"""Deterministic data provenance.

Where every AI answer came from is decided here, from stored metadata, never
by a language model:

* ``is_mock`` on the answer row (the deterministic mock provider wrote it),
* the provider's kind in the registry (a search API, or a language model with
  no web search),
* retrieval evidence on the row (search queries the provider reports it ran,
  and sources it returned).

The disclosure sentences below are fixed text. The report model is not told
where the answers came from and any sentence it writes about data origin is
removed (see ``strip_origin_claims``); the disclosure is attached afterwards.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

ORIGINS = ("simulated", "model_only", "observed")

LABELS = {
    "simulated": "Simulated",
    "model_only": "Model only",
    "observed": "AI search",
    "mixed": "Mixed sources",
    "none": "No answers",
}

SENTENCES = {
    "simulated": ("These answers are simulated: CiteMind's deterministic mock provider wrote them for development. "
                  "They are not real AI output and say nothing about real AI visibility."),
    "model_only": ("These answers come from a language model ({models}) answering from its own training data, with "
                   "no web search. They show what the model says, not what AI search engines show users."),
    "observed": ("These answers come from AI search provider APIs ({models}) that searched the web for each "
                 "question. API answers can differ from what the consumer apps show."),
    "mixed": "These answers mix more than one source ({parts}). Rates are reported per source; do not add them up.",
    "none": "No AI answers were collected in this run.",
}

# Words a model uses when it describes where data came from. A report
# sentence that uses them is removed: origin is stated by the disclosure.
_ORIGIN_CLAIM = re.compile(
    r"\b(?:mock|simulat\w*|synthetic|fictional|dummy|demo data|placeholder data|model[- ]only|"
    r"(?:real|actual|live|genuine|observed) (?:ai )?(?:search|answers?|data|results|visibility)|"
    r"ai search (?:data|results|engines? (?:show|returned))|web search|training data|"
    r"not (?:real|actual|genuine)|without (?:web )?search)\b", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+")


@dataclass
class SourceLine:
    provider: str
    model: str
    origin: str
    answers: int = 0
    with_search_queries: int = 0
    with_sources: int = 0
    trials: set[int] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "origin": self.origin, "label": LABELS[self.origin],
                "answers": self.answers, "answers_with_search_queries": self.with_search_queries,
                "answers_with_sources": self.with_sources, "rounds": len(self.trials)}


def answer_origin(is_mock: bool, provider: str, result_source: str | None = None) -> str:
    """One answer's origin from metadata. A provider in the model-only
    registry is model_only whatever the row says."""
    from ..providers.registry import MODEL_ONLY

    if is_mock or provider == "mock":
        return "simulated"
    if provider in MODEL_ONLY or result_source == "model_only":
        return "model_only"
    return "observed"


def disclose(rows: Iterable[Any]) -> dict[str, Any]:
    """Disclosure for a set of AI answer rows (AIResponse-like objects with
    provider, model, is_mock, result_source, search_queries,
    provider_citations, trial_index, error)."""
    lines: dict[tuple[str, str], SourceLine] = {}
    for r in rows:
        if getattr(r, "error", None):
            continue
        o = answer_origin(bool(r.is_mock), r.provider, getattr(r, "result_source", None))
        key = (r.provider, r.model)
        line = lines.setdefault(key, SourceLine(r.provider, r.model, o))
        line.answers += 1
        line.with_search_queries += bool(r.search_queries)
        line.with_sources += bool(r.provider_citations)
        line.trials.add(getattr(r, "trial_index", 0) or 0)
    by_origin: dict[str, list[SourceLine]] = defaultdict(list)
    for line in lines.values():
        by_origin[line.origin].append(line)
    if not by_origin:
        origin = "none"
    elif len(by_origin) == 1:
        origin = next(iter(by_origin))
    else:
        origin = "mixed"
    warnings: list[str] = []
    for line in by_origin.get("observed", []):
        if line.with_search_queries == 0 and line.with_sources == 0:
            warnings.append(f"{line.provider} reported no searches and no sources for any answer, so these answers "
                            "may not reflect web search.")
    if origin == "mixed":
        parts = ", ".join(f"{LABELS[o].lower()}: {sum(x.answers for x in v)} answers"
                          for o, v in sorted(by_origin.items()))
        sentence = SENTENCES["mixed"].format(parts=parts)
    elif origin == "none":
        sentence = SENTENCES["none"]
    else:
        models = ", ".join(sorted({x.model for x in by_origin[origin]}))
        sentence = SENTENCES[origin].format(models=models)
    counts = Counter({o: sum(x.answers for x in v) for o, v in by_origin.items()})
    return {"origin": origin, "label": LABELS[origin], "sentence": sentence, "answers_by_origin": dict(counts),
            "sources": [x.to_dict() for x in sorted(lines.values(), key=lambda x: (x.origin, x.provider))],
            "warnings": warnings, "method": "decided from stored answer metadata, not by a language model"}


def strip_origin_claims(text: str) -> tuple[str, list[str]]:
    """Remove sentences that describe where the data came from."""
    kept, removed = [], []
    for s in _SENT.split(text or ""):
        (removed if _ORIGIN_CLAIM.search(s) else kept).append(s)
    return " ".join(kept).strip(), removed
