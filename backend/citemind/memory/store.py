"""Persistent agent memory with semantic retrieval (pgvector on PostgreSQL)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import Float, select
from sqlalchemy.orm import Session

from ..models import MemoryRecord
from .embedding import cosine, embed


def remember(db: Session, project_id: int, kind: str, content: str, *, strategy_key: str | None = None,
             data: dict[str, Any] | None = None, run_id: int | None = None, experiment_id: int | None = None) -> MemoryRecord:
    rec = MemoryRecord(project_id=project_id, kind=kind, content=content[:4000], strategy_key=strategy_key,
                       data=data or {}, run_id=run_id, experiment_id=experiment_id, embedding=embed(content))
    db.add(rec)
    db.flush()
    return rec


def recall(db: Session, project_id: int, query: str, *, kinds: list[str] | None = None, limit: int = 5) -> list[tuple[MemoryRecord, float]]:
    q = embed(query)
    stmt = select(MemoryRecord).where(MemoryRecord.project_id == project_id)
    if kinds:
        stmt = stmt.where(MemoryRecord.kind.in_(kinds))
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        dist = MemoryRecord.embedding.op("<=>", return_type=Float)(q)  # pgvector cosine distance
        rows = db.execute(stmt.add_columns(dist.label("d")).order_by(dist).limit(limit)).all()
        return [(r[0], 1 - float(r[1])) for r in rows]
    recs = db.scalars(stmt).all()
    scored = sorted(((r, cosine(q, r.embedding or [])) for r in recs), key=lambda x: -x[1])
    return scored[:limit]
