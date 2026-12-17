"""Request and token budgets per answer provider.

Paid AI search APIs (OpenAI, Gemini, Perplexity) charge per request, per
token and per web search. Each provider gets its own limits, per run and per
UTC day, on top of the run's overall request and cost limits:

    max_requests_per_run, max_tokens_per_run, max_search_calls_per_run,
    max_requests_per_day, max_tokens_per_day, max_search_calls_per_day,
    max_cost_usd_per_day

Defaults below apply to the paid providers; ``CITEMIND_PROVIDER_BUDGETS``
(JSON, provider id -> limits) replaces them, and a run's budget may lower
them further under ``provider_limits``. A limit of 0 blocks the provider; a
missing limit means no limit of that kind. The mock provider is never
limited. Day totals count every project, because a key's bill does.

Before each request the expected cost of the next request (the run's average
so far, or ``expected_tokens_per_request``) is added to what has been used,
so a request that would cross a token limit is not sent. When one provider
reaches a limit it is skipped for the rest of the run; other providers go on.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

PAID = ("openai", "gemini", "perplexity")
DEFAULT_LIMITS: dict[str, dict[str, float]] = {
    pid: {"max_requests_per_run": 36, "max_tokens_per_run": 150_000, "max_search_calls_per_run": 72,
          "max_requests_per_day": 150, "max_tokens_per_day": 600_000, "max_search_calls_per_day": 300,
          "max_cost_usd_per_day": 5.0, "expected_tokens_per_request": 3_000}
    for pid in PAID
}
KEYS = ("max_requests_per_run", "max_tokens_per_run", "max_search_calls_per_run", "max_requests_per_day",
        "max_tokens_per_day", "max_search_calls_per_day", "max_cost_usd_per_day", "expected_tokens_per_request")


def configured_limits(raw: str | None) -> dict[str, dict[str, float]]:
    limits = {k: dict(v) for k, v in DEFAULT_LIMITS.items()}
    if raw:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("CITEMIND_PROVIDER_BUDGETS must be a JSON object")
        for pid, lim in data.items():
            if not isinstance(lim, dict):
                raise ValueError(f"limits for {pid} must be an object")
            bad = set(lim) - set(KEYS)
            if bad:
                raise ValueError(f"unknown provider limit(s) for {pid}: {sorted(bad)}")
            limits[pid] = {k: float(v) for k, v in lim.items()}
    return limits


def limits_for(settings, provider: str, run_budget: dict[str, Any] | None = None) -> dict[str, float]:
    if provider == "mock":
        return {}
    base = dict(configured_limits(getattr(settings, "provider_budgets", "") or "").get(provider, {}))
    override = ((run_budget or {}).get("provider_limits") or {}).get(provider) or {}
    for k, v in override.items():
        if k in KEYS and v is not None:
            # A run may only tighten a configured limit, never loosen it.
            base[k] = min(float(v), base[k]) if k in base and k != "expected_tokens_per_request" else float(v)
    return base


@dataclass
class Used:
    requests: int = 0
    tokens: int = 0
    search_calls: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"requests": self.requests, "tokens": self.tokens, "search_calls": self.search_calls,
                "cost_usd": round(self.cost_usd, 6)}


def used_today(db: Session, provider: str, now: datetime | None = None) -> Used:
    from ..models import UsageRecord

    now = now or datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    row = db.execute(select(func.count(UsageRecord.id), func.coalesce(func.sum(UsageRecord.input_tokens), 0),
                            func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                            func.coalesce(func.sum(UsageRecord.search_calls), 0),
                            func.coalesce(func.sum(UsageRecord.cost_usd), 0.0))
                     .where(UsageRecord.provider == provider, UsageRecord.cached.is_(False),
                            UsageRecord.created_at >= start)).one()
    return Used(int(row[0]), int(row[1]) + int(row[2]), int(row[3]), float(row[4]))


def used_in_run(run_usage: dict[str, Any], provider: str) -> Used:
    p = ((run_usage or {}).get("providers") or {}).get(provider) or {}
    return Used(int(p.get("requests", 0)), int(p.get("tokens", 0)), int(p.get("search_calls", 0)),
                float(p.get("cost_usd", 0.0)))


def check(limits: dict[str, float], run: Used, day: Used) -> str | None:
    """Reason the next request may not be sent, or None."""
    if not limits:
        return None
    nxt = (run.tokens / run.requests) if run.requests else limits.get("expected_tokens_per_request", 0)
    checks = [("max_requests_per_run", run.requests + 1, "requests this run"),
              ("max_tokens_per_run", run.tokens + nxt, "tokens this run"),
              ("max_search_calls_per_run", run.search_calls + 1, "web searches this run"),
              ("max_requests_per_day", day.requests + 1, "requests today"),
              ("max_tokens_per_day", day.tokens + nxt, "tokens today"),
              ("max_search_calls_per_day", day.search_calls + 1, "web searches today"),
              ("max_cost_usd_per_day", day.cost_usd, "dollars today")]
    for key, would_be, what in checks:
        lim = limits.get(key)
        if lim is None:
            continue
        if key == "max_cost_usd_per_day":
            if would_be >= lim:
                return f"daily cost limit (${lim:g}) reached"
        elif would_be > lim:
            return f"limit of {lim:g} {what} would be exceeded"
    return None


def record(run_usage: dict[str, Any], provider: str, *, tokens: int, search_calls: int, cost: float | None) -> dict:
    u = dict(run_usage or {})
    provs = dict(u.get("providers") or {})
    p = dict(provs.get(provider) or {})
    p["requests"] = int(p.get("requests", 0)) + 1
    p["tokens"] = int(p.get("tokens", 0)) + int(tokens or 0)
    p["search_calls"] = int(p.get("search_calls", 0)) + int(search_calls or 0)
    p["cost_usd"] = round(float(p.get("cost_usd", 0.0)) + float(cost or 0.0), 6)
    provs[provider] = p
    u["providers"] = provs
    return u
