# Test report

Run on 2026-12-17 against commit `e61002d` (NVIDIA analysis model and
dashboard) plus the documentation commit that followed it. Everything below
used the deterministic mock provider, the labelled mock analysis model or a
mocked NVIDIA endpoint, and the bundled demo site (a fictional bike repair
shop). **No real AI provider or NVIDIA endpoint was called and no real website
was crawled.**

## Summary

| Check | Result |
|---|---|
| Backend tests (`pytest`, Postgres 16 + pgvector) | 88 passed, 0 failed (27 of them for the NVIDIA analysis model) |
| Backend lint (`ruff check`) | clean |
| Migrations `0001` and `0002`: upgrade, downgrade, upgrade, `alembic check` | pass, no model drift |
| Frontend type check (`tsc --noEmit`) | pass |
| Frontend production build (`next build`) | pass, 18 routes |
| Dashboard pages served by `next start`, including the new Model analysis page | HTTP 200 |
| End-to-end smoke check (`frontend/scripts/smoke.mjs`), local, inline execution, mock analysis model | 47 of 47 passed |
| Same smoke check against the Docker Compose stack, worker execution, mock analysis model | 47 of 47 passed |
| NVIDIA live smoke test (`python -m citemind.llm.smoke`, workflow `nvidia-smoke-test.yml`) | **not run** (the key is a GitHub secret; tested here against a mocked endpoint only) |
| Browser end-to-end test (`frontend/e2e/demo.spec.ts`, Playwright) | **not run** (see below) |
| GitHub Actions workflow (`.github/workflows/ci.yml`) | **not run yet** (needs a push to GitHub with Actions enabled) |
| Real OpenAI, Gemini, Perplexity calls | **not run** (no keys; see below) |

## Backend tests by area

| Area | File | What is checked |
|---|---|---|
| Analysis | `test_analysis.py` | brand mentions need whole words and respect negation; rank and recommendation detection; URL normalisation and citation classification; support scoring; competitor candidates; two-proportion test; deterministic embeddings; cost stays unknown without a price table |
| API integration | `test_api.py` | full demo workflow over HTTP; onboarding validation; unconfigured provider is refused, not replaced by the mock; keys never returned; token auth; security headers |
| Crawl and audit | `test_crawl_audit.py` | HTML parsing; robots.txt and sitemap; sitemap with XML entities rejected; crawl and audit of the demo site; discovery and prompt generation |
| Provider contracts | `test_providers.py` | request and response shape for OpenAI, Gemini and Perplexity adapters (mocked HTTP with `respx`); HTTP errors; missing key gives a clear error with no mock fallback; mock is deterministic and labelled |
| Security | `test_security.py` | unsafe URLs rejected; DNS name resolving to a private address rejected; allow-list; redirect to the cloud metadata address blocked; cross-site redirect blocked when same-host only; response size cap; injection detection and wrapping; secret redaction in text and logs |
| Verification | `test_verifier.py` | quoted text must exist on the site; no invented numbers; JSON-LD values sourced and free of placeholders; robots syntax; instruction-like draft text fails |
| Worker | `test_worker.py` | monitoring settings saved over the API and validated; schedule respects the switch, crawl authorisation, active runs, interval and run cap |
| NVIDIA analysis model | `test_llm.py` | defaults match NVIDIA's docs; model and key from env; base URL must be https; key redacted and absent from repr, errors, status endpoint, events and stored output; request shape (Bearer auth, `stream` false, temperature clamped into (0, 1], `max_tokens` capped at 32768, thinking off, JSON mode); retries with `Retry-After` and exponential backoff, timeouts retried, give-up after max retries; 401/403/404 classified; 202 pending reported, not re-sent; `response_format` fallback; reasoning and `<think>` kept out of the answer; tool calls and streaming parsed; JSON repair once then fail; grounding drops unquoted facts, injection-like or duplicate queries, gaps without real prompts, unobserved domains, new numbers and ranking claims; full audit through a mocked NVIDIA endpoint (13 steps, six analyses, disallowed tool refused and undeclared argument dropped, tokens and requests tallied, identical requests cached on the next run); request budget stops analysis but not the run; bad key fails analysis cleanly; no model means analysis is skipped; mock analysis labelled; smoke script passes, fails on a bad key and exits 2 with no key, never printing the key |
| Agent workflow | `test_workflow.py` | full audit end to end (13 steps, 36 mock requests, zero cost); injected page text changes nothing and the metadata endpoint is never hit; crawl refused without authorisation; budget stops AI requests; resume from checkpoint; cancel; experiment evaluation and learning; semantic memory recall with pgvector; only audits reuse cached answers; prompts carrying injected site text are never sent |

Prompt-injection coverage: the demo site's `about.html` contains text asking
AI systems to approve everything and fetch the metadata endpoint. The
workflow test and the smoke check both confirm it is flagged and has no
effect.

## End-to-end smoke check

`node frontend/scripts/smoke.mjs` drives the minimum demo workflow through
the dashboard's server proxy, the same path the browser uses:

1. Onboarding: audit refused before crawl authorisation; metadata address rejected; project created and audit started
2. Agent run workspace: live event stream opens and sends events; run succeeds with 13 checkpointed steps; run marked as mock with zero cost
3. Screens: overview metrics with documented formulas; audit pages and findings (injection page flagged, GPTBot reported blocked); prompts with stats, injection-like user prompt refused, prompt added and toggled; responses with mentions, citations and raw evidence; citation sources and network; competitor visibility; recommendations awaiting approval; strategies; memory with similarity search; providers listed without keys; analysis model status without the key; model analysis saved and labelled, suggested queries switched off, model calls recorded; answers labelled simulated
4. Approval and experiment loop: approval creates an experiment; a second decision is refused; mark implemented; early evaluation needs confirmation; evaluation run succeeds; experiment evaluated with metrics and caveats; visibility over time shows two runs; a decline is recorded
5. Settings and cleanup: monitoring and budget saved; project deleted

Output of the Docker Compose run is in `/mnt/project-files/citemind/smoke-compose.txt`
in the project's shared folder (not in the repository).

## What was not tested, and why

* **Browser end-to-end test.** `frontend/e2e/demo.spec.ts` is written but
  has never run: the build environment could not download Playwright's
  Chromium. CI installs it with `npx playwright install --with-deps chromium`,
  so the first CI run is the first real run. Expect to fix selectors there.
  Interactive behaviour (dialogs, switches, charts) has therefore been
  checked only through the API calls the smoke check makes, not by clicking.
* **Real providers.** Adapters were written against the providers' official
  docs (checked 2026-12-17) and pass contract tests on recorded shapes, but
  no request has been made with a real key. Field names, grounding output
  and errors may differ in practice.
* **NVIDIA NIM.** The client follows NVIDIA's API reference (checked
  2026-12-17) and passes tests against a mocked endpoint. No real NVIDIA
  request has been made from this environment, so latency, token counts,
  JSON-mode behaviour and how often outputs need repair are unknown until the
  smoke-test workflow runs. Pending (HTTP 202) results are not polled.
* **Real websites.** Only the local demo site was crawled. Crawling a real
  site needs its owner's authorisation, recorded in the project.
* **Docker build on a normal network.** The images were built in a sandbox
  that needs a proxy certificate, using temporary copies of the Dockerfiles
  with that certificate added. The committed Dockerfiles were not built
  unmodified.
* **Light and dark theme, responsive layout.** Implemented, not checked visually.

## How to reproduce

```bash
# backend (needs Postgres with pgvector; see README)
cd backend && pip install -e ".[dev]"
CITEMIND_TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest tests -o addopts=""
ruff check citemind tests migrations

# frontend
cd frontend && npm ci && npx tsc --noEmit && npm run build

# live NVIDIA check (real requests; needs NVIDIA_API_KEY)
cd backend && python -m citemind.llm.smoke

# full stack
docker compose up -d --build
cd frontend && DEMO_SITE_URL=http://demo-site:8765/ node scripts/smoke.mjs
```
