"""Common interface for AI search providers.

``result_source`` separates developer-API answers ("api") from answers taken
from consumer AI search products ("consumer"). Every adapter shipped today is
an API adapter; API answers can differ from what consumers see in apps.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ProviderCitation:
    url: str
    title: str | None = None
    start_index: int | None = None
    end_index: int | None = None
    claim_text: str | None = None
    origin: str = "provider_annotation"  # provider_annotation | provider_source | text_url


@dataclass
class ProviderResult:
    text: str
    citations: list[ProviderCitation] = field(default_factory=list)
    search_queries: list[str] = field(default_factory=list)
    model: str = ""
    model_version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    search_calls: int | None = None
    latency_ms: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class ProviderNotConfigured(ProviderError):
    pass


class SearchProvider(Protocol):
    id: str
    label: str
    result_source: str
    is_mock: bool
    model: str
    docs_url: str

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult: ...


class RateLimiter:
    """Thread-safe minimum interval between requests for one provider."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / max(per_minute, 1)
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            time.sleep(delay)


def claim_for_span(text: str, start: int | None, end: int | None) -> str | None:
    """The sentence containing a cited span, used to check citation support."""
    if start is None or end is None or not text:
        return None
    s = max(0, min(start, len(text)))
    e = max(s, min(end, len(text)))
    left = max(text.rfind(". ", 0, s), text.rfind("\n", 0, s))
    right_candidates = [i for i in (text.find(". ", e), text.find("\n", e)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    segment = text[left + 1 : right + 1].strip() if left >= 0 else text[: right + 1].strip()
    return segment or text[s:e].strip() or None
