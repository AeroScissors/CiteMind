"""Brand mention and recommendation detection in AI answers.

A brand is *mentioned* when its name or an alias appears as a whole word.
It is *recommended* when a sentence that mentions it contains a
recommendation cue and no negative cue, or when it is the first item of a
numbered or bulleted list. ``list_rank`` is its position in such a list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..agents.text import sentences
from ..providers.mock import MOCK_LABEL

REC_CUES = re.compile(
    r"\b(recommend(?:ed|s)?|best|top|leading|popular|excellent|great (?:option|choice)|worth (?:considering|a look)|consider|go with|choose|stand(?:s)? out|highly rated|well[- ]regarded|favou?rite"
    # Added after hand-checking real answers (VALIDATION_REPORT.md): verdicts
    # and "start with X" were the most common recommendations missed.
    r"|verdict|ideal|(?:better|right|safe|safer|good) (?:choice|bet|option|pick)|start with|go-to"
    r"|most (?:reliable|trusted|authoritative)|premier|(?:highly |widely )?(?:praised|acclaimed)|beloved|excels?|shines?)\b",
    re.I,
)
NEG_CUES = re.compile(r"\b(avoid|not recommend|don't recommend|do not recommend|poor|complaints?|scam|worst|negative reviews?)\b", re.I)
LIST_ITEM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+(.*)$")


@dataclass
class BrandRef:
    id: int
    name: str
    aliases: list[str] = field(default_factory=list)

    def patterns(self) -> list[re.Pattern[str]]:
        terms = [self.name] + [a for a in self.aliases if len(a) >= 3]
        return [_term_pattern(t) for t in terms if t]


def _term_pattern(term: str) -> re.Pattern[str]:
    """Whole-word pattern for a brand name or alias.

    Names of several words match in any case. A one-word name matches only as
    written or in capitals, because many brands are ordinary words ("On",
    "Patient", "Notion") and the lower-case word is almost never the brand.
    Measured on real answers in VALIDATION_REPORT.md.
    """
    core = r"(?<![\w-])(?:{})(?![\w-])"
    if len(term.split()) > 1:
        return re.compile(core.format(re.escape(term)), re.I)
    forms = sorted({term, term.upper()}, key=len, reverse=True)
    return re.compile(core.format("|".join(re.escape(f) for f in forms)))


@dataclass
class MentionResult:
    brand_id: int
    count: int
    first_position: int | None
    list_rank: int | None
    recommended: bool
    contexts: list[str]


def strip_mock_label(text: str) -> str:
    return text.replace(MOCK_LABEL, "")


def detect_mentions(text: str, brands: list[BrandRef]) -> list[MentionResult]:
    body = strip_mock_label(text or "")
    sents = sentences(body)
    list_items = [m.group(1) for line in body.splitlines() if (m := LIST_ITEM.match(line))]
    results: list[MentionResult] = []
    for b in brands:
        pats = b.patterns()
        positions = sorted(m.start() for p in pats for m in p.finditer(body))
        if not positions:
            continue
        # count distinct positions (aliases can overlap the name)
        count, last = 0, -10
        for pos in positions:
            if pos - last > 2:
                count += 1
            last = pos
        ctx = [s for s in sents if any(p.search(s) for p in pats)]
        rank = next((i + 1 for i, item in enumerate(list_items) if any(p.search(item) for p in pats)), None)
        rec = any(REC_CUES.search(s) and not NEG_CUES.search(s) for s in ctx) or rank == 1
        if any(NEG_CUES.search(s) for s in ctx) and not any(REC_CUES.search(s) for s in ctx):
            rec = False
        results.append(MentionResult(b.id, count, positions[0], rank, rec, ctx[:5]))
    return results
