"""Deterministic mock provider for development and tests.

Every response is prefixed with a visible MOCK label and stored with
``is_mock=True``. The mock never stands in for a real provider: it runs only
when "mock" is explicitly listed in CITEMIND_PROVIDERS.

Behaviour is a simulation: the chance that the brand is mentioned depends on
how well the brand's crawled pages cover the prompt's words, and third-party
citations use the reserved ``.example`` TLD so they can never be mistaken for
real sources.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from ..agents.text import content_tokens
from .base import ProviderCitation, ProviderResult

MOCK_LABEL = "[MOCK RESPONSE: deterministic development data, not a real AI answer]"
# Fictional names used so competitor discovery has something to find.
MOCK_EXTRA_BRANDS = ["Brightwheel Cycles", "Harbourside Bike Hub"]
PHRASES = [
    ("{name} is a well-regarded choice.", True),
    ("{name} is often recommended by local riders.", True),
    ("{name} also offers {category} services.", False),
    ("{name} is another option to compare.", False),
]
MOCK_SOURCES = [
    ("https://reviews.example/top-picks", "Independent reviews (mock)"),
    ("https://directory.example/listings", "Business directory (mock)"),
    ("https://forum.example/threads/recommendations", "Community forum (mock)"),
    ("https://news.example/industry-guide", "Industry guide (mock)"),
]


@dataclass
class MockContext:
    brand: str
    brand_domain: str
    own_pages: list[tuple[str, str]] = field(default_factory=list)  # (url, text)
    competitors: list[tuple[str, str | None]] = field(default_factory=list)  # (name, domain)
    category: str = "provider"


class MockProvider:
    id = "mock"
    label = "Mock provider (development)"
    result_source = "api"
    is_mock = True
    docs_url = ""

    def __init__(self, context: MockContext, model: str = "mock-search-1"):
        self.ctx = context
        self.model = model

    def _coverage(self, prompt: str) -> tuple[float, tuple[str, str] | None]:
        words = set(content_tokens(prompt)) - set(content_tokens(self.ctx.brand))
        if not words or not self.ctx.own_pages:
            return 0.0, None
        best, best_page = 0.0, None
        for url, text in self.ctx.own_pages:
            tw = set(content_tokens(text))
            score = len(words & tw) / len(words)
            if score > best:
                best, best_page = score, (url, text)
        return best, best_page

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult:
        seed = int(hashlib.sha256(f"{self.model}|{prompt}|{trial_index}".encode()).hexdigest()[:12], 16)
        rng = random.Random(seed)
        coverage, page = self._coverage(prompt)
        brand_named = self.ctx.brand.lower() in prompt.lower()
        p_mention = 0.9 if brand_named else 0.15 + 0.6 * coverage
        mention = rng.random() < p_mention

        names = [c[0] for c in self.ctx.competitors]
        rng.shuffle(names)
        picks = names[: rng.randint(1, min(3, len(names)))] if names else []
        entries: list[str] = list(picks)
        if rng.random() < 0.35:
            entries.append(MOCK_EXTRA_BRANDS[rng.randrange(len(MOCK_EXTRA_BRANDS))])
        if mention:
            entries.insert(rng.randint(0, len(entries)), self.ctx.brand)

        lines = [MOCK_LABEL, f"Here are some options people often consider for {self.ctx.category}:"]
        citations: list[ProviderCitation] = []
        text_so_far = "\n".join(lines) + "\n"
        for i, name in enumerate(entries, start=1):
            phrase, _ = PHRASES[rng.randrange(len(PHRASES))]
            line = f"{i}. " + phrase.format(name=name, category=self.ctx.category)
            start = len(text_so_far) + len(f"{i}. ")
            text_so_far += line + "\n"
            if name == self.ctx.brand and page and rng.random() < 0.5 + 0.4 * coverage:
                citations.append(ProviderCitation(page[0], f"{self.ctx.brand} (own site)", start, start + len(name), line))
            elif name != self.ctx.brand:
                dom = dict(self.ctx.competitors).get(name)
                if dom and rng.random() < 0.5:
                    citations.append(ProviderCitation(f"https://{dom}/", name, start, start + len(name), line))
        src = MOCK_SOURCES[rng.randrange(len(MOCK_SOURCES))]
        closing = "Compare reviews and confirm details directly with each business."
        start = len(text_so_far)
        text_so_far += closing
        citations.append(ProviderCitation(src[0], src[1], start, start + len(closing), closing))
        words = len(text_so_far.split())
        return ProviderResult(
            text=text_so_far,
            citations=citations,
            search_queries=[prompt.lower()],
            model=self.model,
            model_version=f"{self.model}-deterministic",
            input_tokens=len(prompt.split()) * 2,
            output_tokens=words * 2,
            search_calls=1,
            latency_ms=0,
            raw={"mock": True, "seed": seed, "coverage": round(coverage, 3)},
        )
