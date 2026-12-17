from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import SessionLocal, get_db
from ...models import AgentEvent, AgentRun, Project
from ...orchestrator import engine
from ...providers.registry import provider_statuses
from .. import serializers as S
from ..deps import project_or_404
from ..schemas import RunCreate

router = APIRouter(tags=["runs"])


def _validate_providers(providers: list[str] | None) -> list[str]:
    settings = get_settings()
    wanted = [p.lower() for p in (providers or settings.provider_list)]
    statuses = {s.id: s for s in provider_statuses(settings)}
    bad = [p for p in wanted if p not in statuses]
    if bad:
        raise HTTPException(status_code=422, detail=f"unknown provider(s): {', '.join(bad)}")
    unconfigured = [f"{p} ({statuses[p].reason})" for p in wanted if not statuses[p].configured]
    if unconfigured:
        # Never fall back to mock silently.
        raise HTTPException(status_code=422, detail="provider not configured: " + "; ".join(unconfigured))
    return wanted


def start_run(db: Session, project: Project, kind: str, providers: list[str] | None, budget: dict | None,
              background: BackgroundTasks | None = None, experiment_id: int | None = None) -> AgentRun:
    active = db.scalar(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.status.in_(["queued", "running"])))
    if active:
        raise HTTPException(status_code=409, detail=f"run {active.id} is already {active.status} for this project")
    provs = _validate_providers(providers)
    run = engine.create_run(db, project, kind, providers=provs, budget_overrides=budget, experiment_id=experiment_id)
    if get_settings().execution_mode == "inline":
        engine.submit_inline(run.id)
    return run


@router.get("/projects/{project_id}/runs")
def list_runs(p: Project = Depends(project_or_404), db: Session = Depends(get_db), limit: int = Query(50, le=200)):
    runs = db.scalars(select(AgentRun).where(AgentRun.project_id == p.id).order_by(AgentRun.created_at.desc()).limit(limit)).all()
    return [S.run(r, with_steps=False) for r in runs]


@router.post("/projects/{project_id}/runs", status_code=201)
def create_run(body: RunCreate, background: BackgroundTasks, p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    if not p.authorised_domains:
        raise HTTPException(status_code=422, detail="confirm you are authorised to crawl this site first")
    run = start_run(db, p, body.kind, body.providers, body.budget.as_dict() if body.budget else None, background)
    return S.run(run)


def _run_or_404(run_id: int, db: Session) -> AgentRun:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    return S.run(_run_or_404(run_id, db))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: Session = Depends(get_db)):
    run = _run_or_404(run_id, db)
    if run.status in engine.TERMINAL:
        raise HTTPException(status_code=409, detail=f"run is already {run.status}")
    run.cancel_requested = True
    if run.status == "queued":
        run.status = "cancelled"
    db.add(AgentEvent(run_id=run.id, agent="orchestrator", type="status", level="warning", message="Cancel requested"))
    db.commit()
    return S.run(run)


@router.post("/runs/{run_id}/resume")
def resume(run_id: int, db: Session = Depends(get_db)):
    run = _run_or_404(run_id, db)
    if run.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    try:
        engine.resume_run(db, run)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if get_settings().execution_mode == "inline":
        engine.submit_inline(run.id)
    return S.run(run)


@router.get("/runs/{run_id}/events")
def list_events(run_id: int, after: int = 0, limit: int = Query(500, le=2000), db: Session = Depends(get_db)):
    _run_or_404(run_id, db)
    evs = db.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id, AgentEvent.id > after)
                     .order_by(AgentEvent.id).limit(limit)).all()
    return [S.event(e) for e in evs]


@router.get("/runs/{run_id}/stream")
async def stream(run_id: int, request: Request, after: int = 0):
    """Server-sent events: one `event` message per stored agent event, plus a
    `run` message whenever status changes. Ends when the run finishes."""
    with SessionLocal() as db:
        _run_or_404(run_id, db)
    last_id = after
    # Honour the SSE reconnect header.
    hdr = request.headers.get("last-event-id")
    if hdr and hdr.isdigit():
        last_id = int(hdr)

    async def gen():
        nonlocal last_id
        last_status = None
        idle = 0
        while True:
            if await request.is_disconnected():
                return
            with SessionLocal() as db:
                run = db.get(AgentRun, run_id)
                evs = db.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id, AgentEvent.id > last_id)
                                 .order_by(AgentEvent.id).limit(200)).all()
                for e in evs:
                    last_id = e.id
                    yield f"id: {e.id}\nevent: agent_event\ndata: {json.dumps(S.event(e))}\n\n"
                snapshot = S.run(run)
            key = (snapshot["status"], snapshot["current_step"], json.dumps(snapshot["usage"], sort_keys=True),
                   tuple(s["status"] for s in snapshot["steps"]))
            if key != last_status:
                last_status = key
                yield f"event: run\ndata: {json.dumps(snapshot)}\n\n"
            if snapshot["status"] in engine.TERMINAL and not evs:
                yield "event: end\ndata: {}\n\n"
                return
            idle = 0 if evs else idle + 1
            if idle and idle % 15 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
