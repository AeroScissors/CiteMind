"""Brand mention detection in AI answers.

Which brand a name refers to is decided by :mod:`.resolution` (aliases,
acronyms, ambiguous words, similarly named organisations). How the answer
talks about the brand is decided by :mod:`.mention_types`: recommended,
conditional, negative comparison or descriptive. ``recommended`` on the
result is kept for older callers and means recommended or conditional.
``list_rank`` is the brand's position in the first list that names it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..agents.text import sentences
from ..providers.mock import MOCK_LABEL
from .mention_types import LIST_ITEM, classify
from .resolution import EntitySpec, normalise_text, resolve_all


@dataclass
class BrandRef:
    id: int
    name: str
    aliases: list[str] = field(default_factory=list)
    domain: str | None = None
    context: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)

    def spec(self) -> EntitySpec:
        return EntitySpec(self.id, self.name, [a for a in self.aliases if a], self.domain, self.context,
                          self.exclude, self.products)


@dataclass
class MentionResult:
    brand_id: int
    count: int
    first_position: int | None
    list_rank: int | None
    recommended: bool
    contexts: list[str]
    mention_class: str = "descriptive"
    match: dict[str, Any] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)


def strip_mock_label(text: str) -> str:
    return text.replace(MOCK_LABEL, "")


def detect_mentions(text: str, brands: list[BrandRef], *, question: str = "",
                    include_rejected: bool = False) -> list[MentionResult]:
    """Mentions of each brand in ``text``. With ``include_rejected`` a brand
    whose every occurrence was rejected is returned with count 0, so the
    rejection reasons can be shown."""
    body = normalise_text(strip_mock_label(text or ""))
    resolutions = resolve_all(body, [b.spec() for b in brands], question=question)
    sents = sentences(body)
    lines = body.splitlines()
    results: list[MentionResult] = []
    for b in brands:
        res = resolutions[b.id]
        if not res.matched:
            if include_rejected and res.rejected:
                results.append(MentionResult(b.id, 0, None, None, False, [], "not_mentioned", res.summary(), []))
            continue
        spans = [(o.start, o.end) for o in res.accepted]
        forms = {o.form for o in res.accepted}
        pats = [re.compile(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])") for f in forms]
        ctx = [s for s in sents if any(p.search(s) for p in pats)]
        rank = None
        pos = 0
        item_no = 0
        for line in lines:
            m = LIST_ITEM.match(line)
            item_no = item_no + 1 if m else 0
            if m and rank is None and any(a >= pos and a < pos + len(line) for a, _ in spans):
                rank = item_no
            pos += len(line) + 1
        others = [(o.start, o.end) for bid, r in resolutions.items() if bid != b.id for o in r.accepted]
        c = classify(body, spans, question, others)
        results.append(MentionResult(b.id, len(spans), spans[0][0], rank, c.recommended, ctx[:5], c.mention_class,
                                     res.summary(), c.to_dict()["evidence"]))
    return results
