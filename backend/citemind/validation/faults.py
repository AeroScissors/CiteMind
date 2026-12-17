"""Live failure tests against real endpoints.

Usage (inside the manual GitHub workflow)::

    python -m citemind.validation.faults --json-out faults.json

Checks, each against the real service:

* OpenAI, Gemini and Perplexity reject an invalid key, and CiteMind reports
  that as a non-retryable authentication error without echoing the key.
  These requests carry a made-up key, so they cannot be billed to anyone.
* NVIDIA rejects an invalid key (auth) and an unknown model (404), and both
  are classified correctly.
* A request with a very short timeout is reported as a retryable timeout.
* A short burst of small concurrent NVIDIA requests, with CiteMind's own
  pacing switched off, to see whether NVIDIA rate-limits and whether the
  client's retries recover. The burst is bounded (``--burst``, default 40).
* A partial audit of one real site: answers from ``nvidia_chat`` plus an
  OpenAI provider with an invalid key, and an analysis model that does not
  exist. The run must still finish, record each failed request, label its
  answers by what it really holds, and skip or fail model analysis cleanly.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..llm.client import LLMError, NvidiaChat
from ..providers.base import ProviderError
from ..providers.http_adapters import GeminiProvider, OpenAIProvider, PerplexityProvider
from ..security.redact import redact

FAKE_KEYS = {"openai": "sk-citemind-invalid-test-key-000000000000", "gemini": "AIzaCiteMindInvalidTestKey00000000000",
             "perplexity": "pplx-citemind-invalid-test-key-0000000000"}
TINY = [{"role": "user", "content": "Reply with the single word: ready"}]


class Results:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, passed: bool, detail: str, ms: int = 0, **data: Any) -> None:
        self.items.append({"check": name, "passed": bool(passed), "ms": ms, "detail": redact(detail)[:500], **data})
        print(("PASS " if passed else "FAIL ") + name + ": " + redact(detail)[:200], flush=True)


def invalid_key_probes(r: Results, settings) -> None:
    for pid, cls, model in (("openai", OpenAIProvider, settings.openai_model),
                            ("gemini", GeminiProvider, settings.gemini_model),
                            ("perplexity", PerplexityProvider, settings.perplexity_model)):
        key = FAKE_KEYS[pid]
        t0 = time.monotonic()
        try:
            cls(key, model, timeout=20).search("ping")
            r.add(f"{pid}_invalid_key", False, "request with an invalid key was accepted")
        except ProviderError as exc:
            ms = int((time.monotonic() - t0) * 1000)
            msg = str(exc)
            ok = exc.status in (400, 401, 403) and not exc.retryable and key not in msg
            r.add(f"{pid}_invalid_key", ok, f"HTTP {exc.status}, retryable={exc.retryable}: {msg}", ms,
                  status=exc.status)


def nvidia_errors(r: Results, settings) -> None:
    base = settings.nvidia_base_url
    bad = "nvapi-citemind-invalid-test-key-00000000000000000000"
    t0 = time.monotonic()
    try:
        NvidiaChat(api_key=bad, model=settings.nvidia_model, base_url=base, max_retries=0,
                   requests_per_minute=600).chat(TINY, max_tokens=8)
        r.add("nvidia_invalid_key", False, "accepted")
    except LLMError as exc:
        r.add("nvidia_invalid_key", exc.kind == "auth" and bad not in str(exc), f"{exc.kind} HTTP {exc.status}: {exc}",
              int((time.monotonic() - t0) * 1000), status=exc.status)
    t0 = time.monotonic()
    try:
        NvidiaChat(api_key=settings.nvidia_api_key, model="nvidia/citemind-no-such-model", base_url=base,
                   max_retries=0, requests_per_minute=600).chat(TINY, max_tokens=8)
        r.add("nvidia_unknown_model", False, "accepted")
    except LLMError as exc:
        r.add("nvidia_unknown_model", exc.kind == "model_unavailable", f"{exc.kind} HTTP {exc.status}: {exc}",
              int((time.monotonic() - t0) * 1000), status=exc.status)
    t0 = time.monotonic()
    try:
        NvidiaChat(api_key=settings.nvidia_api_key, model=settings.nvidia_model, base_url=base, timeout=0.05,
                   max_retries=1, requests_per_minute=600, backoff_base=0.2).chat(TINY, max_tokens=8)
        r.add("nvidia_timeout", False, "a 50 ms timeout did not trigger (answer came back in time)")
    except LLMError as exc:
        r.add("nvidia_timeout", exc.kind in ("timeout", "network") and exc.retryable,
              f"{exc.kind}, retryable={exc.retryable}: {exc}", int((time.monotonic() - t0) * 1000))


def burst(r: Results, settings, n: int, workers: int, *, paced: bool) -> None:
    """Fire n tiny requests from several threads.

    Unpaced: CiteMind's per-minute limiter is effectively switched off (pacing
    is shared per base URL and rate, so this rate gets its own limiter) to
    provoke HTTP 429. The check passes when every request that still fails
    after retries is classified as a retryable rate limit, never as another
    error, and none crashes. How many succeed is measured, not required.

    Paced: CiteMind's default limits (requests per minute, concurrency,
    retries). The check passes when every request succeeds.
    """
    if paced:
        name = "nvidia_burst_paced"
        chat = NvidiaChat(api_key=settings.nvidia_api_key, model=settings.nvidia_model,
                          base_url=settings.nvidia_base_url, max_retries=settings.llm_max_retries,
                          concurrency=settings.llm_max_concurrency,
                          requests_per_minute=settings.llm_requests_per_minute)
    else:
        name = "nvidia_burst_unpaced"
        chat = NvidiaChat(api_key=settings.nvidia_api_key, model=settings.nvidia_model,
                          base_url=settings.nvidia_base_url, max_retries=4,
                          concurrency=workers, requests_per_minute=100_000, backoff_base=1.0, backoff_cap=20.0)

    def one(i: int) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            res = chat.chat(TINY, max_tokens=8, temperature=0.0, seed=i)
            return {"ok": True, "attempts": res.attempts, "notes": res.notes, "ms": int((time.monotonic() - t0) * 1000)}
        except LLMError as exc:
            return {"ok": False, "kind": exc.kind, "status": exc.status, "retryable": exc.retryable,
                    "ms": int((time.monotonic() - t0) * 1000)}
        except Exception as exc:  # noqa: BLE001 - an unclassified error is a failed check
            return {"ok": False, "kind": f"unclassified {type(exc).__name__}", "status": None, "retryable": None,
                    "ms": int((time.monotonic() - t0) * 1000)}

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        out = list(ex.map(one, range(n)))
    wall = int((time.monotonic() - t0) * 1000)
    ok = [o for o in out if o["ok"]]
    bad = [o for o in out if not o["ok"]]
    retried = [o for o in ok if o["attempts"] > 1]
    throttled = sum(1 for o in ok for note in o["notes"] if "429" in note) + sum(
        1 for o in bad if o.get("status") == 429)
    lat = sorted(o["ms"] for o in ok)
    detail = (f"{len(ok)}/{n} succeeded in {wall} ms with {workers} at a time; {len(retried)} needed a retry; "
              f"{throttled} HTTP 429 response(s) seen; failures: {[(o.get('kind'), o.get('status')) for o in bad]}")
    if paced:
        passed = len(ok) == n
    else:
        passed = all(o.get("kind") == "rate_limited" and o.get("retryable") for o in bad)
    r.add(name, passed, detail, wall, requests=n, workers=workers, succeeded=len(ok), failed=len(bad),
          retried=len(retried), http_429=throttled,
          failure_kinds=dict(Counter(o.get("kind") for o in bad)),
          latency_ms={"median": lat[len(lat) // 2] if lat else None, "max": lat[-1] if lat else None})


def partial_audit(r: Results, settings, site_id: str) -> dict[str, Any]:
    from ..api.serializers import run as run_json
    from ..db import SessionLocal
    from ..models import AgentRun, AIResponse, Analysis
    from ..orchestrator.engine import create_run, execute_run
    from .realsites import load_ground_truth, make_project

    site = next(s for s in load_ground_truth()["sites"] if s["id"] == site_id)
    s2 = settings.model_copy(update={"openai_api_key": FAKE_KEYS["openai"], "llm_provider": "nvidia",
                                     "nvidia_model": "nvidia/citemind-no-such-model",
                                     "nvidia_answer_model": settings.nvidia_answer_model or settings.nvidia_model})
    with SessionLocal() as db:
        p = make_project(db, site)
        p.name = f"{site['brand']} (fault test)"  # kept apart from the real-site validation projects
        db.commit()
        run = create_run(db, p, "audit", settings=s2, providers=["nvidia_chat", "openai"],
                         budget_overrides={"crawl_max_pages": 4, "crawl_max_depth": 1, "max_prompts": 3,
                                           "trials_per_prompt": 1, "max_ai_requests": 6, "max_retries": 1})
        rid = run.id
    t0 = time.monotonic()
    status = execute_run(rid, settings=s2)
    ms = int((time.monotonic() - t0) * 1000)
    with SessionLocal() as db:
        run = db.get(AgentRun, rid)
        rows = db.query(AIResponse).filter(AIResponse.run_id == rid).all()
        an = db.query(Analysis).filter(Analysis.run_id == rid).all()
        j = run_json(run, with_steps=False)
        failed = [x for x in rows if x.error]
        good = [x for x in rows if not x.error]
        summary = {"status": status, "answers_ok": len(good), "answers_failed": len(failed),
                   "failed_providers": sorted({x.provider for x in failed}),
                   "failure_samples": [redact(x.error or "")[:160] for x in failed[:2]],
                   "answers_origin": j["answers_origin"], "answers_by_origin": (run.usage or {}).get("answers_by_origin"),
                   "analyses": {a.kind: a.status for a in an}, "analysis_errors": sorted({(a.error or "")[:120] for a in an
                                                                                          if a.error})}
        ok = (status == "succeeded" and good and failed and {x.provider for x in failed} == {"openai"}
              and all(FAKE_KEYS["openai"] not in (x.error or "") for x in failed)
              and j["answers_origin"] == "model_only" and all(a.status in ("failed", "skipped") for a in an))
        r.add("partial_audit", bool(ok), json.dumps(summary)[:480], ms, summary=summary)
        return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--burst", type=int, default=40)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--paced-burst", type=int, default=20, help="requests in the burst under CiteMind's default limits")
    ap.add_argument("--site", default="sqlite")
    args = ap.parse_args(argv)
    settings = get_settings()
    if not settings.nvidia_api_key:
        print("NVIDIA_API_KEY is not set", file=sys.stderr)
        return 2
    r = Results()
    for name, fn in (("invalid keys", lambda: invalid_key_probes(r, settings)),
                     ("nvidia errors", lambda: nvidia_errors(r, settings)),
                     ("burst unpaced", lambda: burst(r, settings, args.burst, args.workers, paced=False)),
                     ("burst paced", lambda: burst(r, settings, args.paced_burst, args.workers, paced=True)),
                     ("partial audit", lambda: partial_audit(r, settings, args.site))):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - a crash in one check is a result
            r.add(name.replace(" ", "_") + "_crashed", False, f"{type(exc).__name__}: {exc}")
    Path(args.json_out).write_text(json.dumps({"results": r.items}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
