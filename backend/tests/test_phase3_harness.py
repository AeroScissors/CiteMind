"""The Phase 3 evaluation harness keeps its splits apart and records both
the Phase 2 and the Phase 3 view of the same answers."""
import pytest

from citemind.config import get_settings
from citemind.validation import phase3


def test_splits_do_not_share_sites_or_domains():
    tuning, holdout = phase3.load_split("tuning"), phase3.load_split("holdout")
    assert {s["id"] for s in tuning["sites"]}.isdisjoint({s["id"] for s in holdout["sites"]})
    assert {s["domain"] for s in tuning["sites"]}.isdisjoint({s["domain"] for s in holdout["sites"]})
    assert all(s["split"] == "holdout" for s in holdout["sites"])
    assert sum(len(phase3.questions_for(s)) for s in holdout["sites"]) == 32
    tuning_q = {q["q"] for s in tuning["sites"] for q in s["questions"]}
    assert tuning_q.isdisjoint({q for s in holdout["sites"] for q in s["holdout_prompts"]})


def test_overlap_is_refused(monkeypatch, tmp_path):
    import json

    h = json.loads(phase3.SPLITS["holdout"].read_text())
    t = json.loads(phase3.SPLITS["tuning"].read_text())
    h["sites"][0]["domain"] = t["sites"][0]["domain"]
    f = tmp_path / "h.json"
    f.write_text(json.dumps(h))
    monkeypatch.setitem(phase3.SPLITS, "holdout", f)
    with pytest.raises(SystemExit):
        phase3.load_split("holdout")


def test_run_site_on_the_demo_site(db, demo_site):
    site = {"id": "demo", "split": "holdout", "url": demo_site + "/", "domain": "127.0.0.1",
            "brand": "Northwind Cycle Works", "aliases": ["Northwind"],
            "project": {"description": "Fictional bike repair workshop (demo data).", "category": "bike repair shop",
                        "location": "Lakeside", "competitors": [{"name": "Spoke & Chain", "aliases": ["S&C"]}]},
            "holdout_prompts": ["Where can I get my bike serviced in Lakeside?", "Who fixes e-bike brakes in Lakeside?"]}
    data = phase3.run_site(site, get_settings(), rounds=2, pages=5, provider="mock")
    assert data["status"] == "succeeded", data.get("status")
    assert len(data["responses"]) == 4 and {r["trial"] for r in data["responses"]} == {0, 1}
    r = data["responses"][0]
    assert "phase3_mentions" in r and "legacy_mentions" in r
    assert data["page_dump"] and data["offerings_and_questions"]["questions"]["phase3"]
    assert data["disclosure"]["label"] == "Simulated"
    assert "brand_mention_rate|all" in data["repeats"]
