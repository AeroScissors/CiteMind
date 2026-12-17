"""Read endpoints for evidence: pages, audit findings, prompts, AI
responses, citations, competitors and metrics."""
from __future__ import annotations

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...agents.offerings import offerings_for_prompts
from ...analysis.metrics import METRIC_DEFINITIONS
from ...analysis.provenance import disclose
from ...db import get_db
from ...models import (
    AgentRun,
    AgentStep,
    AIResponse,
    Analysis,
    ApprovalRequest,
    AuditFinding,
    BenchmarkPrompt,
    Brand,
    BrandMention,
    Citation,
    LLMCall,
    MetricSnapshot,
    Page,
    Project,
    Website,
)
from ...security.injection import detect_injection
from .. import serializers as S
from ..deps import project_or_404
from ..schemas import BrandUpdate, OfferingsUpdate, PromptCreate, PromptUpdate

router = APIRouter(tags=["evidence"])


def _latest_run(db: Session, project_id: int, *, kinds=("audit", "monitor", "evaluation"), with_responses: bool = False) -> AgentRun | None:
    q = select(AgentRun).where(AgentRun.project_id == project_id, AgentRun.kind.in_(kinds))
    if with_responses:
        q = q.where(AgentRun.id.in_(select(AIResponse.run_id).where(AIResponse.project_id == project_id)))
    return db.scalar(q.order_by(AgentRun.created_at.desc()).limit(1))


def _run_id(db: Session, p: Project, run_id: int | None, **kw) -> int | None:
    if run_id is not None:
        r = db.get(AgentRun, run_id)
        if r is None or r.project_id != p.id:
            raise HTTPException(status_code=404, detail="run not found in this project")
        return r.id
    r = _latest_run(db, p.id, **kw)
    return r.id if r else None


# ------------------------------------------------------------------ overview
@router.get("/projects/{project_id}/overview")
def overview(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    run = _latest_run(db, p.id, with_responses=True)
    latest_any = _latest_run(db, p.id)
    out = {"project": S.project(p), "latest_run": S.run(latest_any, with_steps=False) if latest_any else None,
           "metrics_run": S.run(run, with_steps=False) if run else None, "metrics": [], "competitors": [],
           "history": [], "definitions": METRIC_DEFINITIONS}
    if run:
        snaps = db.scalars(select(MetricSnapshot).where(MetricSnapshot.run_id == run.id)).all()
        out["metrics"] = [S.metric(m) for m in snaps]
        # Where the answers came from, decided from stored metadata only.
        out["data_origin"] = disclose(db.scalars(select(AIResponse).where(AIResponse.run_id == run.id)).all())
    else:
        out["data_origin"] = disclose([])
    out["history"] = _history(db, p.id, ["brand_mention_rate", "citation_rate", "recommendation_rate", "share_of_voice"])
    out["open_approvals"] = db.scalar(select(func.count(ApprovalRequest.id)).where(
        ApprovalRequest.project_id == p.id, ApprovalRequest.status == "pending")) or 0
    out["brands"] = [S.brand(b) for b in db.scalars(select(Brand).where(Brand.project_id == p.id)).all()]
    return out


def _history(db: Session, project_id: int, metrics: list[str], provider: str | None = None) -> list[dict]:
    q = (select(MetricSnapshot, AgentRun).join(AgentRun, AgentRun.id == MetricSnapshot.run_id)
         .where(MetricSnapshot.project_id == project_id, MetricSnapshot.metric.in_(metrics),
                MetricSnapshot.metric != "competitor_visibility",
                MetricSnapshot.provider.is_(None) if provider is None else MetricSnapshot.provider == provider)
         .order_by(AgentRun.created_at))
    rows: dict[int, dict] = {}
    for m, run in db.execute(q).all():
        row = rows.setdefault(run.id, {"run_id": run.id, "kind": run.kind, "at": S.ts(run.created_at),
                                       "is_mock": m.is_mock})
        row[m.metric] = m.value
        row[f"{m.metric}_ci"] = [m.ci_low, m.ci_high]
    return list(rows.values())


@router.get("/projects/{project_id}/metrics")
def metrics(p: Project = Depends(project_or_404), db: Session = Depends(get_db), run_id: int | None = None):
    rid = _run_id(db, p, run_id, with_responses=True)
    snaps = db.scalars(select(MetricSnapshot).where(MetricSnapshot.run_id == rid)).all() if rid else []
    return {"run_id": rid, "metrics": [S.metric(m) for m in snaps], "definitions": METRIC_DEFINITIONS}


@router.get("/projects/{project_id}/metrics/history")
def metrics_history(p: Project = Depends(project_or_404), db: Session = Depends(get_db),
                    metric: list[str] = Query(default=["brand_mention_rate", "citation_rate", "recommendation_rate", "share_of_voice"]),
                    provider: str | None = None):
    bad = [m for m in metric if m not in METRIC_DEFINITIONS]
    if bad:
        raise HTTPException(status_code=422, detail=f"unknown metric(s): {bad}")
    return _history(db, p.id, metric, provider)


@router.get("/metrics/definitions")
def definitions():
    return METRIC_DEFINITIONS


# ------------------------------------------------------------------ audit
@router.get("/projects/{project_id}/pages")
def pages(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    site = db.scalar(select(Website).where(Website.project_id == p.id))
    if not site:
        return {"website": None, "pages": []}
    rows = db.scalars(select(Page).where(Page.website_id == site.id).order_by(Page.depth, Page.url)).all()
    return {"website": {"root_url": site.root_url, "domain": site.domain, "robots_txt": site.robots_txt,
                        "sitemap_urls": site.sitemap_urls, "ai_bot_access": site.ai_bot_access,
                        "last_crawled_at": S.ts(site.last_crawled_at)},
            "pages": [S.page(x) for x in rows]}


@router.get("/projects/{project_id}/findings")
def findings(p: Project = Depends(project_or_404), db: Session = Depends(get_db), run_id: int | None = None):
    rid = _run_id(db, p, run_id, kinds=("audit", "monitor", "evaluation"))
    rows = db.scalars(select(AuditFinding).where(AuditFinding.run_id == rid)).all() if rid else []
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    rows = sorted(rows, key=lambda f: (order.get(f.severity, 9), f.check_id))
    return {"run_id": rid, "findings": [S.finding(f) for f in rows]}


# ------------------------------------------------------------------ prompts
@router.get("/projects/{project_id}/prompts")
def prompts(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    rows = db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == p.id).order_by(BenchmarkPrompt.id)).all()
    run = _latest_run(db, p.id, with_responses=True)
    stats: dict[int, dict] = defaultdict(lambda: {"responses": 0, "mentioned": 0, "cited": 0})
    own = db.scalar(select(Brand).where(Brand.project_id == p.id, Brand.is_own.is_(True)))
    if run:
        resps = db.scalars(select(AIResponse).where(AIResponse.run_id == run.id, AIResponse.error.is_(None))).all()
        by_id = {r.id: r for r in resps}
        for r in resps:
            stats[r.prompt_id]["responses"] += 1
        if own and by_id:
            for m in db.scalars(select(BrandMention).where(BrandMention.response_id.in_(by_id), BrandMention.brand_id == own.id)).all():
                stats[by_id[m.response_id].prompt_id]["mentioned"] += 1
            cited = {c.response_id for c in db.scalars(select(Citation).where(
                Citation.response_id.in_(by_id), Citation.classification == "own")).all()}
            for rid in cited:
                stats[by_id[rid].prompt_id]["cited"] += 1
    out = []
    for x in rows:
        d = S.prompt(x)
        st = stats.get(x.id)
        d["latest"] = None if not st else {**st, "run_id": run.id,
                                           "mention_rate": st["mentioned"] / st["responses"] if st["responses"] else None}
        out.append(d)
    return out


@router.post("/projects/{project_id}/prompts", status_code=201)
def add_prompt(body: PromptCreate, p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    flags = detect_injection(body.text)
    if flags:
        raise HTTPException(status_code=422, detail=f"prompt looks like an instruction to the system ({', '.join(flags)})")
    x = BenchmarkPrompt(project_id=p.id, text=body.text.strip(), intent=body.intent, topic=body.topic,
                        source="user", is_benchmark=body.is_benchmark)
    db.add(x)
    db.commit()
    return S.prompt(x)


@router.patch("/prompts/{prompt_id}")
def update_prompt(prompt_id: int, body: PromptUpdate, db: Session = Depends(get_db)):
    x = db.get(BenchmarkPrompt, prompt_id)
    if x is None:
        raise HTTPException(status_code=404, detail="prompt not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(x, k, v)
    db.commit()
    return S.prompt(x)


# ------------------------------------------------------------------ responses
def _response_details(db: Session, rows: list[AIResponse]) -> dict[int, tuple[list, list]]:
    ids = [r.id for r in rows]
    if not ids:
        return {}
    brands = {b.id: b for b in db.scalars(select(Brand).where(Brand.id.in_(
        select(BrandMention.brand_id).where(BrandMention.response_id.in_(ids))))).all()}
    out: dict[int, tuple[list, list]] = {i: ([], []) for i in ids}
    for m in db.scalars(select(BrandMention).where(BrandMention.response_id.in_(ids))).all():
        b = brands.get(m.brand_id)
        out[m.response_id][0].append({"brand_id": m.brand_id, "brand": b.name if b else None, "is_own": bool(b and b.is_own),
                                      "count": m.count, "list_rank": m.list_rank, "recommended": m.recommended,
                                      "mention_class": m.mention_class, "match": m.match,
                                      "first_position": m.first_position, "contexts": m.contexts})
    for c in db.scalars(select(Citation).where(Citation.response_id.in_(ids))).all():
        out[c.response_id][1].append(S.citation(c))
    return out


@router.get("/projects/{project_id}/responses")
def responses(p: Project = Depends(project_or_404), db: Session = Depends(get_db), run_id: int | None = None,
              provider: str | None = None, prompt_id: int | None = None, mentioned: bool | None = None,
              q: str | None = Query(default=None, max_length=200), offset: int = 0, limit: int = Query(50, le=200)):
    rid = _run_id(db, p, run_id, with_responses=True)
    if rid is None:
        return {"run_id": None, "total": 0, "items": []}
    stmt = select(AIResponse).where(AIResponse.run_id == rid)
    if provider:
        stmt = stmt.where(AIResponse.provider == provider)
    if prompt_id:
        stmt = stmt.where(AIResponse.prompt_id == prompt_id)
    if q:
        stmt = stmt.where(AIResponse.text.ilike(f"%{q}%"))
    own = db.scalar(select(Brand).where(Brand.project_id == p.id, Brand.is_own.is_(True)))
    if mentioned is not None and own:
        sub = select(BrandMention.response_id).where(BrandMention.brand_id == own.id)
        stmt = stmt.where(AIResponse.id.in_(sub) if mentioned else AIResponse.id.not_in(sub))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(AIResponse.prompt_id, AIResponse.provider, AIResponse.trial_index).offset(offset).limit(limit)).all()
    prompts_by_id = {x.id: x.text for x in db.scalars(select(BenchmarkPrompt).where(
        BenchmarkPrompt.id.in_({r.prompt_id for r in rows}))).all()} if rows else {}
    det = _response_details(db, rows)
    return {"run_id": rid, "total": total, "items": [
        S.response(r, mentions=det[r.id][0], citations=det[r.id][1], prompt_text=prompts_by_id.get(r.prompt_id)) for r in rows]}


@router.get("/responses/{response_id}")
def response(response_id: int, db: Session = Depends(get_db)):
    r = db.get(AIResponse, response_id)
    if r is None:
        raise HTTPException(status_code=404, detail="response not found")
    det = _response_details(db, [r])
    pr = db.get(BenchmarkPrompt, r.prompt_id)
    return S.response(r, mentions=det[r.id][0], citations=det[r.id][1], prompt_text=pr.text if pr else None, raw=True)


# ------------------------------------------------------------------ citations
@router.get("/projects/{project_id}/citations")
def citations(p: Project = Depends(project_or_404), db: Session = Depends(get_db), run_id: int | None = None,
              classification: str | None = None, support_status: str | None = None):
    rid = _run_id(db, p, run_id, with_responses=True)
    if rid is None:
        return {"run_id": None, "sources": [], "items": [], "network": {"nodes": [], "edges": []}}
    resp = {r.id: r for r in db.scalars(select(AIResponse).where(AIResponse.run_id == rid)).all()}
    stmt = select(Citation).where(Citation.response_id.in_(resp)) if resp else None
    rows = db.scalars(stmt).all() if stmt is not None else []
    if classification:
        rows = [c for c in rows if c.classification == classification]
    if support_status:
        rows = [c for c in rows if c.support_status == support_status]
    # Recurring sources: aggregate by domain.
    agg: dict[str, dict] = {}
    for c in rows:
        a = agg.setdefault(c.domain, {"domain": c.domain, "classification": c.classification, "citations": 0,
                                      "responses": set(), "prompts": set(), "providers": set(), "urls": Counter(),
                                      "support": Counter()})
        a["citations"] += 1
        a["responses"].add(c.response_id)
        a["prompts"].add(resp[c.response_id].prompt_id)
        a["providers"].add(resp[c.response_id].provider)
        a["urls"][c.normalized_url] += 1
        a["support"][c.support_status] += 1
    sources = sorted(({**a, "responses": len(a["responses"]), "prompts": len(a["prompts"]),
                       "providers": sorted(a["providers"]), "urls": a["urls"].most_common(10),
                       "support": dict(a["support"])} for a in agg.values()),
                     key=lambda a: -a["citations"])
    # Network: prompt -> source domain edges, plus brand -> domain where a
    # response mentioning the brand cites the domain.
    mentions = db.scalars(select(BrandMention).where(BrandMention.response_id.in_(resp))).all() if resp else []
    brands = {b.id: b for b in db.scalars(select(Brand).where(Brand.project_id == p.id)).all()}
    pr_text = {x.id: x.text for x in db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == p.id)).all()}
    edges: Counter = Counter()
    by_resp = defaultdict(set)
    for c in rows:
        by_resp[c.response_id].add(c.domain)
        edges[(f"prompt:{resp[c.response_id].prompt_id}", f"domain:{c.domain}")] += 1
    for m in mentions:
        for d in by_resp.get(m.response_id, ()):
            edges[(f"brand:{m.brand_id}", f"domain:{d}")] += 1
    nodes = {}
    for a, b in edges:
        for n in (a, b):
            kind, ident = n.split(":", 1)
            if n not in nodes:
                if kind == "prompt":
                    label = pr_text.get(int(ident), ident)
                elif kind == "brand":
                    bb = brands.get(int(ident))
                    label = bb.name if bb else ident
                else:
                    label = ident
                extra = {"classification": agg[ident]["classification"]} if kind == "domain" and ident in agg else {}
                if kind == "brand" and brands.get(int(ident)):
                    extra = {"is_own": brands[int(ident)].is_own}
                nodes[n] = {"id": n, "kind": kind, "label": label, **extra}
    return {"run_id": rid, "sources": sources, "items": [S.citation(c) for c in rows[:1000]],
            "network": {"nodes": list(nodes.values()), "edges": [{"source": a, "target": b, "weight": w} for (a, b), w in edges.items()]}}


# ------------------------------------------------------------------ competitors
@router.get("/projects/{project_id}/competitors")
def competitors(p: Project = Depends(project_or_404), db: Session = Depends(get_db), run_id: int | None = None):
    rid = _run_id(db, p, run_id, with_responses=True)
    brands = db.scalars(select(Brand).where(Brand.project_id == p.id).order_by(Brand.is_own.desc(), Brand.name)).all()
    snaps = db.scalars(select(MetricSnapshot).where(MetricSnapshot.run_id == rid)).all() if rid else []
    vis = {(m.brand_id, m.provider): S.metric(m) for m in snaps if m.metric == "competitor_visibility"}
    own_mention = {m.provider: S.metric(m) for m in snaps if m.metric == "brand_mention_rate"}
    gaps = []
    if rid:
        step = db.scalar(select(AgentStep).where(AgentStep.run_id == rid, AgentStep.name == "competitors"))
        gaps = (step.output or {}).get("gaps", []) if step else []
    rows = []
    for b in brands:
        d = S.brand(b)
        if b.is_own:
            d["visibility"] = own_mention.get(None)
            d["by_provider"] = {k: v for k, v in own_mention.items() if k}
        else:
            d["visibility"] = vis.get((b.id, None))
            d["by_provider"] = {prov: v for (bid, prov), v in vis.items() if bid == b.id and prov}
        rows.append(d)
    return {"run_id": rid, "brands": rows, "gaps": gaps}


@router.patch("/brands/{brand_id}")
def update_brand(brand_id: int, body: BrandUpdate, db: Session = Depends(get_db)):
    b = db.get(Brand, brand_id)
    if b is None:
        raise HTTPException(status_code=404, detail="brand not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(b, k, v)
    db.commit()
    return S.brand(b)


@router.delete("/brands/{brand_id}", status_code=204)
def delete_brand(brand_id: int, db: Session = Depends(get_db)):
    b = db.get(Brand, brand_id)
    if b is None:
        raise HTTPException(status_code=404, detail="brand not found")
    if b.is_own:
        raise HTTPException(status_code=409, detail="the project's own brand cannot be removed")
    db.delete(b)
    db.commit()


# ------------------------------------------------------------------ offerings
OFFERINGS_NOTE = ("Proposed from the site's own pages: each one shows the text it was found in. "
                  "Confirm the ones you actually offer; benchmark questions are written from the confirmed list.")


def _own(db: Session, p: Project) -> Brand | None:
    return db.scalar(select(Brand).where(Brand.project_id == p.id, Brand.is_own.is_(True)))


def _offerings_view(b: Brand | None) -> dict:
    ent = (b.entities if b else None) or {}
    topics, basis = offerings_for_prompts(ent)
    return {"brand_id": b.id if b else None, "proposed": ent.get("offerings") or [],
            "confirmed": ent.get("confirmed_offerings") or [], "rejected": ent.get("rejected_offerings") or [],
            "questions_use": {"topics": topics, "basis": basis}, "note": OFFERINGS_NOTE}


@router.get("/projects/{project_id}/offerings")
def offerings(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    return _offerings_view(_own(db, p))


@router.put("/projects/{project_id}/offerings")
def confirm_offerings(body: OfferingsUpdate, p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    b = _own(db, p)
    if b is None:
        raise HTTPException(status_code=409, detail="run an audit first so the site's offerings can be found")
    def clean(xs: list[str]) -> list[str]:
        out: list[str] = []
        for x in xs:
            x = " ".join(str(x).split())
            if not x:
                continue
            if len(x) > 80:
                raise HTTPException(status_code=422, detail=f"offering name too long: {x[:40]}...")
            if detect_injection(x):
                raise HTTPException(status_code=422, detail="an offering name contains instruction-like text")
            if x.lower() not in {o.lower() for o in out}:
                out.append(x)
        return out
    confirmed, rejected = clean(body.confirmed), clean(body.rejected)
    if {c.lower() for c in confirmed} & {r.lower() for r in rejected}:
        raise HTTPException(status_code=422, detail="an offering cannot be both confirmed and rejected")
    ent = dict(b.entities or {})
    ent["confirmed_offerings"], ent["rejected_offerings"] = confirmed, rejected
    props = []
    for o in ent.get("offerings") or []:
        o = dict(o)
        n = o.get("name", "").lower()
        o["status"] = "confirmed" if n in {c.lower() for c in confirmed} else (
            "rejected" if n in {r.lower() for r in rejected} else "proposed")
        props.append(o)
    ent["offerings"] = props
    b.entities = ent
    retired = 0
    if body.refresh_questions:
        for q in db.scalars(select(BenchmarkPrompt).where(BenchmarkPrompt.project_id == p.id,
                                                         BenchmarkPrompt.source == "generated",
                                                         BenchmarkPrompt.is_active.is_(True))).all():
            q.is_active = False
            retired += 1
    db.commit()
    return {**_offerings_view(b), "questions_retired": retired}


# ------------------------------------------------------------ model analysis
ANALYSIS_NOTE = ("Model analysis is a language model's reading of the crawled pages and stored answers. "
                 "It is not observed search data: suggested queries are not real user searches and nothing "
                 "here is a ranking, visibility score or citation from a live search engine.")


@router.get("/projects/{project_id}/analyses")
def analyses(project_id: int, run_id: int | None = None, db: Session = Depends(get_db)):
    p = project_or_404(project_id, db)
    if run_id is None:
        run_id = db.scalar(select(Analysis.run_id).where(Analysis.project_id == p.id)
                           .order_by(Analysis.created_at.desc()).limit(1))
    else:
        run_id = _run_id(db, p, run_id)
    rows = [] if run_id is None else db.scalars(
        select(Analysis).where(Analysis.project_id == p.id, Analysis.run_id == run_id).order_by(Analysis.id)).all()
    suggested = db.scalars(select(BenchmarkPrompt).where(
        BenchmarkPrompt.project_id == p.id, BenchmarkPrompt.source.in_(("model_suggested", "model_suggested_mock")))
        .order_by(BenchmarkPrompt.created_at.desc()).limit(50)).all()
    return {"run_id": run_id, "note": ANALYSIS_NOTE, "analyses": [S.analysis(a) for a in rows],
            "suggested_prompts": [S.prompt(x) for x in suggested]}


@router.get("/projects/{project_id}/llm-usage")
def llm_usage(project_id: int, run_id: int | None = None, limit: int = Query(50, ge=1, le=500),
              db: Session = Depends(get_db)):
    p = project_or_404(project_id, db)
    q = select(LLMCall).where(LLMCall.project_id == p.id)
    if run_id is not None:
        q = q.where(LLMCall.run_id == _run_id(db, p, run_id))
    calls = db.scalars(q.order_by(LLMCall.created_at.desc()).limit(limit)).all()
    tq = select(LLMCall.status, func.count(), func.coalesce(func.sum(LLMCall.total_tokens), 0),
                func.coalesce(func.avg(LLMCall.latency_ms), 0)).where(LLMCall.project_id == p.id)
    if run_id is not None:
        tq = tq.where(LLMCall.run_id == run_id)
    totals = {st: {"calls": n, "tokens": int(tok), "avg_latency_ms": round(float(lat))}
              for st, n, tok, lat in db.execute(tq.group_by(LLMCall.status)).all()}
    return {"totals": totals, "calls": [S.llm_call(c) for c in calls]}
