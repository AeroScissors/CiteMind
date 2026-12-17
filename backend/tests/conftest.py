"""Shared fixtures. Tests use a PostgreSQL database (with pgvector) named by
CITEMIND_TEST_DATABASE_URL; the schema is rebuilt at session start."""
from __future__ import annotations

import os

TEST_DB = os.environ.get("CITEMIND_TEST_DATABASE_URL",
                         "postgresql+psycopg://citemind:citemind@localhost:5432/citemind_test")
os.environ["CITEMIND_DATABASE_URL"] = TEST_DB
os.environ["CITEMIND_CRAWL_ALLOW_HOSTS"] = "127.0.0.1"
os.environ["CITEMIND_CRAWL_DELAY_SECONDS"] = "0"
os.environ["CITEMIND_PROVIDERS"] = "mock"
os.environ["CITEMIND_EXECUTION_MODE"] = "inline"
os.environ["CITEMIND_LLM_PROVIDER"] = "mock"
for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "PERPLEXITY_API_KEY", "CITEMIND_API_TOKEN",
          "NVIDIA_API_KEY", "NVIDIA_MODEL", "NVIDIA_BASE_URL"):
    os.environ.pop(k, None)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import citemind.models  # noqa: E402,F401
from citemind.config import reset_settings_cache  # noqa: E402
from citemind.db import Base, SessionLocal, configure_engine  # noqa: E402
from citemind.demo_server import serve  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    eng = configure_engine(TEST_DB)
    with eng.begin() as c:
        if eng.dialect.name == "postgresql":
            c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(eng)
    yield eng


@pytest.fixture()
def db(engine):
    names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with engine.begin() as c:
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch):
    reset_settings_cache()
    yield
    reset_settings_cache()


@pytest.fixture(scope="session")
def demo_site():
    srv = serve(port=0, background=True)
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def make_project(db, root: str, **settings):
    from citemind.models import Project

    base = {"brand_name": "Northwind Cycle Works", "category": "bike repair shop", "location": "Lakeside",
            "competitors": [{"name": "Spoke & Chain", "domain": "spokechain.example"}, {"name": "Lakeside Bikes"}]}
    base.update(settings)
    p = Project(name="Demo", website_url=root.rstrip("/") + "/", business_description="Fictional bike repair workshop (demo data).",
                authorised_domains=["127.0.0.1"], settings=base)
    db.add(p)
    db.commit()
    return p


def pytest_collection_modifyitems(config, items):
    """CITEMIND_SKIP_DB_TESTS=1 skips every test that needs the database, for
    jobs that run the client tests without Postgres."""
    if os.environ.get("CITEMIND_SKIP_DB_TESTS") != "1":
        return
    skip = pytest.mark.skip(reason="needs the database (CITEMIND_SKIP_DB_TESTS=1)")
    for item in items:
        if {"db", "engine"} & set(getattr(item, "fixturenames", ())):
            item.add_marker(skip)
