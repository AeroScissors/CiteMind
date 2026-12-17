"""Live integration test of the analysis model inside the full pipeline.

    python -m citemind.llm.live [--json-out results.json]

Needs a migrated database (CITEMIND_DATABASE_URL), NVIDIA_API_KEY and
CITEMIND_PROVIDERS=mock. It serves the fictional demo site in-process,
runs two complete audits of it and checks:

* pipeline: the run finishes and both model steps (analyse, report) succeed
  with the real NVIDIA model, never the mock;
* structured outputs: every analysis passed schema validation;
* citation accuracy: an independent re-check that every quote kept from the
  model is on the page it names, every cited domain was observed, every gap
  points to a real prompt and every report reference exists;
* data origin: answers are labelled simulated (mock answer provider) and
  model output is labelled model analysis, through the API;
* usage tracking, caching (second audit reuses identical analyses) and the
  run's server-sent event stream;
* error handling against the real endpoint: a rejected key, an unknown
  model and a timeout each give a clear error;
* live token streaming of a longer answer;
* the key never appears in the database, the API or this script's output.

AI answers come from the deterministic mock provider, so nothing here is a
real search engine or AI assistant observation. The test makes roughly 15
to 25 requests to NVIDIA NIM. It prints check names, pass/fail, timings and
counts only; model output and the key are never printed.

Exit code 0 when every required check passes, 1 otherwise, 2 when the
environment is not set up for a live run.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import secrets
import sys
import time
from typing import Any

from sqlalchemy import select

from ..config import get_settings
from ..security.redact import redact
from .client import LLMError, NvidiaChat

ANALYSIS_KINDS = ["entities", "suggested_queries", "content_gaps", "citation_analysis", "audit_report", "plan"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().casefold()


class Checks:
    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def add(self, name: str, passed: bool, detail: str, *, required: bool = True, ms: int = 0) -> bool:
        self.results.append({"check": name, "passed": bool(passed), "required": required, "ms": ms,
                             "detail": redact(detail)[:400]})
        return passed

    def run(self, name: str, fn, *, required: bool = True) -> Any:
        t0 = time.monotonic()
        try:
            passed, detail, value = fn()
        except LLMError as exc:
            passed, detail, value = False, f"{exc.kind}: {exc}", None
        except Exception as exc:  # report, never raise with request details
            passed, detail, value = False, f"{type(exc).__name__}: {exc}", None
        self.add(name, passed, detail, required=required, ms=int((time.monotonic() - t0) * 1000))
        return value


# --------------------------------------------------------------------------- pipeline
def _audit(db, project_id: int) -> tuple[int, str]:
    from ..models import Project
    from ..orchestrator import engine

    p = db.get(Project, project_id)
    run = engine.create_run(db, p, "audit")
    rid = run.id
    return rid, engine.execute_run(rid)


def _pipeline_checks(c: Checks, model: str) -> None:
    from fastapi.testclient import TestClient

    from ..api.main import app
    from ..cli import make_demo_project
    from ..db import SessionLocal
    from ..demo_server import serve
    from ..models import (
        AgentEvent,
        AgentRun,
        AgentStep,
        AIResponse,
        Analysis,
        BenchmarkPrompt,
        Citation,
        LLMCall,
        Page,
        Recommendation,
    )

    srv = serve("127.0.0.1", 0, background=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        with SessionLocal() as db:
            pid = make_demo_project(db, url, name="Live NVIDIA check: Northwind Cycle Works (fictional)")
            t0 = time.monotonic()
            rid, status = _audit(db, pid)
            ms = int((time.monotonic() - t0) * 1000)
            db.expire_all()
            steps = {s.name: s.status for s in db.scalars(select(AgentStep).where(AgentStep.run_id == rid))}
            ok = status == "succeeded" and steps.get("analyse") == "succeeded" and steps.get("report") == "succeeded"
            bad = {k: v for k, v in steps.items() if v not in ("succeeded", "skipped")}
            c.add("pipeline_run", ok, f"run {status}; {len(steps)} steps; analyse {steps.get('analyse')}, report "
                                      f"{steps.get('report')}" + (f"; not succeeded: {bad}" if bad else ""), ms=ms)
            if not ok:
                return
            run = db.get(AgentRun, rid)
            analyses = {a.kind: a for a in db.scalars(select(Analysis).where(Analysis.run_id == rid))}

            # Real model, never the mock.
            wrong = [k for k in ANALYSIS_KINDS if k not in analyses or analyses[k].is_mock
                     or analyses[k].provider != "nvidia" or analyses[k].model != model]
            c.add("real_model_used", not wrong,
                  f"{len(analyses)} analyses by {model}" + (f"; missing or not from the real model: {wrong}" if wrong
                                                            else ""))

            # Structured outputs: no analysis failed, schema repairs counted.
            calls = db.scalars(select(LLMCall).where(LLMCall.run_id == rid)).all()
            failed = {k: (a.error or "")[:80] for k, a in analyses.items() if a.status == "failed"}
            repairs = sum(1 for x in calls if x.task.endswith(":repair"))
            schema_errors = sum(1 for x in calls if x.status == "error" and "schema" in (x.error or "").lower())
            statuses = {k: a.status for k, a in analyses.items()}
            c.add("structured_outputs", not failed, f"statuses {statuses}; {repairs} repair request(s); "
                                                    f"{schema_errors} schema failure(s)"
                  + (f"; failed: {failed}" if failed else ""))

            # Citation accuracy: independent re-check of everything kept.
            pages = {p.final_url: _norm(p.text or "") for p in db.scalars(select(Page).where(Page.run_id == rid))}
            ent = analyses["entities"].content or {}
            kept = [(f, g) for f in ("services", "locations", "facts") for g in ent.get(f) or []]
            unverified = [g.get("value", "")[:60] for _, g in kept
                          if g.get("url") not in pages or not _norm(g.get("quote", ""))
                          or _norm(g.get("quote", "")) not in pages[g.get("url")]]
            dropped = sum(1 for x in analyses["entities"].checks or [] if not x.get("passed")
                          and x.get("detail", "").split(":")[0] in ("services", "locations", "facts"))
            rids = list(db.scalars(select(AIResponse.id).where(AIResponse.run_id == rid)))
            observed = set(db.scalars(select(Citation.domain).where(Citation.response_id.in_(rids)))) if rids else set()
            srcs = (analyses["citation_analysis"].content or {}).get("sources") or []
            unknown_domains = [s.get("domain") for s in srcs if s.get("domain") not in observed]
            prompt_step = next((x for x in run.steps if x.name == "prompts"), None)
            run_prompts = set((prompt_step.output or {}).get("prompt_ids", [])) if prompt_step else set()
            gaps = (analyses["content_gaps"].content or {}).get("items") or []
            bad_gaps = [g.get("topic", "")[:60] for g in gaps if not g.get("prompt_ids")
                        or not set(g["prompt_ids"]) <= run_prompts
                        or (g.get("target_url") and g["target_url"] not in pages)]
            rec_ids = set(db.scalars(select(Recommendation.id).where(Recommendation.run_id == rid)))
            from ..models import AuditFinding
            finding_ids = set(db.scalars(select(AuditFinding.id).where(AuditFinding.run_id == rid)))
            pr = (analyses["audit_report"].content or {}).get("priorities") or []
            bad_refs = [p.get("title", "")[:60] for p in pr
                        if (p.get("recommendation_id") is not None and p["recommendation_id"] not in rec_ids)
                        or not set(p.get("finding_ids") or []) <= finding_ids]
            number_checks = [x for k in ("citation_analysis", "audit_report")
                             for x in analyses[k].checks or [] if x.get("check") in ("no_new_numbers",
                                                                                     "no_ranking_claims")]
            numbers_ok = all(x.get("passed") for x in number_checks)
            ok = not unverified and not unknown_domains and not bad_gaps and not bad_refs and len(kept) > 0
            c.add("citation_accuracy", ok,
                  f"{len(kept)} quote(s) kept, all re-found on their pages" if not unverified else
                  f"{len(unverified)} kept quote(s) not on their page: {unverified[:3]}",
                  required=True)
            c.results[-1]["detail"] = redact(
                c.results[-1]["detail"] + f"; {dropped} quote(s) the model gave were not on the page and were "
                f"dropped; {len(srcs)} cited source(s), {len(unknown_domains)} not observed; {len(gaps)} gap(s), "
                f"{len(bad_gaps)} with unknown prompts or pages; {len(pr)} report priorities, {len(bad_refs)} with "
                f"unknown references")[:400]
            flagged = [f"{k}/{x['check']}: {x.get('detail') or ''}"[:80] for k in analyses
                       for x in analyses[k].checks or [] if not x.get("passed") and x.get("check") != "quote_found_on_page"]
            c.add("grounding_flags", numbers_ok and not flagged,
                  "every number in the model's text appears in the data, with no ranking claims" if not flagged else
                  "flagged and marked needs_review: " + "; ".join(flagged[:6]), required=False)

            # Data origin, through the API.
            client = TestClient(app)
            tok = get_settings().api_token
            hdr = {"Authorization": f"Bearer {tok}"} if tok else {}
            resp = client.get(f"/api/projects/{pid}/responses", params={"run_id": rid, "limit": 200}, headers=hdr)
            items = resp.json().get("items", []) if resp.status_code == 200 else []
            origins = {x.get("data_origin") for x in items}
            an = client.get(f"/api/projects/{pid}/analyses", params={"run_id": rid}, headers=hdr)
            an_items = an.json().get("analyses", []) if an.status_code == 200 else []
            an_origins = {x.get("data_origin") for x in an_items}
            all_mock = all(r.is_mock for r in db.scalars(select(AIResponse).where(AIResponse.run_id == rid)))
            ok = (resp.status_code == 200 and an.status_code == 200 and origins == {"simulated"} and all_mock
                  and an_origins == {"model_analysis"})
            c.add("data_origin_labels", ok, f"answers {sorted(o or 'none' for o in origins)} ({len(items)}); "
                                            f"model output {sorted(o or 'none' for o in an_origins)} "
                                            f"({len(an_items)}); HTTP {resp.status_code}/{an.status_code}")

            # Usage and latency tracking.
            okc = [x for x in calls if x.status == "ok"]
            missing = [x.task for x in okc if not x.total_tokens or x.latency_ms is None or x.model != model]
            tokens = sum(x.total_tokens or 0 for x in calls)
            usage = client.get(f"/api/projects/{pid}/llm-usage", params={"run_id": rid}, headers=hdr)
            ok = bool(okc) and not missing and usage.status_code == 200
            budget = run.budget or {}
            c.add("usage_tracking", ok and tokens <= budget.get("max_llm_tokens", 10**9),
                  f"{len(okc)} request(s), {tokens} tokens, {sum(x.latency_ms or 0 for x in okc)} ms total; run usage "
                  f"{ {k: v for k, v in (run.usage or {}).items() if k.startswith('llm')} }"
                  + (f"; rows without tokens or latency: {missing}" if missing else ""))

            # Read-only tool calling in the plan.
            trace = (analyses["plan"].content or {}).get("tool_calls") or []
            real = [t for t in trace if t.get("tool") != "all_tools_inline"]
            plan_calls = [x.task for x in calls if x.task.startswith("plan")]
            inline = any(t.get("tool") == "all_tools_inline" for t in trace)
            c.add("tool_calling", bool(real) and all(t.get("ok") for t in real) and not inline,
                  f"{len(real)} tool call(s) {sorted({t.get('tool') for t in real})}; plan requests {plan_calls}"
                  + ("; fell back to sending all evidence at once" if inline else ""), required=False)

            # Server-sent events for the finished run.
            t1 = time.monotonic()
            with client.stream("GET", f"/api/runs/{rid}/stream", headers=hdr) as s:
                body = "".join(s.iter_text())
            n_events = body.count("event: agent_event")
            stored = len(db.scalars(select(AgentEvent.id).where(AgentEvent.run_id == rid)).all())
            c.add("run_event_stream", "event: end" in body and n_events == stored and '"analyse"' in body,
                  f"{n_events} of {stored} stored events streamed, then end", ms=int((time.monotonic() - t1) * 1000))

            # Second identical audit reuses cached analyses.
            rid2, status2 = _audit(db, pid)
            db.expire_all()
            calls2 = db.scalars(select(LLMCall).where(LLMCall.run_id == rid2)).all()
            cached = sorted({x.task for x in calls2 if x.status == "cached"})
            ent2 = db.scalar(select(Analysis).where(Analysis.run_id == rid2, Analysis.kind == "entities"))
            c.add("cache_reuse", status2 == "succeeded" and ent2 is not None and ent2.cached and "entities" in cached,
                  f"second run {status2}; cached tasks {cached}; "
                  f"{sum(1 for x in calls2 if x.status == 'ok')} new request(s)")

            # Suggested prompts stay switched off.
            sugg = db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == pid,
                                                            BenchmarkPrompt.source == "model_suggested")).all()
            c.add("suggestions_off", all(not p.is_active for p in sugg),
                  f"{len(sugg)} model-suggested prompt(s), all switched off" if all(not p.is_active for p in sugg)
                  else "a model-suggested prompt was switched on")
    finally:
        srv.shutdown()


# --------------------------------------------------------------------------- endpoint behaviour
def _endpoint_checks(c: Checks, s) -> None:
    def client(**kw) -> NvidiaChat:
        args = dict(api_key=s.nvidia_api_key, model=s.nvidia_model, base_url=s.nvidia_base_url,
                    timeout=s.llm_timeout_seconds, max_retries=1, concurrency=1, requests_per_minute=30)
        args.update(kw)
        return NvidiaChat(**args)

    msgs = [{"role": "user", "content": "Reply with exactly the word: ready"}]
    fake = "nvapi-" + secrets.token_urlsafe(48)

    def bad_key():
        cl = client(api_key=fake)
        t0 = time.monotonic()
        try:
            cl.chat(msgs, max_tokens=8)
            return False, "a made-up key was accepted", None
        except LLMError as exc:
            leaked = fake in str(exc)
            return (exc.kind == "auth" and not leaked,
                    f"{exc.kind} after {int((time.monotonic() - t0) * 1000)} ms, not retried; key not in message: "
                    f"{not leaked}", None)
        finally:
            cl.close()

    def bad_model():
        cl = client(model="nvidia/citemind-model-that-does-not-exist")
        try:
            cl.chat(msgs, max_tokens=8)
            return False, "an unknown model name was accepted", None
        except LLMError as exc:
            return exc.kind in ("model_unavailable", "http") and exc.status in (400, 404, 422), \
                f"{exc.kind} (HTTP {exc.status})", None
        finally:
            cl.close()

    def timeout():
        cl = client(timeout=0.001, max_retries=1)
        cl._sleep = lambda _s: None
        try:
            cl.chat(msgs, max_tokens=8)
            return False, "a 1 ms timeout did not trigger", None
        except LLMError as exc:
            return exc.kind == "timeout", f"{exc.kind}: {exc}", None
        finally:
            cl.close()

    def streaming():
        cl = client()
        parts, done = [], {}
        try:
            for ev in cl.stream([{"role": "user", "content": "In about 120 words, explain what a bicycle tune-up "
                                                             "usually includes."}], max_tokens=400, temperature=0.3):
                if "content" in ev:
                    parts.append(ev["content"])
                if ev.get("done"):
                    done = ev
        finally:
            cl.close()
        text = "".join(parts)
        words = len(text.split())
        ok = words >= 20 and done.get("done")
        return ok, (f"{done.get('chunks')} content chunk(s), {words} words; first token {done.get('first_token_ms')} "
                    f"ms, total {done.get('latency_ms')} ms; usage reported: {bool(done.get('usage'))}"), done

    c.run("error_rejected_key", bad_key)
    c.run("error_unknown_model", bad_model)
    c.run("error_timeout", timeout)
    done = c.run("streaming_live", streaming)
    if done:
        c.add("streaming_incremental", (done.get("chunks") or 0) > 1,
              f"text arrived in {done.get('chunks')} pieces" if (done.get("chunks") or 0) > 1 else
              "the server sent the whole answer in one piece", required=False)
        c.add("streaming_usage", bool(done.get("usage")), "token usage came with the stream" if done.get("usage")
              else "no usage in the stream", required=False)


def _leak_check(c: Checks, key: str, output: str) -> None:
    from sqlalchemy import text

    from ..db import SessionLocal

    hits = []
    if key and key in output:
        hits.append("script output")
    with SessionLocal() as db:
        for table in ("llm_calls", "analyses", "agent_events", "agent_runs", "agent_steps", "request_cache",
                      "ai_responses"):
            rows = db.execute(text(f"SELECT * FROM {table}")).all()  # noqa: S608 - fixed table names
            if key and any(key in json.dumps([str(v) for v in r]) for r in rows):
                hits.append(table)
    c.add("key_not_exposed", not hits, "the key appears nowhere in the output or the database" if not hits
          else f"the key was found in: {hits}")


def run() -> tuple[int, list[dict[str, Any]], dict[str, Any]]:
    s = get_settings()
    meta = {"model": s.nvidia_model, "base_url": s.nvidia_base_url, "key_set": bool(s.nvidia_api_key),
            "answers": "deterministic mock provider (simulated)"}
    c = Checks()
    problems = []
    if not s.nvidia_api_key:
        problems.append("NVIDIA_API_KEY is not set")
    if s.provider_list != ["mock"]:
        problems.append("CITEMIND_PROVIDERS must be mock so no paid answer provider is called")
    if s.llm_provider not in ("auto", "nvidia"):
        problems.append("CITEMIND_LLM_PROVIDER must be nvidia or auto")
    if problems:
        c.add("environment", False, "; ".join(problems))
        return 2, c.results, meta
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            _pipeline_checks(c, s.nvidia_model)
        except Exception as exc:
            c.add("pipeline_run", False, f"{type(exc).__name__}: {exc}")
        _endpoint_checks(c, s)
    _leak_check(c, s.nvidia_api_key or "", buf.getvalue() + json.dumps(c.results))
    ok = all(x["passed"] for x in c.results if x["required"])
    return (0 if ok else 1), c.results, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json-out", help="write results as JSON (no key, no model output)")
    a = ap.parse_args(argv)
    os.environ.setdefault("CITEMIND_CRAWL_ALLOW_HOSTS", "127.0.0.1")
    code, results, meta = run()
    print(f"CiteMind live NVIDIA test: model {meta['model']} (key set: {meta['key_set']}); answers from the "
          f"{meta['answers']}")
    for x in results:
        flag = "PASS" if x["passed"] else ("FAIL" if x["required"] else "WARN")
        print(f"  {flag:4} {x['check']:<22} {x['ms']:>6} ms  {x['detail']}")
    print("Result:", "all required checks passed" if code == 0 else "failed" if code == 1 else "not set up")
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump({"meta": meta, "results": results, "exit_code": code}, f, indent=2)
    return code


if __name__ == "__main__":
    sys.exit(main())
