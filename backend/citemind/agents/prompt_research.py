"""Prompt research agent: questions a customer would really type into an AI
assistant about this kind of business.

Phase 2 filled fixed templates with H2/H3 headings, which gave questions such
as "What should I know before paying for Latest news?". Here:

* the topics come from the offerings found on the site with evidence (or the
  list the user confirmed during onboarding), never from a bare heading;
* each template is written for a search intent people actually have
  (finding the best option, comparing, price, nearby, alternatives,
  checking a brand) and is only used when its intent fits the topic;
* every question passes a realism check before it is kept: plain language,
  a real noun phrase as its topic, no site jargon, dates or calls to action,
  a sensible length, and the brand named only in brand questions;
* most questions are unbranded, because visibility is about whether an
  assistant brings the business up when the customer did not name it.

Prompts are deterministic for the same inputs, so a benchmark set is stable
across runs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

QUESTION_WORDS = {"what", "which", "how", "is", "who", "where", "should", "can", "are", "does", "do"}
INTENTS = ("commercial", "informational", "comparison", "local", "brand")
_NOT_FOR_SALE = re.compile(r"\b(?:news|research|guide|guides|report|reports|advice|information|campaign|campaigns|"
                           r"journalism|articles?|podcast|analysis|policy|rights|forecasts?|weather|warnings?|"
                           r"data|library|documentation|docs|tutorials?|charity|donations?)\b", re.I)
_JARGON = re.compile(r"[/_#@{}<>\[\]|=+*\\]|\b\d{2,}\b|\b(?:click|here|more|page|section|home|menu|faq|login|"
                     r"cookie|lorem|ipsum|todo|null|undefined)\b", re.I)


@dataclass(frozen=True)
class GeneratedPrompt:
    text: str
    intent: str
    topic: str
    branded: bool = False
    basis: str = ""


def _clean(s: str) -> str:
    return " ".join(s.split()).strip(" .")


def _natural(phrase: str, keep: list[str]) -> str:
    """Lower-case a phrase the way people type it, keeping acronyms,
    mixed-case product names and whole proper names (brand, competitors,
    places)."""
    text = _clean(phrase)
    held: dict[str, str] = {}
    for i, name in enumerate(sorted((k for k in keep if k), key=len, reverse=True)):
        m = re.search(r"\b" + re.escape(name) + r"\b", text, re.I)
        if m:
            held[f"\x00{i}\x00"] = m.group(0)
            text = text[:m.start()] + f"\x00{i}\x00" + text[m.end():]
    out = []
    for w in text.split():
        if (w.isupper() and len(w) > 1) or "\x00" in w or any(c.isupper() for c in w[1:]) or (
                w[:1].isupper() and out and not out[-1][:1].isupper()):
            out.append(w)
        else:
            out.append(w.lower())
    text = " ".join(out)
    for k, v in held.items():
        text = text.replace(k, v)
    return text


def realistic(text: str, *, brand: str = "", branded: bool = False) -> list[str]:
    """Reasons a question would not be typed by a real customer; empty when
    it passes."""
    why = []
    words = text.split()
    if not 4 <= len(words) <= 18:
        why.append("length")
    if _JARGON.search(text):
        why.append("site jargon or markup")
    if re.search(r"\b(\w+)\s+\1\b", text, re.I):
        why.append("repeated word")
    if brand and not branded and re.search(r"\b" + re.escape(brand) + r"\b", text, re.I):
        why.append("names the brand in an unbranded question")
    if text.count("?") > 1:
        why.append("several questions")
    return why


def _commercial(topic: str, category: str) -> bool:
    return not (_NOT_FOR_SALE.search(topic) or _NOT_FOR_SALE.search(category or ""))


def generate_prompts(*, brand: str, category: str, services: list[str], locations: list[str],
                     competitors: list[str], limit: int = 12, basis: str = "") -> list[GeneratedPrompt]:
    keep = [brand, *competitors, *(loc.split(",")[0].strip() for loc in locations)]
    cat = _natural(category, keep) if category else ""
    loc = locations[0].split(",")[0].strip() if locations else ""
    in_loc = f" in {loc}" if loc else ""
    topics: list[str] = []
    for s in services:
        t = _natural(s, keep)
        if t and t not in topics and not realistic(f"where can I get {t} today", brand=brand):
            topics.append(t)
    topics = topics[:4]
    if not topics and cat:
        topics = [cat]
    if not cat and topics:
        cat = topics[0]
    cat = cat or "provider"
    if not topics:
        topics = [cat]
    out: list[GeneratedPrompt] = []

    def add(text: str, intent: str, topic: str, branded: bool = False) -> None:
        text = _clean(text)
        if not text:
            return
        text = text[0].upper() + text[1:]
        if not text.endswith("?") and text.split()[0].lower() in QUESTION_WORDS:
            text += "?"
        if realistic(text, brand=brand, branded=branded) or text in {p.text for p in out}:
            return
        out.append(GeneratedPrompt(text, intent, topic, branded, basis))

    main = topics[0]
    if _commercial(main, cat):
        add(f"What is the best {main}{in_loc}", "commercial", main)
        add(f"Which {cat} would you recommend{in_loc}", "commercial", cat)
    else:
        add(f"Where can I find reliable {main}", "commercial", main)
        add(f"Which {cat} would you recommend for {main}", "commercial", cat)
    add(f"How do I choose a good {cat}", "informational", cat)
    for t in topics[1:3]:
        if _commercial(t, cat):
            add(f"Who offers the best {t}{in_loc}", "commercial", t)
            add(f"How much should I expect to pay for {t}", "informational", t)
        else:
            add(f"What are the most trustworthy sources for {t}", "informational", t)
    if loc:
        add(f"Can you recommend a {cat} near {loc}", "local", cat)
        if len(topics) > 1 and _commercial(topics[1], cat):
            add(f"Where can I get {topics[1]} in {loc}", "local", topics[1])
    if competitors:
        add(f"What are good alternatives to {competitors[0]} for {main}", "comparison", main)
        if len(competitors) > 1:
            add(f"{competitors[0]} or {competitors[1]}: which is better for {main}", "comparison", main)
    add(f"Compare the top {cat} options{in_loc}", "comparison", cat)
    if brand:
        add(f"Is {brand} a good choice for {main}", "brand", brand, branded=True)
        if competitors:
            add(f"How does {brand} compare with {competitors[0]}", "brand", brand, branded=True)
        add(f"What do people say about {brand}", "brand", brand, branded=True)

    # Interleave intents so a small limit still covers every intent, and keep
    # branded questions to at most a quarter of the set.
    by_intent = {i: [p for p in out if p.intent == i] for i in INTENTS}
    max_branded = max(1, limit // 4)
    ordered: list[GeneratedPrompt] = []
    while any(by_intent.values()) and len(ordered) < limit:
        for i in INTENTS:
            if by_intent[i] and len(ordered) < limit:
                p = by_intent[i].pop(0)
                if p.branded and sum(q.branded for q in ordered) >= max_branded:
                    continue
                ordered.append(p)
    return ordered
