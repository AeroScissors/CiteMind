"""Discovery agent: understand the business from its own website.

Everything returned is extracted from the site or from what the user typed.
Nothing is invented; fields that cannot be found stay empty.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .offerings import IS_A, _clean_phrase, extract_offerings
from .text import sentences, top_terms

GENERIC_HEADINGS = {
    "home", "about", "about us", "contact", "contact us", "faq", "faqs", "blog", "news", "menu", "services",
    "our services", "products", "testimonials", "reviews", "team", "our team", "get in touch", "follow us",
    "privacy policy", "terms", "careers", "pricing", "login", "sign up", "search", "newsletter", "subscribe",
}
_SEP = re.compile(r"\s+[|\-–—:·•]\s+")
_SUFFIX = re.compile(r"\b(ltd|limited|inc|llc|llp|plc|pvt|gmbh|co)\.?$", re.I)
_LEGAL = re.compile(r"\b(?:registered|authori[sz]ed|regulated|trade ?marks?|incorporated|company number)\b", re.I)
USP_CUES = re.compile(
    r"\b(only|first|award|certified|accredited|licensed|guarantee|warranty|since \d{4}|\d+\+? years|family[- ]owned|free (?:delivery|shipping|consultation|quote)|same[- ]day|24/7|independent|official)\b",
    re.I,
)


@dataclass
class BrandProfile:
    name: str
    aliases: list[str] = field(default_factory=list)
    domain: str = ""
    description: str = ""
    category: str = ""
    services: list[str] = field(default_factory=list)
    # Evidence-grounded offerings (agents/offerings.py), each with its quotes.
    offerings: list[dict[str, Any]] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    usps: list[str] = field(default_factory=list)
    audience: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    contact: dict[str, str] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _iter_sd(items: Any):
    if isinstance(items, list):
        for i in items:
            yield from _iter_sd(i)
    elif isinstance(items, dict):
        yield items
        graph = items.get("@graph")
        if isinstance(graph, list):
            for g in graph:
                yield from _iter_sd(g)


def _is_org(node: dict) -> bool:
    t = node.get("@type")
    ts = t if isinstance(t, list) else [t]
    return any(isinstance(x, str) and (x in {"Organization", "Corporation", "LocalBusiness"} or x.endswith("Business") or x.endswith("Store")) for x in ts)


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def discover(pages: list[dict[str, Any]], root_url: str, *, description: str = "", name_hint: str | None = None,
             category_hint: str | None = None, location_hint: str | None = None) -> BrandProfile:
    """``pages`` are dicts with keys: url, depth, title, meta_description,
    headings, structured_data, open_graph, paragraphs/text."""
    domain = _domain(root_url)
    home = min(pages, key=lambda p: p.get("depth", 0)) if pages else {}
    sources: dict[str, str] = {}

    orgs = [n for p in pages for n in _iter_sd(p.get("structured_data") or []) if _is_org(n)]
    org = orgs[0] if orgs else {}

    name = (name_hint or "").strip()
    if name:
        sources["name"] = "user"
    elif isinstance(org.get("name"), str):
        name, sources["name"] = org["name"].strip(), "json-ld"
    elif (home.get("open_graph") or {}).get("og:site_name"):
        name, sources["name"] = home["open_graph"]["og:site_name"].strip(), "og:site_name"
    else:
        segs: Counter[str] = Counter()
        for p in pages:
            if p.get("title"):
                for s in _SEP.split(p["title"]):
                    if 1 <= len(s.split()) <= 5:
                        segs[s.strip()] += 1
        common = [s for s, c in segs.most_common() if c >= max(2, len(pages) // 2)]
        if common:
            name, sources["name"] = common[0], "page titles"
        elif home.get("title"):
            name, sources["name"] = _SEP.split(home["title"])[0].strip(), "home title"
        else:
            name, sources["name"] = domain.split(".")[0].replace("-", " ").title(), "domain"

    aliases: list[str] = []
    for key in ("alternateName", "legalName"):
        v = org.get(key)
        for item in v if isinstance(v, list) else [v]:
            if isinstance(item, str) and item.strip():
                aliases.append(item.strip())
    stripped = _SUFFIX.sub("", name).strip(" ,.")
    if stripped and stripped != name:
        aliases.append(stripped)
    aliases.append(domain)
    label = domain.split(".")[0]
    if label.lower() != name.lower().replace(" ", ""):
        aliases.append(label)
    aliases = [a for i, a in enumerate(aliases) if a and a.lower() != name.lower() and a.lower() not in [x.lower() for x in aliases[:i]]]

    desc = description.strip()
    if desc:
        sources["description"] = "user"
    else:
        desc = (org.get("description") if isinstance(org.get("description"), str) else None) or home.get("meta_description") or ""
        sources["description"] = "site" if desc else "none"

    # Phase 3: offerings come from evidence on the site's own pages (structured
    # data, "we offer ..." sentences, offering-section pages), never from a
    # heading alone. ``services`` keeps the well-evidenced names.
    found = extract_offerings(pages, name)
    offerings = [o.to_dict() for o in found]
    services = [o.name for o in found if o.confidence in ("high", "medium")][:12]

    locations: list[str] = []
    for node in orgs:
        addr = node.get("address")
        for a in addr if isinstance(addr, list) else [addr]:
            if isinstance(a, dict):
                loc = ", ".join(str(a[k]) for k in ("addressLocality", "addressRegion", "addressCountry") if isinstance(a.get(k), str) and a.get(k))
                if loc:
                    locations.append(loc)
        area = node.get("areaServed")
        for a in area if isinstance(area, list) else [area]:
            if isinstance(a, str):
                locations.append(a)
            elif isinstance(a, dict) and isinstance(a.get("name"), str):
                locations.append(a["name"])
    if location_hint:
        locations.insert(0, location_hint.strip())
    locations = list(dict.fromkeys(loc for loc in locations if loc))[:6]

    texts = [" ".join(p.get("paragraphs") or [p.get("text", "")]) for p in pages]
    usps: list[str] = []
    for t in texts[:5]:
        for s in sentences(t):
            if USP_CUES.search(s) and 30 <= len(s) <= 220:
                usps.append(s)
    usps = list(dict.fromkeys(usps))[:6]

    contact: dict[str, str] = {}
    for key in ("telephone", "email", "url"):
        if isinstance(org.get(key), str):
            contact[key] = org[key]

    category = (category_hint or "").strip()
    if category:
        sources["category"] = "user"
    else:
        # The home page first, every block of it: its opening blocks are often navigation menus. Blocks stay
        # separate because menus have no full stops and would run into the sentence after them.
        texts = [desc, *(home.get("paragraphs") or [])]
        texts += [t for p in pages[:3] if p is not home for t in (p.get("paragraphs") or [])[:3]]
        category = _category_from_text(texts, name)
        top = next((o.name for o in found if o.confidence == "high"), "")
        if category:
            sources["category"] = "site sentence"
        elif top:  # a medium-confidence offering is too weak to name the whole business
            category, sources["category"] = top, "first offering"

    keywords = top_terms([desc] + [p.get("title") or "" for p in pages] + [h["text"] for p in pages for h in p.get("headings") or []], 15)

    return BrandProfile(
        name=name, aliases=aliases, domain=domain, description=desc, category=category, services=services, offerings=offerings,
        locations=locations, usps=usps, keywords=keywords, contact=contact, sources=sources,
    )


def _category_from_text(texts: list[str], name: str) -> str:
    """The noun phrase in "<Name> is a ..." on the site, if there is one. Legal footers ("Acme Ltd is a
    company registered in ...") say what the business is in law, not what it does."""
    words = {w.lower() for w in name.split()}
    for t in texts:
        for sent in sentences(t or ""):
            m = IS_A.match(sent)
            if m and not _LEGAL.search(sent) and words & {w.lower() for w in m.group("subj").split()}:
                c = _clean_phrase(m.group("obj"), words)
                if c and len(c.split()) <= 5:
                    return c
    return ""
