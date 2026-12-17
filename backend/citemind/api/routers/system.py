from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...llm.service import llm_status
from ...providers import budgets
from ...providers.registry import provider_statuses

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"status": "ok", "database": db.bind.dialect.name if db.bind else None}


@router.get("/providers")
def providers(db: Session = Depends(get_db)):
    """Provider status for the settings screen. Keys are never returned:
    only whether one is set."""
    s = get_settings()
    out = []
    for st in provider_statuses(s):
        d = asdict(st)
        d["enabled"] = st.id in s.provider_list
        d["usable"] = d["enabled"] and st.configured
        d["limits"] = budgets.limits_for(s, st.id)
        if d["limits"] and db is not None:
            d["used_today"] = budgets.used_today(db, st.id).to_dict()
        out.append(d)
    return {"active": s.provider_list, "providers": out,
            "price_table_configured": sorted(s.prices.keys()),
            "note": "Set keys and CITEMIND_PROVIDERS in the server environment (.env). Keys are never sent to the browser."}


@router.get("/settings")
def settings():
    s = get_settings()
    return {
        "execution_mode": s.execution_mode,
        "auth_required": bool(s.api_token),
        "budget_defaults": s.default_budget(),
        "crawl": {"max_pages": s.crawl_max_pages, "max_depth": s.crawl_max_depth, "timeout_seconds": s.crawl_timeout_seconds,
                  "max_bytes": s.crawl_max_bytes, "delay_seconds": s.crawl_delay_seconds, "user_agent": s.crawl_user_agent,
                  "render_js": s.crawl_render_js, "allow_private_hosts": sorted(s.allow_hosts)},
        "loop_max_iterations": s.loop_max_iterations,
        "experiment_min_wait_days": s.experiment_min_wait_days,
        "cache_ttl_hours": s.cache_ttl_hours,
        "provider_requests_per_minute": s.provider_requests_per_minute,
    }


@router.get("/llm")
def llm():
    """Analysis model status. The API key is never returned, only whether
    one is set on the server."""
    return llm_status(get_settings())
