"""OpenAI-compatible chat client for NVIDIA NIM.

Request and response shapes follow NVIDIA's API reference for
``POST /v1/chat/completions`` (checked 2026-12-17):

* Bearer authentication, ``Authorization: Bearer $NVIDIA_API_KEY``.
* ``stream`` defaults to true on the hosted endpoint, so it is always sent.
* ``temperature`` must be greater than 0 and at most 1 on the hosted
  endpoint, so values are clamped into that range.
* Thinking is on by default and is switched with
  ``chat_template_kwargs.enable_thinking``. Reasoning text comes back as
  ``message.reasoning_content`` (hosted) or ``message.reasoning`` (self-hosted
  NIM with the reasoning parser); it is kept apart from the answer.
* ``usage`` has ``prompt_tokens``, ``completion_tokens`` and ``total_tokens``,
  with reasoning tokens under ``completion_tokens_details.reasoning_tokens``.
* 202 means the result is still pending (``NVCF-REQID`` header); CiteMind
  does not poll for it and reports a clear error instead of re-sending.

The API key lives only in this object and in request headers. It is never
logged, returned, cached or included in errors.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..providers.base import RateLimiter
from ..security.redact import redact
from .models import output_cap

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
_THINK = re.compile(r"<think>.*?</think>\s*", re.S | re.I)


class LLMError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False, kind: str = "error"):
        super().__init__(redact(message))
        self.status = status
        self.retryable = retryable
        self.kind = kind


class LLMNotConfigured(LLMError):
    def __init__(self, message: str):
        super().__init__(message, kind="not_configured")


@dataclass
class ChatResult:
    content: str
    model: str
    finish_reason: str | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int = 0
    attempts: int = 1
    reasoning: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    request_id: str | None = None
    notes: list[str] = field(default_factory=list)

    def usage(self) -> dict[str, Any]:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "reasoning_tokens": self.reasoning_tokens, "total_tokens": self.total_tokens}


_SEMAPHORES: dict[str, threading.BoundedSemaphore] = {}
_LIMITERS: dict[str, RateLimiter] = {}
_LOCK = threading.Lock()


def _shared(base_url: str, concurrency: int, per_minute: int) -> tuple[threading.BoundedSemaphore, RateLimiter]:
    with _LOCK:
        sem = _SEMAPHORES.setdefault(f"{base_url}|{concurrency}", threading.BoundedSemaphore(max(concurrency, 1)))
        lim = _LIMITERS.setdefault(f"{base_url}|{per_minute}", RateLimiter(per_minute))
    return sem, lim


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("retry-after")
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        return None


def _error_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return redact(resp.text[:300])
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return redact(str(err.get("message") or err)[:300])
        return redact(str(body.get("detail") or body.get("title") or err or body)[:300])
    return redact(str(body)[:300])


class NvidiaChat:
    """Chat client for NVIDIA NIM (hosted or self-hosted) and other
    OpenAI-compatible servers."""

    provider_id = "nvidia"
    label = "NVIDIA NIM"
    is_mock = False

    def __init__(self, *, api_key: str | None, model: str, base_url: str, timeout: float = 120.0,
                 max_retries: int = 3, concurrency: int = 4, requests_per_minute: int = 30,
                 json_mode: str = "json_object", backoff_base: float = 1.0, backoff_cap: float = 30.0,
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        if not api_key and base_url.startswith("https://"):
            raise LLMNotConfigured("NVIDIA_API_KEY is not set")
        self._key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.json_mode = json_mode
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self._sleep = sleep
        self._sem, self._limiter = _shared(self.base_url, concurrency, requests_per_minute)
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=min(timeout, 15.0)), transport=transport,
                                    follow_redirects=False)

    def __repr__(self) -> str:  # never show the key
        return f"NvidiaChat(model={self.model!r}, base_url={self.base_url!r})"

    # ------------------------------------------------------------------ helpers
    def _headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._key:
            h["Authorization"] = f"Bearer {self._key}"
        return h

    def _body(self, messages: list[dict[str, Any]], *, max_tokens: int, temperature: float, json_object: bool,
              thinking: bool, tools: list[dict[str, Any]] | None, tool_choice: Any, seed: int | None,
              stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": output_cap(self.model, max(1, max_tokens)),
            "temperature": min(1.0, max(0.01, temperature)),
            "stream": stream,
            "chat_template_kwargs": {"enable_thinking": thinking},
        }
        if seed is not None:
            body["seed"] = seed
        if json_object and self.json_mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        return body

    def _backoff(self, attempt: int, resp: httpx.Response | None) -> float:
        ra = _retry_after(resp) if resp is not None else None
        if ra is not None:
            return min(ra, 60.0)
        return min(self.backoff_cap, self.backoff_base * (2 ** (attempt - 1))) * (0.5 + random.random() / 2)

    def _post(self, path: str, body: dict[str, Any]) -> tuple[httpx.Response, int, list[str]]:
        """POST with retries, backoff, rate limiting and a concurrency cap."""
        notes: list[str] = []
        attempt = 0
        while True:
            attempt += 1
            self._limiter.wait()
            try:
                with self._sem:
                    resp = self._client.post(f"{self.base_url}{path}", headers=self._headers(), json=body)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt <= self.max_retries:
                    notes.append(f"attempt {attempt}: {type(exc).__name__}")
                    self._sleep(self._backoff(attempt, None))
                    continue
                kind = "timeout" if isinstance(exc, httpx.TimeoutException) else "network"
                raise LLMError(f"NVIDIA request failed after {attempt} attempt(s): {type(exc).__name__}",
                               retryable=True, kind=kind) from None
            if resp.status_code == 200:
                return resp, attempt, notes
            if resp.status_code == 202:
                req = resp.headers.get("nvcf-reqid", "unknown")
                raise LLMError(f"NVIDIA queued the request (202, request id {req}); pending results are not polled",
                               status=202, kind="pending")
            detail = _error_detail(resp)
            if resp.status_code in (400, 422) and "response_format" in body and "response_format" in detail.lower():
                # Some deployments reject response_format; fall back to
                # instruction-only JSON (output is still schema-validated).
                body = {k: v for k, v in body.items() if k != "response_format"}
                notes.append("response_format rejected; retried without it")
                attempt -= 1
                continue
            if resp.status_code in RETRYABLE_STATUS and attempt <= self.max_retries:
                notes.append(f"attempt {attempt}: HTTP {resp.status_code}")
                self._sleep(self._backoff(attempt, resp))
                continue
            if resp.status_code in (401, 403):
                raise LLMError(f"NVIDIA rejected the API key (HTTP {resp.status_code})", status=resp.status_code,
                               kind="auth")
            if resp.status_code == 404:
                raise LLMError(f"NVIDIA does not offer model {self.model!r} at this endpoint (HTTP 404): {detail}",
                               status=404, kind="model_unavailable")
            if resp.status_code == 429:
                raise LLMError(f"NVIDIA rate limit reached after {attempt} attempt(s)", status=429, retryable=True,
                               kind="rate_limited")
            raise LLMError(f"NVIDIA returned HTTP {resp.status_code}: {detail}", status=resp.status_code,
                           retryable=resp.status_code in RETRYABLE_STATUS, kind="http")

    # ------------------------------------------------------------------ API
    def chat(self, messages: list[dict[str, Any]], *, max_tokens: int = 2048, temperature: float = 0.2,
             json_object: bool = False, thinking: bool = False, tools: list[dict[str, Any]] | None = None,
             tool_choice: Any = None, seed: int | None = 42) -> ChatResult:
        body = self._body(messages, max_tokens=max_tokens, temperature=temperature, json_object=json_object,
                          thinking=thinking, tools=tools, tool_choice=tool_choice, seed=seed, stream=False)
        t0 = time.monotonic()
        resp, attempts, notes = self._post("/chat/completions", body)
        latency = int((time.monotonic() - t0) * 1000)
        try:
            data = resp.json()
        except ValueError:
            raise LLMError("NVIDIA returned a response that is not JSON", kind="bad_response") from None
        return self._parse(data, latency, attempts, notes, resp.headers.get("nvcf-reqid"))

    def _parse(self, data: dict[str, Any], latency: int, attempts: int, notes: list[str],
               request_id: str | None) -> ChatResult:
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("NVIDIA response has no choices", kind="bad_response")
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or msg.get("reasoning")
        if "<think>" in content.lower():
            content = _THINK.sub("", content)
        if "</think>" in content:
            # Reasoning without its opening tag (server without a reasoning parser).
            content = content.split("</think>", 1)[1]
        usage = data.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        tool_calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            tool_calls.append({"id": tc.get("id"), "name": fn.get("name"), "arguments": fn.get("arguments") or "{}"})
        return ChatResult(content=content.strip(), model=data.get("model") or self.model,
                          finish_reason=choices[0].get("finish_reason"), prompt_tokens=usage.get("prompt_tokens"),
                          completion_tokens=usage.get("completion_tokens"),
                          reasoning_tokens=details.get("reasoning_tokens"), total_tokens=usage.get("total_tokens"),
                          latency_ms=latency, attempts=attempts, reasoning=reasoning, tool_calls=tool_calls,
                          request_id=request_id, notes=notes)

    def stream(self, messages: list[dict[str, Any]], *, max_tokens: int = 2048, temperature: float = 0.2,
               thinking: bool = False) -> Iterator[dict[str, Any]]:
        """Yield ``{"content": str}`` / ``{"reasoning": str}`` deltas, then a
        final ``{"done": True, "usage": {...}, "latency_ms": int,
        "first_token_ms": int | None, "chunks": int, "attempts": int}``.

        Retries (with backoff) only before the first delta arrives, so text
        already yielded is never repeated. Usage is requested with
        ``stream_options.include_usage``; if the server rejects that field the
        request is sent again without it."""
        body = self._body(messages, max_tokens=max_tokens, temperature=temperature, json_object=False,
                          thinking=thinking, tools=None, tool_choice=None, seed=None, stream=True)
        body["stream_options"] = {"include_usage": True}
        t0 = time.monotonic()
        usage: dict[str, Any] = {}
        first: int | None = None
        chunks = 0
        attempt = 0
        while True:
            attempt += 1
            self._limiter.wait()
            try:
                with self._sem, self._client.stream("POST", f"{self.base_url}/chat/completions",
                                                    headers=self._headers(), json=body) as resp:
                    if resp.status_code != 200:
                        resp.read()
                        detail = _error_detail(resp)
                        if (resp.status_code in (400, 422) and "stream_options" in body
                                and "stream_options" in detail.lower()):
                            body.pop("stream_options")
                            attempt -= 1
                            continue
                        if resp.status_code in RETRYABLE_STATUS and attempt <= self.max_retries:
                            self._sleep(self._backoff(attempt, resp))
                            continue
                        kind = {401: "auth", 403: "auth", 404: "model_unavailable", 429: "rate_limited"}.get(
                            resp.status_code, "http")
                        raise LLMError(f"NVIDIA returned HTTP {resp.status_code}: {detail}",
                                       status=resp.status_code, retryable=resp.status_code in RETRYABLE_STATUS,
                                       kind=kind)
                    for line in resp.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            chunk = json.loads(payload)
                        except ValueError:
                            continue
                        if chunk.get("usage"):
                            usage = chunk["usage"]
                        for ch in chunk.get("choices") or []:
                            delta = ch.get("delta") or {}
                            text = delta.get("reasoning_content") or delta.get("reasoning")
                            if text:
                                yield {"reasoning": text}
                            if delta.get("content"):
                                if first is None:
                                    first = int((time.monotonic() - t0) * 1000)
                                chunks += 1
                                yield {"content": delta["content"]}
                break
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if first is None and attempt <= self.max_retries:
                    self._sleep(self._backoff(attempt, None))
                    continue
                kind = "timeout" if isinstance(exc, httpx.TimeoutException) else "network"
                raise LLMError(f"NVIDIA stream failed after {attempt} attempt(s): {type(exc).__name__}",
                               retryable=True, kind=kind) from None
        yield {"done": True, "usage": usage, "latency_ms": int((time.monotonic() - t0) * 1000),
               "first_token_ms": first, "chunks": chunks, "attempts": attempt}

    def list_models(self) -> list[str] | None:
        """Model ids from ``GET /models``, or None if the endpoint is absent."""
        self._limiter.wait()
        try:
            resp = self._client.get(f"{self.base_url}/models", headers=self._headers())
        except httpx.HTTPError as exc:
            raise LLMError(f"could not list NVIDIA models: {type(exc).__name__}", retryable=True) from None
        if resp.status_code in (401, 403):
            raise LLMError(f"NVIDIA rejected the API key (HTTP {resp.status_code})", status=resp.status_code, kind="auth")
        if resp.status_code != 200:
            return None
        try:
            return [m.get("id") for m in resp.json().get("data", []) if isinstance(m, dict)]
        except ValueError:
            return None

    def close(self) -> None:
        self._client.close()
