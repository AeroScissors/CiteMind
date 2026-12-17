"""Live smoke test for the NVIDIA NIM connection.

    python -m citemind.llm.smoke [--json-out results.json]

Reads NVIDIA_API_KEY, NVIDIA_MODEL and NVIDIA_BASE_URL from the environment
and checks, in order: authentication, model availability, a plain inference,
streaming, and structured JSON output validated against a schema. It prints
only check names, pass/fail, latency, token counts and short error text. The
key is never printed, and every message goes through redaction first.

Exit code 0 when every required check passes, 1 otherwise, 2 when no key is
set. This makes real (billable or quota-counted) requests: about four short
completions per run.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

from pydantic import BaseModel, Field

from ..config import get_settings
from ..security.redact import redact
from .client import LLMError, NvidiaChat
from .structured import generate_structured


class SmokeAnswer(BaseModel):
    city: str = Field(max_length=80)
    country: str = Field(max_length=80)
    confident: bool


def _check(name: str, fn, results: list[dict[str, Any]], required: bool = True) -> Any:
    t0 = time.monotonic()
    try:
        detail, value = fn()
        results.append({"check": name, "passed": True, "required": required,
                        "ms": int((time.monotonic() - t0) * 1000), "detail": redact(detail)})
        return value
    except LLMError as exc:
        results.append({"check": name, "passed": False, "required": required, "ms": int((time.monotonic() - t0) * 1000),
                        "detail": redact(f"{exc.kind}: {exc}")[:300]})
    except Exception as exc:  # report, never raise with request details
        results.append({"check": name, "passed": False, "required": required, "ms": int((time.monotonic() - t0) * 1000),
                        "detail": redact(f"{type(exc).__name__}: {exc}")[:300]})
    return None


def run() -> tuple[int, list[dict[str, Any]], dict[str, Any]]:
    s = get_settings()
    meta = {"model": s.nvidia_model, "base_url": s.nvidia_base_url, "key_set": bool(s.nvidia_api_key)}
    results: list[dict[str, Any]] = []
    if not s.nvidia_api_key:
        results.append({"check": "api_key_present", "passed": False, "required": True, "ms": 0,
                        "detail": "NVIDIA_API_KEY is not set in this environment"})
        return 2, results, meta
    client = NvidiaChat(api_key=s.nvidia_api_key, model=s.nvidia_model, base_url=s.nvidia_base_url,
                        timeout=s.llm_timeout_seconds, max_retries=2, concurrency=1, requests_per_minute=30,
                        json_mode=s.llm_json_mode)
    msgs = [{"role": "user", "content": "Reply with exactly the word: ready"}]

    def models():
        ids = client.list_models()
        if ids is None:
            return "GET /models is not offered here; availability is shown by the inference check", None
        if s.nvidia_model not in ids:
            raise LLMError(f"{s.nvidia_model} is not in the {len(ids)} listed models", kind="model_unavailable")
        return f"{s.nvidia_model} is listed ({len(ids)} models)", ids

    def inference():
        r = client.chat(msgs, max_tokens=16, temperature=0.01)
        if not r.content:
            raise LLMError("empty completion", kind="bad_response")
        return (f"served by {r.model}; finish {r.finish_reason}; {r.total_tokens} tokens; {r.latency_ms} ms; "
                f"{r.attempts} attempt(s)"), r

    def streaming():
        parts, last = [], {}
        for ev in client.stream(msgs, max_tokens=16, temperature=0.01):
            if "content" in ev:
                parts.append(ev["content"])
            if ev.get("done"):
                last = ev
        if not "".join(parts).strip():
            raise LLMError("stream produced no content", kind="bad_response")
        return f"{len(parts)} chunk(s); {last.get('latency_ms')} ms", None

    def structured():
        out = generate_structured(client, SmokeAnswer, task="Answer the question.",
                                  user="Which city is the Eiffel Tower in? Set confident to true if you are sure.",
                                  max_tokens=256)
        tokens = sum(r.total_tokens or 0 for r in out.results)
        if out.value.city.strip().lower() != "paris":
            raise LLMError("structured output parsed but gave an unexpected answer", kind="bad_response")
        return f"schema-valid JSON{' after one repair' if out.repaired else ''}; {tokens} tokens", out.value

    # Authentication is proven by the first call that gets a 200; a 401/403
    # from any call is reported as an auth failure.
    _check("model_listed", models, results, required=False)
    r = _check("inference", inference, results)
    auth_failed = any("auth:" in x["detail"] for x in results)
    results.insert(0, {"check": "authentication", "passed": r is not None and not auth_failed, "required": True,
                       "ms": 0, "detail": "key accepted" if r is not None and not auth_failed
                       else "key rejected" if auth_failed else "not confirmed; see the inference check"})
    if r is not None:
        _check("streaming", streaming, results, required=False)
        _check("structured_json", structured, results)
    client.close()
    ok = all(x["passed"] for x in results if x["required"])
    return (0 if ok else 1), results, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json-out", help="write results as JSON (no key, no model output)")
    a = ap.parse_args(argv)
    code, results, meta = run()
    print(f"NVIDIA NIM smoke test: model {meta['model']} at {meta['base_url']} (key set: {meta['key_set']})")
    for x in results:
        flag = "PASS" if x["passed"] else ("FAIL" if x["required"] else "WARN")
        print(f"  {flag:4} {x['check']:<16} {x['ms']:>6} ms  {x['detail']}")
    print("Result:", "all required checks passed" if code == 0 else "failed")
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump({"meta": meta, "results": results, "exit_code": code}, f, indent=2)
    return code


if __name__ == "__main__":
    sys.exit(main())
