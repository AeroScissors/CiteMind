"""Background worker for CITEMIND_EXECUTION_MODE=worker.

Claims queued runs from PostgreSQL (SELECT ... FOR UPDATE SKIP LOCKED, so
several workers can run side by side), re-queues runs whose worker stopped
heartbeating, and starts scheduled monitoring runs for projects that turned
monitoring on. Monitoring is capped by CITEMIND_LOOP_MAX_ITERATIONS per
project unless the person raises it."""
from __future__ import annotations

import logging
import os
import signal
import socket
import time
from datetime import timedelta, timezone

from sqlalchemy import func, select

from .config import get_settings
from .db import SessionLocal
from .models import AgentRun, Project, utcnow
from .orchestrator import engine
from .security.redact import install_log_redaction

log = logging.getLogger("citemind.worker")
_stop = False


def _handle(sig, frame):  # pragma: no cover - signal path
    global _stop
    _stop = True


def schedule_monitoring(db) -> list[int]:
    """Queue a monitor run for each project whose monitoring interval has
    passed. Settings live in project.settings["monitoring"]:
    {"enabled": true, "interval_hours": 168, "max_runs": 5}."""
    settings = get_settings()
    started = []
    for p in db.scalars(select(Project)).all():
        mon = (p.settings or {}).get("monitoring") or {}
        if not mon.get("enabled") or not p.authorised_domains:
            continue
        interval = max(1, int(mon.get("interval_hours", 168)))
        cap = int(mon.get("max_runs", settings.loop_max_iterations))
        done = db.scalar(select(func.count(AgentRun.id)).where(AgentRun.project_id == p.id, AgentRun.kind == "monitor")) or 0
        if done >= cap:
            continue
        active = db.scalar(select(AgentRun.id).where(AgentRun.project_id == p.id, AgentRun.status.in_(["queued", "running"])))
        if active:
            continue
        last = db.scalar(select(AgentRun).where(AgentRun.project_id == p.id).order_by(AgentRun.created_at.desc()).limit(1))
        last_at = last.created_at if last else None
        if last_at is not None and last_at.tzinfo is None:
            last_at = last_at.replace(tzinfo=timezone.utc)
        if last_at is None or utcnow() - last_at >= timedelta(hours=interval):
            run = engine.create_run(db, p, "monitor")
            started.append(run.id)
            log.info("queued monitor run %s for project %s", run.id, p.id)
    return started


def main(poll_seconds: float = 2.0) -> None:  # pragma: no cover - long-running loop
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    install_log_redaction()
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    last_maintenance = 0.0
    log.info("worker %s started", worker_id)
    while not _stop:
        if time.monotonic() - last_maintenance > 60:
            with SessionLocal() as db:
                recovered = engine.recover_stale(db)
                if recovered:
                    log.warning("re-queued stale runs %s", recovered)
                schedule_monitoring(db)
            last_maintenance = time.monotonic()
        with SessionLocal() as db:
            run_id = engine.claim_next(db, worker_id)
        if run_id is None:
            time.sleep(poll_seconds)
            continue
        log.info("executing run %s", run_id)
        try:
            engine.execute_run(run_id, worker_id=worker_id)
        except Exception:
            log.exception("run %s crashed", run_id)
    log.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()
