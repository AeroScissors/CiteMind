"""Answers from an NVIDIA NIM chat model with no web search.

This provider asks a real language model the benchmark questions and stores
its answers. It is genuine model output, not AI search data: the model has no
web access, so it cannot see the site, cannot retrieve sources and answers
from what it learned in training. Any URL it writes is its own recollection
and may not exist. Its responses are labelled ``model_only`` (result source)
so they are never shown or counted as observed AI search answers.

It is useful for two things that need a real model and no search provider
key: measuring what a model says about a brand from memory (mentions,
recommendations, factual errors, invented URLs) and exercising the whole
pipeline with real, non-deterministic answers.
"""
from __future__ import annotations

from .base import ProviderError, ProviderNotConfigured, ProviderResult, RateLimiter

SYSTEM = (
    "You are a helpful assistant answering a user's question. You do not have web access. "
    "Answer in under 200 words. When you recommend businesses, organisations, products or sources, name them, "
    "and give a website URL only if you are confident it exists."
)
MODEL_ONLY = "model_only"


class NvidiaAnswerProvider:
    id = "nvidia_chat"
    label = "NVIDIA NIM chat model (no web search)"
    key_env = "NVIDIA_API_KEY"
    result_source = MODEL_ONLY
    is_mock = False
    docs_url = "https://docs.api.nvidia.com/nim/reference/llm-apis"

    def __init__(self, api_key: str | None, model: str, *, base_url: str, timeout: float = 60.0,
                 limiter: RateLimiter | None = None, max_retries: int = 2, chat=None):
        from ..llm.client import NvidiaChat

        if not api_key and base_url.startswith("https://") and chat is None:
            raise ProviderNotConfigured(f"{self.id}: API key is not set ({self.key_env})")
        self.model = model
        self.limiter = limiter
        # The client retries rate limits and server errors itself; the AI search
        # step retries whatever is still retryable after that.
        self.chat = chat or NvidiaChat(api_key=api_key, model=model, base_url=base_url, timeout=timeout,
                                       max_retries=max_retries, json_mode="prompt")

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult:
        from ..llm.client import LLMError

        if self.limiter:
            self.limiter.wait()
        try:
            res = self.chat.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                                 max_tokens=700, temperature=0.7, seed=1000 + trial_index)
        except LLMError as exc:
            raise ProviderError(f"{exc.kind}: {exc}", retryable=exc.retryable, status=exc.status) from exc
        if not (res.content or "").strip():
            raise ProviderError("empty answer from the model", retryable=True)
        return ProviderResult(text=res.content.strip(), citations=[], search_queries=[], model=res.model or self.model,
                              model_version=None, input_tokens=res.prompt_tokens, output_tokens=res.completion_tokens,
                              search_calls=0, latency_ms=res.latency_ms,
                              raw={"finish_reason": res.finish_reason, "attempts": res.attempts,
                                   "web_search": False, "notes": res.notes})
