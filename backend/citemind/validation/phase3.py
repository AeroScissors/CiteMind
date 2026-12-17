"""Phase 3 evaluation run: the same real answers scored by the Phase 2 code
and by the Phase 3 code, on either the tuning or the holdout split.

Usage (inside the manual GitHub workflow, where the network is open)::

    python -m citemind.validation.phase3 --split holdout --rounds 3 --json-out out.json

Splits are kept apart on purpose:

* ``tuning`` is the eight Phase 2 sites in ``ground_truth.json``. Phase 3
  rules were adjusted while looking at these.
* ``holdout`` is ``holdout.json``: eight different public sites and 32
  questions that were written before any Phase 3 run and never used to tune
  anything. Its numbers are the before/after figures in PHASE3_REPORT.md.

The run refuses to start if the two files share a site id or domain.

For every site this creates a project with the site's brand, aliases,
category and competitors (with their aliases), adds the split's fixed
questions as the benchmark set, and runs a normal CiteMind audit with the
NVIDIA model answering without web access (labelled "model only"; these are
genuine model answers, not AI search results). Each question is asked
``--rounds`` times so the spread between rounds can be measured.

It records, for later hand-labelling and scoring:

* every answer with Phase 3 mentions (class, matched form, evidence) and the
  Phase 2 detector's mentions and recommendation flag for the same text;
* every link in the answers with the Phase 3 verification status and the
  Phase 2 check (HTTP status only);
* the crawled pages (trimmed), the offerings found by the Phase 2 heading
  rule and by the Phase 3 evidence rule, and the questions each would write;
* the deterministic data-origin disclosure and any origin sentences removed
  from the model's report;
* per-round rates and the prompt-cluster interval.

Crawling is polite: robots.txt is obeyed, at most a handful of pages per site
with a delay between requests, nothing is submitted and no login is
attempted. No API key is printed or written. The mock provider is refused.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..agents.discovery import discover
from ..agents.prompt_research import generate_prompts
from ..analysis.provenance import disclose
from ..config import Settings, get_settings
from ..models import AgentRun, AIResponse, Analysis, BenchmarkPrompt, Brand, BrandMention, Citation, MetricSnapshot, Page, Project
from ..security.redact import redact
from .legacy import discovery as legacy_discovery
from .legacy import mentions as legacy_mentions
from .legacy import prompt_research as legacy_prompts
from .realsites import _host, check_urls, collect, make_project

HERE = Path(__file__).parent
SPLITS = {"tuning": HERE / "ground_truth.json", "holdout": HERE / "holdout.json"}


def load_split(name: str) -> dict[str, Any]:
    data = {k: json.loads(p.read_text()) for k, p in SPLITS.items()}
    ids = {k: {s["id"] for s in v["sites"]} for k, v in data.items()}
    doms = {k: {s["domain"].removeprefix("www.") for s in v["sites"]} for k, v in data.items()}
    if ids["tuning"] & ids["holdout"] or doms["tuning"] & doms["holdout"]:
        raise SystemExit(f"tuning and holdout overlap: {sorted((ids['tuning'] & ids['holdout']) | (doms['tuning'] & doms['holdout']))}")
    d = data[name]
    for s in d["sites"]:
        s["split"] = name
    return d


def questions_for(site: dict[str, Any]) -> list[str]:
    if site["split"] == "holdout":
        return list(site["holdout_prompts"])
    return [q["q"] for q in site.get("prompts") or []] or [q["q"] for q in site["questions"]]


def _page_dicts(db, run_id: int) -> list[dict[str, Any]]:
    pages = db.scalars(select(Page).where(Page.run_id == run_id, Page.status_code == 200).order_by(Page.id)).all()
    return [{"url": p.final_url, "depth": p.depth, "title": p.title, "meta_description": p.meta_description,
             "headings": (p.headings or [])[:60], "structured_data": p.structured_data, "open_graph": p.open_graph,
             "paragraphs": (p.paragraphs or [])[:40], "text": ""} for p in pages]


def _legacy_refs(site: dict[str, Any], brands: dict[int, Brand]) -> list[legacy_mentions.BrandRef]:
    """Brands as the Phase 2 detector saw them: the own brand with the
    aliases discovery adds (domain, domain label, user aliases) and
    competitors by name only (Phase 2 took no competitor aliases)."""
    own = next((b for b in brands.values() if b.is_own), None)
    refs = [legacy_mentions.BrandRef(0, own.name if own else site["brand"], list(own.aliases or []) if own else [])]
    for i, c in enumerate(site["project"]["competitors"]):
        refs.append(legacy_mentions.BrandRef(i + 1, c["name"], []))
    return refs


def offerings_and_questions(site: dict[str, Any], pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Phase 2 and Phase 3 offerings and questions from the same pages, with
    and without the user's hints."""
    p = site["project"]
    comps = [c["name"] for c in p["competitors"]]
    locs = [p["location"]] if p.get("location") else []
    out: dict[str, Any] = {}
    for mode, kw in (("unassisted", {}), ("hinted", {"name_hint": site["brand"], "category_hint": p.get("category"),
                                                     "location_hint": p.get("location"),
                                                     "description": p.get("description") or ""})):
        old = legacy_discovery.discover(pages, site["url"], **kw)
        new = discover(pages, site["url"], **kw)
        out[mode] = {
            "legacy": {"name": old.name, "category": old.category, "services": old.services},
            "phase3": {"name": new.name, "category": new.category, "services": new.services,
                       "offerings": new.offerings},
        }
        if mode == "hinted":
            out["questions"] = {
                "legacy": [{"text": g.text, "intent": g.intent, "topic": g.topic} for g in legacy_prompts.generate_prompts(
                    brand=site["brand"], category=p.get("category") or old.category, services=old.services,
                    locations=locs or old.locations, competitors=comps, limit=12)],
                "phase3": [{"text": g.text, "intent": g.intent, "topic": g.topic, "branded": g.branded}
                           for g in generate_prompts(brand=site["brand"], category=p.get("category") or new.category,
                                                     services=new.services, locations=locs or new.locations,
                                                     competitors=comps, limit=12,
                                                     basis="proposed from site evidence (not yet confirmed)")],
            }
    return out


def augment(db, run: AgentRun, project: Project, data: dict[str, Any], site: dict[str, Any]) -> None:
    brands = {b.id: b for b in db.scalars(select(Brand).where(Brand.project_id == project.id)).all()}
    rids = [r["id"] for r in data["responses"]]
    mentions = db.scalars(select(BrandMention).where(BrandMention.response_id.in_(rids))).all() if rids else []
    cites = db.scalars(select(Citation).where(Citation.response_id.in_(rids))).all() if rids else []
    mby: dict[int, list] = {}
    for m in mentions:
        mby.setdefault(m.response_id, []).append({
            "brand": brands[m.brand_id].name if m.brand_id in brands else m.brand_id, "is_own": brands.get(m.brand_id).is_own
            if m.brand_id in brands else None, "class": m.mention_class, "recommended": m.recommended,
            "list_rank": m.list_rank, "match": m.match})
    cby: dict[int, list] = {}
    for c in cites:
        cby.setdefault(c.response_id, []).append({
            "url": c.url, "origin": c.origin, "classification": c.classification, "claim": c.claim_text,
            "status": c.verification_status, "http_status": c.http_status, "verification": c.verification,
            "support_status": c.support_status})
    refs = _legacy_refs(site, brands)
    for r in data["responses"]:
        r["phase3_mentions"] = mby.get(r["id"], [])
        r["phase3_citations"] = cby.get(r["id"], [])
        r.pop("mentions", None)
        r.pop("citations", None)
        r["legacy_mentions"] = [{"brand": refs[m.brand_id].name,
                                 "recommended": m.recommended, "count": m.count}
                                for m in legacy_mentions.detect_mentions(r["text"] or "", refs)] if r.get("text") else []
    data["disclosure"] = disclose(db.scalars(select(AIResponse).where(AIResponse.run_id == run.id)).all())
    rep = db.scalar(select(Analysis).where(Analysis.run_id == run.id, Analysis.kind == "audit_report"))
    content = (rep.content if rep else None) or {}
    data["report"] = {"status": rep.status if rep else None, "summary": content.get("summary"),
                      "disclosure_in_report": content.get("disclosure"),
                      "removed_origin_sentences": content.get("removed_origin_sentences")}
    snaps = db.scalars(select(MetricSnapshot).where(MetricSnapshot.run_id == run.id)).all()
    data["repeats"] = {f"{m.metric}|{m.provider or 'all'}": (m.details or {}).get("repeats")
                       for m in snaps if m.metric in ("brand_mention_rate", "recommendation_rate")
                       and (m.brand_id is None or (m.brand_id in brands and brands[m.brand_id].is_own))}
    data.pop("analyses", None)  # bulky and not scored here
    data.pop("llm_calls", None)


def run_site(site: dict[str, Any], settings: Settings, rounds: int, pages: int, *,
             provider: str = "nvidia_chat") -> dict[str, Any]:
    from ..db import SessionLocal
    from ..orchestrator.engine import create_run, execute_run

    t0 = time.monotonic()
    qs = questions_for(site)
    budget = {"crawl_max_pages": pages, "crawl_max_depth": 1, "max_prompts": len(qs), "trials_per_prompt": rounds,
              "max_ai_requests": len(qs) * rounds, "max_llm_requests": 30, "max_seconds": 2400, "max_retries": 2,
              "max_citation_fetches": 40}
    with SessionLocal() as db:
        project = make_project(db, site)
        for q in qs:
            db.add(BenchmarkPrompt(project_id=project.id, text=q, intent="holdout" if site["split"] == "holdout"
                                   else "tuning", topic="", source=site["split"]))
        db.commit()
        run = create_run(db, project, "audit", settings=settings, providers=[provider], budget_overrides=budget)
        run_id, project_id = run.id, project.id
    try:
        status = execute_run(run_id, settings=settings)
    except Exception as exc:  # noqa: BLE001 - recorded, the next site still runs
        status = f"crashed: {redact(f'{type(exc).__name__}: {exc}')[:300]}"
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        project = db.get(Project, project_id)
        data = collect(db, run, project)
        augment(db, run, project, data, site)
        page_dicts = _page_dicts(db, run_id)
    data["status"] = status
    data["split"] = site["split"]
    data["page_dump"] = page_dicts
    data["offerings_and_questions"] = offerings_and_questions(site, page_dicts) if page_dicts else {}
    # Phase 2 link check on the same links: HTTP status only.
    urls = [c["url"] for r in data["responses"] for c in r["phase3_citations"]]
    data["legacy_url_checks"] = check_urls(settings, urls, limit=60)
    data["elapsed_s"] = round(time.monotonic() - t0, 1)
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--split", choices=sorted(SPLITS), required=True)
    ap.add_argument("--sites", default="all")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--json-out", required=True)
    args = ap.parse_args(argv)
    settings = get_settings()
    if "mock" in settings.provider_list:
        print("the mock provider is not allowed here", file=sys.stderr)
        return 2
    d = load_split(args.split)
    wanted = None if args.sites == "all" else set(args.sites.split(","))
    sites = [s for s in d["sites"] if wanted is None or s["id"] in wanted]
    out: dict[str, Any] = {"meta": {"split": args.split, "dataset_version": d["version"], "rounds": args.rounds,
                                    "pages": args.pages, "answer_model": settings.nvidia_answer_model or settings.nvidia_model,
                                    "analysis_model": settings.nvidia_model, "user_agent": settings.crawl_user_agent,
                                    "crawl_delay_s": settings.crawl_delay_seconds,
                                    "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, "sites": {}}
    for site in sites:
        print(f"== {site['id']} ({_host(site['url'])}, {args.split})", flush=True)
        try:
            data = run_site(site, settings, args.rounds, args.pages)
        except Exception as exc:  # noqa: BLE001
            data = {"status": "harness_error", "error": redact(f"{type(exc).__name__}: {exc}")[:500]}
        out["sites"][site["id"]] = data
        print(json.dumps({"site": site["id"], "status": data.get("status"), "elapsed_s": data.get("elapsed_s"),
                          "answers": len(data.get("responses") or []), "pages": len(data.get("page_dump") or []),
                          "origin": (data.get("disclosure") or {}).get("label")}, default=str), flush=True)
        Path(args.json_out).write_text(json.dumps(out, default=str))
    out["meta"]["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    Path(args.json_out).write_text(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
