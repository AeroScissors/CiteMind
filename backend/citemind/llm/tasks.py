"""Analysis tasks for the analysis model.

Every task has a Pydantic output schema, a prompt builder that wraps
untrusted text, a grounding check that drops anything the inputs do not
support, and a deterministic mock used only when CITEMIND_LLM_PROVIDER=mock.
Outputs are model analysis of observed evidence: they never become AI search
observations, metrics or published content by themselves.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from ..agents.text import content_tokens
from ..optimisation.recommender import STRATEGIES
from ..security.injection import detect_injection, new_injection, wrap_untrusted

SCHEMA_VERSION = "1"
Intent = Literal["commercial", "informational", "comparison", "local", "brand"]
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _clip(v: Any, n: int) -> Any:
    """Shorten an over-long explanation instead of rejecting the whole output.
    Only used on free-text explanation fields, never on quotes, which must
    match the page exactly."""
    if isinstance(v, str) and len(v) > n:
        cut = v[: n - 1]
        return (cut.rsplit(" ", 1)[0] if " " in cut[-40:] else cut) + "…"
    return v


def _first_text(v: Any) -> Any:
    """Models sometimes return ["Acme"] or {"value": "Acme"} for a plain name."""
    if isinstance(v, list):
        v = next((x for x in v if isinstance(x, (str, dict))), None)
    if isinstance(v, dict):
        v = v.get("value") or v.get("name")
    return v if isinstance(v, str) or v is None else str(v)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().casefold()


# --------------------------------------------------------------------------- entities
class Grounded(BaseModel):
    value: str = Field(max_length=200)
    quote: str = Field(max_length=400, description="exact text copied from the page that supports the value")
    url: str = Field(max_length=500)


class EntitiesOut(BaseModel):
    business_name: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=120)
    services: list[Grounded] = Field(default_factory=list, max_length=20)
    locations: list[Grounded] = Field(default_factory=list, max_length=10)
    facts: list[Grounded] = Field(default_factory=list, max_length=15)

    # Seen on real sites (VALIDATION_REPORT.md): a list or object in place of a name.
    @field_validator("business_name", "category", mode="before")
    @classmethod
    def _plain(cls, v: Any) -> Any:
        return _clip(_first_text(v), 120)


ENTITIES_TASK = ("Extract the business's name, category, services, locations and plain facts from its own web pages. "
                 "Every service, location and fact needs a quote copied exactly from the page it came from, and that "
                 "page's url.")


def entities_prompt(pages: list[dict[str, Any]], description: str) -> str:
    parts = [f"Business description given by the user: {description or '(none)'}"]
    for p in pages[:8]:
        parts.append(wrap_untrusted(f"url: {p['url']}\ntitle: {p.get('title') or ''}\n{p.get('text') or ''}",
                                    "website", 6000))
    return "\n\n".join(parts)


def ground_entities(out: EntitiesOut, pages: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    texts = {p["url"]: _norm(p.get("text") or "") for p in pages}
    checks: list[dict[str, Any]] = []
    kept: dict[str, Any] = {"business_name": out.business_name, "category": out.category}
    for field in ("services", "locations", "facts"):
        items = []
        for g in getattr(out, field):
            ok = g.url in texts and _norm(g.quote) and _norm(g.quote) in texts[g.url] and not detect_injection(g.value)
            if ok:
                items.append(g.model_dump())
            else:
                checks.append({"check": "quote_found_on_page", "passed": False, "detail": f"{field}: {g.value[:80]}"})
        kept[field] = items
    checks.insert(0, {"check": "quote_found_on_page", "passed": not checks,
                      "detail": f"{sum(len(kept[f]) for f in ('services', 'locations', 'facts'))} item(s) kept"})
    return kept, checks


def mock_entities(pages: list[dict[str, Any]], profile: dict[str, Any]) -> EntitiesOut:
    services, locations = [], []
    for name, bucket in (("services", services), ("locations", locations)):
        for v in profile.get(name) or []:
            for p in pages:
                if _norm(v) and _norm(v) in _norm(p.get("text") or ""):
                    i = (p.get("text") or "").casefold().find(v.casefold())
                    bucket.append(Grounded(value=v, quote=(p.get("text") or "")[i:i + len(v)] if i >= 0 else v,
                                           url=p["url"]))
                    break
    return EntitiesOut(business_name=profile.get("name"), category=profile.get("category"), services=services[:20],
                       locations=locations[:10])


# --------------------------------------------------------------------------- query simulation
class SimQuery(BaseModel):
    text: str = Field(min_length=8, max_length=200)
    intent: Intent
    why: str = Field(default="", max_length=200)


class QueriesOut(BaseModel):
    queries: list[SimQuery] = Field(default_factory=list, max_length=15)


QUERIES_TASK = ("Suggest questions that real customers might type into an AI assistant when looking for a business "
                "like this one. Cover the given intents. Do not include the business's own name except for the "
                "'brand' intent. These are suggested benchmark prompts, not observed searches.")


def queries_prompt(profile: dict[str, Any], competitors: list[str], existing: list[str], n: int) -> str:
    return json.dumps({"business": {k: profile.get(k) for k in ("name", "category", "services", "locations")},
                       "competitors": competitors[:10], "existing_prompts": existing[:30], "how_many": n,
                       "intents": ["commercial", "informational", "comparison", "local", "brand"]})


def clean_queries(out: QueriesOut, existing: list[str], n: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    seen = {_norm(e) for e in existing}
    kept, dropped = [], []
    for q in out.queries:
        if detect_injection(q.text):
            dropped.append({"check": "no_instruction_like_text", "passed": False, "detail": q.text[:80]})
            continue
        if _norm(q.text) in seen:
            continue
        seen.add(_norm(q.text))
        kept.append(q.model_dump())
    return kept[:n], [{"check": "no_instruction_like_text", "passed": not dropped, "detail": f"{len(kept[:n])} kept"},
                      *dropped]


def mock_queries(profile: dict[str, Any], n: int) -> QueriesOut:
    cat = (profile.get("category") or "service").lower()
    loc = (profile.get("locations") or ["my area"])[0]
    svc = (profile.get("services") or [cat])[0].lower()
    qs = [SimQuery(text=f"Who offers reliable {svc} near {loc}?", intent="local", why="mock"),
          SimQuery(text=f"How much does {svc} usually cost?", intent="informational", why="mock"),
          SimQuery(text=f"What should I look for when choosing a {cat}?", intent="commercial", why="mock")]
    return QueriesOut(queries=qs[:n])


# --------------------------------------------------------------------------- content gaps
class Gap(BaseModel):
    topic: str = Field(max_length=160)
    why: str = Field(max_length=400)

    @field_validator("why", mode="before")
    @classmethod
    def _short_why(cls, v: Any) -> Any:
        return _clip(v, 400)
    prompt_ids: list[int] = Field(default_factory=list, max_length=12)
    suggestion: Literal["new_page", "expand_page", "faq", "comparison"]
    target_url: str | None = Field(default=None, max_length=500)


class GapsOut(BaseModel):
    gaps: list[Gap] = Field(default_factory=list, max_length=8)


GAPS_TASK = ("Find topics the benchmark prompts ask about that the business's own pages do not answer well, using "
             "the prompt statistics (how often AI answers mentioned the business) and the page outline. Refer to "
             "prompts only by the ids given. Suggest a page type, not page copy.")


def gaps_prompt(pages: list[dict[str, Any]], prompt_stats: list[dict[str, Any]], competitor_gaps: list[Any]) -> str:
    outline = "\n".join(f"{p['url']}: {p.get('title') or ''} | " + "; ".join(
        h.get("text", "") if isinstance(h, dict) else str(h) for h in (p.get("headings") or [])[:12]) for p in pages[:15])
    stats = [{k: s[k] for k in ("prompt_id", "text", "intent", "mention_rate", "covered")} for s in prompt_stats[:30]]
    return (wrap_untrusted(outline, "website outline", 8000) + "\n\nPrompt statistics (observed): "
            + json.dumps(stats) + "\n\nCompetitor gaps (observed): " + json.dumps(competitor_gaps[:10])[:4000])


def ground_gaps(out: GapsOut, prompts: dict[int, str], urls: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep a cited prompt only if the gap's topic shares a word with it. Words in most prompts (brand,
    category) say nothing about which prompt a gap is about, unless they are all a prompt has."""
    words = {i: set(content_tokens(t)) for i, t in prompts.items()}
    df = Counter(w for ws in words.values() for w in ws)
    common = {w for w, n in df.items() if n > len(words) / 2}
    distinct = {i: (ws - common) or ws for i, ws in words.items()}
    kept, checks = [], []
    for g in out.gaps:
        topic = set(content_tokens(g.topic))
        ids = [i for i in g.prompt_ids if i in distinct and topic & distinct[i]]
        if not ids or detect_injection(g.topic + " " + g.why):
            checks.append({"check": "refers_to_known_prompts", "passed": False, "detail": g.topic[:80]})
            continue
        d = g.model_dump()
        d["prompt_ids"] = ids
        if d["target_url"] and d["target_url"] not in urls:
            d["target_url"] = None
        kept.append(d)
    checks.insert(0, {"check": "refers_to_known_prompts", "passed": not checks, "detail": f"{len(kept)} gap(s) kept"})
    return kept, checks


def mock_gaps(prompt_stats: list[dict[str, Any]]) -> GapsOut:
    weak = [s for s in prompt_stats if not s.get("covered")][:3]
    return GapsOut(gaps=[Gap(topic=s["text"][:160], why="Mock analysis: the site has no page covering this prompt.",
                             prompt_ids=[s["prompt_id"]], suggestion="faq") for s in weak])


# --------------------------------------------------------------------------- citation analysis
SourceRole = Literal["directory", "review_site", "news", "forum", "reference", "competitor", "own_site", "other"]


class SourceNote(BaseModel):
    domain: str = Field(max_length=200)
    role: SourceRole
    observation: str = Field(max_length=300)

    # Real runs returned roles outside the list (for example "official" or
    # "educational"); those become "other" rather than failing the task.
    @field_validator("role", mode="before")
    @classmethod
    def _known_role(cls, v: Any) -> Any:
        v = v.strip().lower().replace(" ", "_") if isinstance(v, str) else v
        return v if v in SourceRole.__args__ else "other"

    @field_validator("observation", mode="before")
    @classmethod
    def _short_obs(cls, v: Any) -> Any:
        return _clip(v, 300)


class CitationsOut(BaseModel):
    summary: str = Field(max_length=800)
    sources: list[SourceNote] = Field(default_factory=list, max_length=15)

    @field_validator("summary", mode="before")
    @classmethod
    def _short_summary(cls, v: Any) -> Any:
        return _clip(v, 800)


CITATIONS_TASK = ("Describe which kinds of sources the observed AI answers cite for these prompts and what that means "
                  "for the business. Use only the domains and counts given.")


def citations_prompt(domains: list[dict[str, Any]]) -> str:
    return "Observed citation domains: " + json.dumps(domains[:25])


def ground_citations(out: CitationsOut, domains: set[str], allowed_numbers: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    sources = [s.model_dump() for s in out.sources if s.domain in domains]
    checks = [{"check": "domains_observed", "passed": len(sources) == len(out.sources),
               "detail": f"{len(out.sources) - len(sources)} unknown domain(s) dropped"}]
    checks += _number_checks(out.summary + " " + " ".join(s["observation"] for s in sources), allowed_numbers)
    return {"summary": out.summary, "sources": sources}, checks


def mock_citations(domains: list[dict[str, Any]]) -> CitationsOut:
    top = domains[:3]
    return CitationsOut(summary="Mock analysis of mock answers: " + ", ".join(d["domain"] for d in top) + " are cited most.",
                        sources=[SourceNote(domain=d["domain"], role="other", observation="Mock observation.")
                                 for d in top])


# --------------------------------------------------------------------------- report and plan
class Priority(BaseModel):
    title: str = Field(max_length=160)
    why: str = Field(max_length=500)
    recommendation_id: int | None = None
    finding_ids: list[int] = Field(default_factory=list, max_length=10)


class ReportOut(BaseModel):
    summary: str = Field(max_length=1500)
    priorities: list[Priority] = Field(default_factory=list, max_length=6)
    caveats: list[str] = Field(default_factory=list, max_length=6)


REPORT_TASK = ("Write a short, actionable audit report for the business owner from the observed metrics, audit "
               "findings and proposed recommendations. Refer to recommendations and findings by id. Only repeat "
               "numbers that appear in the data. Do not describe where the AI answers came from or whether they are "
               "real, simulated or from web search: the application adds that statement itself.")

# Where the AI answers came from, in words the report model is given (see answers_origin in the API).
ANSWER_SOURCES = {
    "simulated": "simulated answers from CiteMind's mock provider, not real AI output",
    "model_only": "real answers from a language model with no web search, written from the model's own knowledge",
    "observed": "real answers from AI search providers",
    "mixed": "a mix of simulated and real answers",
    "none": "no AI answers were collected",
}
_MOCK_WORDS = re.compile(r"\b(mock|simulat\w*|synthetic|fictional|dummy|demo data)\b", re.I)


class PlanOut(BaseModel):
    focus_strategies: list[str] = Field(default_factory=list, max_length=3)
    next_run: Literal["monitor", "evaluation", "none"]
    reason: str = Field(max_length=500)
    notes: list[str] = Field(default_factory=list, max_length=5)


PLAN_TASK = ("Decide which improvement strategies to focus on first and what kind of run should come next. Use the "
             "read-only tools to look at the evidence. Choose strategies only from this list: "
             + ", ".join(STRATEGIES) + ".")


def ground_report(out: ReportOut, rec_ids: set[int], finding_ids: set[int], allowed_numbers: str,
                  answers_simulated: bool = True, disclosure: dict[str, Any] | None = None,
                  ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Check the model's report against the data. Any sentence about where
    the data came from is removed and the deterministic disclosure is
    attached instead (see analysis/provenance.py)."""
    from ..analysis.provenance import strip_origin_claims

    removed: list[str] = []
    summary, gone = strip_origin_claims(out.summary)
    removed += gone
    caveats = []
    for c in out.caveats:
        kept, gone = strip_origin_claims(c)
        removed += gone
        if kept:
            caveats.append(kept)
    out = ReportOut(summary=summary, priorities=out.priorities, caveats=caveats)
    pr = []
    for p in out.priorities:
        d = p.model_dump()
        if d["recommendation_id"] not in rec_ids:
            d["recommendation_id"] = None
        d["finding_ids"] = [i for i in d["finding_ids"] if i in finding_ids]
        pr.append(d)
    text = out.summary + " " + " ".join(p["title"] + " " + p["why"] for p in pr) + " " + " ".join(out.caveats)
    checks = _number_checks(text, allowed_numbers)
    hits = new_injection(text, allowed_numbers)
    checks.append({"check": "no_instruction_like_text", "passed": not hits, "detail": ", ".join(hits)})
    caveats = list(out.caveats)
    for p in pr:
        p["why"], gone = strip_origin_claims(p["why"])
        removed += gone
    # Kept as a check so a model that keeps describing data origin is visible.
    checks.append({"check": "data_origin_from_metadata", "passed": True,
                   "detail": (f"{len(removed)} model sentence(s) about data origin removed; origin stated by the "
                              "application" if removed else "origin stated by the application")})
    content: dict[str, Any] = {"summary": out.summary, "priorities": pr, "caveats": caveats,
                               "removed_origin_sentences": removed[:10]}
    if disclosure is not None:
        content["disclosure"] = disclosure
    return content, checks


def ground_plan(out: PlanOut) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    focus = [s for s in out.focus_strategies if s in STRATEGIES]
    return ({"focus_strategies": focus, "next_run": out.next_run, "reason": out.reason, "notes": out.notes},
            [{"check": "known_strategies", "passed": len(focus) == len(out.focus_strategies),
              "detail": f"{len(out.focus_strategies) - len(focus)} unknown strategy name(s) dropped"}])


def mock_report(metrics: dict[str, Any], recs: list[dict[str, Any]]) -> ReportOut:
    return ReportOut(summary="Example report from the stand-in analysis model. It shows the report format only.",
                     priorities=[Priority(title=r["title"][:160], why="Example priority.", recommendation_id=r["id"])
                                 for r in recs[:3]],
                     caveats=["Written by the stand-in analysis model, not a real model."])


def mock_plan(recs: list[dict[str, Any]]) -> PlanOut:
    focus = list(dict.fromkeys(r["strategy_key"] for r in recs))[:2]
    return PlanOut(focus_strategies=focus, next_run="monitor", reason="Mock plan.", notes=[])


def _allowed_numbers(source: str) -> set[str]:
    """Every number in the source data, rounded to 0-3 decimals, plus
    fractions written as percentages (0.25 -> 25, 25.0) so a model may say
    "25%" for a rate of 0.25 or 0.389 for 0.3888..."""
    out: set[str] = set()
    for n in _NUM.findall(source):
        n = n.replace(",", ".")
        out.add(n)
        try:
            v = float(n)
        except ValueError:
            continue
        out.add(f"{v:g}")
        for d in (0, 1, 2, 3):  # the model may round a long decimal
            out.update({f"{round(v, d):g}", f"{v:.{d}f}"})
        if 0 <= v <= 1:
            out.update({f"{v * 100:g}", f"{round(v * 100)}", f"{v * 100:.1f}", f"{round(v * 100, 1):g}"})
    return out


_RANKING = re.compile(r"\b(?:rank(?:s|ed|ing)?|position(?:ed)?)\s+(?:#|no\.?\s*|number\s+)?\d+|#\s?\d+\b|\btop\s+\d+\b"
                      r"|\bAI Overviews?\b|\bpage one\b", re.I)


def _number_checks(text: str, allowed: str) -> list[dict[str, Any]]:
    ok = _allowed_numbers(allowed)
    bad = sorted({n for n in _NUM.findall(text) if n.replace(",", ".") not in ok
                  and f"{float(n.replace(',', '.')):g}" not in ok})
    checks = [{"check": "no_new_numbers", "passed": not bad, "detail": ", ".join(bad[:10])}]
    hits = sorted({m.group(0) for m in _RANKING.finditer(text)})
    if not _RANKING.search(allowed):
        # CiteMind never observes search rankings or AI Overview placements, so
        # a model that mentions them is inventing them.
        checks.append({"check": "no_ranking_claims", "passed": not hits, "detail": ", ".join(hits[:5])})
    return checks
