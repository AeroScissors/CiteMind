"""Recommendations, human approvals, experiments, memory and learning.

CiteMind never edits a website itself. Approving a recommendation records
the decision and opens an experiment; the person makes the change on their
site, marks it implemented, and later asks for an evaluation run that
compares the same benchmark prompts against the baseline run."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...memory.learning import posterior_mean
from ...memory.store import recall, remember
from ...models import (
    ApprovalRequest,
    Experiment,
    MemoryRecord,
    Project,
    Recommendation,
    StrategyStat,
    utcnow,
)
from ...optimisation.recommender import STRATEGIES
from .. import serializers as S
from ..deps import project_or_404
from ..schemas import Decision, EvaluateIn, ImplementedIn, MemorySearch
from .runs import start_run

router = APIRouter(tags=["optimisation"])


def _aware(dt):
    from datetime import timezone

    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


@router.get("/projects/{project_id}/recommendations")
def recommendations(p: Project = Depends(project_or_404), db: Session = Depends(get_db), status: str | None = None):
    stmt = select(Recommendation).where(Recommendation.project_id == p.id)
    if status:
        stmt = stmt.where(Recommendation.status == status)
    rows = db.scalars(stmt.order_by(Recommendation.created_at.desc(), Recommendation.priority.desc())).all()
    approvals = {a.recommendation_id: a for a in db.scalars(select(ApprovalRequest).where(
        ApprovalRequest.project_id == p.id, ApprovalRequest.recommendation_id.is_not(None))).all()}
    exps = db.scalars(select(Experiment).where(Experiment.project_id == p.id)).all()
    exp_by_rec = {rid: e for e in exps for rid in (e.recommendation_ids or [])}
    out = []
    for r in rows:
        d = S.recommendation(r)
        a = approvals.get(r.id)
        d["approval"] = S.approval(a) if a else None
        e = exp_by_rec.get(r.id)
        d["experiment_id"] = e.id if e else None
        d["strategy_label"] = STRATEGIES.get(r.strategy_key, r.strategy_key)
        out.append(d)
    return out


@router.get("/projects/{project_id}/approvals")
def approvals(p: Project = Depends(project_or_404), db: Session = Depends(get_db), status: str | None = "pending"):
    stmt = select(ApprovalRequest).where(ApprovalRequest.project_id == p.id)
    if status:
        stmt = stmt.where(ApprovalRequest.status == status)
    return [S.approval(a) for a in db.scalars(stmt.order_by(ApprovalRequest.created_at.desc())).all()]


@router.post("/approvals/{approval_id}/decision")
def decide(approval_id: int, body: Decision, db: Session = Depends(get_db)):
    a = db.get(ApprovalRequest, approval_id)
    if a is None:
        raise HTTPException(status_code=404, detail="approval request not found")
    if a.status != "pending":
        raise HTTPException(status_code=409, detail=f"already {a.status}")
    a.status = "approved" if body.decision == "approve" else "rejected"
    a.decided_by = body.decided_by or "dashboard user"
    a.decision_note = body.note
    a.decided_at = utcnow()
    result: dict = {"approval": None, "experiment": None}
    rec = db.get(Recommendation, a.recommendation_id) if a.recommendation_id else None
    if a.action == "apply_recommendation" and rec is not None:
        if a.status == "approved":
            rec.status = "approved"
            project = db.get(Project, a.project_id)
            wait = int((project.settings or {}).get("experiment_min_wait_days") or get_settings().experiment_min_wait_days)
            exp = Experiment(project_id=a.project_id, strategy_key=rec.strategy_key, recommendation_ids=[rec.id],
                             hypothesis=f"Applying '{rec.title}' will raise the brand mention rate for the benchmark prompts.",
                             baseline_run_id=rec.run_id, status="awaiting_implementation", min_wait_days=wait,
                             result={})
            db.add(exp)
            db.flush()
            a.experiment_id = exp.id
            result["experiment"] = S.experiment(exp)
        else:
            rec.status = "rejected"
            remember(db, a.project_id, "strategy_note",
                     f"You declined '{rec.title}' ({rec.strategy_key})." + (f" Note: {body.note}" if body.note else ""),
                     strategy_key=rec.strategy_key, data={"declined": True})
    db.commit()
    result["approval"] = S.approval(a)
    return result


@router.get("/projects/{project_id}/experiments")
def experiments(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    rows = db.scalars(select(Experiment).where(Experiment.project_id == p.id).order_by(Experiment.created_at.desc())).all()
    out = []
    for e in rows:
        d = S.experiment(e)
        if e.implemented_at:
            ready = _aware(e.implemented_at) + timedelta(days=e.min_wait_days)
            d["evaluate_after"] = S.ts(ready)
            d["wait_passed"] = utcnow() >= ready
        out.append(d)
    return out


def _exp(db: Session, experiment_id: int) -> Experiment:
    e = db.get(Experiment, experiment_id)
    if e is None:
        raise HTTPException(status_code=404, detail="experiment not found")
    return e


@router.post("/experiments/{experiment_id}/implemented")
def mark_implemented(experiment_id: int, body: ImplementedIn, db: Session = Depends(get_db)):
    e = _exp(db, experiment_id)
    if e.status != "awaiting_implementation":
        raise HTTPException(status_code=409, detail=f"experiment is {e.status}")
    e.status = "awaiting_evaluation"
    e.implemented_at = utcnow()
    e.result = {**(e.result or {}), "implementation_note": body.note}
    for rid in e.recommendation_ids or []:
        r = db.get(Recommendation, rid)
        if r:
            r.status = "implemented"
    db.commit()
    return S.experiment(e)


@router.post("/experiments/{experiment_id}/evaluate")
def evaluate(experiment_id: int, body: EvaluateIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    e = _exp(db, experiment_id)
    if e.status not in ("awaiting_evaluation", "evaluating", "evaluated"):
        raise HTTPException(status_code=409, detail=f"experiment is {e.status}; mark it implemented first")
    ready = _aware(e.implemented_at) + timedelta(days=e.min_wait_days)
    early = utcnow() < ready
    if early and not body.allow_early:
        raise HTTPException(status_code=409, detail=f"the recommended wait for AI search to pick up the change ends {ready.date()}; "
                                                    "set allow_early to evaluate anyway (it will be marked as early)")
    project = db.get(Project, e.project_id)
    e.result = {**(e.result or {}), "evaluated_early": early}
    db.commit()
    run = start_run(db, project, "evaluation", body.providers, None, background, experiment_id=e.id)
    e.status = "evaluating"
    db.commit()
    return {"experiment": S.experiment(e), "run": S.run(run, with_steps=False)}


@router.post("/experiments/{experiment_id}/abandon")
def abandon(experiment_id: int, db: Session = Depends(get_db)):
    e = _exp(db, experiment_id)
    if e.status in ("evaluated", "abandoned"):
        raise HTTPException(status_code=409, detail=f"experiment is {e.status}")
    e.status = "abandoned"
    db.commit()
    return S.experiment(e)


@router.get("/projects/{project_id}/memory")
def memory(p: Project = Depends(project_or_404), db: Session = Depends(get_db), kind: str | None = None,
           limit: int = Query(100, le=500)):
    stmt = select(MemoryRecord).where(MemoryRecord.project_id == p.id)
    if kind:
        stmt = stmt.where(MemoryRecord.kind == kind)
    return [S.memory(m) for m in db.scalars(stmt.order_by(MemoryRecord.created_at.desc()).limit(limit)).all()]


@router.post("/projects/{project_id}/memory/search")
def memory_search(body: MemorySearch, p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    return [S.memory(m, sim) for m, sim in recall(db, p.id, body.query, kinds=body.kinds, limit=body.limit)]


@router.get("/projects/{project_id}/strategies")
def strategies(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    stats = {s.strategy_key: s for s in db.scalars(select(StrategyStat).where(StrategyStat.project_id == p.id)).all()}
    out = []
    for key, label in STRATEGIES.items():
        s = stats.get(key)
        out.append({"key": key, "label": label, "successes": s.successes if s else 0, "failures": s.failures if s else 0,
                    "inconclusive": s.inconclusive if s else 0, "posterior_mean": round(posterior_mean(s), 4),
                    "evidence_is_mock": bool(s and s.evidence_is_mock), "updated_at": S.ts(s.updated_at) if s else None})
    return out
