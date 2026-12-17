# Test report

Updated 2026-12-17 on `develop` (live NVIDIA pipeline figures below are for commit `c211abd`). Two kinds of run are
reported here, and they are kept apart:

* **Offline runs** use the deterministic mock answer provider, the labelled
  mock analysis model or a mocked NVIDIA endpoint, and the bundled demo site
  (a fictional bike repair shop).
* **Live NVIDIA runs** in GitHub Actions call the real NVIDIA NIM endpoint
  with the `NVIDIA_API_KEY` secret and `nvidia/nemotron-3.5-lightning-30b-a3b`.
  The AI answers being analysed in those runs still come from the mock
  provider and are labelled simulated.

**No real AI search provider (OpenAI, Gemini, Perplexity) was called with a
working key.** Nothing here is a real search ranking or retrieved citation.
Phase 2 validation on 8 real websites, with real (Model only) answers from
the NVIDIA model, is reported separately in
[VALIDATION_REPORT.md](VALIDATION_REPORT.md).

## Summary

| Check | Where | Result |
|---|---|---|
| Backend tests (`pytest`, Postgres 16 + pgvector) | local and CI | 94 passed, 0 failed (33 of them for the NVIDIA analysis model) |
| Backend lint (`ruff check`) | local and CI | clean |
| Migrations: upgrade, downgrade, upgrade, `alembic check` | local and CI | pass, no model drift |
| Frontend type check and production build | local and CI | pass, 18 routes |
| Demo workflow through the dashboard proxy (`frontend/scripts/smoke.mjs`) | local, Docker Compose and CI | 47 of 47 passed |
| Browser end-to-end test (`frontend/e2e/demo.spec.ts`, Playwright, Chromium) | CI | passed (first real run; two stale expectations fixed) |
| GitHub Actions CI (`ci.yml`: backend, frontend, end-to-end) | CI | all three jobs pass on `c211abd` |
| NVIDIA smoke test (`suite: smoke`) | Actions, live | 5 of 5 checks passed (run by the owner, then again on every full run) |
| NVIDIA live pipeline test (`suite: full`, `python -m citemind.llm.live`) | Actions, live | 19 of 19 checks passed, no warnings (run 50079802286) |
| Real-website validation (`suite: validation`, 8 sites) | Actions, live | 5 runs; all audits succeeded; details in VALIDATION_REPORT.md |
| Fault tests (`python -m citemind.validation.faults`) | Actions, live | 9 of 9 passed in every run since `3e7af0b` |
| Browser test on real audits (`frontend/e2e/realdata.spec.ts`) | Actions | see VALIDATION_REPORT.md section 1.8 |
| Model benchmark (`suite: benchmark`) | Actions, live | Lightning 30B and Super VL 120B measured on 3 sites; Ultra 550B timed out |
| Real OpenAI, Gemini, Perplexity calls | Actions, live | **only with invalid keys** (error handling); no working keys |

## Live NVIDIA pipeline test

`python -m citemind.llm.live` (also `citemind nvidia-live`) serves the
fictional demo site in-process, runs two complete audits with the real
analysis model and checks the results independently of the code that
produced them. Latest run, on `c211abd`:

| Check | Result |
|---|---|
| Full audit with the real model | run succeeded, 13 steps, analyse and report succeeded in about 40 s |
| Real model used, never the mock | all 6 analyses by `nvidia/nemotron-3.5-lightning-30b-a3b` |
| Structured outputs | all 6 schema-valid on the first try; no repair requests |
| Citation accuracy (independent re-check) | 13 quotes kept, every one found on the page it names; 1 quote the model gave was not on its page and was dropped; 6 cited sources, all observed in the answers; 6 content gaps, all tied to real prompts; 6 report priorities, all referring to real recommendations and findings |
| Numbers and ranking claims | every number in the model's text is in the data; no ranking claims |
| Data-origin labels through the API | 36 answers labelled simulated; 6 analyses labelled model analysis |
| Usage and latency tracking | 10 requests, about 14,300 tokens, latency recorded for every request |
| Read-only tool calling | 4 tool calls (metrics, findings, recommendations), then the plan as JSON |
| Run event stream (server-sent events) | 90 of 90 stored events streamed, then end |
| Cache | second identical audit reused the entity analysis; the other tasks see changed inputs and run again |
| Model-suggested prompts | 8 suggested, all saved switched off |
| Rejected key | classified as an authentication error in about 0.1 s, not retried, key not in the message |
| Unknown model | classified as model unavailable (HTTP 404) |
| Timeout | classified as a timeout after one retry |
| Live token streaming | 110-word answer in 64 pieces; first token after about 2.2 s; usage reported at the end |
| Secret exposure | the key appears nowhere in the script output or any stored table |

What the live runs found and what was changed:

1. The planner sometimes ran out of tool rounds or answered in prose, and
   then fell back to sending every tool's output again. It now asks once more
   for the JSON in the same conversation first; later runs no longer fall
   back.
2. The report check flagged numbers the model had only rounded (0.389 for
   0.3888...) and a demo page URL on 127.0.0.1 it repeated from the data.
   Numbers may now be rounded to three decimals, and an instruction-like
   match counts only when it is not copied from the data.
3. Short answers stream in one piece; longer ones stream in many. Streaming
   now asks for usage, records time to first token and chunk count, and
   retries before the first token arrives.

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
| NVIDIA analysis model | `test_llm.py` | defaults match NVIDIA's docs; model and key from env; base URL must be https; key redacted and absent from repr, errors, status endpoint, events and stored output; request shape (Bearer auth, `stream` false, temperature clamped into (0, 1], `max_tokens` capped at 32768, thinking off, JSON mode); retries with `Retry-After` and exponential backoff, timeouts retried, give-up after max retries; 401/403/404 classified; 202 pending reported, not re-sent; `response_format` fallback; reasoning and `<think>` kept out of the answer; tool calls and streaming parsed; JSON repair once then fail; grounding drops unquoted facts, injection-like or duplicate queries, gaps without real prompts, unobserved domains, new numbers and ranking claims; full audit through a mocked NVIDIA endpoint (13 steps, six analyses, disallowed tool refused and undeclared argument dropped, tokens and requests tallied, identical requests cached on the next run); request budget stops analysis but not the run; bad key fails analysis cleanly; no model means analysis is skipped; mock analysis labelled; smoke script passes, fails on a bad key and exits 2 with no key, never printing the key; streaming retries before the first token, drops an unsupported `stream_options` and classifies errors; the planner asks once more for JSON before the inline fallback; report grounding allows rounding and repeated source URLs but flags new numbers and new local addresses; the live test script passes against a well-behaved fake endpoint and refuses to run with paid answer providers |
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

* **Real providers.** Adapters were written against the providers' official
  docs (checked 2026-12-17) and pass contract tests on recorded shapes, but
  no request has been made with a real key. Field names, grounding output
  and errors may differ in practice.
* **NVIDIA NIM at scale.** Live runs cover one small fictional site. Rate
  limits are not documented by NVIDIA and were not reached; behaviour under
  heavy load, pending (HTTP 202) results, which are not polled, and the two
  future models are untested.
* **Real websites.** Covered in phase 2 (VALIDATION_REPORT.md): 8 public
  sites crawled as a public visitor, within robots.txt, 2 seconds between
  requests.
* **Docker build on a normal network.** The images were built in a sandbox
  that needs a proxy certificate, using temporary copies of the Dockerfiles
  with that certificate added. The committed Dockerfiles were not built
  unmodified.
* **Light and dark theme, responsive layout.** Measured by the real-data
  browser test (page width at 390 px, theme switching); screenshots are in
  the run artifacts, which were not inspected by eye.

## How to reproduce

```bash
# backend (needs Postgres with pgvector; see README)
cd backend && pip install -e ".[dev]"
CITEMIND_TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest tests -o addopts=""
ruff check citemind tests migrations

# frontend
cd frontend && npm ci && npx tsc --noEmit && npm run build

# live NVIDIA checks (real requests; need NVIDIA_API_KEY)
cd backend && python -m citemind.llm.smoke
# full live pipeline (also needs the database and CITEMIND_PROVIDERS=mock)
cd backend && CITEMIND_PROVIDERS=mock python -m citemind.llm.live
# or in GitHub: Actions > NVIDIA smoke test > Run workflow > develop, suite full

# full stack
docker compose up -d --build
cd frontend && DEMO_SITE_URL=http://demo-site:8765/ node scripts/smoke.mjs
```
