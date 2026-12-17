"""Command line entry point: ``citemind <command>``."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _alembic_cfg():
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def cmd_migrate(_: argparse.Namespace) -> None:
    from alembic import command

    command.upgrade(_alembic_cfg(), "head")
    print("database is at the latest migration")


def cmd_worker(_: argparse.Namespace) -> None:
    from .worker import main

    main()


def cmd_demo_site(a: argparse.Namespace) -> None:
    from .demo_server import _Handler, serve

    srv = serve(a.host, a.port, public_url=a.public_url)
    print(f"Demo site (fictional business) at {_Handler.root_url}/")
    srv.serve_forever()


def make_demo_project(db, url: str, *, name: str = "Demo: Northwind Cycle Works (fictional)") -> int:
    """Create the clearly labelled demo project for the fictional demo site."""
    from urllib.parse import urlsplit

    from .models import Project

    url = url.rstrip("/") + "/"
    host = urlsplit(url).hostname or ""
    p = Project(name=name, website_url=url,
                business_description="DEMO DATA. A fictional bicycle repair shop used to show CiteMind end to end.",
                authorised_domains=[host],
                settings={"brand_name": "Northwind Cycle Works", "category": "bike repair shop", "location": "Lakeside",
                          "demo": True, "competitors": [{"name": "Spoke & Chain", "domain": "spokechain.example"},
                                                        {"name": "Lakeside Bikes", "domain": None}]})
    db.add(p)
    db.commit()
    return p.id


def cmd_demo(a: argparse.Namespace) -> None:
    """Create the clearly labelled demo project (fictional business, mock
    provider) and run one audit synchronously."""
    from .config import get_settings
    from .db import SessionLocal
    from .models import Project
    from .orchestrator import engine

    settings = get_settings()
    if settings.provider_list != ["mock"] and not a.allow_real:
        sys.exit("CITEMIND_PROVIDERS includes real providers; pass --allow-real to spend real API calls on the demo")
    with SessionLocal() as db:
        pid = make_demo_project(db, a.url)
        run = engine.create_run(db, db.get(Project, pid), "audit")
        rid = run.id
    status = engine.execute_run(rid)
    print(f"demo project {pid}, run {rid}: {status}")


def cmd_nvidia_live(a: argparse.Namespace) -> None:
    from .llm.live import main as live_main
    raise SystemExit(live_main(["--json-out", a.json_out] if a.json_out else []))


def cmd_nvidia_smoke(a: argparse.Namespace) -> None:
    from .llm.smoke import main as smoke_main
    raise SystemExit(smoke_main(["--json-out", a.json_out] if a.json_out else []))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="citemind")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(fn=cmd_migrate)
    sub.add_parser("worker", help="run the background worker").set_defaults(fn=cmd_worker)
    d = sub.add_parser("demo-site", help="serve the fictional demo website")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8765)
    d.add_argument("--public-url", default=None)
    d.set_defaults(fn=cmd_demo_site)
    m = sub.add_parser("demo", help="create the demo project and run an audit with the mock provider")
    m.add_argument("--url", default="http://127.0.0.1:8765/", help="where the demo site is served")
    m.add_argument("--allow-real", action="store_true")
    m.set_defaults(fn=cmd_demo)
    n = sub.add_parser("nvidia-smoke", help="live check of the NVIDIA NIM key and model (makes real requests)")
    n.add_argument("--json-out", default=None)
    n.set_defaults(fn=cmd_nvidia_smoke)
    lv = sub.add_parser("nvidia-live", help="live test of the full pipeline with NVIDIA NIM (makes real requests)")
    lv.add_argument("--json-out", default=None)
    lv.set_defaults(fn=cmd_nvidia_live)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
