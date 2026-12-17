"""Prompt research agent: realistic questions customers ask AI assistants.

Prompts are generated from templates filled with discovered entities, so a
benchmark set is stable across runs (needed for fair comparisons).
"""
from __future__ import annotations

from dataclasses import dataclass

INTENTS = ("commercial", "informational", "comparison", "local", "brand")


@dataclass(frozen=True)
class GeneratedPrompt:
    text: str
    intent: str
    topic: str


def _clean(s: str) -> str:
    return " ".join(s.split()).strip(" .")


def generate_prompts(*, brand: str, category: str, services: list[str], locations: list[str],
                     competitors: list[str], limit: int = 12) -> list[GeneratedPrompt]:
    cat = _clean(category or (services[0] if services else "provider")).lower()
    loc = locations[0] if locations else ""
    in_loc = f" in {loc}" if loc else ""
    svc = [_clean(s).lower() for s in services[:3]] or [cat]
    out: list[GeneratedPrompt] = []

    def add(text: str, intent: str, topic: str) -> None:
        text = _clean(text)
        if text[-1] not in "?":
            text += "?" if text.split()[0].lower() in {"what", "which", "how", "is", "who", "where", "should", "can"} else ""
        if text and text not in {p.text for p in out}:
            out.append(GeneratedPrompt(text, intent, topic))

    add(f"What is the best {cat}{in_loc}?", "commercial", cat)
    add(f"Which {cat} would you recommend{in_loc}?", "commercial", cat)
    add(f"How do I choose a good {cat}?", "informational", cat)
    add(f"What is {brand}?", "brand", brand)
    if competitors:
        add(f"{brand} vs {competitors[0]}: which is better for {svc[0]}?", "comparison", svc[0])
    add(f"Compare the top {cat} options{in_loc}", "comparison", cat)
    if loc:
        add(f"Where can I find a reliable {cat} near {loc}?", "local", cat)
    for s in svc[:2]:
        add(f"Who offers the best {s}{in_loc}?", "commercial", s)
        add(f"What should I know before paying for {s}?", "informational", s)
    add(f"Is {brand} a good choice for {svc[0]}?", "brand", brand)
    if loc and len(svc) > 1:
        add(f"Best {svc[1]} in {loc}", "local", svc[1])
    for c in competitors[1:3]:
        add(f"Is {c} or {brand} better?", "comparison", cat)
    add(f"What do customers say about {brand}?", "brand", brand)

    # Interleave intents so a small limit still covers every intent.
    by_intent = {i: [p for p in out if p.intent == i] for i in INTENTS}
    ordered: list[GeneratedPrompt] = []
    while any(by_intent.values()) and len(ordered) < limit:
        for i in INTENTS:
            if by_intent[i] and len(ordered) < limit:
                ordered.append(by_intent[i].pop(0))
    return ordered
