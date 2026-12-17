"""FastAPI application."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal
from ..models import AgentRun
from ..orchestrator import engine
from ..security.redact import install_log_redaction, redact
from .deps import require_token
from .routers import data, optimisation, projects, runs, system

log = logging.getLogger("citemind.api")


def _resume_inline_runs() -> None:
    """In inline mode the API process runs the agents itself. Runs that
    were interrupted by a restart are re-queued and resumed from their last
    checkpoint."""
    with SessionLocal() as db:
        engine.recover_stale(db, stale_seconds=0)
        for run_id in db.scalars(select(AgentRun.id).where(AgentRun.status == "queued")).all():
            engine.submit_inline(run_id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    install_log_redaction()
    if get_settings().execution_mode == "inline":
        try:
            _resume_inline_runs()
        except Exception:  # database may not be migrated yet
            log.warning("could not resume runs at startup; is the database migrated?", exc_info=True)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="CiteMind API", version="0.1.0", lifespan=lifespan,
                  description="AI search visibility monitoring and evidence-backed optimisation.")
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                       allow_credentials=False, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "Last-Event-ID"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # pragma: no cover - safety net
        log.error("unhandled error on %s: %s", request.url.path, redact(repr(exc)))
        return JSONResponse(status_code=500, content={"detail": "internal error; see server logs"})

    deps = [Depends(require_token)]
    app.include_router(system.router, prefix="/api", dependencies=deps)
    for r in (projects.router, runs.router, data.router, optimisation.router):
        app.include_router(r, prefix="/api", dependencies=deps)
    return app


app = create_app()
