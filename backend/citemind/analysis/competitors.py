"""Competitor intelligence: discover candidates and content gaps from evidence."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .mentions import LIST_ITEM, strip_mock_label

_NAME = re.compile(r"^\**([A-Z][\w&'.-]*(?:\s+(?:[A-Z][\w&'.-]*|&|of|and|the))*)\**\s*(?:[:\-–—(]|is\b|are\b|offers\b|provides\b|has\b)")
_GENERIC = {"here", "the", "this", "these", "some", "many", "most", "you", "they", "it", "in", "for", "if", "when", "however", "overall", "note", "pros", "cons", "price", "location"}


@dataclass
class CompetitorCandidate:
    name: str
    occurrences: int
    prompts: list[int]


def candidates_from_responses(responses: list[tuple[int, str]], known_names: list[str], min_occurrences: int = 2) -> list[CompetitorCandidate]:
    """``responses`` is ``[(prompt_id, text)]``. Names are taken from the start
    of list items, which is where AI answers name options."""
    known = {n.lower() for n in known_names}
    counts: Counter[str] = Counter()
    prompts: dict[str, set[int]] = {}
    for pid, text in responses:
        for line in strip_mock_label(text).splitlines():
            m = LIST_ITEM.match(line)
            if not m:
                continue
            nm = _NAME.match(m.group(1).strip())
            if not nm:
                continue
            name = nm.group(1).strip(" .*")
            if len(name) < 3 or name.lower() in known or name.split()[0].lower() in _GENERIC or len(name.split()) > 5:
                continue
            counts[name] += 1
            prompts.setdefault(name, set()).add(pid)
    return [CompetitorCandidate(n, c, sorted(prompts[n])) for n, c in counts.most_common() if c >= min_occurrences]
