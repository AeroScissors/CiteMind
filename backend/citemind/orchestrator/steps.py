"""The specialist agents, as durable workflow steps.

Each step reads its inputs from the database (or earlier checkpoints),
writes its results, and returns a small JSON checkpoint. Steps are
idempotent: re-running a step for the same run replaces what it wrote, and
the AI search step skips calls that already succeeded, so an interrupted run
resumes without paying twice.
"""
from __future__ import annotations

import hashlib
import time
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, select

from ..agents.discovery import discover
from ..agents.offerings import offerings_for_prompts
from ..agents.prompt_research import generate_prompts
from ..analysis.citations import citation_domain, classify, normalize_url
from ..analysis.competitors import candidates_from_responses
from ..analysis.mentions import BrandRef, detect_mentions
from ..analysis.metrics import compute_run_metrics
from ..analysis.stats import compare_measurements
from ..analysis.verification import Verifier, claim_for_url, claim_kind
from ..audit.checks import run_audit
from ..crawler.crawler import CrawledPage, Crawler, CrawlResult, normalise_root
from ..crawler.fetcher import SafeFetcher
from ..crawler.parser import ParsedPage
from ..memory.learning import record_outcome, strategy_scores
from ..memory.store import recall, remember
from ..models import (
    AgentRun,
    AIResponse,
    Analysis,
    ApprovalRequest,
    AuditFinding,
    BenchmarkPrompt,
    Brand,
    BrandMention,
    Citation,
    Experiment,
    MetricSnapshot,
    Page,
    Recommendation,
    RequestCache,
    UsageRecord,
    Website,
    utcnow,
)
from ..optimisation.recommender import STRATEGIES, generate
from ..optimisation.verifier import verify
from ..providers import budgets
from ..providers.base import ProviderError, ProviderNotConfigured
from ..providers.http_adapters import extract_text_urls
from ..providers.mock import MockContext
from ..providers.pricing import estimate_cost
from ..providers.registry import build_provider
from ..security.injection import detect_injection
from .context import BudgetExceeded, StepContext


class StepError(Exception):
    """A step failed for a reason retrying will not fix."""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _website(ctx: StepContext) -> Website:
    root = normalise_root(ctx.project.website_url)
    host = _host(root)
    site = ctx.db.scalar(select(Website).where(Website.project_id == ctx.project.id, Website.domain == host))
    if site is None:
        site = Website(project_id=ctx.project.id, root_url=root, domain=host)
        ctx.db.add(site)
        ctx.db.flush()
    return site


def _pages(ctx: StepContext) -> list[Page]:
    site = _website(ctx)
    run_pages = ctx.db.scalars(select(Page).where(Page.run_id == ctx.run.id)).all()
    if run_pages:
        return list(run_pages)
    # Fall back to the most recent crawl of the site.
    last = ctx.db.scalar(select(Page.run_id).where(Page.website_id == site.id).order_by(Page.id.desc()).limit(1))
    return list(ctx.db.scalars(select(Page).where(Page.website_id == site.id, Page.run_id == last)).all()) if last else []


def _page_dict(p: Page) -> dict[str, Any]:
    return {"url": p.final_url, "depth": p.depth, "title": p.title, "meta_description": p.meta_description,
            "headings": p.headings, "structured_data": p.structured_data, "open_graph": p.open_graph,
            "paragraphs": p.paragraphs, "text": p.text}


# --------------------------------------------------------------------------- crawl
def step_crawl(ctx: StepContext) -> dict[str, Any]:
    root = normalise_root(ctx.project.website_url)
    host = _host(root)
    authorised = {d.lower().removeprefix("www.") for d in (ctx.project.authorised_domains or [])}
    if host not in authorised:
        raise StepError(f"{host} has not been confirmed as a site you are authorised to crawl")
    site = _website(ctx)
    ctx.db.execute(delete(AuditFinding).where(AuditFinding.run_id == ctx.run.id))
    ctx.db.execute(delete(Page).where(Page.run_id == ctx.run.id))
    ctx.db.commit()
    ctx.emit("status", f"Crawling {root}", {"max_pages": ctx.budget.get("crawl_max_pages"),
                                             "max_depth": ctx.budget.get("crawl_max_depth")})
    with SafeFetcher(ctx.settings) as fetcher:
        result = Crawler(ctx.settings, fetcher, on_event=lambda t, m, d: ctx.emit(t, m, d)).crawl(
            ctx.project.website_url, max_pages=int(ctx.budget.get("crawl_max_pages", 25)),
            max_depth=int(ctx.budget.get("crawl_max_depth", 2)))
    for cp in result.pages:
        d = cp.parsed or ParsedPage()
        ctx.db.add(Page(
            website_id=site.id, run_id=ctx.run.id, url=cp.url, final_url=cp.final_url, status_code=cp.status_code,
            depth=cp.depth, content_type=cp.content_type, title=d.title, meta_description=d.meta_description,
            canonical=d.canonical, lang=d.lang, meta_robots=d.meta_robots, headings=d.headings,
            structured_data=d.structured_data, open_graph=d.open_graph, internal_links=d.internal_links,
            external_links=d.external_links[:200], images_total=d.images_total, images_missing_alt=d.images_missing_alt,
            word_count=d.word_count, text=d.text, content_hash=d.content_hash, rendered=cp.rendered,
            script_count=d.script_count, injection_flags=cp.injection_flags, paragraphs=d.paragraphs,
            structured_data_errors=d.structured_data_errors, redirects=cp.redirects, error=cp.error,
        ))
    site.robots_txt = result.robots_txt
    site.sitemap_urls = result.sitemap_urls
    site.ai_bot_access = result.ai_bot_access
    site.last_crawled_at = utcnow()
    ctx.db.commit()
    ok = sum(1 for p in result.pages if p.status_code == 200)
    ctx.emit("finding", f"Crawled {len(result.pages)} page(s), {ok} OK", {"skipped_by_robots": len(result.skipped_by_robots)})
    return {"website_id": site.id, "pages": len(result.pages), "ok_pages": ok, "robots_status": result.robots_status,
            "robots_present": result.robots_txt is not None, "sitemaps": result.sitemap_urls,
            "llms_txt_present": result.llms_txt_present, "skipped_by_robots": result.skipped_by_robots[:50],
            "errors": result.errors[:50], "ai_bot_access": result.ai_bot_access}


def _crawl_result_from_db(ctx: StepContext) -> CrawlResult:
    site = _website(ctx)
    crawl = ctx.outputs.get("crawl", {})
    pages: list[CrawledPage] = []
    for p in _pages(ctx):
        parsed = None
        if p.status_code == 200 and "html" in (p.content_type or ""):
            parsed = ParsedPage(title=p.title, meta_description=p.meta_description, canonical=p.canonical, lang=p.lang,
                                meta_robots=p.meta_robots, headings=p.headings, structured_data=p.structured_data,
                                structured_data_errors=p.structured_data_errors, open_graph=p.open_graph,
                                internal_links=p.internal_links, external_links=p.external_links,
                                images_total=p.images_total, images_missing_alt=p.images_missing_alt, text=p.text,
                                word_count=p.word_count, script_count=p.script_count, content_hash=p.content_hash,
                                paragraphs=p.paragraphs)
        pages.append(CrawledPage(p.url, p.final_url, p.status_code, p.depth, p.content_type, parsed, p.rendered,
                                 p.error, p.injection_flags, p.redirects))
    return CrawlResult(site.root_url, site.domain, site.robots_txt, crawl.get("robots_status"), site.sitemap_urls or [],
                       [], site.ai_bot_access or {}, pages, crawl.get("skipped_by_robots", []), crawl.get("errors", []),
                       bool(crawl.get("llms_txt_present")))


# --------------------------------------------------------------------------- audit
def step_audit(ctx: StepContext) -> dict[str, Any]:
    ctx.db.execute(delete(AuditFinding).where(AuditFinding.run_id == ctx.run.id))
    result = _crawl_result_from_db(ctx)
    page_ids = {p.final_url: p.id for p in _pages(ctx)}
    findings = run_audit(result)
    for f in findings:
        ctx.db.add(AuditFinding(run_id=ctx.run.id, project_id=ctx.project.id, page_id=page_ids.get(f.url or ""),
                                check_id=f.check_id, severity=f.severity, category=f.category, title=f.title,
                                detail=f.detail, url=f.url, evidence=f.evidence))
    ctx.db.commit()
    sev = Counter(f.severity for f in findings)
    ctx.emit("finding", f"Audit found {len(findings)} issue(s)", dict(sev))
    return {"findings": len(findings), "by_severity": dict(sev)}


# --------------------------------------------------------------------------- discovery
KEEP_ENTITY_KEYS = ("confirmed_offerings", "rejected_offerings", "context", "exclude")


def _model_category(ctx: StepContext) -> str:
    """The category the real analysis model read in this project's latest audit (never the mock)."""
    a = ctx.db.scalar(select(Analysis).where(Analysis.project_id == ctx.project.id, Analysis.kind == "entities",
                                             Analysis.is_mock.is_(False), Analysis.status.in_(("ok", "needs_review")))
                      .order_by(Analysis.id.desc()).limit(1))
    cat = " ".join(str((a.content or {}).get("category") or "").split()) if a else ""
    # Model text, not a quote from the site: keep it short and free of instructions before prompts use it.
    return cat if cat and len(cat.split()) <= 6 and not detect_injection(cat) else ""


def step_discovery(ctx: StepContext) -> dict[str, Any]:
    pages = [_page_dict(p) for p in _pages(ctx) if p.status_code == 200]
    s = ctx.project.settings or {}
    profile = discover(pages, ctx.project.website_url, description=ctx.project.business_description or "",
                       name_hint=s.get("brand_name"), category_hint=s.get("category"), location_hint=s.get("location"))
    if not profile.category:
        cat = _model_category(ctx)
        if cat:
            profile.category, profile.sources["category"] = cat, "model analysis of an earlier audit"
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    if own is None:
        clash = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.name == profile.name))
        own = clash or Brand(project_id=ctx.project.id, name=profile.name, is_own=True, source="discovered")
        own.is_own = True
        ctx.db.add(own)
    elif own.source == "discovered" and not s.get("brand_name"):
        own.name = profile.name
    extra = [a for a in (s.get("aliases") or []) if isinstance(a, str)]
    own.aliases = list(dict.fromkeys(extra + profile.aliases))
    own.domain = profile.domain
    own.description = profile.description
    # Keep what the user decided in onboarding across re-runs: confirmed and
    # rejected offerings, extra context and names to exclude.
    old = own.entities or {}
    ent = profile.to_dict()
    for k in KEEP_ENTITY_KEYS:
        if k in old:
            ent[k] = old[k]
    rejected = {str(x).lower() for x in ent.get("rejected_offerings") or []}
    for o in ent.get("offerings") or []:
        if o["name"].lower() in rejected:
            o["status"] = "rejected"
        elif o["name"].lower() in {str(x).lower() for x in ent.get("confirmed_offerings") or []}:
            o["status"] = "confirmed"
    own.entities = ent
    for comp in s.get("competitors") or []:
        name = (comp.get("name") if isinstance(comp, dict) else str(comp)).strip()
        if not name:
            continue
        b = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.name == name))
        if b is None:
            b = Brand(project_id=ctx.project.id, name=name, source="user", confirmed=True)
            ctx.db.add(b)
        if isinstance(comp, dict) and comp.get("domain"):
            b.domain = _host("https://" + comp["domain"].removeprefix("https://").removeprefix("http://"))
        if isinstance(comp, dict) and isinstance(comp.get("aliases"), list):
            b.aliases = [str(a).strip() for a in comp["aliases"] if str(a).strip()][:20]
    ctx.db.commit()
    ctx.emit("finding", f"Identified the business as {profile.name}",
             {"category": profile.category, "services": profile.services[:5], "locations": profile.locations,
              "offerings_found": len(profile.offerings), "sources": profile.sources})
    return {"brand_id": own.id, "profile": profile.to_dict()}


# --------------------------------------------------------------------------- prompts
def step_prompts(ctx: StepContext) -> dict[str, Any]:
    existing = ctx.db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == ctx.project.id,
                                                            BenchmarkPrompt.is_active.is_(True))
                              .order_by(BenchmarkPrompt.id)).all()
    if existing or ctx.run.kind != "audit":
        if not existing:
            raise StepError("no benchmark prompts exist yet; run a full audit first")
        ctx.emit("status", f"Reusing the stable benchmark set of {len(existing)} prompt(s)")
        return {"prompt_ids": [p.id for p in existing], "generated": 0}
    prof = ctx.outputs.get("discovery", {}).get("profile") or {}
    comps = [b.name for b in ctx.db.scalars(select(Brand).where(Brand.project_id == ctx.project.id,
                                                                Brand.is_own.is_(False), Brand.confirmed.is_(True))).all()]
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    offerings, basis = offerings_for_prompts((own.entities if own else None) or prof)
    gen = generate_prompts(brand=(own.name if own else "") or prof.get("name", ""), category=prof.get("category", ""),
                           services=offerings, locations=prof.get("locations", []), competitors=comps,
                           limit=int(ctx.budget.get("max_prompts", 12)), basis=basis)
    rows = []
    for g in gen:
        # Service names come from crawled headings (untrusted). A prompt that
        # carries instruction-like text is never sent to an AI provider.
        flags = detect_injection(g.text)
        if flags:
            ctx.emit("finding", "Dropped a generated prompt containing instruction-like site text", {"flags": flags},
                     level="warning")
            continue
        row = ctx.db.scalar(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == ctx.project.id,
                                                          BenchmarkPrompt.text == g.text))
        if row is None:
            row = BenchmarkPrompt(project_id=ctx.project.id, text=g.text, intent=g.intent, topic=g.topic,
                                  source="generated")
            ctx.db.add(row)
        else:  # retired earlier (for example after the offerings were confirmed): bring it back
            row.is_active, row.intent, row.topic = True, g.intent, g.topic
        rows.append(row)
    ctx.db.commit()
    ctx.emit("finding", f"Generated {len(rows)} benchmark prompt(s)",
             {**dict(Counter(r.intent for r in rows)), "topics_from": basis, "topics": offerings[:6]})
    return {"prompt_ids": [r.id for r in rows], "generated": len(rows), "topics_from": basis,
            "topics": offerings[:6], "branded": sum(g.branded for g in gen)}


# --------------------------------------------------------------------------- AI search
def _mock_context(ctx: StepContext) -> MockContext:
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    comps = ctx.db.scalars(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(False),
                                               Brand.confirmed.is_(True))).all()
    pages = [(p.final_url, p.text) for p in _pages(ctx) if p.status_code == 200]
    cat = ((own.entities or {}).get("category") if own else "") or "provider"
    return MockContext(brand=own.name if own else ctx.project.name, brand_domain=own.domain if own else "",
                       own_pages=pages, competitors=[(c.name, c.domain) for c in comps], category=cat.lower())


def _aware(dt):
    from datetime import timezone

    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _cache_key(provider: str, model: str, prompt: str, trial: int) -> str:
    return hashlib.sha256(f"{provider}|{model}|{trial}|{prompt}".encode()).hexdigest()


def step_ai_search(ctx: StepContext) -> dict[str, Any]:
    prompt_ids = ctx.outputs.get("prompts", {}).get("prompt_ids") or []
    prompts = [ctx.db.get(BenchmarkPrompt, i) for i in prompt_ids][: int(ctx.budget.get("max_prompts", 12))]
    trials = int(ctx.budget.get("trials_per_prompt", 3))
    done = {(r.prompt_id, r.provider, r.trial_index) for r in ctx.db.scalars(
        select(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_(None))).all()}
    ctx.db.execute(delete(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_not(None)))
    ctx.db.commit()

    providers, skipped = [], []
    mock_ctx = None
    for pid in ctx.run.providers:
        try:
            if pid == "mock":
                mock_ctx = mock_ctx or _mock_context(ctx)
            providers.append(build_provider(ctx.settings, pid, mock_ctx))
        except ProviderNotConfigured as exc:
            skipped.append({"provider": pid, "reason": str(exc)})
            ctx.emit("error", f"Provider {pid} skipped: {exc}", level="warning")
    if not providers:
        raise StepError("no AI search provider is configured; set an API key or enable the mock provider")

    calls = errors = cached_n = 0
    stopped: str | None = None
    limits = {p.id: budgets.limits_for(ctx.settings, p.id, ctx.budget) for p in providers}
    provider_stopped: dict[str, str] = {}
    for prompt in prompts:
        for prov in providers:
            for trial in range(trials):
                if (prompt.id, prov.id, trial) in done or prov.id in provider_stopped:
                    continue
                ctx.check_cancel_and_time()
                key = _cache_key(prov.id, prov.model, prompt.text, trial)
                # Monitoring and experiment follow-ups must observe AI search
                # as it is now, so only audits reuse recent cached answers.
                cache = ctx.db.get(RequestCache, key) if ctx.run.kind == "audit" else None
                if cache is not None and _aware(cache.expires_at) > utcnow():
                    data = cache.response
                    from_cache = True
                else:
                    ok, why = ctx.can_spend()
                    if not ok:
                        stopped = why
                        break
                    why = budgets.check(limits[prov.id], budgets.used_in_run(ctx.run.usage or {}, prov.id),
                                        budgets.used_today(ctx.db, prov.id) if limits[prov.id] else budgets.Used())
                    if why:
                        provider_stopped[prov.id] = why
                        ctx.emit("budget", f"Stopped asking {prov.id}: {why}", {"provider": prov.id}, level="warning")
                        break
                    data, from_cache = None, False
                    attempt = 0
                    while True:
                        try:
                            res = prov.search(prompt.text, trial_index=trial)
                            data = {
                                "text": res.text, "citations": [c.__dict__ for c in res.citations],
                                "search_queries": res.search_queries, "model": res.model or prov.model,
                                "model_version": res.model_version, "input_tokens": res.input_tokens,
                                "output_tokens": res.output_tokens, "search_calls": res.search_calls,
                                "latency_ms": res.latency_ms, "raw": res.raw if prov.is_mock else _trim_raw(res.raw),
                            }
                            break
                        except ProviderError as exc:
                            attempt += 1
                            if exc.retryable and attempt <= int(ctx.budget.get("max_retries", 2)):
                                ctx.emit("tool", f"{prov.id} request failed ({exc}); retrying", level="warning")
                                time.sleep(min(2 ** attempt, 10))
                                continue
                            data = {"error": str(exc)}
                            break
                    if "error" not in data and not prov.is_mock:
                        ctx.db.merge(RequestCache(key=key, provider=prov.id, model=prov.model, response=data,
                                                  expires_at=utcnow() + timedelta(hours=ctx.settings.cache_ttl_hours)))
                if "error" in data:
                    errors += 1
                    ctx.db.add(AIResponse(run_id=ctx.run.id, project_id=ctx.project.id, prompt_id=prompt.id,
                                          provider=prov.id, model=prov.model, is_mock=prov.is_mock, trial_index=trial,
                                          result_source=prov.result_source, error=data["error"][:1000]))
                    ctx.add_usage(cost=None, cached=False, is_mock=prov.is_mock)
                    ctx.db.commit()
                    ctx.emit("error", f"{prov.id} failed for prompt {prompt.id}: {data['error']}", level="error")
                    continue
                cost = estimate_cost(ctx.settings.prices, prov.id, data["model"], input_tokens=data.get("input_tokens"),
                                     output_tokens=data.get("output_tokens"), search_calls=data.get("search_calls"),
                                     is_mock=prov.is_mock)
                resp = AIResponse(
                    run_id=ctx.run.id, project_id=ctx.project.id, prompt_id=prompt.id, provider=prov.id,
                    model=data["model"], model_version=data.get("model_version"), result_source=prov.result_source,
                    is_mock=prov.is_mock, trial_index=trial, text=data["text"], raw=data.get("raw") or {},
                    search_queries=data.get("search_queries") or [], provider_citations=data.get("citations") or [],
                    latency_ms=data.get("latency_ms"), input_tokens=data.get("input_tokens"),
                    output_tokens=data.get("output_tokens"), cost_usd=None if from_cache else cost, from_cache=from_cache,
                    injection_flags=detect_injection(data["text"]),
                )
                ctx.db.add(resp)
                ctx.db.add(UsageRecord(project_id=ctx.project.id, run_id=ctx.run.id, provider=prov.id, model=data["model"],
                                       input_tokens=data.get("input_tokens"), output_tokens=data.get("output_tokens"),
                                       search_calls=data.get("search_calls"), cost_usd=0.0 if from_cache else cost,
                                       cached=from_cache))
                ctx.add_usage(cost=0.0 if from_cache else cost, cached=from_cache, is_mock=prov.is_mock)
                if not from_cache:
                    ctx.run.usage = budgets.record(ctx.run.usage, prov.id,
                                                   tokens=(data.get("input_tokens") or 0) + (data.get("output_tokens") or 0),
                                                   search_calls=data.get("search_calls") or 0, cost=cost)
                calls += 0 if from_cache else 1
                cached_n += 1 if from_cache else 0
                ctx.db.commit()
                ctx.emit("tool", f"Asked {prov.id} ({data['model']}): {prompt.text}",
                         {"provider": prov.id, "trial": trial, "citations": len(data.get("citations") or []),
                          "cached": from_cache, "mock": prov.is_mock})
            if stopped:
                break
        if stopped:
            break
    if provider_stopped:
        u = ctx.usage()
        u["provider_budget_stops"] = provider_stopped
        ctx.run.usage = u
        ctx.db.commit()
    if stopped:
        u = ctx.usage()
        u["budget_exhausted"] = stopped
        ctx.run.usage = u
        ctx.db.commit()
        ctx.emit("budget", f"Stopped querying providers: {stopped}", level="warning")
    # Record where the stored answers actually came from, so a run whose real
    # provider failed every request is not labelled as holding observed data.
    origins: Counter[str] = Counter()
    for r in ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_(None))):
        origins["simulated" if r.is_mock else "model_only" if r.result_source == "model_only" else "observed"] += 1
    u = ctx.usage()
    u["answers_by_origin"] = dict(origins)
    ctx.run.usage = u
    ctx.db.commit()
    return {"calls": calls, "answers_by_origin": dict(origins), "cached": cached_n, "errors": errors, "skipped_providers": skipped,
            "providers": [p.id for p in providers], "stopped": stopped, "provider_budget_stops": provider_stopped,
            "provider_limits": limits}


def _trim_raw(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep provider raw output for evidence but bound its size."""
    import json

    s = json.dumps(raw)[:200_000]
    try:
        return json.loads(s)
    except ValueError:
        return {"truncated": True, "prefix": s[:20_000]}


# --------------------------------------------------------------------------- citations & mentions
def _brand_ref(b: Brand, market: list[str]) -> BrandRef:
    """Everything the name resolver may use to tell this brand from look-alikes:
    its aliases, its domain, words of its market (the project's category and
    description, shared by its competitors), its products, and names it must
    not be confused with (user-editable under entities.exclude)."""
    ent = b.entities or {}
    context = [t for t in [*market, ent.get("category") or "", b.description or "", *(ent.get("context") or [])] if t]
    products = [str(x) for x in (ent.get("confirmed_offerings") or ent.get("products") or [])][:20]
    return BrandRef(b.id, b.name, list(b.aliases or []), b.domain, context, list(ent.get("exclude") or []), products)


def _market_terms(ctx: StepContext) -> list[str]:
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    ent = (own.entities if own else {}) or {}
    s = ctx.project.settings or {}
    return [t for t in [s.get("category") or "", ent.get("category") or "", ctx.project.business_description or ""] if t]


def _brand_refs(ctx: StepContext, include_unconfirmed: bool = False) -> list[BrandRef]:
    q = select(Brand).where(Brand.project_id == ctx.project.id)
    if not include_unconfirmed:
        q = q.where((Brand.confirmed.is_(True)) | (Brand.is_own.is_(True)))
    market = _market_terms(ctx)
    return [_brand_ref(b, market) for b in ctx.db.scalars(q).all()]


def _questions(ctx: StepContext, responses: list[AIResponse]) -> dict[int, str]:
    ids = {r.prompt_id for r in responses}
    if not ids:
        return {}
    return {p.id: p.text for p in ctx.db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.id.in_(ids))).all()}


def _add_mentions(ctx: StepContext, r: AIResponse, brands: list[BrandRef], question: str) -> int:
    n = 0
    for m in detect_mentions(r.text, brands, question=question):
        ctx.db.add(BrandMention(response_id=r.id, brand_id=m.brand_id, count=m.count, first_position=m.first_position,
                                list_rank=m.list_rank, recommended=m.recommended, contexts=m.contexts,
                                mention_class=m.mention_class, match={**m.match, "evidence": m.evidence[:5]}))
        n += 1
    return n


def step_citations(ctx: StepContext) -> dict[str, Any]:
    responses = ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_(None))).all()
    ids = [r.id for r in responses]
    if ids:
        ctx.db.execute(delete(BrandMention).where(BrandMention.response_id.in_(ids)))
        ctx.db.execute(delete(Citation).where(Citation.response_id.in_(ids)))
        ctx.db.commit()
    brands = _brand_refs(ctx, include_unconfirmed=True)
    questions = _questions(ctx, list(responses))
    all_brands = ctx.db.scalars(select(Brand).where(Brand.project_id == ctx.project.id)).all()
    own = next((b for b in all_brands if b.is_own), None)
    comp_domains = {b.domain: b.id for b in all_brands if not b.is_own and b.domain}
    names_by_id = {b.id: [b.name, *(b.aliases or [])] for b in all_brands}
    page_text = {normalize_url(p.final_url): (p.title or "", p.text) for p in _pages(ctx) if p.status_code == 200}

    n_mentions = n_cites = 0
    to_verify: list[tuple[Citation, str, str]] = []
    for r in responses:
        n_mentions += _add_mentions(ctx, r, brands, questions.get(r.prompt_id, ""))
        seen: set[str] = set()
        for pc in r.provider_citations or []:
            url = pc.get("url")
            if not url or not str(url).startswith(("http://", "https://")):
                continue
            norm = normalize_url(url)
            key = f"{norm}|{pc.get('start_index')}"
            if key in seen:
                continue
            seen.add(key)
            dom = citation_domain(url, pc.get("title"))
            cls, bid = classify(dom, own.domain if own else "", comp_domains)
            c = Citation(response_id=r.id, url=url[:4096], normalized_url=norm[:2048], domain=dom, title=pc.get("title"),
                         origin=pc.get("origin") or "provider_annotation", start_index=pc.get("start_index"),
                         end_index=pc.get("end_index"), claim_text=pc.get("claim_text"), classification=cls,
                         brand_id=bid if cls == "competitor" else (own.id if cls == "own" and own else None))
            ctx.db.add(c)
            if pc.get("claim_text"):
                claim, kind = pc["claim_text"], claim_kind(pc["claim_text"])
            else:
                claim, kind = claim_for_url(r.text, url)
            to_verify.append((c, claim or "", kind))
            n_cites += 1
        cited = {normalize_url(pc.get("url", "")) for pc in r.provider_citations or [] if pc.get("url")}
        for url in extract_text_urls(r.text):
            norm = normalize_url(url)
            if norm in cited or norm in seen:
                continue
            seen.add(norm)
            dom = citation_domain(url)
            cls, bid = classify(dom, own.domain if own else "", comp_domains)
            claim, kind = claim_for_url(r.text, url)
            c = Citation(response_id=r.id, url=url[:4096], normalized_url=norm[:2048], domain=dom, origin="text_url",
                         classification=cls, brand_id=bid if cls == "competitor" else (own.id if cls == "own" and own else None),
                         claim_text=claim or None)
            ctx.db.add(c)
            to_verify.append((c, claim, kind))
            n_cites += 1
    ctx.db.commit()

    # Verification: does the page exist, can it be read, and does it back the
    # claim? A page that loads is not by itself evidence for the claim.
    budget = int(ctx.budget.get("max_citation_fetches", 20))
    delay = float(ctx.budget.get("citation_fetch_delay_s", 1.0))
    counts: Counter[str] = Counter()
    with SafeFetcher(ctx.settings) as fetcher:
        verifier = Verifier(fetcher, ctx.settings.crawl_user_agent, budget=budget, delay=delay)
        for c, claim, kind in to_verify:
            names = names_by_id.get(c.brand_id, []) if c.brand_id else []
            if c.origin == "provider_source" and not claim:
                kind = "reference"
            known = page_text.get(c.normalized_url)
            v = verifier.verify(c.url, claim, kind, names, known_text=known[1] if known else None,
                                known_title=known[0] if known else "")
            c.verification_status, c.http_status = v.status, v.http_status
            c.verification = v.to_dict()
            c.support_status, c.support_detail = v.support_status, v.reason
            c.support_score = v.score
            counts[v.status] += 1
            if v.status in ("broken", "inaccessible") and v.http_status is None:
                ctx.emit("tool", f"Cited page {v.status}: {v.reason}", {"url": c.url}, level="warning")
    ctx.db.commit()
    checked = counts["verified"] + counts["unsupported"]
    ctx.emit("finding", f"Recorded {n_mentions} brand mention(s) and {n_cites} citation(s)",
             {"support_checked": checked, "verification": dict(counts)})
    return {"mentions": n_mentions, "citations": n_cites, "support_checked": checked, "verification": dict(counts)}


# --------------------------------------------------------------------------- competitors
def step_competitors(ctx: StepContext) -> dict[str, Any]:
    responses = ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id, AIResponse.error.is_(None))).all()
    brands = ctx.db.scalars(select(Brand).where(Brand.project_id == ctx.project.id)).all()
    known = [b.name for b in brands] + [a for b in brands for a in (b.aliases or [])]
    cands = candidates_from_responses([(r.prompt_id, r.text) for r in responses], known)
    new = []
    for c in cands[:10]:
        b = Brand(project_id=ctx.project.id, name=c.name, source="ai_response", confirmed=False,
                  entities={"occurrences": c.occurrences, "prompt_ids": c.prompts})
        ctx.db.add(b)
        new.append(b)
    ctx.db.commit()
    if new:
        market = _market_terms(ctx)
        refs = [_brand_ref(b, market) for b in new]
        questions = _questions(ctx, list(responses))
        for r in responses:
            _add_mentions(ctx, r, refs, questions.get(r.prompt_id, ""))
        ctx.db.commit()
        ctx.emit("finding", f"Found {len(new)} possible competitor(s) in AI answers (unconfirmed)",
                 {"names": [b.name for b in new]})

    own = next((b for b in brands if b.is_own), None)
    confirmed = {b.id: b.name for b in brands if not b.is_own and b.confirmed}
    by_prompt: dict[int, list[AIResponse]] = defaultdict(list)
    for r in responses:
        by_prompt[r.prompt_id].append(r)
    mentions = ctx.db.scalars(select(BrandMention).where(BrandMention.response_id.in_([r.id for r in responses]))).all() if responses else []
    mset: dict[int, set[int]] = defaultdict(set)
    for m in mentions:
        mset[m.response_id].add(m.brand_id)
    gaps = []
    for pid, rs in by_prompt.items():
        comp_hits = sorted({confirmed[b] for r in rs for b in mset[r.id] if b in confirmed})
        own_hits = sum(1 for r in rs if own and own.id in mset[r.id])
        if comp_hits and own_hits == 0:
            prompt = ctx.db.get(BenchmarkPrompt, pid)
            gaps.append({"prompt_id": pid, "text": prompt.text if prompt else "", "competitors": comp_hits,
                         "response_ids": [r.id for r in rs]})
    ctx.emit("finding", f"{len(gaps)} prompt(s) where competitors appear and the brand does not")
    return {"new_candidates": [b.name for b in new], "gaps": gaps}


# --------------------------------------------------------------------------- metrics
def step_metrics(ctx: StepContext) -> dict[str, Any]:
    ctx.db.execute(delete(MetricSnapshot).where(MetricSnapshot.run_id == ctx.run.id))
    snaps = compute_run_metrics(ctx.db, ctx.run.id)
    for s in snaps:
        ctx.db.add(s)
    ctx.db.commit()
    headline = {s.metric: s.value for s in snaps if s.provider is None and s.metric != "competitor_visibility"}
    ctx.emit("finding", "Calculated visibility metrics", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in headline.items()})
    return {"headline": headline}


# --------------------------------------------------------------------------- optimise
def step_optimise(ctx: StepContext) -> dict[str, Any]:
    ctx.db.execute(delete(ApprovalRequest).where(ApprovalRequest.recommendation_id.in_(
        select(Recommendation.id).where(Recommendation.run_id == ctx.run.id))))
    ctx.db.execute(delete(Recommendation).where(Recommendation.run_id == ctx.run.id))
    ctx.db.commit()
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    profile = (own.entities if own else {}) or {}
    findings = [{"id": f.id, "check_id": f.check_id, "url": f.url, "title": f.title, "evidence": f.evidence}
                for f in ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == ctx.run.id)).all()]
    pages = [_page_dict(p) for p in _pages(ctx) if p.status_code == 200]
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
    prompt_stats = []
    for pid in ctx.outputs.get("prompts", {}).get("prompt_ids", []):
        p = ctx.db.get(BenchmarkPrompt, pid)
        rs = by_prompt.get(pid, [])
        prompt_stats.append({"prompt_id": pid, "text": p.text, "intent": p.intent, "responses": len(rs),
                             "mention_rate": (sum(1 for x in rs if x in own_resp) / len(rs)) if rs else 0.0,
                             "covered": covered.get(pid, False), "response_ids": rs})
    cites = ctx.db.scalars(select(Citation).where(Citation.response_id.in_(rids), Citation.classification == "third_party",
                                                  Citation.origin != "provider_source")).all() if rids else []
    dom_counts: Counter[str] = Counter(c.domain for c in cites)
    dom_with_brand = {c.domain for c in cites if c.response_id in own_resp}
    cdomains = [{"domain": d, "count": n, "brand_cited_alongside": d in dom_with_brand} for d, n in dom_counts.most_common(15)]
    gaps = ctx.outputs.get("competitors", {}).get("gaps", [])

    proposals = generate(profile=profile, root_url=normalise_root(ctx.project.website_url), findings=findings, pages=pages,
                         prompt_stats=prompt_stats, citation_domains=cdomains, competitor_gaps=gaps,
                         n_prompts=max(len(prompt_stats), 1))
    scores = strategy_scores(ctx.db, ctx.project.id, include_mock=ctx.run.uses_mock)
    created = []
    for p in proposals:
        prior = scores.get(p.strategy_key, 0.5)
        evidence = dict(p.evidence)
        memories = recall(ctx.db, ctx.project.id, f"{STRATEGIES.get(p.strategy_key, '')} {p.title}",
                          kinds=["failed_approach", "experiment_outcome"], limit=3)
        related = [{"memory_id": m.id, "kind": m.kind, "similarity": round(sim, 3), "content": m.content[:200]}
                   for m, sim in memories if sim > 0.35 and m.strategy_key == p.strategy_key
                   and (ctx.run.uses_mock or not (m.data or {}).get("is_mock"))]
        penalty = 0.8 if any(m["kind"] == "failed_approach" for m in related) else 1.0
        if related:
            evidence["related_memory"] = related
        evidence["strategy_prior"] = round(prior, 3)
        priority = round(p.impact * (0.5 + prior) * penalty, 4)
        rec = Recommendation(run_id=ctx.run.id, project_id=ctx.project.id, strategy_key=p.strategy_key, title=p.title,
                             rationale=p.rationale, target_url=p.target_url, proposed_change=p.proposed_change,
                             evidence=evidence, priority=priority, status="proposed",
                             verification={"sources": p.sources})
        ctx.db.add(rec)
        created.append(rec)
    ctx.db.commit()
    ctx.emit("finding", f"Proposed {len(created)} evidence-backed improvement(s)",
             {"strategies": [r.strategy_key for r in created]})
    return {"recommendation_ids": [r.id for r in created]}


# --------------------------------------------------------------------------- verify
def step_verify(ctx: StepContext) -> dict[str, Any]:
    from ..optimisation.recommender import Proposal

    recs = ctx.db.scalars(select(Recommendation).where(Recommendation.run_id == ctx.run.id)).all()
    pages = {p.final_url: p.text for p in _pages(ctx) if p.status_code == 200}
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    prof = (own.entities if own else {}) or {}
    allowed = {str(v) for v in [prof.get("name"), prof.get("description"), normalise_root(ctx.project.website_url),
                                ctx.project.business_description, *(prof.get("contact") or {}).values()] if v}
    passed = 0
    for r in recs:
        p = Proposal(r.strategy_key, r.title, r.rationale, r.target_url, r.proposed_change, r.evidence, 0.0,
                     (r.verification or {}).get("sources", []))
        result = verify(p, page_text_by_url=pages, allowed_values=allowed)
        result["sources"] = p.sources
        r.verification = result
        if result["passed"]:
            r.status = "pending_approval"
            passed += 1
            ctx.db.add(ApprovalRequest(project_id=ctx.project.id, recommendation_id=r.id, action="apply_recommendation",
                                       summary=f"Approve to start an experiment: {r.title}",
                                       payload={"strategy_key": r.strategy_key}))
        else:
            r.status = "failed_verification"
    ctx.db.commit()
    ctx.emit("finding", f"{passed} of {len(recs)} proposal(s) passed verification and await your approval")
    return {"verified": passed, "failed": len(recs) - passed}


# --------------------------------------------------------------------------- learn
def _rate_for(ctx: StepContext, run_id: int, brand_id: int, metric: str, prompts: set[int],
              providers: set[str]) -> tuple[dict[int, tuple[int, int]], int]:
    """Per prompt (hits, answers) for one metric in one run, and the number of
    repeated rounds the run asked each prompt."""
    rs = ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == run_id, AIResponse.error.is_(None))).all()
    rs = [r for r in rs if r.prompt_id in prompts and r.provider in providers]
    ids = [r.id for r in rs]
    if not ids:
        return {}, 0
    if metric == "citation_rate":
        hit = {c.response_id for c in ctx.db.scalars(select(Citation).where(
            Citation.response_id.in_(ids), Citation.classification == "own", Citation.origin != "provider_source")).all()}
    else:
        ms = ctx.db.scalars(select(BrandMention).where(BrandMention.response_id.in_(ids), BrandMention.brand_id == brand_id)).all()
        hit = {m.response_id for m in ms
               if metric != "recommendation_rate" or (m.mention_class in ("recommended", "conditional")
                                                      if m.mention_class else m.recommended)}
    per: dict[int, list[int]] = {}
    for r in rs:
        h, n = per.setdefault(r.prompt_id, [0, 0])
        per[r.prompt_id] = [h + (r.id in hit), n + 1]
    rounds = len({r.trial_index for r in rs}) if rs else 0
    return {k: (v[0], v[1]) for k, v in per.items()}, rounds


def step_learn(ctx: StepContext) -> dict[str, Any]:
    headline = ctx.outputs.get("metrics", {}).get("headline", {})
    is_mock = ctx.run.uses_mock
    remember(ctx.db, ctx.project.id, "observation",
             f"Run {ctx.run.id} ({ctx.run.kind}) observed " + ", ".join(
                 f"{k}={round(v, 3)}" for k, v in headline.items() if isinstance(v, (int, float))),
             data={"headline": headline, "is_mock": is_mock}, run_id=ctx.run.id)
    out: dict[str, Any] = {"observation_saved": True}
    if ctx.run.kind != "evaluation" or not ctx.run.experiment_id:
        ctx.db.commit()
        return out

    exp = ctx.db.get(Experiment, ctx.run.experiment_id)
    base = ctx.db.get(AgentRun, exp.baseline_run_id) if exp and exp.baseline_run_id else None
    own = ctx.db.scalar(select(Brand).where(Brand.project_id == ctx.project.id, Brand.is_own.is_(True)))
    if not exp or not base or not own:
        raise StepError("experiment, baseline run or brand missing")
    b_prompts = {r.prompt_id for r in ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == base.id)).all()}
    f_prompts = {r.prompt_id for r in ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id)).all()}
    providers = set(base.providers) & set(ctx.run.providers)
    common = b_prompts & f_prompts
    results = {}
    for metric in ("brand_mention_rate", "citation_rate", "recommendation_rate"):
        b_per, b_rounds = _rate_for(ctx, base.id, own.id, metric, common, providers)
        f_per, f_rounds = _rate_for(ctx, ctx.run.id, own.id, metric, common, providers)
        results[metric] = compare_measurements(b_per, f_per, base_rounds=b_rounds, new_rounds=f_rounds)
    target = results.get(exp.target_metric) or results["brand_mention_rate"]
    # The verdict comes from the prompt-cluster interval, not the z-test,
    # because repeated answers to one prompt are not independent.
    outcome = {"higher": "improved", "lower": "worse"}.get(target["verdict"], "inconclusive")
    versions_base = sorted({r.model_version or r.model for r in ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == base.id)).all()})
    versions_new = sorted({r.model_version or r.model for r in ctx.db.scalars(select(AIResponse).where(AIResponse.run_id == ctx.run.id)).all()})
    caveats = ["An observed change shows correlation with the change you made, not proof that it caused it."]
    if versions_base != versions_new:
        caveats.append(f"Model versions changed between runs ({versions_base} -> {versions_new}).")
    if is_mock or base.uses_mock:
        caveats.append("These results come from the mock provider and are not evidence about real AI search.")
    if exp.result.get("evaluated_early"):
        caveats.append("Evaluated before the recommended discovery wait had passed.")
    if target["verdict"] == "insufficient_data":
        caveats.append("Too few prompts or repeated rounds to tell a change from normal variation: "
                       + "; ".join(target["warnings"]))
    elif target["warnings"]:
        caveats.extend(target["warnings"])
    exp.result = {**exp.result, "metrics": results, "outcome": outcome, "common_prompts": sorted(common),
                  "providers": sorted(providers), "caveats": caveats, "model_versions": {"baseline": versions_base, "followup": versions_new}}
    exp.status = "evaluated"
    exp.evaluated_at = utcnow()
    exp.followup_run_id = ctx.run.id
    record_outcome(ctx.db, ctx.project.id, exp.strategy_key, outcome, is_mock=is_mock or base.uses_mock)
    kind = "experiment_outcome" if outcome != "worse" else "failed_approach"
    remember(ctx.db, ctx.project.id, kind,
             f"Strategy {exp.strategy_key} ({STRATEGIES.get(exp.strategy_key, '')}): {outcome}. "
             f"{exp.target_metric} {target['baseline']} -> {target['followup']} (95% interval for the change "
             f"{target['ci_low']} to {target['ci_high']}). Hypothesis: {exp.hypothesis}",
             strategy_key=exp.strategy_key, data={"outcome": outcome, "is_mock": is_mock}, run_id=ctx.run.id,
             experiment_id=exp.id)
    ctx.db.commit()
    ctx.emit("finding", f"Experiment {exp.id} evaluated: {outcome}", {"target": exp.target_metric, **target})
    out.update({"experiment_id": exp.id, "outcome": outcome})
    return out


from .analysis_steps import step_analyse, step_report  # noqa: E402

STEP_FUNCS = {
    "crawl": ("crawler", step_crawl),
    "audit": ("crawler", step_audit),
    "discovery": ("discovery", step_discovery),
    "prompts": ("prompt_research", step_prompts),
    "ai_search": ("ai_search", step_ai_search),
    "citations": ("citation_intelligence", step_citations),
    "competitors": ("competitor_intelligence", step_competitors),
    "metrics": ("evaluation", step_metrics),
    "analyse": ("analysis", step_analyse),
    "optimise": ("optimisation", step_optimise),
    "verify": ("verification", step_verify),
    "report": ("analysis", step_report),
    "learn": ("memory_learning", step_learn),
}

WORKFLOWS: dict[str, list[str]] = {
    "audit": ["crawl", "audit", "discovery", "prompts", "ai_search", "citations", "competitors", "metrics",
              "analyse", "optimise", "verify", "report", "learn"],
    "evaluation": ["crawl", "audit", "discovery", "prompts", "ai_search", "citations", "competitors", "metrics", "learn"],
    "monitor": ["crawl", "audit", "prompts", "ai_search", "citations", "competitors", "metrics", "learn"],
}

__all__ = ["STEP_FUNCS", "WORKFLOWS", "StepError", "BudgetExceeded"]
