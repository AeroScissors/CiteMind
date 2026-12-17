"""Scheduled monitoring: the worker queues monitor runs only for authorised
projects that turned monitoring on, respects the interval and the cap."""
from datetime import timedelta

from conftest import make_project
from fastapi.testclient import TestClient

from citemind.api.main import create_app
from citemind.models import AgentRun
from citemind.worker import schedule_monitoring


def test_monitoring_setting_saved_over_api(db, demo_site):
    p = make_project(db, demo_site)
    with TestClient(create_app()) as c:
        r = c.patch(f"/api/projects/{p.id}", json={"monitoring": {"enabled": True, "interval_hours": 24, "max_runs": 2}})
        assert r.status_code == 200
        assert r.json()["settings"]["monitoring"] == {"enabled": True, "interval_hours": 24, "max_runs": 2}
        assert c.patch(f"/api/projects/{p.id}", json={"monitoring": {"interval_hours": 1}}).status_code == 422


def test_schedule_respects_switch_authorisation_interval_and_cap(db, demo_site):
    off = make_project(db, demo_site)
    unauth = make_project(db, demo_site, monitoring={"enabled": True, "interval_hours": 24})
    unauth.authorised_domains = []
    on = make_project(db, demo_site, monitoring={"enabled": True, "interval_hours": 24, "max_runs": 2})
    db.commit()

    first = schedule_monitoring(db)
    assert len(first) == 1
    run = db.get(AgentRun, first[0])
    assert run.project_id == on.id and run.kind == "monitor" and run.status == "queued"
    assert off.id != on.id and unauth.id != on.id

    # Still queued: nothing new while a run is active.
    assert schedule_monitoring(db) == []
    run.status = "succeeded"
    db.commit()
    # Interval not passed yet.
    assert schedule_monitoring(db) == []
    run.created_at = run.created_at - timedelta(hours=25)
    db.commit()
    second = schedule_monitoring(db)
    assert len(second) == 1
    r2 = db.get(AgentRun, second[0])
    r2.status = "succeeded"
    r2.created_at = r2.created_at - timedelta(hours=25)
    db.commit()
    # Cap of two monitor runs reached.
    assert schedule_monitoring(db) == []
