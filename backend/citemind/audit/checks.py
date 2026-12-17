"""Website audit checks focused on discoverability by AI search systems.

Each check returns findings with the evidence it relied on. Checks are
deterministic; there is no hidden score. ``CHECKS`` documents every check.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ..crawler.crawler import CrawledPage, CrawlResult

CHECKS: dict[str, str] = {
    "robots_missing": "robots.txt could not be found (crawlers will assume everything is allowed).",
    "ai_bot_blocked": "robots.txt blocks a documented AI search or answer crawler.",
    "sitemap_missing": "No XML sitemap was found in robots.txt or at /sitemap.xml.",
    "llms_txt_missing": "No /llms.txt file (an emerging, non-standard convention; informational only).",
    "page_error": "A crawled page returned an HTTP error or could not be fetched.",
    "noindex": "The page asks search engines not to index it.",
    "title_missing": "The page has no <title>.",
    "title_length": "The title is shorter than 10 or longer than 65 characters.",
    "title_duplicate": "Several pages share the same title.",
    "meta_description_missing": "The page has no meta description.",
    "h1_missing": "The page has no <h1> heading.",
    "h1_multiple": "The page has more than one <h1> heading.",
    "heading_skip": "Heading levels skip (for example h2 followed by h4).",
    "thin_content": "The page has under 150 words of visible text.",
    "js_dependent": "Little text in the raw HTML but many scripts: content may only appear after JavaScript runs, which many AI crawlers do not execute.",
    "lang_missing": "The <html> element has no lang attribute.",
    "canonical_missing": "The page has no canonical link.",
    "structured_data_missing": "No JSON-LD structured data on the site's home page.",
    "structured_data_invalid": "A JSON-LD block could not be parsed.",
    "organization_schema_missing": "No Organization or LocalBusiness JSON-LD on any crawled page.",
    "faq_missing": "No page has question-style headings or FAQPage markup that answer common questions directly.",
    "images_missing_alt": "Images without alt text.",
    "open_graph_missing": "The page has no Open Graph title or description.",
    "broken_internal_link": "An internal link points to a page that returned an error.",
    "prompt_injection_text": "Page text contains instruction-like phrases aimed at AI systems. CiteMind treated it as data; AI systems may treat the site as untrustworthy.",
}

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


@dataclass
class Finding:
    check_id: str
    severity: str
    category: str
    title: str
    detail: str = ""
    url: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


def _is_question(text: str) -> bool:
    t = text.strip().lower()
    return t.endswith("?") or t.split(" ")[0] in {"what", "how", "why", "when", "where", "who", "which", "can", "do", "does", "is", "are", "should"}


def _types(sd: Any) -> list[str]:
    out: list[str] = []
    if isinstance(sd, dict):
        t = sd.get("@type")
        if isinstance(t, str):
            out.append(t)
        elif isinstance(t, list):
            out.extend(str(x) for x in t)
        for g in sd.get("@graph", []) if isinstance(sd.get("@graph"), list) else []:
            out.extend(_types(g))
    elif isinstance(sd, list):
        for item in sd:
            out.extend(_types(item))
    return out


def run_audit(result: CrawlResult) -> list[Finding]:
    f: list[Finding] = []
    root = result.root_url
    if result.robots_txt is None:
        f.append(Finding("robots_missing", "low", "crawlability", "robots.txt not found", CHECKS["robots_missing"],
                         root, {"status": result.robots_status}))
    blocked = [ua for ua, ok in result.ai_bot_access.items() if not ok]
    if blocked:
        f.append(Finding("ai_bot_blocked", "high", "ai_access",
                         f"robots.txt blocks {', '.join(blocked)}",
                         "These crawlers are used to discover or cite pages in AI answers. Blocking them can be a deliberate choice; confirm it is intended.",
                         root, {"blocked_user_agents": blocked}))
    if not result.sitemap_urls:
        f.append(Finding("sitemap_missing", "medium", "crawlability", "No XML sitemap found", CHECKS["sitemap_missing"], root))
    if not result.llms_txt_present:
        f.append(Finding("llms_txt_missing", "info", "ai_access", "No /llms.txt", CHECKS["llms_txt_missing"], root))

    ok_pages = [p for p in result.pages if p.parsed is not None]
    status_by_url = {p.url: p.status_code for p in result.pages}
    status_by_url.update({p.final_url: p.status_code for p in result.pages})

    for p in result.pages:
        if p.error or p.status_code >= 400:
            f.append(Finding("page_error", "high" if p.depth == 0 else "medium", "crawlability",
                             f"Page error {p.status_code or ''}".strip(), p.error or f"HTTP {p.status_code}",
                             p.url, {"status": p.status_code}))

    titles = Counter(p.parsed.title for p in ok_pages if p.parsed.title)
    has_org = False
    has_faq = False
    for p in ok_pages:
        d = p.parsed
        url = p.final_url
        if d.meta_robots and "noindex" in d.meta_robots.lower():
            f.append(Finding("noindex", "high", "crawlability", "Page is set to noindex", CHECKS["noindex"], url,
                             {"meta_robots": d.meta_robots}))
        if not d.title:
            f.append(Finding("title_missing", "high", "metadata", "Missing title", CHECKS["title_missing"], url))
        else:
            if not 10 <= len(d.title) <= 65:
                f.append(Finding("title_length", "low", "metadata", f"Title is {len(d.title)} characters",
                                 CHECKS["title_length"], url, {"title": d.title}))
            if titles[d.title] > 1:
                f.append(Finding("title_duplicate", "low", "metadata", "Duplicate title", CHECKS["title_duplicate"], url,
                                 {"title": d.title, "pages_sharing": titles[d.title]}))
        if not d.meta_description:
            f.append(Finding("meta_description_missing", "medium", "metadata", "Missing meta description",
                             CHECKS["meta_description_missing"], url))
        h1s = [h for h in d.headings if h["level"] == 1]
        if not h1s:
            f.append(Finding("h1_missing", "medium", "structure", "Missing h1", CHECKS["h1_missing"], url))
        elif len(h1s) > 1:
            f.append(Finding("h1_multiple", "low", "structure", f"{len(h1s)} h1 headings", CHECKS["h1_multiple"], url,
                             {"h1": [h["text"] for h in h1s]}))
        prev = 0
        for h in d.headings:
            if prev and h["level"] > prev + 1:
                f.append(Finding("heading_skip", "low", "structure", f"h{prev} followed by h{h['level']}",
                                 CHECKS["heading_skip"], url, {"heading": h["text"]}))
                break
            prev = h["level"]
        if d.word_count < 150:
            if d.word_count < 50 and d.script_count >= 3:
                f.append(Finding("js_dependent", "high", "crawlability", "Content may need JavaScript",
                                 CHECKS["js_dependent"], url, {"words": d.word_count, "scripts": d.script_count}))
            else:
                f.append(Finding("thin_content", "medium", "content", f"Only {d.word_count} words",
                                 CHECKS["thin_content"], url, {"words": d.word_count}))
        if not d.lang:
            f.append(Finding("lang_missing", "low", "accessibility", "Missing lang attribute", CHECKS["lang_missing"], url))
        if not d.canonical:
            f.append(Finding("canonical_missing", "low", "metadata", "Missing canonical link", CHECKS["canonical_missing"], url))
        for err in d.structured_data_errors:
            f.append(Finding("structured_data_invalid", "medium", "structured_data", "Invalid JSON-LD", err, url))
        types = _types(d.structured_data)
        if any(t in {"Organization", "LocalBusiness", "Corporation"} or t.endswith("Business") for t in types):
            has_org = True
        if "FAQPage" in types or sum(1 for h in d.headings if _is_question(h["text"])) >= 2:
            has_faq = True
        if p.depth == 0 and not d.structured_data:
            f.append(Finding("structured_data_missing", "medium", "structured_data", "No JSON-LD on home page",
                             CHECKS["structured_data_missing"], url))
        if d.images_missing_alt:
            f.append(Finding("images_missing_alt", "low", "accessibility",
                             f"{d.images_missing_alt} of {d.images_total} images lack alt text",
                             CHECKS["images_missing_alt"], url,
                             {"missing": d.images_missing_alt, "total": d.images_total}))
        if not (d.open_graph.get("og:title") or d.open_graph.get("og:description")):
            f.append(Finding("open_graph_missing", "info", "metadata", "No Open Graph tags", CHECKS["open_graph_missing"], url))
        for link in d.internal_links:
            st = status_by_url.get(link)
            if st is not None and st >= 400:
                f.append(Finding("broken_internal_link", "medium", "crawlability", f"Broken link to {link}",
                                 CHECKS["broken_internal_link"], url, {"target": link, "status": st}))
        if p.injection_flags:
            f.append(Finding("prompt_injection_text", "medium", "trust", "Instruction-like text aimed at AI systems",
                             CHECKS["prompt_injection_text"], url, {"flags": p.injection_flags}))

    if ok_pages and not has_org:
        f.append(Finding("organization_schema_missing", "medium", "structured_data", "No Organization schema",
                         CHECKS["organization_schema_missing"], root))
    if ok_pages and not has_faq:
        f.append(Finding("faq_missing", "medium", "content", "No direct question-and-answer content",
                         CHECKS["faq_missing"], root))
    f.sort(key=lambda x: (SEVERITY_ORDER.get(x.severity, 9), x.check_id))
    return f


def pages_by_url(result: CrawlResult) -> dict[str, CrawledPage]:
    return {p.final_url: p for p in result.pages}
