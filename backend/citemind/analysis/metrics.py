"""Visibility metrics with documented calculations.

Every metric is a ratio computed from stored evidence rows for one run. The
unit of analysis is one AI response (one provider x prompt x trial) unless
stated otherwise. Wilson 95% intervals show sampling uncertainty from
repeated trials. These numbers describe what was observed; they do not prove
why visibility changed.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents.text import content_tokens
from ..models import (
    AgentRun,
    AIResponse,
    BenchmarkPrompt,
    Brand,
    BrandMention,
    Citation,
    MetricSnapshot,
    Page,
    Project,
    UsageRecord,
    Website,
)
from .stats import wilson_interval

METRIC_DEFINITIONS: dict[str, dict[str, str]] = {
    "brand_mention_rate": {
        "label": "Brand mention rate",
        "formula": "responses that mention the brand (name or alias, whole word) / successful responses",
    },
    "citation_rate": {
        "label": "Citation rate",
        "formula": "responses citing (inline, not just consulting) at least one URL on the brand's own domain / successful responses",
    },
    "recommendation_rate": {
        "label": "Recommendation rate",
        "formula": "responses where the brand is recommended (recommendation cue in a sentence naming it, or first list item) / successful responses",
    },
    "share_of_voice": {
        "label": "AI share of voice",
        "formula": "brand mentions / mentions of the brand and all tracked competitors (counted once per response per brand)",
    },
    "competitor_visibility": {
        "label": "Competitor visibility",
        "formula": "per competitor: responses mentioning the competitor / successful responses",
    },
    "citation_accuracy": {
        "label": "Citation accuracy",
        "formula": "citations whose cited page supports the claim (supported) / citations that could be checked (supported + partial + unsupported)",
    },
    "brand_info_accuracy": {
        "label": "Brand information accuracy",
        "formula": "checkable facts (years, percentages, phone numbers, URLs) in sentences about the brand that also appear on the brand's crawled site / all checkable facts found",
    },
    "content_coverage": {
        "label": "Content coverage",
        "formula": "benchmark prompts whose topic words (excluding the brand name) are at least 60% present on one crawled page / benchmark prompts",
    },
    "api_cost": {
        "label": "API cost per audit",
        "formula": "sum of estimated provider costs for the run; unknown when any non-mock call has no configured price",
    },
}

_FACT = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+(?:\.\d+)?%|\+?\d[\d\s().-]{7,}\d|https?://\S+|\b[\w-]+\.(?:com|org|net|io|co|uk|in|dev)\b", re.I)


def _rate(num: float, den: float) -> tuple[float | None, float | None, float | None]:
    if den <= 0:
        return None, None, None
    lo, hi = wilson_interval(num, den)
    return num / den, lo, hi


def compute_run_metrics(db: Session, run_id: int) -> list[MetricSnapshot]:
    run = db.get(AgentRun, run_id)
    assert run is not None
    project = db.get(Project, run.project_id)
    assert project is not None
    brands = db.scalars(select(Brand).where(Brand.project_id == project.id)).all()
    own = next((b for b in brands if b.is_own), None)
    competitors = [b for b in brands if not b.is_own and b.confirmed]
    responses = db.scalars(select(AIResponse).where(AIResponse.run_id == run_id, AIResponse.error.is_(None))).all()
    resp_ids = [r.id for r in responses]
    mentions = db.scalars(select(BrandMention).where(BrandMention.response_id.in_(resp_ids))).all() if resp_ids else []
    cites = db.scalars(select(Citation).where(Citation.response_id.in_(resp_ids))).all() if resp_ids else []
    is_mock = any(r.is_mock for r in responses)
    kinds = {"simulated" if r.is_mock else ("model_only" if r.result_source == "model_only" else "observed")
             for r in responses}
    origin = (kinds.pop() if len(kinds) == 1 else "mixed") if kinds else None

    by_provider: dict[str | None, list[AIResponse]] = defaultdict(list)
    for r in responses:
        by_provider[None].append(r)
        by_provider[r.provider].append(r)
    mention_by_resp: dict[int, dict[int, BrandMention]] = defaultdict(dict)
    for m in mentions:
        mention_by_resp[m.response_id][m.brand_id] = m
    inline = [c for c in cites if c.origin != "provider_source"]
    own_cite_resp = {c.response_id for c in inline if c.classification == "own"}

    snaps: list[MetricSnapshot] = []

    def add(metric: str, num: float | None, den: float | None, *, provider: str | None = None,
            brand_id: int | None = None, value: float | None = None, details: dict[str, Any] | None = None,
            interval: bool = True) -> None:
        if value is None and num is not None and den:
            value, lo, hi = _rate(num, den)
        else:
            lo = hi = None
            if interval and num is not None and den:
                lo, hi = wilson_interval(num, den)
        snaps.append(MetricSnapshot(run_id=run_id, project_id=project.id, metric=metric, provider=provider,
                                    brand_id=brand_id, value=value, numerator=num, denominator=den,
                                    ci_low=lo, ci_high=hi, is_mock=is_mock,
                                    details={**(details or {}), **({"data_origin": origin} if origin else {})}))

    for provider, rs in by_provider.items():
        n = len(rs)
        if own:
            mentioned = [r.id for r in rs if own.id in mention_by_resp[r.id]]
            recommended = [r.id for r in rs if (m := mention_by_resp[r.id].get(own.id)) and m.recommended]
            cited = [r.id for r in rs if r.id in own_cite_resp]
            add("brand_mention_rate", len(mentioned), n, provider=provider, brand_id=own.id,
                details={"response_ids": mentioned})
            add("citation_rate", len(cited), n, provider=provider, brand_id=own.id, details={"response_ids": cited})
            add("recommendation_rate", len(recommended), n, provider=provider, brand_id=own.id,
                details={"response_ids": recommended})
            tracked = [own] + competitors
            total = sum(1 for r in rs for b in tracked if b.id in mention_by_resp[r.id])
            add("share_of_voice", len(mentioned), total, provider=provider, brand_id=own.id,
                details={"tracked_brands": [b.name for b in tracked]}, interval=False)
        for c in competitors:
            ids = [r.id for r in rs if c.id in mention_by_resp[r.id]]
            add("competitor_visibility", len(ids), n, provider=provider, brand_id=c.id,
                details={"brand": c.name, "response_ids": ids})

    checked = [c for c in inline if c.support_status in ("supported", "partial", "unsupported")]
    supported = [c for c in checked if c.support_status == "supported"]
    add("citation_accuracy", len(supported), len(checked),
        details={"checked": len(checked), "unverifiable": sum(1 for c in inline if c.support_status == "unverifiable"),
                 "inline_citations": len(inline), "consulted_sources": len(cites) - len(inline)})

    website_ids = [w.id for w in db.scalars(select(Website).where(Website.project_id == project.id)).all()]
    pages = db.scalars(select(Page).where(Page.website_id.in_(website_ids), Page.status_code == 200)).all() if website_ids else []
    site_text = " ".join(p.text for p in pages).lower() + " " + (project.business_description or "").lower()
    if own:
        facts, consistent, evidence = 0, 0, []
        for m in mentions:
            if m.brand_id != own.id:
                continue
            for ctx in m.contexts:
                for fact in _FACT.findall(ctx):
                    f = fact.strip().lower().rstrip(".,)")
                    facts += 1
                    ok = f in site_text or f.removeprefix("https://").removeprefix("http://").removeprefix("www.") in site_text
                    consistent += ok
                    evidence.append({"response_id": m.response_id, "fact": fact, "found_on_site": ok})
        add("brand_info_accuracy", consistent if facts else None, facts or None,
            details={"facts": evidence[:200], "note": "not measurable when no checkable facts were found" if not facts else ""})

    prompts = db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == project.id,
                                                      BenchmarkPrompt.is_active.is_(True))).all()
    brand_tokens = set(content_tokens(own.name if own else ""))
    page_tokens = [(p.url, set(content_tokens(p.text))) for p in pages]
    covered, cov_details = 0, []
    for pr in prompts:
        words = set(content_tokens(pr.text)) - brand_tokens
        best_url, best = None, 0.0
        for url, toks in page_tokens:
            if words:
                s = len(words & toks) / len(words)
                if s > best:
                    best, best_url = s, url
        ok = best >= 0.6
        covered += ok
        cov_details.append({"prompt_id": pr.id, "best_page": best_url, "overlap": round(best, 2), "covered": ok})
    add("content_coverage", covered, len(prompts), details={"prompts": cov_details})

    usage = db.scalars(select(UsageRecord).where(UsageRecord.run_id == run_id)).all()
    unknown = [u for u in usage if u.cost_usd is None]
    cost = None if unknown else round(sum(u.cost_usd or 0 for u in usage), 6)
    add("api_cost", None, None, value=cost, interval=False,
        details={"requests": len(usage), "unpriced_requests": len(unknown), "cached": sum(u.cached for u in usage)})
    return snaps
