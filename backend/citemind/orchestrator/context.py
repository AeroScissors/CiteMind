"""Execution context passed to every agent step."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from ..config import Settings
from ..models import AgentEvent, AgentRun, Project, utcnow
from ..security.redact import redact


class BudgetExceeded(Exception):
    pass


class RunCancelled(Exception):
    pass


@dataclass
class StepContext:
    db: Session
    run: AgentRun
    project: Project
    settings: Settings
    step: str
    agent: str
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    started: float = field(default_factory=time.monotonic)

    @property
    def budget(self) -> dict[str, Any]:
        return self.run.budget

    def emit(self, type_: str, message: str, data: dict[str, Any] | None = None, level: str = "info") -> None:
        self.db.add(AgentEvent(run_id=self.run.id, step=self.step, agent=self.agent, level=level, type=type_,
                               message=redact(message)[:2000], data=data or {}))
        self.run.heartbeat_at = utcnow()
        self.db.commit()

    def check_cancel_and_time(self) -> None:
        self.db.refresh(self.run, ["cancel_requested"])
        if self.run.cancel_requested:
            raise RunCancelled()
        started = self.run.started_at
        if started is not None:
            elapsed = (utcnow() - started).total_seconds()
            if elapsed > float(self.budget.get("max_seconds", self.settings.run_max_seconds)):
                raise BudgetExceeded(f"run time limit of {self.budget.get('max_seconds')}s reached")

    def usage(self) -> dict[str, Any]:
        u = dict(self.run.usage or {})
        u.setdefault("ai_requests", 0)
        u.setdefault("cost_usd", 0.0)
        u.setdefault("unpriced_requests", 0)
        u.setdefault("cached_requests", 0)
        return u

    def can_spend(self) -> tuple[bool, str | None]:
        u = self.usage()
        if u["ai_requests"] >= int(self.budget.get("max_ai_requests", 0)):
            return False, f"AI request limit ({self.budget.get('max_ai_requests')}) reached"
        if u["cost_usd"] >= float(self.budget.get("max_cost_usd", 0)):
            return False, f"cost limit (${self.budget.get('max_cost_usd')}) reached"
        return True, None

    def add_usage(self, *, cost: float | None, cached: bool, is_mock: bool) -> None:
        u = self.usage()
        if not cached:
            u["ai_requests"] += 1
        else:
            u["cached_requests"] += 1
        if cost is None and not is_mock:
            u["unpriced_requests"] += 1
        elif cost:
            u["cost_usd"] = round(u["cost_usd"] + cost, 6)
        self.run.usage = u
