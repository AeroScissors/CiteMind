"""Evidence-based strategy learning.

Each strategy keeps a Beta(1 + successes, 1 + failures) posterior over "an
experiment using this strategy improves its target metric". Planning ranks
strategies by posterior mean, so evidence shifts priorities over time. This
is adaptation of future choices, not model retraining or self-modification.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import StrategyStat


def get_stat(db: Session, project_id: int, key: str) -> StrategyStat:
    stat = db.scalar(select(StrategyStat).where(StrategyStat.project_id == project_id, StrategyStat.strategy_key == key))
    if stat is None:
        stat = StrategyStat(project_id=project_id, strategy_key=key, successes=0, failures=0, inconclusive=0,
                            evidence_is_mock=False)
        db.add(stat)
        db.flush()
    return stat


def posterior_mean(stat: StrategyStat | None) -> float:
    if stat is None:
        return 0.5
    return (1 + stat.successes) / (2 + stat.successes + stat.failures)


def strategy_scores(db: Session, project_id: int, *, include_mock: bool = True) -> dict[str, float]:
    """Posterior mean per strategy. Evidence gathered with the mock provider
    is left out when ranking for a real-provider run."""
    stats = db.scalars(select(StrategyStat).where(StrategyStat.project_id == project_id)).all()
    return {s.strategy_key: posterior_mean(s) for s in stats if include_mock or not s.evidence_is_mock}


def record_outcome(db: Session, project_id: int, key: str, outcome: str, *, is_mock: bool = False) -> StrategyStat:
    stat = get_stat(db, project_id, key)
    if is_mock:
        stat.evidence_is_mock = True
    if outcome == "improved":
        stat.successes += 1
    elif outcome == "worse":
        stat.failures += 1
    else:
        stat.inconclusive += 1
    db.flush()
    return stat
