"""Competitor intelligence: discover candidates and content gaps from evidence."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .mentions import LIST_ITEM, strip_mock_label

_NAME = re.compile(r"^\**([A-Z][\w&'.-]*(?:\s+(?:[A-Z][\w&'.-]*|&|of|and|the))*)\**\s*(?:[:\-–—(]|is\b|are\b|offers\b|provides\b|has\b)")
# Words that open list items as headings or labels rather than as names.
# Found on real answers (VALIDATION_REPORT.md): "Website", "Performance",
# "Verdict", "What", "Getting Started" and "Author Credentials" were taken
# for competitors before this list was widened.
_GENERIC = {
    # Seen as false "competitors" on the Phase 3 holdout answers: qualities,
    # operating systems and other headings that are not organisations.
    "accreditation", "rigour", "rigor", "editorial", "independence", "transparency", "credibility", "objectivity",
    "impartiality", "depth", "breadth", "analysis", "linux", "windows", "macos", "ios", "android", "unix",
    "installation", "usage", "syntax", "flexibility", "portability", "convenience", "accessibility", "cost-effectiveness",
    "here", "the", "this", "these", "those", "some", "many", "most", "you", "they", "it", "in", "for", "if", "when",
    "however", "overall", "note", "pros", "cons", "price", "prices", "pricing", "location", "locations",
    "what", "why", "how", "who", "where", "which", "whether", "best", "top", "key", "main", "final", "bottom",
    "summary", "verdict", "conclusion", "recommendation", "recommendations", "tip", "tips", "example", "examples",
    "website", "web", "site", "link", "links", "source", "sources", "url", "contact", "address", "phone", "email",
    "hours", "menu", "booking", "reservations", "cost", "costs", "budget", "value", "quality", "performance",
    "features", "feature", "benefits", "advantages", "disadvantages", "drawbacks", "limitations", "considerations",
    "consider", "alternatives", "alternative", "options", "option", "overview", "background", "history", "use",
    "uses", "ideal", "good", "great", "getting", "start", "started", "step", "steps", "author", "authors",
    "credentials", "reputation", "reviews", "review", "rating", "ratings", "support", "availability", "comfort",
    "style", "fit", "sizing", "durability", "materials", "sustainability", "security", "fees", "interest",
    "eligibility", "speed", "scalability", "reliability", "ease", "community", "documentation", "license",
    "licensing", "cuisine", "atmosphere", "ambience", "service", "services", "products", "product", "type",
    "category", "accuracy", "trust", "evidence", "expertise", "updated", "free", "paid", "yes", "no", "both",
    "each", "all", "other", "others", "also", "and", "or", "but", "so", "then", "first", "second", "third",
    "finally", "next", "lastly", "important", "warning", "caution", "disclaimer", "answer", "question",
    "strengths", "strength", "weaknesses", "weakness", "vibe", "culture", "focus", "cross-platform", "platform",
    "platforms", "concurrency", "identify", "choose", "check", "compare", "look", "read", "find", "try", "ask", "visit", "think",
}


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
            words = name.split()
            if (len(name) < 3 or name.lower() in known or words[0].lower() in _GENERIC or len(words) > 5
                    or (len(words) > 1 and words[-1].lower() in _GENERIC)):
                continue
            counts[name] += 1
            prompts.setdefault(name, set()).add(pid)
    return [CompetitorCandidate(n, c, sorted(prompts[n])) for n, c in counts.most_common() if c >= min_occurrences]
