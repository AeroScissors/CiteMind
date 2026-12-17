"""Run analysis tasks for an agent step: client selection, caching, budgets,
usage and latency tracking, and the tool-calling planner loop."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..models import LLMCall, RequestCache, utcnow
from ..security.redact import redact
from .client import ChatResult, LLMError, LLMNotConfigured, NvidiaChat
from .models import info
from .structured import SYSTEM_RULES, Structured, generate_structured, parse, schema_prompt
from .tasks import SCHEMA_VERSION

T = TypeVar("T", bound=BaseModel)
CACHE_PROVIDER = "llm"


class MockChat:
    """Deterministic stand-in, selected only by CITEMIND_LLM_PROVIDER=mock.
    Its output is labelled mock everywhere it appears."""

    provider_id = "mock"
    label = "Mock analysis model"
    is_mock = True
    model = "mock-analysis-1"


def build_client(settings: Settings, **kw: Any) -> NvidiaChat | MockChat | None:
    active = settings.llm_active
    if active == "none":
        return None
    if active == "mock":
        return MockChat()
    if not settings.nvidia_api_key and settings.nvidia_base_url.startswith("https://"):
        raise LLMNotConfigured("CITEMIND_LLM_PROVIDER is nvidia but NVIDIA_API_KEY is not set")
    return NvidiaChat(api_key=settings.nvidia_api_key, model=settings.nvidia_model, base_url=settings.nvidia_base_url,
                      timeout=settings.llm_timeout_seconds, max_retries=settings.llm_max_retries,
                      concurrency=settings.llm_max_concurrency, requests_per_minute=settings.llm_requests_per_minute,
                      json_mode=settings.llm_json_mode, **kw)


def llm_status(settings: Settings) -> dict[str, Any]:
    m = info(settings.nvidia_model)
    active = settings.llm_active
    reason = None
    if active == "none":
        reason = ("NVIDIA_API_KEY is not set" if settings.llm_provider == "auto"
                  else "CITEMIND_LLM_PROVIDER is none")
    return {"active": active, "provider_setting": settings.llm_provider, "nvidia_key_set": bool(settings.nvidia_api_key),
            "model": settings.nvidia_model, "model_known": m is not None, "model_status": m.status if m else "unlisted",
            "base_url": settings.nvidia_base_url, "json_mode": settings.llm_json_mode, "thinking": settings.llm_thinking,
            "max_output_tokens": settings.llm_max_output_tokens, "max_concurrency": settings.llm_max_concurrency,
            "requests_per_minute": settings.llm_requests_per_minute, "cache_ttl_hours": settings.llm_cache_ttl_hours,
            "reason": reason, "docs_url": m.docs_url if m else "https://docs.api.nvidia.com/nim/reference/llm-apis"}


class AnalysisRunner:
    """Bound to one step context; every call is budgeted and recorded."""

    def __init__(self, ctx: Any, client: NvidiaChat | MockChat):
        self.ctx = ctx
        self.client = client
        self.settings: Settings = ctx.settings

    @property
    def is_mock(self) -> bool:
        return self.client.is_mock

    # ------------------------------------------------------------- budgeting
    def _usage(self) -> dict[str, Any]:
        u = dict(self.ctx.run.usage or {})
        for k in ("llm_requests", "llm_tokens", "llm_cached", "llm_latency_ms", "llm_errors"):
            u.setdefault(k, 0)
        return u

    def can_spend(self) -> tuple[bool, str | None]:
        if self.is_mock:
            return True, None
        u = self._usage()
        b = self.ctx.budget
        if u["llm_requests"] >= int(b.get("max_llm_requests", self.settings.run_max_llm_requests)):
            return False, f"analysis model request limit ({b.get('max_llm_requests')}) reached"
        if u["llm_tokens"] >= int(b.get("max_llm_tokens", self.settings.run_max_llm_tokens)):
            return False, f"analysis model token limit ({b.get('max_llm_tokens')}) reached"
        return True, None

    def _record(self, task: str, *, status: str, result: ChatResult | None = None, key: str | None = None,
                error: str | None = None) -> None:
        u = self._usage()
        if status == "cached":
            u["llm_cached"] += 1
        elif not self.is_mock:
            u["llm_requests"] += result.attempts if result else 1
            if result:
                u["llm_tokens"] += result.total_tokens or 0
                u["llm_latency_ms"] += result.latency_ms
            if status == "error":
                u["llm_errors"] += 1
        self.ctx.run.usage = u
        self.ctx.db.add(LLMCall(project_id=self.ctx.project.id, run_id=self.ctx.run.id, task=task,
                                provider=self.client.provider_id, model=getattr(result, "model", None) or self.client.model,
                                status=status, attempts=result.attempts if result else 1,
                                prompt_tokens=result.prompt_tokens if result else None,
                                completion_tokens=result.completion_tokens if result else None,
                                reasoning_tokens=result.reasoning_tokens if result else None,
                                total_tokens=result.total_tokens if result else None,
                                latency_ms=result.latency_ms if result else None,
                                finish_reason=result.finish_reason if result else None, cache_key=key,
                                error=redact(error)[:1000] if error else None, notes=result.notes if result else []))
        self.ctx.db.commit()

    def _key(self, task: str, schema: type[BaseModel], user: str) -> str:
        raw = f"{self.client.provider_id}|{self.client.model}|{task}|{schema.__name__}|{SCHEMA_VERSION}|{user}"
        return hashlib.sha256(raw.encode()).hexdigest()

    # ------------------------------------------------------------- tasks
    def structured(self, task_name: str, schema: type[T], *, task: str, user: str,
                   mock: Callable[[], T], max_tokens: int | None = None) -> tuple[T, bool]:
        """Return (validated output, from_cache). Raises LLMError."""
        if self.is_mock:
            value = parse(schema, mock().model_dump_json())  # same validation path as real output
            self._record(task_name, status="ok", result=ChatResult("", self.client.model, "stop", 0, 0, None, 0, 0))
            return value, False
        key = self._key(task_name, schema, user)
        cache = self.ctx.db.get(RequestCache, key)
        if cache is not None and _aware(cache.expires_at) > utcnow():
            try:
                value = schema.model_validate(cache.response["value"])
                self._record(task_name, status="cached", key=key)
                return value, True
            except (ValidationError, KeyError, TypeError):
                pass
        ok, why = self.can_spend()
        if not ok:
            raise LLMError(why or "analysis budget reached", kind="budget")
        try:
            out: Structured[T] = generate_structured(self.client, schema, task=task, user=user,
                                                     max_tokens=max_tokens or self.settings.llm_max_output_tokens,
                                                     thinking=self.settings.llm_thinking)
        except LLMError as exc:
            spent = getattr(exc, "results", None) or [None]
            for r in spent:
                self._record(task_name, status="error", result=r, error=str(exc))
            raise
        for i, r in enumerate(out.results):
            self._record(task_name if i == 0 else f"{task_name}:repair", status="ok", result=r, key=key)
        self.ctx.db.merge(RequestCache(key=key, provider=CACHE_PROVIDER, model=self.client.model,
                                       response={"value": out.value.model_dump(), "task": task_name},
                                       expires_at=utcnow() + timedelta(hours=self.settings.llm_cache_ttl_hours)))
        self.ctx.db.commit()
        return out.value, False

    def plan_with_tools(self, schema: type[T], *, task: str, tools: dict[str, tuple[dict[str, Any], Callable[..., Any]]],
                        mock: Callable[[], T], max_rounds: int = 4) -> tuple[T, list[dict[str, Any]]]:
        """Tool-calling loop over read-only tools. Returns (plan, tool trace).

        Only the tools passed in can run, arguments are JSON-parsed and passed
        as keyword arguments, and the loop stops after ``max_rounds``. If the
        last reply is not valid JSON (or rounds run out), one more request in
        the same conversation asks for the JSON without tools. Only if that
        also fails, or the model does not support tools, is every tool's
        output given to it at once and a structured answer requested.
        """
        trace: list[dict[str, Any]] = []
        if self.is_mock:
            for name, (_, fn) in tools.items():
                trace.append({"tool": name, "arguments": {}, "ok": True})
                fn()
            value = parse(schema, mock().model_dump_json())
            self._record("plan", status="ok", result=ChatResult("", self.client.model, "stop", 0, 0, None, 0, 0))
            return value, trace
        m = info(self.client.model)
        mode = getattr(self.settings, "llm_tools", "auto")
        use_tools = mode == "on" or (mode == "auto" and m is not None and m.tools)
        if use_tools:
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": f"{SYSTEM_RULES}\nTask: {task}\nWhen you have enough evidence, "
                                              f"reply with the final JSON object. {schema_prompt(schema)}"},
                {"role": "user", "content": "Look at the evidence with the tools, then give the plan."}]
            specs = [spec for spec, _ in tools.values()]
            for _ in range(max_rounds):
                ok, why = self.can_spend()
                if not ok:
                    raise LLMError(why or "analysis budget reached", kind="budget")
                try:
                    r = self.client.chat(messages, tools=specs, max_tokens=self.settings.llm_max_output_tokens,
                                         thinking=self.settings.llm_thinking)
                except LLMError as exc:
                    self._record("plan", status="error", error=str(exc))
                    raise
                self._record("plan", status="ok", result=r)
                if not r.tool_calls:
                    try:
                        return parse(schema, r.content), trace
                    except (ValueError, ValidationError) as exc:
                        messages.append({"role": "assistant", "content": r.content or ""})
                        messages.append({"role": "user", "content": f"That reply was not valid for the schema "
                                         f"({type(exc).__name__}). Reply with only the JSON object."})
                        break
                messages.append({"role": "assistant", "content": r.content or "",
                                 "tool_calls": [{"id": tc["id"], "type": "function",
                                                 "function": {"name": tc["name"], "arguments": tc["arguments"]}}
                                                for tc in r.tool_calls]})
                for tc in r.tool_calls:
                    result, ok_call, used = _run_tool(tools, tc["name"], tc["arguments"])
                    trace.append({"tool": str(tc["name"])[:64], "arguments": used, "ok": ok_call})
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
            else:
                messages.append({"role": "user", "content": "No more tool calls. Reply now with only the final "
                                                            "JSON object."})
            # One more request in the same conversation, without tools and in
            # JSON mode, before falling back to sending all evidence again.
            ok, why = self.can_spend()
            if not ok:
                raise LLMError(why or "analysis budget reached", kind="budget")
            try:
                r = self.client.chat(messages, json_object=True, max_tokens=self.settings.llm_max_output_tokens,
                                     thinking=self.settings.llm_thinking)
                self._record("plan:final", status="ok", result=r)
                return parse(schema, r.content), trace
            except LLMError as exc:
                if exc.kind in {"auth", "budget", "model_unavailable"}:
                    self._record("plan:final", status="error", error=str(exc))
                    raise
                self._record("plan:final", status="error", error=str(exc))
            except (ValueError, ValidationError):
                pass
        # Fallback: give every tool's output at once and ask for the JSON.
        evidence = {name: _call_quietly(fn) for name, (_, fn) in tools.items()}
        trace.append({"tool": "all_tools_inline", "arguments": {}, "ok": True})
        value, _ = self.structured("plan", schema, task=task, user="Evidence: " + json.dumps(evidence)[:30000],
                                   mock=mock)
        return value, trace


def _run_tool(tools: dict[str, tuple[dict[str, Any], Callable[..., Any]]], name: str,
              arguments: str) -> tuple[str, bool, dict[str, Any]]:
    """Run one allowlisted read-only tool. Only declared arguments are passed,
    and an argument with an enum must use one of its values."""
    if name not in tools:
        return json.dumps({"error": f"unknown tool {name!r}"}), False, {}
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return json.dumps({"error": "arguments must be a JSON object"}), False, {}
    spec, fn = tools[name]
    props = (spec.get("function", {}).get("parameters", {}) or {}).get("properties", {})
    args = {k: v for k, v in args.items() if k in props and ("enum" not in props[k] or v in props[k]["enum"])}
    try:
        return json.dumps(fn(**args), default=str)[:8000], True, args
    except Exception as exc:  # a tool failure is reported to the model, not raised
        return json.dumps({"error": type(exc).__name__}), False, args


def _call_quietly(fn: Callable[..., Any]) -> Any:
    try:
        return fn()
    except Exception as exc:
        return {"error": type(exc).__name__}


def _aware(dt):
    from datetime import timezone

    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
