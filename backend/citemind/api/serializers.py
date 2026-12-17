"""Convert ORM rows to JSON-safe dicts. Raw provider payloads are only
returned by the single-response endpoint."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models import (
    AgentEvent,
    AgentRun,
    AgentStep,
    AIResponse,
    Analysis,
    ApprovalRequest,
    AuditFinding,
    BenchmarkPrompt,
    Brand,
    Citation,
    Experiment,
    LLMCall,
    MemoryRecord,
    MetricSnapshot,
    Page,
    Project,
    Recommendation,
)


def data_origin(is_mock: bool, result_source: str | None = None) -> str:
    """Label for answer-engine data: "simulated" when the deterministic mock
    produced it, "model_only" when a real language model answered with no web
    search (genuine output, but not AI search data), "observed" when a real AI
    search provider API returned it."""
    if is_mock:
        return "simulated"
    return "model_only" if result_source == "model_only" else "observed"


def provider_origin(provider: str) -> str:
    from ..providers.registry import MODEL_ONLY

    if provider == "mock":
        return "simulated"
    return "model_only" if provider in MODEL_ONLY else "observed"


def answers_origin(providers: list[str] | None, by_origin: dict[str, int] | None = None) -> str | None:
    """One label for a run's answers: simulated, model_only, observed or mixed.

    Once answers are stored, the label comes from them (``by_origin``); before
    that it comes from the providers the run was planned with."""
    if by_origin is not None:
        kinds = {k for k, n in by_origin.items() if n}
        if not kinds:
            return "none"  # the answer step ran and stored no answers
    else:
        kinds = {provider_origin(p) for p in providers or []}
    if not kinds:
        return None
    return kinds.pop() if len(kinds) == 1 else "mixed"


def ts(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def project(p: Project) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "website_url": p.website_url, "business_description": p.business_description,
            "settings": p.settings or {}, "authorised_domains": p.authorised_domains or [], "created_at": ts(p.created_at)}


def step(s: AgentStep) -> dict[str, Any]:
    return {"name": s.name, "agent": s.agent, "status": s.status, "attempts": s.attempts, "error": s.error,
            "started_at": ts(s.started_at), "finished_at": ts(s.finished_at), "output": s.output,
            "position": s.position}


def run(r: AgentRun, with_steps: bool = True) -> dict[str, Any]:
    d = {"id": r.id, "project_id": r.project_id, "kind": r.kind, "status": r.status, "current_step": r.current_step,
         "budget": r.budget, "usage": r.usage, "providers": r.providers, "uses_mock": r.uses_mock,
         "answers_origin": answers_origin(r.providers, (r.usage or {}).get("answers_by_origin")), "error": r.error,
         "experiment_id": r.experiment_id, "created_at": ts(r.created_at), "started_at": ts(r.started_at),
         "finished_at": ts(r.finished_at), "cancel_requested": r.cancel_requested}
    if with_steps:
        d["steps"] = [step(s) for s in r.steps]
    return d


def event(e: AgentEvent) -> dict[str, Any]:
    return {"id": e.id, "run_id": e.run_id, "step": e.step, "agent": e.agent, "level": e.level, "type": e.type,
            "message": e.message, "data": e.data, "created_at": ts(e.created_at)}


def page(p: Page) -> dict[str, Any]:
    return {"id": p.id, "url": p.url, "final_url": p.final_url, "status_code": p.status_code, "depth": p.depth,
            "title": p.title, "meta_description": p.meta_description, "canonical": p.canonical, "lang": p.lang,
            "headings": p.headings, "word_count": p.word_count, "structured_data_types": _sd_types(p.structured_data),
            "images_total": p.images_total, "images_missing_alt": p.images_missing_alt,
            "internal_links": len(p.internal_links or []), "external_links": len(p.external_links or []),
            "rendered": p.rendered, "injection_flags": p.injection_flags, "error": p.error}


def _sd_types(sd: Any) -> list[str]:
    out = []
    for item in sd or []:
        if isinstance(item, dict):
            t = item.get("@type")
            out.extend(t if isinstance(t, list) else [t] if t else [])
    return [str(x) for x in out]


def finding(f: AuditFinding) -> dict[str, Any]:
    return {"id": f.id, "check_id": f.check_id, "severity": f.severity, "category": f.category, "title": f.title,
            "detail": f.detail, "url": f.url, "evidence": f.evidence, "run_id": f.run_id}


def brand(b: Brand) -> dict[str, Any]:
    return {"id": b.id, "name": b.name, "aliases": b.aliases, "domain": b.domain, "is_own": b.is_own, "source": b.source,
            "confirmed": b.confirmed, "description": b.description, "entities": b.entities}


def prompt(p: BenchmarkPrompt) -> dict[str, Any]:
    return {"id": p.id, "text": p.text, "intent": p.intent, "topic": p.topic, "source": p.source,
            "is_active": p.is_active, "is_benchmark": p.is_benchmark, "created_at": ts(p.created_at)}


def citation(c: Citation) -> dict[str, Any]:
    return {"id": c.id, "response_id": c.response_id, "url": c.url, "normalized_url": c.normalized_url,
            "domain": c.domain, "title": c.title, "origin": c.origin, "classification": c.classification,
            "brand_id": c.brand_id, "claim_text": c.claim_text, "support_status": c.support_status,
            "support_score": c.support_score, "support_detail": c.support_detail,
            "verification_status": c.verification_status, "http_status": c.http_status,
            "verification": c.verification, "start_index": c.start_index, "end_index": c.end_index}


def response(r: AIResponse, *, mentions: list[dict] | None = None, citations: list[dict] | None = None,
             prompt_text: str | None = None, raw: bool = False) -> dict[str, Any]:
    d = {"id": r.id, "run_id": r.run_id, "prompt_id": r.prompt_id, "prompt": prompt_text, "provider": r.provider,
         "model": r.model, "model_version": r.model_version, "result_source": r.result_source, "is_mock": r.is_mock,
         "trial_index": r.trial_index, "text": r.text, "search_queries": r.search_queries, "latency_ms": r.latency_ms,
         "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "cost_usd": r.cost_usd,
         "from_cache": r.from_cache, "error": r.error, "data_origin": data_origin(r.is_mock, r.result_source), "injection_flags": r.injection_flags,
         "created_at": ts(r.created_at), "mentions": mentions or [], "citations": citations or []}
    if raw:
        d["raw"] = r.raw
    return d


def metric(m: MetricSnapshot) -> dict[str, Any]:
    return {"id": m.id, "run_id": m.run_id, "metric": m.metric, "provider": m.provider, "brand_id": m.brand_id,
            "value": m.value, "numerator": m.numerator, "denominator": m.denominator, "ci_low": m.ci_low,
            "ci_high": m.ci_high, "is_mock": m.is_mock,
            "data_origin": (m.details or {}).get("data_origin") or data_origin(m.is_mock), "details": m.details, "created_at": ts(m.created_at)}


def recommendation(r: Recommendation) -> dict[str, Any]:
    return {"id": r.id, "run_id": r.run_id, "strategy_key": r.strategy_key, "title": r.title, "rationale": r.rationale,
            "target_url": r.target_url, "proposed_change": r.proposed_change, "evidence": r.evidence,
            "priority": r.priority, "status": r.status, "verification": r.verification, "created_at": ts(r.created_at)}


def approval(a: ApprovalRequest) -> dict[str, Any]:
    return {"id": a.id, "recommendation_id": a.recommendation_id, "experiment_id": a.experiment_id, "action": a.action,
            "summary": a.summary, "payload": a.payload, "status": a.status, "decided_by": a.decided_by,
            "decision_note": a.decision_note, "decided_at": ts(a.decided_at), "created_at": ts(a.created_at)}


def experiment(e: Experiment) -> dict[str, Any]:
    return {"id": e.id, "hypothesis": e.hypothesis, "strategy_key": e.strategy_key,
            "recommendation_ids": e.recommendation_ids, "target_metric": e.target_metric,
            "baseline_run_id": e.baseline_run_id, "followup_run_id": e.followup_run_id, "status": e.status,
            "min_wait_days": e.min_wait_days, "implemented_at": ts(e.implemented_at), "evaluated_at": ts(e.evaluated_at),
            "result": e.result, "created_at": ts(e.created_at)}


def memory(m: MemoryRecord, similarity: float | None = None) -> dict[str, Any]:
    return {"id": m.id, "kind": m.kind, "strategy_key": m.strategy_key, "content": m.content, "data": m.data,
            "run_id": m.run_id, "experiment_id": m.experiment_id, "created_at": ts(m.created_at),
            "similarity": None if similarity is None else round(similarity, 4)}


def analysis(a: Analysis) -> dict[str, Any]:
    """Model analysis is the language model's reading of the evidence. It is
    never observed search data, so it carries its own origin label."""
    return {"id": a.id, "run_id": a.run_id, "kind": a.kind, "provider": a.provider, "model": a.model,
            "is_mock": a.is_mock, "status": a.status, "content": a.content, "checks": a.checks, "error": a.error,
            "cached": a.cached, "data_origin": "model_analysis_mock" if a.is_mock else "model_analysis",
            "created_at": ts(a.created_at)}


def llm_call(c: LLMCall) -> dict[str, Any]:
    return {"id": c.id, "run_id": c.run_id, "task": c.task, "provider": c.provider, "model": c.model,
            "status": c.status, "attempts": c.attempts, "prompt_tokens": c.prompt_tokens,
            "completion_tokens": c.completion_tokens, "reasoning_tokens": c.reasoning_tokens,
            "total_tokens": c.total_tokens, "latency_ms": c.latency_ms, "finish_reason": c.finish_reason,
            "error": c.error, "notes": c.notes, "created_at": ts(c.created_at)}
