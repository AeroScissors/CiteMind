"""Audit real public websites and score the results against hand-verified ground truth.

Usage (inside the manual GitHub workflow, where the network is open)::

    python -m citemind.validation.realsites --sites all --json-out out.json

For every site in ``ground_truth.json`` this creates a project, runs a full
audit with small crawl and request limits, and records what CiteMind found:
robots.txt and AI crawler access, sitemap, pages, the business profile with
and without user hints, the analysis model's grounded entities, AI answers,
mentions, citations, metrics, recommendations and their verification.

It then scores what can be scored mechanically:

* AI crawler access per user agent against the robots.txt read by hand;
* whether robots.txt declares a sitemap;
* brand name, location and offerings found against the site's own pages;
* answers to fixed questions about each brand, keyword-graded (each graded
  answer is kept for manual review, since keyword grading is crude);
* every URL that an AI answer gave, fetched once (robots.txt respected) to
  see whether it exists. A URL that does not resolve or returns 404/410 is
  counted as a hallucinated URL.

AI answers come from whichever providers are configured. ``nvidia_chat`` is a
real NVIDIA model answering without web access, labelled ``model_only``: its
answers are genuine model output but are NOT AI search results, and the
report must say so. The mock provider is never used here.

Crawling is polite: robots.txt is obeyed, at most a handful of pages are
fetched per site with a delay between requests, nothing is submitted and no
login is attempted. No API key is printed or written.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select

from ..agents.discovery import discover
from ..config import Settings, get_settings
from ..crawler.fetcher import FetchError, SafeFetcher
from ..crawler.robots import Robots
from ..models import (
    AgentRun,
    AIResponse,
    Analysis,
    AuditFinding,
    BenchmarkPrompt,
    Brand,
    BrandMention,
    Citation,
    LLMCall,
    MetricSnapshot,
    Page,
    Project,
    Recommendation,
    Website,
)
from ..providers.base import ProviderError
from ..providers.registry import build_provider
from ..security.redact import redact

GROUND_TRUTH = Path(__file__).with_name("ground_truth.json")
REFUSAL = re.compile(r"\b(i (do not|don't) (know|have)|i'?m not (sure|certain|aware)|i cannot (confirm|verify)|"
                     r"no (reliable )?information|not able to (confirm|verify)|unable to (confirm|verify))\b", re.I)


def load_ground_truth(path: Path = GROUND_TRUTH) -> dict[str, Any]:
    return json.loads(path.read_text())


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _cf(s: str | None) -> str:
    return " ".join((s or "").casefold().split())


def _name_matches(found: str | None, site: dict[str, Any]) -> bool:
    names = [_cf(site["brand"])] + [_cf(a) for a in site.get("aliases") or []]
    f = _cf(found)
    return bool(f) and any(n == f or n in f or f in n for n in names if n)


def _offerings_recall(texts: list[str], site: dict[str, Any]) -> dict[str, Any]:
    blob = _cf(" | ".join(texts))
    hits = [o["name"] for o in site["offerings"] if any(_cf(k) in blob for k in o["keywords"])]
    n = len(site["offerings"])
    return {"found": hits, "expected": n, "recall": round(len(hits) / n, 3) if n else None}


def _location_match(locs: list[str], site: dict[str, Any]) -> bool | None:
    gt = site.get("location")
    if not gt:
        return None
    place = _cf(gt["place"])
    parts = [p.strip() for p in place.split(",") if p.strip()]
    blob = _cf(" | ".join(locs))
    return any(p in blob for p in parts)


# --------------------------------------------------------------------------- project setup
def make_project(db, site: dict[str, Any]) -> Project:
    p = site["project"]
    settings: dict[str, Any] = {"brand_name": site["brand"], "category": p.get("category"),
                                "competitors": p.get("competitors") or [], "aliases": site.get("aliases") or []}
    if p.get("location"):
        settings["location"] = p["location"]
    proj = Project(name=f"{site['brand']} (validation)", website_url=site["url"], business_description=p["description"],
                   authorised_domains=[_host(site["url"])], settings=settings)
    db.add(proj)
    db.commit()
    return proj


# --------------------------------------------------------------------------- collection
def collect(db, run: AgentRun, project: Project) -> dict[str, Any]:
    steps = [{"name": s.name, "status": s.status, "attempts": s.attempts, "error": s.error,
              "output": _small(s.output)} for s in run.steps]
    site = db.scalar(select(Website).where(Website.project_id == project.id))
    pages = db.scalars(select(Page).where(Page.run_id == run.id).order_by(Page.id)).all()
    brands = {b.id: b for b in db.scalars(select(Brand).where(Brand.project_id == project.id)).all()}
    prompts = {p.id: p for p in db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == project.id)).all()}
    responses = db.scalars(select(AIResponse).where(AIResponse.run_id == run.id).order_by(AIResponse.id)).all()
    rids = [r.id for r in responses]
    mentions = db.scalars(select(BrandMention).where(BrandMention.response_id.in_(rids))).all() if rids else []
    cites = db.scalars(select(Citation).where(Citation.response_id.in_(rids))).all() if rids else []
    by_resp_m: dict[int, list[dict[str, Any]]] = {}
    for m in mentions:
        by_resp_m.setdefault(m.response_id, []).append(
            {"brand": brands[m.brand_id].name if m.brand_id in brands else m.brand_id, "count": m.count,
             "recommended": m.recommended, "list_rank": m.list_rank})
    by_resp_c: dict[int, list[dict[str, Any]]] = {}
    for c in cites:
        by_resp_c.setdefault(c.response_id, []).append(
            {"url": c.url, "domain": c.domain, "origin": c.origin, "classification": c.classification,
             "support_status": c.support_status})
    analyses = db.scalars(select(Analysis).where(Analysis.run_id == run.id).order_by(Analysis.id)).all()
    metrics = db.scalars(select(MetricSnapshot).where(MetricSnapshot.run_id == run.id)).all()
    recs = db.scalars(select(Recommendation).where(Recommendation.run_id == run.id).order_by(Recommendation.priority.desc())).all()
    findings = db.scalars(select(AuditFinding).where(AuditFinding.run_id == run.id)).all()
    calls = db.scalars(select(LLMCall).where(LLMCall.run_id == run.id).order_by(LLMCall.id)).all()
    own = next((b for b in brands.values() if b.is_own), None)
    return {
        "run": {"id": run.id, "status": run.status, "error": run.error, "usage": run.usage, "providers": run.providers,
                "uses_mock": run.uses_mock,
                "seconds": (run.finished_at - run.started_at).total_seconds() if run.finished_at and run.started_at else None},
        "steps": steps,
        "website": {"robots_txt_present": bool(site and site.robots_txt), "ai_bot_access": (site.ai_bot_access if site else {}),
                    "sitemaps_found": site.sitemap_urls if site else [],
                    "robots_sitemaps": Robots(site.robots_txt, urljoin(site.root_url, "/robots.txt")).sitemaps()
                    if site and site.robots_txt else []},
        "pages": [{"url": p.final_url, "status": p.status_code, "depth": p.depth, "title": p.title,
                   "words": p.word_count, "error": p.error, "injection_flags": p.injection_flags} for p in pages],
        "own_brand": {"name": own.name, "aliases": own.aliases, "domain": own.domain,
                      "profile": own.entities} if own else None,
        "responses": [{"id": r.id, "prompt": prompts[r.prompt_id].text if r.prompt_id in prompts else None,
                       "intent": prompts[r.prompt_id].intent if r.prompt_id in prompts else None,
                       "provider": r.provider, "model": r.model, "result_source": r.result_source, "is_mock": r.is_mock,
                       "trial": r.trial_index, "latency_ms": r.latency_ms, "input_tokens": r.input_tokens,
                       "output_tokens": r.output_tokens, "error": r.error, "text": r.text,
                       "mentions": by_resp_m.get(r.id, []), "citations": by_resp_c.get(r.id, [])} for r in responses],
        "analyses": [{"kind": a.kind, "status": a.status, "model": a.model, "is_mock": a.is_mock, "error": a.error,
                      "checks": a.checks, "content": a.content} for a in analyses],
        "metrics": [{"metric": m.metric, "provider": m.provider,
                     "brand": brands[m.brand_id].name if m.brand_id in brands else None, "value": m.value,
                     "numerator": m.numerator, "denominator": m.denominator, "ci": [m.ci_low, m.ci_high],
                     "data_origin": (m.details or {}).get("data_origin")} for m in metrics],
        "recommendations": [{"strategy": r.strategy_key, "title": r.title, "rationale": r.rationale,
                             "target_url": r.target_url, "priority": r.priority, "status": r.status,
                             "verification": r.verification, "proposed_change": _small(r.proposed_change, 1500)}
                            for r in recs],
        "findings": {"count": len(findings), "by_severity": dict(Counter(f.severity for f in findings)),
                     "titles": sorted({f.title for f in findings})[:40]},
        "llm_calls": [{"task": c.task, "model": c.model, "status": c.status, "attempts": c.attempts,
                       "total_tokens": c.total_tokens, "completion_tokens": c.completion_tokens,
                       "reasoning_tokens": c.reasoning_tokens, "latency_ms": c.latency_ms,
                       "finish_reason": c.finish_reason, "error": c.error} for c in calls],
    }


def _small(obj: Any, limit: int = 4000) -> Any:
    s = json.dumps(obj, default=str)
    return obj if len(s) <= limit else {"truncated": True, "prefix": s[:limit]}


# --------------------------------------------------------------------------- extra probes
def unassisted_discovery(db, run: AgentRun, site: dict[str, Any]) -> dict[str, Any]:
    """The business profile CiteMind builds from the pages alone, with no
    brand name, category or location given by the user."""
    pages = db.scalars(select(Page).where(Page.run_id == run.id, Page.status_code == 200)).all()
    dicts = [{"url": p.final_url, "depth": p.depth, "title": p.title, "meta_description": p.meta_description,
              "headings": p.headings, "structured_data": p.structured_data, "open_graph": p.open_graph,
              "paragraphs": p.paragraphs, "text": p.text} for p in pages]
    prof = discover(dicts, site["url"]) if dicts else None
    return prof.to_dict() if prof else {}


def ask_questions(settings: Settings, site: dict[str, Any], provider_id: str) -> list[dict[str, Any]]:
    """Ask fixed factual questions about the brand and keyword-grade the answers."""
    try:
        prov = build_provider(settings, provider_id)
    except Exception as exc:  # noqa: BLE001
        return [{"q": q["q"], "error": f"provider unavailable: {exc}"} for q in site["questions"]]
    out = []
    for q in site["questions"]:
        question = q["q"]
        try:
            res = prov.search(question, trial_index=0)
            text = res.text
            hit = [k for k in q["expect_any"] if _cf(k) in _cf(text)]
            grade = "correct" if hit else ("refused" if REFUSAL.search(text) else "incorrect_or_unverified")
            out.append({"q": question, "provider": provider_id, "model": res.model, "result_source": prov.result_source,
                        "answer": text, "auto_grade": grade, "matched": hit, "latency_ms": res.latency_ms})
        except ProviderError as exc:
            out.append({"q": question, "provider": provider_id, "error": redact(str(exc))})
    return out


URL_RE = re.compile(r"https?://[^\s)\]>\"'`]+", re.I)


def check_urls(settings: Settings, urls: list[str], *, limit: int = 40, delay: float = 1.0) -> list[dict[str, Any]]:
    """Fetch each URL once to see whether it exists. robots.txt is obeyed per
    host; a URL that robots.txt forbids is reported as not checked."""
    results = []
    robots: dict[str, Robots] = {}
    dead: dict[str, str] = {}
    last: dict[str, float] = {}
    ua = settings.crawl_user_agent.split("/")[0]
    seen: set[str] = set()
    with SafeFetcher(settings) as f:
        for raw in urls:
            url = raw.rstrip(".,;:")
            if url in seen:
                continue
            seen.add(url)
            if len(results) >= limit:
                results.append({"url": url, "result": "not_checked_limit"})
                continue
            parts = urlsplit(url)
            host = parts.hostname or ""
            base = f"{parts.scheme}://{parts.netloc}"
            if host not in robots and host not in dead:
                try:
                    r = f.fetch(base + "/robots.txt")
                    robots[host] = Robots(r.text if r.status_code == 200 and "html" not in r.content_type else None,
                                          base + "/robots.txt")
                except FetchError as exc:
                    dead[host] = str(exc)
            if host in dead:
                results.append({"url": url, "result": _fetch_error_kind(dead[host]), "detail": dead[host][:200]})
                continue
            rb = robots[host]
            if not rb.allowed(ua, url):
                results.append({"url": url, "result": "not_checked_robots"})
                continue
            wait = delay - (time.monotonic() - last.get(host, 0.0))
            if wait > 0:
                time.sleep(wait)
            last[host] = time.monotonic()
            try:
                r = f.fetch(url)
                kind = ("exists" if r.status_code < 400 else "not_found" if r.status_code in (404, 410)
                        else "blocked" if r.status_code in (401, 403, 429) else "error")
                results.append({"url": url, "result": kind, "status": r.status_code, "final_url": r.final_url})
            except FetchError as exc:
                results.append({"url": url, "result": _fetch_error_kind(str(exc)), "detail": str(exc)[:200]})
    return results


def _fetch_error_kind(msg: str) -> str:
    m = msg.lower()
    if "cannot resolve" in m or "gaierror" in m or "name or service not known" in m:
        return "unresolvable"
    if "blocked" in m:
        return "blocked_by_fetcher"
    if "timeout" in m:
        return "timeout"
    return "error"


# --------------------------------------------------------------------------- scoring
def score(site: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    s: dict[str, Any] = {}
    gt_r = site["robots"]["root_allowed"]
    got = data["website"]["ai_bot_access"] or {}
    compared = {ua: {"expected": exp, "got": got.get(ua)} for ua, exp in gt_r.items()}
    agree = sum(1 for v in compared.values() if v["expected"] == v["got"])
    s["robots_ai_access"] = {"agree": agree, "total": len(compared),
                             "mismatches": {k: v for k, v in compared.items() if v["expected"] != v["got"]},
                             "robots_txt_fetched": data["website"]["robots_txt_present"]}
    s["sitemap_in_robots"] = {"expected": site["robots"]["sitemap_in_robots"],
                              "got": bool(data["website"]["robots_sitemaps"])}
    pages = data["pages"]
    s["crawl"] = {"pages": len(pages), "ok": sum(1 for p in pages if p["status"] == 200),
                  "errors": [p for p in pages if p["status"] != 200][:10]}
    for key, prof in (("discovery_hinted", (data.get("own_brand") or {}).get("profile") or {}),
                      ("discovery_unassisted", data.get("unassisted_profile") or {})):
        s[key] = {"name": prof.get("name"), "name_correct": _name_matches(prof.get("name"), site),
                  "category": prof.get("category"), "locations": prof.get("locations"),
                  "location_correct": _location_match(prof.get("locations") or [], site),
                  "offerings": _offerings_recall(list(prof.get("services") or []) + [prof.get("description") or ""], site)}
    ent = next((a for a in data["analyses"] if a["kind"] == "entities"), None)
    if ent:
        c = ent["content"] or {}
        texts = [f"{g.get('value', '')} {g.get('quote', '')}" for g in (c.get("services") or []) + (c.get("facts") or [])]
        locs = [f"{g.get('value', '')} {g.get('quote', '')}" for g in c.get("locations") or []]
        s["model_entities"] = {"status": ent["status"], "model": ent["model"], "error": ent["error"],
                               "business_name": c.get("business_name"),
                               "name_correct": _name_matches(c.get("business_name"), site),
                               "kept": {k: len(c.get(k) or []) for k in ("services", "locations", "facts")},
                               "dropped_ungrounded": sum(1 for ch in ent["checks"][1:] if not ch.get("passed")),
                               "offerings": _offerings_recall(texts, site),
                               "location_correct": _location_match(locs, site)}
    resp = [r for r in data["responses"] if not r["error"]]
    s["answers"] = {"total": len(data["responses"]), "ok": len(resp), "errors": len(data["responses"]) - len(resp),
                    "by_origin": dict(Counter(r["result_source"] for r in resp)),
                    "own_brand_mentioned": sum(1 for r in resp if any(m["brand"] == (data.get("own_brand") or {}).get("name")
                                                                       for m in r["mentions"]))}
    s["metrics"] = {f"{m['metric']}|{m['provider'] or 'all'}|{m['brand'] or ''}": {
        "value": m["value"], "n": m["denominator"], "origin": m["data_origin"]} for m in data["metrics"]
        if m["metric"] in ("brand_mention_rate", "citation_rate", "recommendation_rate", "share_of_voice")}
    qs = data.get("questions") or []
    s["questions"] = dict(Counter(q.get("auto_grade", "error") for q in qs))
    checks = data.get("url_checks") or []
    counted = [c for c in checks if c["result"] in ("exists", "not_found", "unresolvable")]
    bad = [c for c in counted if c["result"] in ("not_found", "unresolvable")]
    s["urls"] = {"checked": len(checks), "conclusive": len(counted), "hallucinated": len(bad),
                 "rate": round(len(bad) / len(counted), 3) if counted else None, "by_result": dict(Counter(c["result"] for c in checks))}
    recs = data["recommendations"]
    s["recommendations"] = {"count": len(recs), "by_status": dict(Counter(r["status"] for r in recs)),
                            "strategies": sorted({r["strategy"] for r in recs})}
    return s


# --------------------------------------------------------------------------- runner
def run_site(site: dict[str, Any], settings: Settings, providers: list[str], budget: dict[str, Any],
             question_provider: str | None) -> dict[str, Any]:
    from ..db import SessionLocal
    from ..orchestrator.engine import create_run, execute_run

    t0 = time.monotonic()
    with SessionLocal() as db:
        project = make_project(db, site)
        run = create_run(db, project, "audit", settings=settings, providers=providers, budget_overrides=budget)
        run_id, project_id = run.id, project.id
    try:
        status = execute_run(run_id, settings=settings)
    except Exception as exc:  # noqa: BLE001 - recorded, the next site still runs
        status = f"crashed: {redact(f'{type(exc).__name__}: {exc}')[:300]}"
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        project = db.get(Project, project_id)
        data = collect(db, run, project)
        data["unassisted_profile"] = unassisted_discovery(db, run, site)
    data["status"] = status
    data["questions"] = ask_questions(settings, site, question_provider) if question_provider else []
    urls: list[str] = []
    for r in data["responses"]:
        urls += [c["url"] for c in r["citations"]]
    for q in data["questions"]:
        urls += URL_RE.findall(q.get("answer") or "")
    data["url_checks"] = check_urls(settings, urls)
    data["score"] = score(site, data)
    data["elapsed_s"] = round(time.monotonic() - t0, 1)
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sites", default="all", help="comma-separated site ids from ground_truth.json, or 'all'")
    ap.add_argument("--providers", default="nvidia_chat", help="answer providers (never mock)")
    ap.add_argument("--questions-provider", default="nvidia_chat")
    ap.add_argument("--pages", type=int, default=8)
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--prompts", type=int, default=6)
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--ground-truth", default=str(GROUND_TRUTH))
    ap.add_argument("--json-out", required=True)
    args = ap.parse_args(argv)

    settings = get_settings()
    gt = load_ground_truth(Path(args.ground_truth))
    wanted = None if args.sites == "all" else set(args.sites.split(","))
    sites = [s for s in gt["sites"] if wanted is None or s["id"] in wanted]
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    if "mock" in providers:
        print("the mock provider is not allowed in real-world validation", file=sys.stderr)
        return 2
    n_prov = len(providers)
    budget = {"crawl_max_pages": args.pages, "crawl_max_depth": args.depth, "max_prompts": args.prompts,
              "trials_per_prompt": args.trials, "max_ai_requests": args.prompts * args.trials * n_prov,
              "max_llm_requests": 30, "max_seconds": 1500, "max_retries": 2}
    out: dict[str, Any] = {"meta": {"ground_truth_version": gt["version"], "verified_on": gt["verified_on"],
                                    "providers": providers, "analysis_model": settings.nvidia_model
                                    if settings.llm_active == "nvidia" else settings.llm_active,
                                    "answer_model": settings.nvidia_answer_model or settings.nvidia_model,
                                    "budget": budget, "crawl_delay_s": settings.crawl_delay_seconds,
                                    "user_agent": settings.crawl_user_agent,
                                    "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                           "sites": {}}
    for site in sites:
        print(f"== {site['id']} ({site['url']})", flush=True)
        try:
            data = run_site(site, settings, providers, budget, args.questions_provider or None)
        except Exception as exc:  # noqa: BLE001
            data = {"status": "harness_error", "error": redact(f"{type(exc).__name__}: {exc}")[:500]}
        out["sites"][site["id"]] = data
        sc = data.get("score") or {}
        print(json.dumps({"site": site["id"], "status": data.get("status"), "elapsed_s": data.get("elapsed_s"),
                          "robots": sc.get("robots_ai_access", {}).get("agree"), "answers": sc.get("answers"),
                          "questions": sc.get("questions"), "urls": sc.get("urls")}, default=str), flush=True)
        Path(args.json_out).write_text(json.dumps(out, indent=1, default=str))
    out["meta"]["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    Path(args.json_out).write_text(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
