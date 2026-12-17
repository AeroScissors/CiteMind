"""Evidence-grounded offering extraction.

Phase 2 took the business's "services" from H2/H3 headings, which picked up
news headlines, dates, navigation and slogans. Here every proposed offering
must come with a quote copied from one of the site's own pages, from one of:

* structured data the site publishes (schema.org Service, Product, Offer,
  Course, OfferCatalog, makesOffer),
* a sentence where the business says what it offers ("we offer ...",
  "<name> is a ... for ...", "provides", "sells", "helps you ..."),
* the title of a page that sits in an offering section of the site
  (/services/, /products/, /courses/, /shop/ ...),
* a heading, only when the same words also appear in one of the above or in
  a page address (a heading alone is not evidence).

Candidates that look like dates, news, questions, calls to action or
navigation are dropped. Each offering keeps all its evidence so the user can
see why it was proposed and confirm or reject it during onboarding; prompts
are generated from confirmed offerings when there are any.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .text import STOPWORDS, content_tokens, sentences

OFFER_TYPES = {"Service", "Product", "Offer", "Course", "ProductModel", "SoftwareApplication", "FinancialProduct",
               "BankAccount", "LoanOrCredit", "PaymentCard", "MenuItem", "Menu", "EducationalOccupationalProgram",
               "TouristTrip", "Event"}
SECTION = re.compile(r"/(?:services?|products?|solutions|shop|store|collections?|courses?|programmes?|programs?|"
                     r"qualifications|subjects|study|menu|offers?|plans?|pricing|features|accounts?|cards?|"
                     r"loans?|mortgages?|insurance|treatments?|what-we-do|our-work|tools?|downloads?)(?:\.\w{2,5})?(?:/|$)", re.I)
SECTION_H1 = re.compile(r"^(?:our|what we|all|browse|explore)?\s*(?:services?|products?|solutions|offer|offers|do|"
                        r"courses?|programmes?|menu|treatments?|plans?|pricing|accounts?|range|collections?)\b", re.I)
OFFER_VERB = re.compile(
    r"\b(?:we|they|it|you can)\s+(?:also\s+)?(?:offer|provide|sell|make|design|build|deliver|run|publish|produce|"
    r"supply|create|teach|serve|repair|fix|service|install|fit|clean|host|cater|train|ship|stock|bake|brew|roast|"
    r"specialise in|specialize in|help (?:you|people|businesses|customers) (?:to )?)\s+"
    r"(?P<obj>[^.;:!?]{3,140})", re.I)
IS_A = re.compile(r"^(?P<subj>[A-Z][\w&'’.-]*(?:\s+[A-Z][\w&'’.-]*){0,5})\s+(?:is|are)\s+(?:a|an|the)\s+"
                  r"(?P<obj>[^.;!?]{3,160})")
NAME_VERB = r"\s+(?:offers|provides|repairs|services|installs|stocks|sells|makes|designs|builds|delivers|publishes|produces|supplies|teaches|serves|lets you|helps you)\s+(?P<obj>[^.;:!?]{3,140})"
NOISE = re.compile(
    r"^\s*(?:\d{1,2}\s+\w+\s+\d{4}|\w+\s+\d{1,2},?\s+\d{4})|\b(?:19|20)\d{2}\b|\b(?:january|february|march|april|may|june|"
    r"july|august|september|october|november|december)\b|\?$|^(?:read|learn|find out|discover|see|view|shop|sign|log|"
    r"download|get|join|subscribe|follow|contact|explore|watch|click|book now|apply now)\b|\b(?:cookies?|privacy|"
    r"terms|newsletter|copyright|all rights|skip to|menu|navigation|breadcrumb|you are here|latest news|"
    r"press release|announces?|announced|wins?|won|appointed|celebrates?|launches|launched|said|says)\b", re.I)
# Site furniture: navigation, footer and form headings that name no offering.
CHROME = {"resources", "resource", "company", "team", "help", "support", "products", "product", "services", "service",
          "press", "media", "donate", "donation", "thank", "thanks", "about", "careers", "jobs", "contact", "blog", "news",
          "overview", "legal", "partners", "partner", "investors", "investor", "community", "features", "feature",
          "solutions", "personal", "business", "pricing", "home", "menu", "account", "login", "search", "faq", "faqs",
          "questions", "events", "stories", "story", "insights", "updates", "connect", "social", "shop", "store",
          "categories", "category", "popular", "related", "trending", "more", "discover", "explore", "welcome",
          "info", "information", "links", "useful", "quick", "get", "started", "involved", "mission",
          "values", "history", "people", "leadership", "governance", "policies", "policy", "accessibility",
          "sitemap", "language", "country", "region", "location", "locations", "office", "offices", "rated",
          "reviews", "review", "testimonials", "awards", "recognition", "certifications", "security", "safety"}
QUESTION_LEAD = re.compile(r"^(?:how|what|why|who|when|where|which|are you|do you|did you|can we|would you|will you|is it|"
                           r"have you|tell us|let us|we'?d love|we want)\b", re.I)
LEAD = re.compile(r"^(?:a|an|the|our|your|their|its|all|any|some|high[- ]quality|great|best|free)\s+", re.I)
TRAIL = re.compile(r"\s+(?:for|to|with|that|which|who|where|in|on|at|as|across|around|from|since|so|because|by|"
                   r"while|when|until|created|used|based|founded|made|designed|built|located|offering|providing|"
                   r"including|such)\b.*$", re.I)
# Words that describe a business rather than name what it offers.
ADJECTIVES = {"fictional", "leading", "independent", "award-winning", "family-owned", "family-run", "small", "local",
              "global", "international", "national", "british", "american", "european", "online", "digital", "new",
              "trusted", "premier", "modern", "friendly", "popular", "unique", "innovative", "official", "demo",
              "non-profit", "nonprofit", "not-for-profit", "private", "public", "world's", "uk's", "largest", "biggest",
              "oldest", "first", "only", "top", "well-known", "renowned", "boutique", "specialist"}
SPLIT = re.compile(r",\s*|\s+(?:and|&|or)\s+(?=[a-z])")
_WS = re.compile(r"\s+")


@dataclass
class Evidence:
    url: str
    quote: str
    source: str  # structured_data | offering_sentence | section_page | section_heading | heading

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class Offering:
    name: str
    evidence: list[Evidence] = field(default_factory=list)
    status: str = "proposed"  # proposed | confirmed | rejected

    @property
    def score(self) -> float:
        w = {"structured_data": 3.0, "offering_sentence": 2.0, "section_page": 2.0, "section_heading": 2.0,
         "heading": 0.5}
        kinds = {e.source for e in self.evidence}
        pages = {e.url for e in self.evidence}
        return sum(w[k] for k in kinds) + 0.5 * (len(pages) - 1)

    @property
    def confidence(self) -> str:
        s = self.score
        return "high" if s >= 3 else "medium" if s >= 2 else "low"

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "confidence": self.confidence, "score": self.score,
                "evidence": [e.to_dict() for e in self.evidence[:5]]}


def _key(name: str) -> str:
    toks = [t[:-1] if t.endswith("s") and len(t) > 4 else t for t in content_tokens(name)]
    return " ".join(sorted(set(toks)))


def _clean_phrase(s: str, brand_words: set[str]) -> str | None:
    s = _WS.sub(" ", re.sub(r"[*_`\"“”]+", "", s)).strip(" -–—,.:;")
    s = LEAD.sub("", s)
    s = TRAIL.sub("", s)
    s = LEAD.sub("", s).strip(" -–—,.:;")
    words = s.split()
    while len(words) > 1 and words[0].lower().strip(",") in ADJECTIVES:
        words = words[1:]
    s = " ".join(words)
    if not (1 <= len(words) <= 6) or len(s) < 3 or len(s) > 60:
        return None
    if NOISE.search(s):
        return None
    toks = content_tokens(s)
    if not toks or all(t in STOPWORDS for t in toks):
        return None
    if {w.lower() for w in words} <= brand_words:
        return None
    if len(words) == 1 and words[0].lower() in ADJECTIVES:
        return None
    if QUESTION_LEAD.match(s) or all(t in CHROME or t in STOPWORDS for t in toks):
        return None
    return s[0].upper() + s[1:] if s[:1].islower() else s


_EXAMPLES = re.compile(r",?\s+(?:including|such as|like|e\.g\.|for example|whether)\b.*$", re.I)
_VERB_LEAD = re.compile(r"^(?:replace|replaces|adjust|check|repair|fix|fit|clean|make|get|keep|help|give|offer|"
                        r"provide|let|allow|bring|take|use|send|pay|save|find|choose|build|run|do|be|have)\b", re.I)


def _phrases(obj: str, brand_words: set[str]) -> list[str]:
    obj = _EXAMPLES.sub("", obj)
    obj = TRAIL.sub("", obj) if len(obj.split()) > 8 else obj
    out = []
    for part in SPLIT.split(obj):
        if _VERB_LEAD.match(part.strip()):
            continue
        c = _clean_phrase(part, brand_words)
        if c:
            out.append(c)
    # "brakes, gears and tyres" lists parts of a thing, not offerings.
    if sum(len(c.split()) == 1 for c in out) >= 3:
        out = [c for c in out if len(c.split()) > 1]
    return out[:6]


def _iter_nodes(items: Any):
    if isinstance(items, list):
        for i in items:
            yield from _iter_nodes(i)
    elif isinstance(items, dict):
        yield items
        for k in ("@graph", "itemListElement", "hasOfferCatalog", "makesOffer", "offers", "itemOffered",
                  "hasMenuSection", "hasMenuItem", "hasCourseInstance", "subjectOf"):
            v = items.get(k)
            if isinstance(v, (list, dict)):
                yield from _iter_nodes(v)


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    return {x for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}


def _page_text(p: dict[str, Any]) -> str:
    return " ".join(p.get("paragraphs") or []) or p.get("text") or ""


def extract_offerings(pages: list[dict[str, Any]], brand: str, *, limit: int = 12) -> list[Offering]:
    brand_words = {w.lower() for w in brand.split()} | {"we", "us", "our"}
    found: dict[str, Offering] = {}

    def add(name: str, ev: Evidence) -> None:
        k = _key(name)
        if not k:
            return
        o = found.get(k)
        if o is None:
            found[k] = o = Offering(name)
        if not any(e.url == ev.url and e.source == ev.source for e in o.evidence):
            o.evidence.append(ev)

    ordered = sorted(pages, key=lambda p: p.get("depth", 0))
    for p in ordered:
        url = p.get("url") or ""
        for node in _iter_nodes(p.get("structured_data") or []):
            if _types(node) & OFFER_TYPES and isinstance(node.get("name"), str):
                c = _clean_phrase(node["name"], brand_words)
                if c:
                    add(c, Evidence(url, node["name"].strip()[:200], "structured_data"))
    brand_re = re.compile(r"\b" + re.escape(brand) + r"\b") if brand else None
    for p in ordered[:30]:
        url = p.get("url") or ""
        texts = [p.get("meta_description") or "", (p.get("open_graph") or {}).get("og:description") or ""]
        texts += (p.get("paragraphs") or [])[:12]
        for t in texts:
            for s in sentences(t):
                if len(s) > 400:
                    continue
                objs = [m.group("obj") for m in OFFER_VERB.finditer(s)]
                if brand_re:
                    objs += [m.group("obj") for m in re.finditer(re.escape(brand) + NAME_VERB, s)]
                    m = IS_A.match(s)
                    if m and brand_re.search(m.group("subj")):
                        np = noun_phrase(m.group("obj"), brand_words)
                        if np:
                            add(np, Evidence(url, s.strip()[:300], "offering_sentence"))
                for obj in objs:
                    for c in _phrases(obj, brand_words):
                        add(c, Evidence(url, s.strip()[:300], "offering_sentence"))
        path = urlsplit(url).path
        if SECTION.search(path) and len([x for x in path.split("/") if x]) >= 2 and p.get("title"):
            title = re.split(r"\s+[|\-–—:·•]\s+", p["title"])[0]
            c = _clean_phrase(title, brand_words)
            if c:
                add(c, Evidence(url, p["title"].strip()[:200], "section_page"))
    # A heading repeated on most pages is navigation or footer, not content.
    seen_on: dict[str, set[str]] = {}
    for p in pages:
        for h in p.get("headings") or []:
            seen_on.setdefault(_WS.sub(" ", (h.get("text") or "").strip().lower()), set()).add(p.get("url") or "")
    chrome = {t for t, urls in seen_on.items() if len(urls) >= 3 and len(urls) >= 0.4 * len(pages)}

    def is_chrome(text: str) -> bool:
        return _WS.sub(" ", (text or "").strip().lower()) in chrome

    # Headings on a page that lists what the business offers (its path or
    # main heading says services, products, courses, menu ...) are evidence.
    for p in ordered[:30]:
        hs = p.get("headings") or []
        h1 = next((h.get("text") or "" for h in hs if h.get("level") == 1), "")
        if not (SECTION.search(urlsplit(p.get("url") or "").path) or SECTION_H1.match(h1.strip())):
            continue
        for h in hs:
            if h.get("level") in (2, 3) and not is_chrome(h.get("text") or ""):
                c = _clean_phrase(h.get("text") or "", brand_words)
                if c:
                    add(c, Evidence(p.get("url") or "", (h.get("text") or "").strip()[:200], "section_heading"))
    # Headings only corroborate: kept when the heading's words also appear in
    # stronger evidence or in a page address.
    slugs = " ".join(urlsplit(p.get("url") or "").path.replace("-", " ").replace("/", " ") for p in pages).lower()
    strong_text = " ".join(e.quote for o in found.values() for e in o.evidence).lower()
    for p in ordered[:8]:
        for h in p.get("headings") or []:
            if h.get("level") not in (2, 3) or is_chrome(h.get("text") or ""):
                continue
            c = _clean_phrase(h.get("text") or "", brand_words)
            if not c:
                continue
            toks = content_tokens(c)
            if toks and all(t in slugs or t in strong_text for t in toks):
                add(c, Evidence(p.get("url") or "", h["text"].strip()[:200], "heading"))
    offers = [o for o in found.values() if any(e.source != "heading" for e in o.evidence)
              or len({e.url for e in o.evidence}) >= 2]
    # Drop an offering whose words are all inside a longer, better-evidenced one.
    offers.sort(key=lambda o: (-o.score, len(o.name)))
    kept: list[Offering] = []
    for o in offers:
        ok = set(_key(o.name).split())
        if any(ok < set(_key(k.name).split()) and k.score >= o.score for k in kept):
            continue
        kept.append(o)
    return kept[:limit]


def noun_phrase(obj: str, brand_words: set[str]) -> str | None:
    """The thing a business says it is, from the object of "<Name> is a ...":
    adjectives listed before it with commas are dropped ("a fictional,
    family-owned bike repair workshop created as ..." -> "Bike repair
    workshop")."""
    head = TRAIL.sub("", obj.strip())
    parts = [x.strip() for x in head.split(",") if x.strip()]
    if not parts:
        return None
    return _clean_phrase(parts[-1], brand_words)


def grounded(quote: str, pages: list[dict[str, Any]]) -> bool:
    """True when ``quote`` appears (whitespace-insensitive) on one of the
    pages: used to check offerings suggested by a model."""
    q = _WS.sub(" ", quote or "").strip().lower()
    if len(q) < 8:
        return False
    for p in pages:
        blob = _WS.sub(" ", " ".join([p.get("title") or "", p.get("meta_description") or "", _page_text(p)])).lower()
        if q in blob:
            return True
    return False


def offerings_for_prompts(entities: dict[str, Any]) -> tuple[list[str], str]:
    """The offerings prompt generation should use, and where they came from:
    the user's confirmed list first, then well-evidenced proposals."""
    confirmed = [str(x) for x in (entities.get("confirmed_offerings") or []) if str(x).strip()]
    if confirmed:
        return confirmed, "confirmed by user"
    props = entities.get("offerings") or []
    good = [o["name"] for o in props if o.get("status") != "rejected" and o.get("confidence") in ("high", "medium")]
    if good:
        return good, "proposed from site evidence (not yet confirmed)"
    return [], "none found"
