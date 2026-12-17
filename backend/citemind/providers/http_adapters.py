"""Real AI search adapters, built from each vendor's official documentation.

Checked on 2026-12-17:
- OpenAI Responses API web search:
  https://developers.openai.com/api/docs/guides/tools-web-search
- Gemini grounding with Google Search:
  https://ai.google.dev/gemini-api/docs/generate-content/google-search
- Perplexity Agent API web search (Sonar chat completions ended 2026-09-27):
  https://docs.perplexity.ai/docs/agent-api/tools/web-search

Model ids are configurable; the defaults are the ones used in those docs.
"""
from __future__ import annotations

import re
import time
from typing import Any

import httpx

from .base import (
    ProviderCitation,
    ProviderError,
    ProviderNotConfigured,
    ProviderResult,
    RateLimiter,
    claim_for_span,
)

_URL = re.compile(r"https?://[^\s)\]>\"'`]+")


def _post(client: httpx.Client, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> dict[str, Any]:
    try:
        resp = client.post(url, headers=headers, json=json)
    except httpx.HTTPError as exc:
        raise ProviderError(f"network error: {type(exc).__name__}", retryable=True) from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise ProviderError(f"HTTP {resp.status_code}", retryable=True, status=resp.status_code)
    if resp.status_code >= 400:
        # Error bodies can echo request details; keep only the vendor's message.
        try:
            msg = resp.json().get("error", {})
            msg = msg.get("message") if isinstance(msg, dict) else str(msg)
        except Exception:
            msg = ""
        raise ProviderError(f"HTTP {resp.status_code}: {str(msg)[:300]}", status=resp.status_code)
    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderError("response was not JSON", retryable=True) from exc
    if not isinstance(data, dict):
        raise ProviderError(f"response was JSON but not an object ({type(data).__name__})", retryable=True)
    return data


def _require_answer(res: ProviderResult, data: dict[str, Any]) -> ProviderResult:
    """An answer with no text is a failed request, not an answer that leaves
    the brand out: storing it would lower every visibility metric."""
    if (res.text or "").strip():
        return res
    status = data.get("status")
    why = data.get("incomplete_details") or data.get("error") or data.get("promptFeedback") or status
    reason = f" ({str(why)[:120]})" if why else ""
    # A response the vendor marked incomplete or blocked will not change on retry.
    retryable = status not in ("incomplete", "failed") and not data.get("promptFeedback")
    raise ProviderError(f"response contained no answer text{reason}", retryable=retryable)


class _Base:
    result_source = "api"
    is_mock = False

    def __init__(self, api_key: str | None, model: str, *, timeout: float = 60.0,
                 client: httpx.Client | None = None, limiter: RateLimiter | None = None):
        if not api_key:
            raise ProviderNotConfigured(f"{self.id}: API key is not set ({self.key_env})")
        self._key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=timeout)
        self.limiter = limiter

    def _timed(self, fn):
        if self.limiter:
            self.limiter.wait()
        start = time.monotonic()
        data = fn()
        return data, int((time.monotonic() - start) * 1000)


class OpenAIProvider(_Base):
    id = "openai"
    label = "OpenAI (Responses API + web_search)"
    key_env = "OPENAI_API_KEY"
    docs_url = "https://developers.openai.com/api/docs/guides/tools-web-search"
    endpoint = "https://api.openai.com/v1/responses"

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult:
        body = {
            "model": self.model,
            "tools": [{"type": "web_search"}],
            "include": ["web_search_call.action.sources"],
            "input": prompt,
        }
        data, ms = self._timed(lambda: _post(
            self.client, self.endpoint,
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}, json=body))
        return _require_answer(parse_openai(data, ms), data)


def parse_openai(data: dict[str, Any], latency_ms: int | None = None) -> ProviderResult:
    text_parts: list[str] = []
    cites: list[ProviderCitation] = []
    queries: list[str] = []
    sources: list[ProviderCitation] = []
    searches = 0
    offset = 0
    for item in data.get("output") or []:
        if item.get("type") == "web_search_call":
            searches += 1
            action = item.get("action") or {}
            if action.get("query"):
                queries.append(action["query"])
            queries.extend(q for q in action.get("queries") or [] if isinstance(q, str))
            for s in action.get("sources") or []:
                if isinstance(s, dict) and s.get("url"):
                    sources.append(ProviderCitation(s["url"], s.get("title"), origin="provider_source"))
        elif item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") != "output_text":
                    continue
                t = c.get("text") or ""
                for a in c.get("annotations") or []:
                    if a.get("type") == "url_citation" and a.get("url"):
                        s, e = a.get("start_index"), a.get("end_index")
                        cites.append(ProviderCitation(
                            a["url"], a.get("title"),
                            None if s is None else s + offset, None if e is None else e + offset,
                        ))
                text_parts.append(t)
                offset += len(t) + 1
    text = "\n".join(text_parts)
    for c in cites:
        c.claim_text = claim_for_span(text, c.start_index, c.end_index)
    cited = {c.url for c in cites}
    cites.extend(s for s in sources if s.url not in cited)
    usage = data.get("usage") or {}
    return ProviderResult(
        text=text, citations=cites, search_queries=list(dict.fromkeys(queries)),
        model=data.get("model") or "", model_version=data.get("model"),
        input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
        search_calls=searches or None, latency_ms=latency_ms, raw=data,
    )


class GeminiProvider(_Base):
    id = "gemini"
    label = "Google Gemini (generateContent + google_search grounding)"
    key_env = "GEMINI_API_KEY"
    docs_url = "https://ai.google.dev/gemini-api/docs/generate-content/google-search"

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}
        data, ms = self._timed(lambda: _post(
            self.client, url, headers={"x-goog-api-key": self._key, "Content-Type": "application/json"}, json=body))
        res = parse_gemini(data, self.model, ms)
        finish = ((data.get("candidates") or [{}])[0] or {}).get("finishReason")
        meta = data if finish in (None, "STOP") else {**data, "status": "incomplete", "incomplete_details": finish}
        return _require_answer(res, meta)


def parse_gemini(data: dict[str, Any], model: str, latency_ms: int | None = None) -> ProviderResult:
    cands = data.get("candidates") or []
    if not cands:
        raise ProviderError("no candidates in response")
    cand = cands[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [] if isinstance(p, dict))
    gm = cand.get("groundingMetadata") or {}
    chunks = gm.get("groundingChunks") or []
    cites: list[ProviderCitation] = []
    used: set[int] = set()
    for sup in gm.get("groundingSupports") or []:
        seg = sup.get("segment") or {}
        for idx in sup.get("groundingChunkIndices") or []:
            if isinstance(idx, int) and 0 <= idx < len(chunks):
                web = (chunks[idx] or {}).get("web") or {}
                if web.get("uri"):
                    used.add(idx)
                    cites.append(ProviderCitation(
                        web["uri"], web.get("title"), seg.get("startIndex"), seg.get("endIndex"),
                        claim_text=seg.get("text")))
    for i, ch in enumerate(chunks):
        web = (ch or {}).get("web") or {}
        if i not in used and web.get("uri"):
            cites.append(ProviderCitation(web["uri"], web.get("title"), origin="provider_source"))
    usage = data.get("usageMetadata") or {}
    queries = [q for q in gm.get("webSearchQueries") or [] if isinstance(q, str)]
    return ProviderResult(
        text=text, citations=cites, search_queries=queries, model=model,
        model_version=data.get("modelVersion"), input_tokens=usage.get("promptTokenCount"),
        output_tokens=usage.get("candidatesTokenCount"), search_calls=len(queries) or None,
        latency_ms=latency_ms, raw=data,
    )


class PerplexityProvider(_Base):
    id = "perplexity"
    label = "Perplexity (Agent API + web_search)"
    key_env = "PERPLEXITY_API_KEY"
    docs_url = "https://docs.perplexity.ai/docs/agent-api/tools/web-search"
    endpoint = "https://api.perplexity.ai/v1/agent"

    def search(self, prompt: str, *, trial_index: int = 0) -> ProviderResult:
        body = {
            "model": self.model,
            "input": prompt,
            "tools": [{"type": "web_search"}],
            "instructions": "Cite sources with bracketed numbers like [1] that match the search result ids.",
        }
        data, ms = self._timed(lambda: _post(
            self.client, self.endpoint,
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}, json=body))
        return _require_answer(parse_perplexity(data, self.model, ms), data)


_MARKER = re.compile(r"\[(\d{1,3})\]")


def parse_perplexity(data: dict[str, Any], model: str, latency_ms: int | None = None) -> ProviderResult:
    results: list[dict[str, Any]] = []
    queries: list[str] = []
    text_parts: list[str] = []
    searches = 0
    for item in data.get("output") or []:
        if item.get("type") == "search_results":
            searches += 1
            results.extend(r for r in item.get("results") or [] if isinstance(r, dict))
            queries.extend(q for q in item.get("queries") or [] if isinstance(q, str))
        elif item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    text_parts.append(c.get("text") or "")
    # The docs' examples also show a top-level ``results`` array.
    if not results and isinstance(data.get("results"), list):
        results = [r for r in data["results"] if isinstance(r, dict)]
    text = "\n".join(text_parts) or data.get("output_text") or ""
    by_id: dict[str, dict[str, Any]] = {}
    for pos, r in enumerate(results, start=1):
        rid = str(r.get("id", pos))
        by_id[rid] = r
    cites: list[ProviderCitation] = []
    used: set[str] = set()
    for m in _MARKER.finditer(text):
        r = by_id.get(m.group(1))
        if r and r.get("url"):
            used.add(m.group(1))
            cites.append(ProviderCitation(r["url"], r.get("title"), m.start(), m.end(),
                                          claim_text=claim_for_span(text, m.start(), m.end())))
    for rid, r in by_id.items():
        if rid not in used and r.get("url"):
            cites.append(ProviderCitation(r["url"], r.get("title"), origin="provider_source"))
    usage = data.get("usage") or {}
    tool = ((usage.get("tool_calls_details") or {}).get("search_web") or {}).get("invocation")
    return ProviderResult(
        text=text, citations=cites, search_queries=list(dict.fromkeys(queries)), model=model,
        model_version=data.get("model"), input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"), search_calls=tool if isinstance(tool, int) else (searches or None),
        latency_ms=latency_ms, raw=data,
    )


def extract_text_urls(text: str) -> list[str]:
    # Markdown emphasis and closing brackets often touch a URL in model text
    # ("*Rust: https://foundation.rust-lang.org/*"); they are not part of it.
    return [u.rstrip(".,;:*_)]'\"!?`") for u in _URL.findall(text or "")]
