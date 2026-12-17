"""Durable workflow engine (the Orchestrator agent).

Why not LangGraph: CiteMind's pipeline is a fixed, auditable sequence of
deterministic steps whose state already lives in PostgreSQL. A small engine
that checkpoints each step's output to ``agent_steps`` gives resumable,
inspectable runs with no extra service, and every decision stays testable
without an LLM. The step interface (context in, JSON checkpoint out) maps
directly onto LangGraph nodes if model-driven planning is added later.
"""
from __future__ import annotations

import logging
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..db import SessionLocal
from ..models import AgentEvent, AgentRun, AgentStep, Project, utcnow
from ..providers.base import ProviderError
from ..security.redact import redact
from .context import BudgetExceeded, RunCancelled, StepContext
from .steps import STEP_FUNCS, WORKFLOWS, StepError

log = logging.getLogger("citemind.orchestrator")
TERMINAL = {"succeeded", "failed", "cancelled", "budget_exceeded"}


def plan_for(kind: str) -> list[dict[str, Any]]:
    names = WORKFLOWS[kind]
    return [{"name": n, "agent": STEP_FUNCS[n][0], "depends_on": names[i - 1:i]} for i, n in enumerate(names)]


def create_run(db: Session, project: Project, kind: str = "audit", *, settings: Settings | None = None,
               experiment_id: int | None = None, providers: list[str] | None = None,
               budget_overrides: dict[str, Any] | None = None) -> AgentRun:
    if kind not in WORKFLOWS:
        raise ValueError(f"unknown workflow {kind!r}")
    settings = settings or get_settings()
    budget = settings.default_budget()
    budget.setdefault("max_citation_fetches", 20)
    budget.update({k: v for k, v in (project.settings or {}).get("budget", {}).items() if k in budget})
    budget.update({k: v for k, v in (budget_overrides or {}).items() if k in budget})
    provs = providers or settings.provider_list
    run = AgentRun(project_id=project.id, kind=kind, status="queued", plan=plan_for(kind), budget=budget,
                   usage={}, providers=provs, uses_mock="mock" in provs, experiment_id=experiment_id)
    db.add(run)
    db.flush()
    for i, step in enumerate(run.plan):
        db.add(AgentStep(run_id=run.id, position=i, name=step["name"], agent=step["agent"], depends_on=step["depends_on"]))
    db.add(AgentEvent(run_id=run.id, agent="orchestrator", type="status",
                      message=f"Planned {kind} workflow with {len(run.plan)} steps",
                      data={"plan": [s["name"] for s in run.plan], "providers": provs, "budget": budget}))
    db.commit()
    return run


def _event(db: Session, run: AgentRun, message: str, *, step: str | None = None, level: str = "info",
           type_: str = "status", data: dict[str, Any] | None = None) -> None:
    db.add(AgentEvent(run_id=run.id, step=step, agent="orchestrator", level=level, type=type_,
                      message=redact(message)[:2000], data=data or {}))
    db.commit()


def execute_run(run_id: int, *, settings: Settings | None = None, worker_id: str = "inline") -> str:
    """Execute (or resume) a run. Returns its final status."""
    settings = settings or get_settings()
    db = SessionLocal()
    try:
        run = db.get(AgentRun, run_id)
        if run is None:
            raise ValueError(f"run {run_id} not found")
        if run.status in TERMINAL:
            return run.status
        project = db.get(Project, run.project_id)
        run.status = "running"
        run.worker_id = worker_id
        run.started_at = run.started_at or utcnow()
        run.heartbeat_at = utcnow()
        db.commit()
        resumed = any(s.status == "succeeded" for s in run.steps)
        _event(db, run, "Resuming from last checkpoint" if resumed else "Run started")
        outputs: dict[str, dict[str, Any]] = {s.name: s.output for s in run.steps if s.status == "succeeded"}
        max_retries = int(run.budget.get("max_retries", 2))

        for step in run.steps:
            if step.status in ("succeeded", "skipped"):
                continue
            agent, fn = STEP_FUNCS[step.name]
            ctx = StepContext(db=db, run=run, project=project, settings=settings, step=step.name, agent=agent,
                              outputs=outputs)
            while True:
                step.status = "running"
                step.attempts += 1
                step.started_at = utcnow()
                step.error = None
                run.current_step = step.name
                db.commit()
                ctx.emit("status", f"{agent} agent started {step.name}", {"attempt": step.attempts})
                try:
                    ctx.check_cancel_and_time()
                    out = fn(ctx) or {}
                    step.output = out
                    step.status = "succeeded"
                    step.finished_at = utcnow()
                    outputs[step.name] = out
                    db.commit()
                    ctx.emit("status", f"{agent} agent finished {step.name}")
                    break
                except RunCancelled:
                    db.rollback()
                    step.status = "pending"
                    run.status = "cancelled"
                    run.finished_at = utcnow()
                    db.commit()
                    _event(db, run, "Run cancelled by user", step=step.name, level="warning")
                    return run.status
                except BudgetExceeded as exc:
                    db.rollback()
                    step.status = "failed"
                    step.error = str(exc)
                    run.status = "budget_exceeded"
                    run.error = str(exc)
                    run.finished_at = utcnow()
                    db.commit()
                    _event(db, run, f"Budget limit reached: {exc}", step=step.name, level="error", type_="budget")
                    return run.status
                except Exception as exc:  # noqa: BLE001 - every failure is recorded
                    db.rollback()
                    retryable = not isinstance(exc, StepError) and (
                        not isinstance(exc, ProviderError) or exc.retryable)
                    msg = redact(f"{type(exc).__name__}: {exc}")
                    log.warning("step %s failed: %s", step.name, msg)
                    step.error = msg[:2000]
                    if retryable and step.attempts <= max_retries:
                        step.status = "pending"
                        db.commit()
                        _event(db, run, f"{step.name} failed, retrying ({step.attempts}/{max_retries})",
                               step=step.name, level="warning", type_="error",
                               data={"trace": redact(traceback.format_exc()[-1500:])})
                        continue
                    step.status = "failed"
                    step.finished_at = utcnow()
                    run.status = "failed"
                    run.error = msg[:2000]
                    run.finished_at = utcnow()
                    db.commit()
                    _event(db, run, f"Run failed at {step.name}: {msg}", step=step.name, level="error", type_="error")
                    return run.status
        run.status = "succeeded"
        run.current_step = None
        run.finished_at = utcnow()
        db.commit()
        _event(db, run, "Run completed")
        return run.status
    finally:
        db.close()


def resume_run(db: Session, run: AgentRun) -> AgentRun:
    """Re-queue a failed, cancelled or interrupted run; succeeded steps are kept."""
    if run.status == "succeeded":
        raise ValueError("run already succeeded")
    run.status = "queued"
    run.cancel_requested = False
    run.error = None
    run.finished_at = None
    run.started_at = None  # the time budget restarts on resume
    for s in run.steps:
        if s.status in ("failed", "running"):
            s.status = "pending"
            s.attempts = 0
    db.commit()
    _event(db, run, "Run re-queued for resume")
    return run


_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def submit_inline(run_id: int) -> None:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="citemind-run")
    _executor.submit(_safe_execute, run_id)


def _safe_execute(run_id: int) -> None:
    try:
        execute_run(run_id)
    except Exception:  # pragma: no cover - logged for operators
        log.exception("run %s crashed", run_id)


def claim_next(db: Session, worker_id: str) -> int | None:
    stmt = select(AgentRun).where(AgentRun.status == "queued").order_by(AgentRun.created_at).limit(1)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    run = db.scalar(stmt)
    if run is None:
        return None
    run.status = "running"
    run.worker_id = worker_id
    run.heartbeat_at = utcnow()
    db.commit()
    return run.id


def recover_stale(db: Session, stale_seconds: int = 180) -> list[int]:
    """Re-queue runs whose worker stopped heartbeating (crash or restart)."""
    now = utcnow()
    out = []
    for run in db.scalars(select(AgentRun).where(AgentRun.status == "running")).all():
        hb = run.heartbeat_at
        if hb is not None and hb.tzinfo is None:
            from datetime import timezone

            hb = hb.replace(tzinfo=timezone.utc)
        if hb is None or (now - hb).total_seconds() > stale_seconds:
            resume_run(db, run)
            out.append(run.id)
    return out
