"""Model-analysis steps (Analysis agent).

``analyse`` runs after metrics: entity extraction, suggested benchmark
queries, content gaps and citation analysis. ``report`` runs after
verification: an actionable audit report and a plan made with read-only
tool calls. Both use the configured analysis model (NVIDIA NIM by default)
and are skipped, never mocked, when no model is configured.

Model output is stored as ``analyses`` rows labelled model analysis. It does
not change observed responses, citations or metrics. Suggested queries are
saved switched off, so the stable benchmark set only changes when the user
switches one on.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import delete, select

from ..llm import tasks as T
from ..llm.client import LLMError, LLMNotConfigured
from ..llm.service import AnalysisRunner, build_client
from ..models import (
    AIResponse,
    Analysis,
    AuditFinding,
    BenchmarkPrompt,
    Brand,
    BrandMention,
    Citation,
    MetricSnapshot,
    Recommendation,
)
from .context import StepContext


def _runner(ctx: StepContext) -> tuple[AnalysisRunner | None, str | None]:
    try:
        client = build_client(ctx.settings)
    except LLMNotConfigured as exc:
        return None, str(exc)
    if client is None:
        return None, ("no analysis model is configured (set NVIDIA_API_KEY, or CITEMIND_LLM_PROVIDER=mock for a "
                      "labelled demo)")
    return AnalysisRunner(ctx, client), None


def _save(ctx: StepContext, r: AnalysisRunner, kind: str, content: Any, checks: list[dict[str, Any]], *,
          cached: bool = False, status: str | None = None, error: str | None = None) -> Analysis:
    if status is None:
        status = "ok" if all(c.get("passed", True) for c in checks) else "needs_review"
    a = Analysis(run_id=ctx.run.id, project_id=ctx.project.id, kind=kind, provider=r.client.provider_id,
                 model=r.client.model, is_mock=r.is_mock, status=status, content=content if isinstance(content, dict)
                 else {"items": content}, checks=checks, error=error, cached=cached)
    ctx.db.add(a)
    ctx.db.commit()
    return a


def prompt_stats(ctx: StepContext) -> list[dict[str, Any]]:
    """Per-prompt observed mention rate and site coverage for this run."""
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    responses = ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_(None))).all()
    rids = [r.id for r in responses]
    mentions = ctx.db.scalars(select(BrandMention).where(BrandMention.response_id.in_(rids))).all() if rids else []
    own_resp = {m.response_id for m in mentions if own and m.brand_id == own.id}
    cov = ctx.db.scalar(select(MetricSnapshot).where(MetricSnapshot.run_id == ctx.run.id,
                                                     MetricSnapshot.metric == "content_coverage"))
    covered = {d["prompt_id"]: d["covered"] for d in ((cov.details or {}).get("prompts", []) if cov else [])}
    by_prompt: dict[int, list[int]] = defaultdict(list)
    for r in responses:
        by_prompt[r.prompt_id].append(r.id)
    out = []
    for pid in ctx.outputs.get("prompts", {}).get("prompt_ids", []):
        p = ctx.db.get(BenchmarkPrompt, pid)
        if p is None:
            continue
        rs = by_prompt.get(pid, [])
        out.append({"prompt_id": pid, "text": p.text, "intent": p.intent, "responses": len(rs),
                    "mention_rate": round(sum(1 for x in rs if x in own_resp) / len(rs), 3) if rs else 0.0,
                    "covered": covered.get(pid, False), "response_ids": rs})
    return out


def _pages(ctx: StepContext) -> list[dict[str, Any]]:
    from .steps import _pages as pages_of

    return [{"url": p.final_url, "title": p.title, "headings": p.headings, "text": (p.text or "")[:12000]}
            for p in pages_of(ctx) if p.status_code == 200]


def step_analyse(ctx: StepContext) -> dict[str, Any]:
    r, why = _runner(ctx)
    ctx.db.execute(delete(Analysis).where(Analysis.run_id == ctx.run.id, Analysis.kind.in_(
        ["entities", "suggested_queries", "content_gaps", "citation_analysis"])))
    ctx.db.commit()
    if r is None:
        ctx.emit("status", f"Model analysis skipped: {why}", level="warning")
        return {"skipped": why}
    label = "mock analysis model" if r.is_mock else f"{r.client.label} ({r.client.model})"
    ctx.emit("status", f"Analysing evidence with the {label}", {"provider": r.client.provider_id, "mock": r.is_mock})
    pages = _pages(ctx)
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    profile = ctx.outputs.get("discovery", {}).get("profile") or ((own.entities if own else {}) or {})
    stats = prompt_stats(ctx)
    done: dict[str, str] = {}

    def attempt(kind: str, fn) -> bool:
        ctx.check_cancel_and_time()
        try:
            fn()
            done[kind] = "ok"
            return True
        except LLMError as exc:
            _save(ctx, r, kind, {}, [], status="failed", error=str(exc))
            ctx.emit("error", f"Model analysis '{kind}' failed: {exc}", level="warning")
            done[kind] = "failed"
            return exc.kind not in {"budget", "auth", "model_unavailable"}

    def entities() -> None:
        out, cached = r.structured("entities", T.EntitiesOut, task=T.ENTITIES_TASK,
                                   user=T.entities_prompt(pages, ctx.project.business_description or ""),
                                   mock=lambda: T.mock_entities(pages, profile))
        content, checks = T.ground_entities(out, pages)
        _save(ctx, r, "entities", content, checks, cached=cached)
        ctx.emit("finding", f"Model extracted {len(content['services'])} service(s) and {len(content['facts'])} "
                            "fact(s), each backed by a quote from the site")

    def queries() -> None:
        existing = [p.text for p in ctx.db.scalars(select(BenchmarkPrompt).where(
            BenchmarkPrompt.project_id == ctx.project.id)).all()]
        comps = [b.name for b in ctx.db.scalars(select(Brand).where(Brand.project_id == ctx.project.id,
                                                                    Brand.is_own.is_(False), Brand.confirmed.is_(True)))]
        n = 8
        out, cached = r.structured("suggested_queries", T.QueriesOut, task=T.QUERIES_TASK,
                                   user=T.queries_prompt(profile, comps, existing, n), mock=lambda: T.mock_queries(profile, n))
        kept, checks = T.clean_queries(out, existing, n)
        ids = []
        for q in kept:
            row = BenchmarkPrompt(project_id=ctx.project.id, text=q["text"], intent=q["intent"], topic="",
                                  source="model_suggested_mock" if r.is_mock else "model_suggested",
                                  is_active=False, is_benchmark=False)
            ctx.db.add(row)
            ctx.db.flush()
            ids.append(row.id)
            q["prompt_id"] = row.id
        ctx.db.commit()
        _save(ctx, r, "suggested_queries", kept, checks, cached=cached)
        ctx.emit("finding", f"Model suggested {len(ids)} new prompt(s); they are saved switched off for your review")

    def gaps() -> None:
        out, cached = r.structured("content_gaps", T.GapsOut, task=T.GAPS_TASK,
                                   user=T.gaps_prompt(pages, stats, ctx.outputs.get("competitors", {}).get("gaps", [])),
                                   mock=lambda: T.mock_gaps(stats))
        kept, checks = T.ground_gaps(out, {s["prompt_id"]: s["text"] for s in stats}, {p["url"] for p in pages})
        _save(ctx, r, "content_gaps", kept, checks, cached=cached)
        ctx.emit("finding", f"Model found {len(kept)} content gap(s) tied to benchmark prompts")

    def citations() -> None:
        rids = list(ctx.db.scalars(select(AIResponse.id).where(AIResponse.run_id == ctx.run.id,
                                                               AIResponse.error.is_(None))))
        cites = ctx.db.scalars(select(Citation).where(Citation.response_id.in_(rids))).all() if rids else []
        counts: Counter[tuple[str, str]] = Counter((c.domain, c.classification) for c in cites)
        domains = [{"domain": d, "classification": cl, "citations": n} for (d, cl), n in counts.most_common(25)]
        if not domains:
            _save(ctx, r, "citation_analysis", {"summary": "No citations were observed in this run.", "sources": []}, [],
                  status="skipped")
            return
        out, cached = r.structured("citation_analysis", T.CitationsOut, task=T.CITATIONS_TASK,
                                   user=T.citations_prompt(domains), mock=lambda: T.mock_citations(domains))
        content, checks = T.ground_citations(out, {d["domain"] for d in domains}, json.dumps(domains))
        _save(ctx, r, "citation_analysis", content, checks, cached=cached)

    for kind, fn in (("entities", entities), ("suggested_queries", queries), ("content_gaps", gaps),
                     ("citation_analysis", citations)):
        if kind == "suggested_queries" and ctx.run.kind != "audit":
            continue
        if not attempt(kind, fn):
            break
    return {"tasks": done, "provider": r.client.provider_id, "model": r.client.model, "mock": r.is_mock}


def step_report(ctx: StepContext) -> dict[str, Any]:
    r, why = _runner(ctx)
    ctx.db.execute(delete(Analysis).where(Analysis.run_id == ctx.run.id, Analysis.kind.in_(["audit_report", "plan"])))
    ctx.db.commit()
    if r is None:
        ctx.emit("status", f"Model report skipped: {why}", level="warning")
        return {"skipped": why}
    headline = ctx.outputs.get("metrics", {}).get("headline", {})
    recs = ctx.db.scalars(select(Recommendation).where(Recommendation.run_id == ctx.run.id)).all()
    rec_list = [{"id": x.id, "strategy_key": x.strategy_key, "title": x.title, "status": x.status,
                 "priority": x.priority} for x in recs]
    findings = ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == ctx.run.id)).all()
    f_list = [{"id": f.id, "severity": f.severity, "title": f.title, "url": f.url} for f in findings][:40]
    gap_row = ctx.db.scalar(select(Analysis).where(Analysis.run_id == ctx.run.id, Analysis.kind == "content_gaps"))
    gap_items = (gap_row.content or {}).get("items", []) if gap_row else []
    from ..analysis.provenance import disclose
    disclosure = disclose(ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id)).all())
    origin = disclosure["origin"]
    # The model is not told where the answers came from; it cannot get it wrong.
    data = {"metrics": headline, "findings": f_list, "recommendations": rec_list, "content_gaps": gap_items}
    allowed = json.dumps(data)
    done: dict[str, str] = {}
    try:
        out, cached = r.structured("audit_report", T.ReportOut, task=T.REPORT_TASK, user="Data: " + allowed,
                                   mock=lambda: T.mock_report(headline, rec_list))
        content, checks = T.ground_report(out, {x["id"] for x in rec_list}, {f.id for f in findings}, allowed,
                                          answers_simulated=origin in {"simulated", "mixed"}, disclosure=disclosure)
        _save(ctx, r, "audit_report", content, checks, cached=cached)
        done["audit_report"] = "ok"
    except LLMError as exc:
        _save(ctx, r, "audit_report", {}, [], status="failed", error=str(exc))
        ctx.emit("error", f"Model report failed: {exc}", level="warning")
        done["audit_report"] = "failed"
        if exc.kind in {"budget", "auth", "model_unavailable"}:
            return {"tasks": done}

    sev_values = ["critical", "high", "medium", "low", "info"]
    tools = {
        "get_metrics": (_tool("get_metrics", "Observed visibility metrics for this run."), lambda: headline),
        "get_findings": (_tool("get_findings", "Audit findings, optionally filtered by severity.",
                               {"severity": {"type": "string", "enum": sev_values}}),
                         lambda severity=None: [f for f in f_list if severity is None or f["severity"] == severity]),
        "get_recommendations": (_tool("get_recommendations", "Proposed recommendations with their verification status."),
                                lambda: rec_list),
        "get_content_gaps": (_tool("get_content_gaps", "Content gaps found by the model analysis."), lambda: gap_items),
    }
    try:
        plan, trace = r.plan_with_tools(T.PlanOut, task=T.PLAN_TASK, tools=tools, mock=lambda: T.mock_plan(rec_list))
        content, checks = T.ground_plan(plan)
        content["tool_calls"] = trace
        boosted = []
        for x in recs:
            if x.strategy_key in content["focus_strategies"]:
                ev = dict(x.evidence or {})
                ev["planner_focus"] = {"boost": 1.1, "reason": content["reason"][:300], "model": r.client.model,
                                       "mock": r.is_mock}
                x.evidence = ev
                x.priority = round((x.priority or 0) * 1.1, 4)
                boosted.append(x.id)
        content["boosted_recommendation_ids"] = boosted
        ctx.db.commit()
        _save(ctx, r, "plan", content, checks)
        done["plan"] = "ok"
        ctx.emit("finding", f"Model plan: focus on {', '.join(content['focus_strategies']) or 'no strategy'}; "
                            f"next run {content['next_run']}", {"tool_calls": len(trace)})
    except LLMError as exc:
        _save(ctx, r, "plan", {}, [], status="failed", error=str(exc))
        ctx.emit("error", f"Model plan failed: {exc}", level="warning")
        done["plan"] = "failed"
    return {"tasks": done, "provider": r.client.provider_id, "model": r.client.model, "mock": r.is_mock}


def _tool(name: str, description: str, props: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": props or {},
                                                            "additionalProperties": False}}}
