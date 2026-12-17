"""Small text utilities shared by the agents."""
from __future__ import annotations

import re
from collections import Counter

STOPWORDS = set(
    """a about above after again against all am an and any are as at be because been before being below between both
    but by can could did do does doing down during each few for from further had has have having he her here hers
    herself him himself his how i if in into is it its itself just me more most my myself no nor not now of off on
    once only or other our ours ourselves out over own same she should so some such than that the their theirs them
    themselves then there these they this those through to too under until up very was we were what when where which
    while who whom why will with would you your yours yourself yourselves also get us one may new use using best top
    make like well way within without via per etc home page contact menu read learn click find see site website""".split()
)

_WORD = re.compile(r"[a-zA-Z][a-zA-Z\-']{1,}")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def tokens(text: str) -> list[str]:
    return [w.lower().strip("-'") for w in _WORD.findall(text or "")]


def content_tokens(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOPWORDS and len(t) > 2]


def top_terms(texts: list[str], n: int = 20) -> list[str]:
    c: Counter[str] = Counter()
    for t in texts:
        c.update(set(content_tokens(t)))
    return [w for w, _ in c.most_common(n)]


def sentences(text: str) -> list[str]:
    parts = []
    for block in re.split(r"\n+", text or ""):
        parts.extend(s.strip() for s in _SENT.split(block) if s.strip())
    return parts


def overlap(a: str, b: str) -> float:
    """Share of ``a``'s content tokens that also occur in ``b`` (0..1)."""
    ta = set(content_tokens(a))
    if not ta:
        return 0.0
    tb = set(content_tokens(b))
    return len(ta & tb) / len(ta)
