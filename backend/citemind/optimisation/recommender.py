"""Optimisation agent: evidence-backed website improvement proposals.

Rules:
- Every proposal lists the evidence (finding ids, prompt ids, response ids).
- Draft text is extracted from the brand's own pages; anything the site does
  not state is left as an explicit ``[Needs your input: ...]`` placeholder.
- No statistics, reviews, qualifications or business facts are invented.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..agents.text import content_tokens, sentences

STRATEGIES: dict[str, str] = {
    "ai_crawler_access": "Allow AI search crawlers in robots.txt",
    "crawlability_fix": "Fix crawlability problems (errors, noindex, JavaScript-only content, sitemap)",
    "organization_schema": "Add Organization structured data built from facts on the site",
    "faq_answers": "Answer the questions customers ask AI assistants directly on the site",
    "faq_schema": "Mark up existing question-and-answer content with FAQPage structured data",
    "meta_descriptions": "Add clear meta descriptions to pages that lack them",
    "topic_page": "Create or expand a page for a topic AI answers cover but the site does not",
    "comparison_content": "Publish factual comparison content for prompts where competitors appear and the brand does not",
    "third_party_presence": "Make sure frequently cited third-party sources describe the brand accurately",
}

PLACEHOLDER = "[Needs your input: {}]"


@dataclass
class Proposal:
    strategy_key: str
    title: str
    rationale: str
    target_url: str | None
    proposed_change: dict[str, Any]
    evidence: dict[str, Any]
    impact: float  # share of benchmark prompts or pages affected, 0..1
    sources: list[dict[str, str]] = field(default_factory=list)  # [{url, text}] the drafts quote


def best_site_sentences(question: str, pages: list[dict[str, Any]], *, exclude: set[str], k: int = 2) -> list[tuple[str, str, float]]:
    q = set(content_tokens(question)) - exclude
    if not q:
        return []
    scored: list[tuple[float, str, str]] = []
    for p in pages:
        for s in sentences(" ".join(p.get("paragraphs") or [])):
            if not 40 <= len(s) <= 300:
                continue
            score = len(q & set(content_tokens(s))) / len(q)
            if score > 0:
                scored.append((score, s, p["url"]))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for score, s, url in scored:
        if s not in seen and score >= 0.34:
            out.append((s, url, score))
            seen.add(s)
        if len(out) >= k:
            break
    return out


def generate(*, profile: dict[str, Any], root_url: str, findings: list[dict[str, Any]], pages: list[dict[str, Any]],
             prompt_stats: list[dict[str, Any]], citation_domains: list[dict[str, Any]],
             competitor_gaps: list[dict[str, Any]], n_prompts: int) -> list[Proposal]:
    """Inputs are plain dicts so the agent is easy to test.

    prompt_stats: [{prompt_id, text, intent, mention_rate, responses, covered, response_ids}]
    citation_domains: [{domain, count, brand_cited_alongside}]
    competitor_gaps: [{prompt_id, text, competitors: [...], response_ids}]
    """
    out: list[Proposal] = []
    by_check: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        by_check.setdefault(f["check_id"], []).append(f)
    brand = profile.get("name", "")
    exclude = set(content_tokens(brand))

    if "ai_bot_blocked" in by_check:
        f = by_check["ai_bot_blocked"][0]
        bots = f["evidence"].get("blocked_user_agents", [])
        rules = "\n".join(f"User-agent: {b}\nAllow: /\n" for b in bots)
        out.append(Proposal("ai_crawler_access", f"Allow {', '.join(bots)} in robots.txt",
                            "robots.txt currently blocks crawlers that AI search systems use to find and cite pages. "
                            "Keep the block if it is a deliberate policy decision.",
                            root_url.rstrip("/") + "/robots.txt",
                            {"type": "robots_txt", "add_rules": rules, "user_agents": bots},
                            {"finding_ids": [x["id"] for x in by_check["ai_bot_blocked"]]}, 1.0))

    crawl_checks = [c for c in ("page_error", "noindex", "js_dependent", "sitemap_missing") if c in by_check]
    if crawl_checks:
        items = [f for c in crawl_checks for f in by_check[c]]
        out.append(Proposal("crawlability_fix", f"Fix {len(items)} crawlability problem(s)",
                            "Pages that error, are set to noindex, or need JavaScript to show text are hard for AI crawlers to read.",
                            root_url, {"type": "checklist", "items": [{"check": f["check_id"], "url": f.get("url"), "detail": f["title"]} for f in items]},
                            {"finding_ids": [f["id"] for f in items]}, min(1.0, len(items) / max(len(pages), 1))))

    if "organization_schema_missing" in by_check:
        schema: dict[str, Any] = {"@context": "https://schema.org", "@type": "Organization", "name": brand, "url": root_url}
        if profile.get("description") and profile.get("sources", {}).get("description") != "user":
            schema["description"] = profile["description"]
        contact = profile.get("contact") or {}
        if contact.get("telephone"):
            schema["telephone"] = contact["telephone"]
        if contact.get("email"):
            schema["email"] = contact["email"]
        missing = [k for k in ("logo", "address", "sameAs") if k not in schema]
        out.append(Proposal("organization_schema", "Add Organization JSON-LD to the home page",
                            "No crawled page declares the business as an Organization, so AI systems must guess its name, URL and details.",
                            root_url, {"type": "json_ld", "json_ld": schema,
                                       "needs_input": [PLACEHOLDER.format(f"{k} (only add if accurate)") for k in missing]},
                            {"finding_ids": [f["id"] for f in by_check["organization_schema_missing"]]}, 0.5))

    gaps = [p for p in prompt_stats if p["responses"] and p["mention_rate"] < 0.5 and p["intent"] != "brand"]
    if gaps:
        qa = []
        quoted: list[dict[str, str]] = []
        for p in gaps[:6]:
            found = best_site_sentences(p["text"], pages, exclude=exclude)
            if found:
                answer = " ".join(s for s, _, _ in found)
                quoted.extend({"url": u, "text": s} for s, u, _ in found)
                qa.append({"question": p["text"], "draft_answer": answer, "answer_source": "quoted from your site",
                           "source_urls": sorted({u for _, u, _ in found})})
            else:
                qa.append({"question": p["text"], "draft_answer": PLACEHOLDER.format("a direct, factual answer; the site does not cover this yet"),
                           "answer_source": "none", "source_urls": []})
        out.append(Proposal("faq_answers", f"Answer {len(qa)} customer questions directly on the site",
                            f"The brand was mentioned in under half of AI answers for these prompts. Pages that answer the exact question "
                            f"in plain language give AI systems something specific to cite.",
                            root_url, {"type": "faq_section", "items": qa},
                            {"prompt_ids": [p["prompt_id"] for p in gaps[:6]],
                             "response_ids": [rid for p in gaps[:6] for rid in p.get("response_ids", [])][:60]},
                            len(gaps) / max(n_prompts, 1), quoted))
        sourced = [q for q in qa if q["answer_source"] != "none"]
        if sourced and "faq_missing" in by_check:
            out.append(Proposal("faq_schema", "Mark up the new FAQ answers with FAQPage JSON-LD",
                                "Structured Q&A helps machines match questions to answers. Only add it once the answers are published on the page.",
                                root_url, {"type": "json_ld", "json_ld": {
                                    "@context": "https://schema.org", "@type": "FAQPage",
                                    "mainEntity": [{"@type": "Question", "name": q["question"],
                                                    "acceptedAnswer": {"@type": "Answer", "text": q["draft_answer"]}} for q in sourced]}},
                                {"finding_ids": [f["id"] for f in by_check["faq_missing"]], "prompt_ids": [p["prompt_id"] for p in gaps[:6]]},
                                len(sourced) / max(n_prompts, 1), [x for x in quoted]))

    if "meta_description_missing" in by_check:
        items = []
        quoted = []
        page_by_url = {p["url"]: p for p in pages}
        for f in by_check["meta_description_missing"][:10]:
            p = page_by_url.get(f.get("url") or "")
            first = next((s for s in sentences(" ".join((p or {}).get("paragraphs") or [])) if 50 <= len(s) <= 160), None)
            items.append({"url": f.get("url"), "draft": first or PLACEHOLDER.format("a one-sentence summary of this page")})
            if first:
                quoted.append({"url": f.get("url") or "", "text": first})
        out.append(Proposal("meta_descriptions", f"Add meta descriptions to {len(items)} page(s)",
                            "Meta descriptions are often used as the summary of a page. Drafts reuse a sentence already on each page.",
                            None, {"type": "meta_descriptions", "items": items},
                            {"finding_ids": [f["id"] for f in by_check["meta_description_missing"][:10]]},
                            len(items) / max(len(pages), 1), quoted))

    uncovered = [p for p in prompt_stats if not p["covered"] and p["intent"] in ("commercial", "local", "informational")]
    if uncovered:
        topics = sorted({p["text"] for p in uncovered})[:5]
        out.append(Proposal("topic_page", f"Cover {len(topics)} topic(s) the site does not address",
                            "No crawled page contains most of the words in these questions, so there is little for an AI system to cite.",
                            None, {"type": "content_outline", "topics": topics,
                                   "outline": [{"heading": t, "body": PLACEHOLDER.format("your own expertise and facts about this topic")} for t in topics]},
                            {"prompt_ids": [p["prompt_id"] for p in uncovered]}, len(uncovered) / max(n_prompts, 1)))

    if competitor_gaps:
        comps = sorted({c for g in competitor_gaps for c in g["competitors"]})
        out.append(Proposal("comparison_content", "Publish factual comparison content",
                            f"Competitors ({', '.join(comps[:5])}) appeared in AI answers where {brand} did not.",
                            None, {"type": "content_outline", "outline": [
                                {"heading": f"How {brand} compares", "body": PLACEHOLDER.format("verifiable differences: services, pricing model, coverage area")},
                                {"heading": "Who we are best suited for", "body": PLACEHOLDER.format("the customers you serve best")},
                            ], "competitors": comps},
                            {"prompt_ids": [g["prompt_id"] for g in competitor_gaps],
                             "response_ids": [r for g in competitor_gaps for r in g.get("response_ids", [])][:60]},
                            len(competitor_gaps) / max(n_prompts, 1)))

    third = [d for d in citation_domains if d["count"] >= 2 and not d.get("brand_cited_alongside")]
    if third:
        out.append(Proposal("third_party_presence", f"Check how {len(third)} frequently cited source(s) describe you",
                            "AI answers repeatedly cite these sites. If they list businesses like yours, make sure your listing exists and is accurate. Contacting them is your decision.",
                            None, {"type": "checklist", "items": [{"domain": d["domain"], "times_cited": d["count"]} for d in third[:8]]},
                            {"domains": [d["domain"] for d in third[:8]]}, min(1.0, sum(d["count"] for d in third) / max(n_prompts * 3, 1))))
    return out


def as_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)
