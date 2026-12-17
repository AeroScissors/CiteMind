"""Build provider instances from settings. Never substitutes the mock."""
from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from .base import ProviderNotConfigured, RateLimiter
from .http_adapters import GeminiProvider, OpenAIProvider, PerplexityProvider
from .mock import MockContext, MockProvider
from .nvidia_answer import NvidiaAnswerProvider

REAL = {"openai": OpenAIProvider, "gemini": GeminiProvider, "perplexity": PerplexityProvider}
# Real model answers without web search: genuine, but not AI search data.
MODEL_ONLY = {"nvidia_chat": NvidiaAnswerProvider}
_LIMITERS: dict[str, RateLimiter] = {}


@dataclass
class ProviderStatus:
    id: str
    label: str
    model: str
    configured: bool
    is_mock: bool
    result_source: str
    reason: str | None
    docs_url: str
    key_env: str | None


def _model(settings: Settings, pid: str) -> str:
    return {"openai": settings.openai_model, "gemini": settings.gemini_model,
            "perplexity": settings.perplexity_model,
            "nvidia_chat": settings.nvidia_answer_model or settings.nvidia_model}.get(pid, "mock-search-1")


def _key(settings: Settings, pid: str) -> str | None:
    return {"openai": settings.openai_api_key, "gemini": settings.gemini_api_key,
            "perplexity": settings.perplexity_api_key, "nvidia_chat": settings.nvidia_api_key}.get(pid)


def provider_statuses(settings: Settings) -> list[ProviderStatus]:
    out = [ProviderStatus("mock", MockProvider.label, "mock-search-1", True, True, "api",
                          None if "mock" in settings.provider_list else "not listed in CITEMIND_PROVIDERS",
                          "", None)]
    for pid, cls in REAL.items():
        key = _key(settings, pid)
        reason = None
        if not key:
            reason = f"{cls.key_env} is not set"
        elif pid not in settings.provider_list:
            reason = "not listed in CITEMIND_PROVIDERS"
        out.append(ProviderStatus(pid, cls.label, _model(settings, pid), bool(key), False, "api", reason,
                                  cls.docs_url, cls.key_env))
    for pid, cls in MODEL_ONLY.items():
        key = _key(settings, pid)
        reason = None
        if not key:
            reason = f"{cls.key_env} is not set"
        elif pid not in settings.provider_list:
            reason = "not listed in CITEMIND_PROVIDERS"
        out.append(ProviderStatus(pid, cls.label, _model(settings, pid), bool(key), False, cls.result_source, reason,
                                  cls.docs_url, cls.key_env))
    return out


def build_provider(settings: Settings, pid: str, mock_context: MockContext | None = None, model: str | None = None):
    if pid == "mock":
        if mock_context is None:
            raise ProviderNotConfigured("mock provider needs project context")
        return MockProvider(mock_context, model or "mock-search-1")
    if pid in MODEL_ONLY:
        limiter = _LIMITERS.setdefault(pid, RateLimiter(settings.provider_requests_per_minute))
        return MODEL_ONLY[pid](_key(settings, pid), model or _model(settings, pid), base_url=settings.nvidia_base_url,
                               timeout=settings.provider_timeout_seconds, limiter=limiter)
    cls = REAL.get(pid)
    if cls is None:
        raise ProviderNotConfigured(f"unknown provider {pid!r}")
    limiter = _LIMITERS.setdefault(pid, RateLimiter(settings.provider_requests_per_minute))
    return cls(_key(settings, pid), model or _model(settings, pid),
               timeout=settings.provider_timeout_seconds, limiter=limiter)
