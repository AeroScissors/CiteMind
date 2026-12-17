"""Benchmark NVIDIA analysis models on identical audit inputs.

Usage (inside the manual GitHub workflow)::

    python -m citemind.validation.benchmark --sites sqlite,monzo,lrb \
        --models nvidia/nemotron-3.5-lightning-30b-a3b,nvidia/nemotron-3.5-super-vl-120b-a12b \
        --json-out bench.json

Each site is crawled and audited once, with real model answers from the
``nvidia_chat`` provider (no web search, labelled ``model_only``) and with
model analysis switched off. The analysis and report steps are then run
again for every model against that same stored run, so every model sees
exactly the same pages, answers, citations, metrics and recommendations.
Before each model, cached model output, earlier model suggestions and
planner priority boosts are removed so nothing carries over.

Measured per model: availability, latency per task (wall clock and per
request), tokens, attempts, schema failures, outputs that failed grounding
checks, and accuracy of extracted entities against the hand-verified ground
truth. Cost is reported as tokens only: no per-token price for these hosted
models was verified, so no dollar figure is given.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from ..config import get_settings
from ..llm.client import LLMError, NvidiaChat
from ..llm.service import CACHE_PROVIDER
from ..models import AgentRun, Analysis, BenchmarkPrompt, LLMCall, Project, Recommendation, RequestCache, utcnow
from ..security.redact import redact
from .realsites import load_ground_truth, run_site, score

DEFAULT_MODELS = ["nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3.5-super-vl-120b-a12b",
                  "nvidia/nemotron-3-ultra-550b-a55b"]
PROBE = [{"role": "user", "content": "In one sentence, what is a sitemap.xml file for?"}]


def probe(settings, model: str, n: int = 3) -> dict[str, Any]:
    """A few identical tiny requests: is the model callable, and how fast."""
    chat = NvidiaChat(api_key=settings.nvidia_api_key, model=model, base_url=settings.nvidia_base_url,
                      timeout=settings.llm_timeout_seconds, max_retries=2, json_mode="prompt")
    lat, errors, tokens = [], [], []
    for i in range(n):
        if i:
            time.sleep(2.5)  # stay clear of the client's own 30-per-minute pacing, so latency is the model's
        try:
            r = chat.chat(PROBE, max_tokens=200, temperature=0.0, seed=7)
            lat.append(r.latency_ms)
            tokens.append(r.total_tokens)
            if i == 0:
                sample = (r.content or "")[:300]
        except LLMError as exc:
            errors.append({"kind": exc.kind, "status": exc.status, "error": redact(str(exc))[:300]})
    out: dict[str, Any] = {"requests": n, "ok": len(lat), "errors": errors, "latency_ms": lat, "tokens": tokens}
    if lat:
        out["sample"] = sample
    return out


TOOL_SPEC = [{"type": "function", "function": {
    "name": "get_metric", "description": "Return one observed visibility metric for the audited brand.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string", "enum": [
        "brand_mention_rate", "citation_rate", "recommendation_rate"]}}, "required": ["name"],
        "additionalProperties": False}}}]
TOOL_VALUES = {"brand_mention_rate": 0.42, "citation_rate": 0.17, "recommendation_rate": 0.25}
TOOL_Q = [("What is the brand's recommendation rate? Use the tool, then answer with the number.", "recommendation_rate"),
          ("Look up the citation rate with the tool and tell me the value.", "citation_rate"),
          ("Use the tool to get the brand mention rate and report it.", "brand_mention_rate")]


def tool_probe(settings, model: str, rounds: int = 2) -> dict[str, Any]:
    """Native tool calling, under the same settings for every model: does the
    model call the declared tool with valid arguments, and does it use the
    tool's result in its answer?"""
    chat = NvidiaChat(api_key=settings.nvidia_api_key, model=model, base_url=settings.nvidia_base_url,
                      timeout=settings.llm_timeout_seconds, max_retries=2, json_mode="prompt")
    trials = []
    for i in range(rounds):
        for q, want in TOOL_Q:
            if trials:
                time.sleep(2.5)
            t: dict[str, Any] = {"question": q, "expected_tool_arg": want}
            msgs: list[dict[str, Any]] = [{"role": "user", "content": q}]
            try:
                r = chat.chat(msgs, tools=TOOL_SPEC, max_tokens=800, temperature=0.0, seed=7 + i)
                t["latency_ms"] = [r.latency_ms]
                calls = r.tool_calls or []
                t["called"] = bool(calls)
                args = None
                if calls:
                    try:
                        args = json.loads(calls[0]["arguments"] or "{}")
                    except ValueError:
                        args = None
                t["valid_arguments"] = isinstance(args, dict) and args.get("name") in TOOL_VALUES
                t["right_argument"] = isinstance(args, dict) and args.get("name") == want
                if calls and t["valid_arguments"]:
                    msgs.append({"role": "assistant", "content": r.content or "", "tool_calls": [
                        {"id": calls[0]["id"], "type": "function",
                         "function": {"name": calls[0]["name"], "arguments": calls[0]["arguments"]}}]})
                    msgs.append({"role": "tool", "tool_call_id": calls[0]["id"],
                                 "content": json.dumps({"value": TOOL_VALUES[args["name"]]})})
                    time.sleep(2.5)
                    r2 = chat.chat(msgs, tools=TOOL_SPEC, max_tokens=800, temperature=0.0, seed=7 + i)
                    t["latency_ms"].append(r2.latency_ms)
                    val = TOOL_VALUES[args["name"]]
                    text = r2.content or ""
                    t["used_result"] = any(x in text for x in (str(val), f"{round(val * 100)}%",
                                                               f"{round(val * 100)} %", f"{val * 100:.0f}"))
                    t["answer"] = text[:300]
                else:
                    t["used_result"] = False
                    t["answer"] = (r.content or "")[:300]
            except LLMError as exc:
                t["error"] = {"kind": exc.kind, "status": exc.status, "error": redact(str(exc))[:300]}
            trials.append(t)
    ok = [t for t in trials if "error" not in t]
    def rate(k):
        return round(sum(bool(t.get(k)) for t in ok) / len(ok), 3) if ok else None
    return {"requests_planned": len(trials), "answered": len(ok), "errors": [t["error"] for t in trials if "error" in t],
            "called_tool_rate": rate("called"), "valid_arguments_rate": rate("valid_arguments"),
            "right_argument_rate": rate("right_argument"), "used_result_rate": rate("used_result"),
            "trials": trials}


def _reset(db, run: AgentRun, project: Project, priorities: dict[int, float]) -> None:
    run.started_at = utcnow()
    run.usage = {k: v for k, v in (run.usage or {}).items() if not k.startswith("llm_")}
    db.execute(delete(RequestCache).where(RequestCache.provider == CACHE_PROVIDER))
    db.execute(delete(BenchmarkPrompt).where(BenchmarkPrompt.project_id == project.id,
                                             BenchmarkPrompt.source.like("model_suggested%")))
    db.execute(delete(Analysis).where(Analysis.run_id == run.id))
    for rec in db.scalars(select(Recommendation).where(Recommendation.run_id == run.id)).all():
        rec.priority = priorities.get(rec.id, rec.priority)
        ev = dict(rec.evidence or {})
        ev.pop("planner_focus", None)
        rec.evidence = ev
    db.commit()


def analyse_with(settings, model: str, run_id: int) -> dict[str, Any]:
    from ..db import SessionLocal
    from ..orchestrator.analysis_steps import step_analyse, step_report
    from ..orchestrator.context import StepContext

    # Equivalent conditions: same stored run, same output cap, thinking and
    # JSON settings, and native tool calling tried for every model.
    sm = settings.model_copy(update={"llm_provider": "nvidia", "nvidia_model": model, "llm_tools": "on"})
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        project = db.get(Project, run.project_id)
        pri = run.usage.get("_bench_priorities") if run.usage else None
        if pri is None:
            pri = {r.id: r.priority for r in db.scalars(select(Recommendation).where(Recommendation.run_id == run.id))}
        _reset(db, run, project, {int(k): v for k, v in pri.items()})
        u = dict(run.usage or {})
        u["_bench_priorities"] = {str(k): v for k, v in pri.items()}
        run.usage = u
        db.commit()
        last_call = db.scalar(select(LLMCall.id).order_by(LLMCall.id.desc()).limit(1)) or 0
        outputs = {s.name: s.output for s in run.steps if s.status == "succeeded"}
        steps: dict[str, Any] = {}
        for name, fn in (("analyse", step_analyse), ("report", step_report)):
            ctx = StepContext(db=db, run=run, project=project, settings=sm, step=name, agent="analysis", outputs=outputs)
            t0 = time.monotonic()
            try:
                out = fn(ctx)
                steps[name] = {"output": out, "wall_ms": int((time.monotonic() - t0) * 1000)}
            except Exception as exc:  # noqa: BLE001 - a crashing model is a result
                db.rollback()
                steps[name] = {"crashed": redact(f"{type(exc).__name__}: {exc}")[:400],
                               "wall_ms": int((time.monotonic() - t0) * 1000)}
            outputs[name] = steps[name].get("output") or {}
        analyses = db.scalars(select(Analysis).where(Analysis.run_id == run.id).order_by(Analysis.id)).all()
        calls = db.scalars(select(LLMCall).where(LLMCall.run_id == run.id, LLMCall.id > last_call)
                           .order_by(LLMCall.id)).all()
        return {
            "steps": steps,
            "analyses": [{"kind": a.kind, "status": a.status, "model": a.model, "error": a.error, "checks": a.checks,
                          "content": a.content} for a in analyses],
            "calls": [{"task": c.task, "status": c.status, "attempts": c.attempts, "latency_ms": c.latency_ms,
                       "total_tokens": c.total_tokens, "completion_tokens": c.completion_tokens,
                       "reasoning_tokens": c.reasoning_tokens, "finish_reason": c.finish_reason,
                       "error": c.error} for c in calls],
        }


def summarise(model_runs: list[dict[str, Any]]) -> dict[str, Any]:
    tasks, lat, toks, failures, review, ok, attempts, entity_recall, entity_names = 0, [], 0, 0, 0, 0, 0, [], []
    plans: list[dict[str, Any]] = []
    errors: dict[str, int] = {}
    for m in model_runs:
        for a in m["analyses"]:
            if a["status"] == "skipped":
                continue
            tasks += 1
            ok += a["status"] == "ok"
            review += a["status"] == "needs_review"
            failures += a["status"] == "failed"
        for c in m["calls"]:
            if c["latency_ms"] is not None and c["status"] == "ok":
                lat.append(c["latency_ms"])
            toks += c["total_tokens"] or 0
            attempts += c["attempts"] or 0
            if c["status"] == "error":
                key = (c["error"] or "error").split(":")[0][:60]
                errors[key] = errors.get(key, 0) + 1
        plan = next((a for a in m["analyses"] if a["kind"] == "plan"), None)
        if plan is not None:
            trace = (plan.get("content") or {}).get("tool_calls") or []
            native = [t for t in trace if t.get("tool") != "all_tools_inline"]
            plans.append({"native_calls": len(native), "fell_back_inline": any(t.get("tool") == "all_tools_inline"
                                                                                for t in trace),
                          "status": plan["status"]})
        ent = m.get("entity_score")
        if ent:
            entity_recall.append(ent["offerings"]["recall"] or 0.0)
            entity_names.append(ent["name_correct"])
    lat.sort()
    return {
        "tasks": tasks, "ok": ok, "needs_review": review, "failed": failures,
        "valid_rate": round((ok + review) / tasks, 3) if tasks else None,
        "requests": attempts, "request_errors": errors,
        "latency_ms": {"n": len(lat), "median": statistics.median(lat) if lat else None,
                       "p90": lat[min(len(lat) - 1, int(len(lat) * 0.9))] if lat else None,
                       "max": lat[-1] if lat else None},
        "tokens_total": toks,
        "entities_offerings_recall_mean": round(statistics.mean(entity_recall), 3) if entity_recall else None,
        "entities_name_correct": sum(entity_names), "entities_scored": len(entity_names),
        "wall_ms_total": sum(s.get("wall_ms", 0) for m in model_runs for s in m["steps"].values()),
        "planner": {"runs": len(plans), "used_native_tools": sum(p["native_calls"] > 0 for p in plans),
                    "fell_back_inline": sum(p["fell_back_inline"] for p in plans),
                    "native_tool_calls": sum(p["native_calls"] for p in plans)},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sites", default="sqlite,monzo,lrb")
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--prompts", type=int, default=5)
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--ground-truth", default=None)
    ap.add_argument("--no-tool-probe", action="store_true")
    ap.add_argument("--json-out", required=True)
    args = ap.parse_args(argv)
    settings = get_settings()
    if not settings.nvidia_api_key:
        print("NVIDIA_API_KEY is not set", file=sys.stderr)
        return 2
    gt = load_ground_truth(Path(args.ground_truth)) if args.ground_truth else load_ground_truth()
    ids = args.sites.split(",")
    sites = [s for s in gt["sites"] if s["id"] in ids]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    out: dict[str, Any] = {"meta": {"models": models, "sites": ids, "base_answers": "nvidia_chat (model_only)",
                                    "answer_model": settings.nvidia_answer_model or settings.nvidia_model,
                                    "thinking": settings.llm_thinking, "json_mode": settings.llm_json_mode,
                                    "max_output_tokens": settings.llm_max_output_tokens,
                                    "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                           "probes": {}, "sites": {}, "models": {}}

    for m in models:
        print(f"probe {m}", flush=True)
        out["probes"][m] = probe(settings, m)
        print(json.dumps({"model": m, "ok": out["probes"][m]["ok"], "latency": out["probes"][m]["latency_ms"],
                          "errors": [e["kind"] for e in out["probes"][m]["errors"]]}), flush=True)
        if out["probes"][m]["ok"] and not args.no_tool_probe:
            out.setdefault("tool_probes", {})[m] = tp = tool_probe(settings, m)
            print(json.dumps({"model": m, "tool_probe": {k: v for k, v in tp.items() if k != "trials"}}), flush=True)
    callable_models = [m for m in models if out["probes"][m]["ok"]]

    base = settings.model_copy(update={"llm_provider": "none"})
    budget = {"crawl_max_pages": 6, "crawl_max_depth": 1, "max_prompts": args.prompts,
              "trials_per_prompt": args.trials, "max_ai_requests": args.prompts * args.trials,
              "max_llm_requests": 40, "max_seconds": 1500, "max_retries": 2}
    per_model: dict[str, list[dict[str, Any]]] = {m: [] for m in callable_models}
    for site in sites:
        print(f"== base audit {site['id']}", flush=True)
        data = run_site(site, base, ["nvidia_chat"], budget, None)
        out["sites"][site["id"]] = {"status": data["status"], "run_id": data["run"]["id"],
                                    "pages": len(data["pages"]), "answers": data["score"]["answers"],
                                    "recommendations": data["score"]["recommendations"]["count"]}
        if data["status"] != "succeeded":
            continue
        for m in callable_models:
            print(f"   analyse with {m}", flush=True)
            res = analyse_with(settings, m, data["run"]["id"])
            fake = dict(data)
            fake["analyses"] = res["analyses"]
            res["entity_score"] = score(site, fake).get("model_entities")
            res["site"] = site["id"]
            per_model[m].append(res)
            print(json.dumps({"site": site["id"], "model": m,
                              "statuses": {a["kind"]: a["status"] for a in res["analyses"]},
                              "entities": res["entity_score"]}, default=str)[:1500], flush=True)
            Path(args.json_out).write_text(json.dumps(out | {"runs": per_model}, indent=1, default=str))
    for m in callable_models:
        out["models"][m] = summarise(per_model[m])
    out["runs"] = per_model
    out["meta"]["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    Path(args.json_out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out["models"], indent=1), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
