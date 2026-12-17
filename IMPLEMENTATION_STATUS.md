# Implementation status

As of 2026-12-17, branch `develop`. Labels:

* **Tested**: covered by backend tests and/or the end-to-end smoke check (see [TEST_REPORT.md](TEST_REPORT.md))
* **Built, untested**: code exists, no automated check exercises it yet
* **Not built**: planned, see [ROADMAP.md](ROADMAP.md)

## Works end to end (tested, mock provider)

Submit URL → crawl → audit → discovery → generate prompts → query provider
(repeated trials) → extract mentions and citations → competitor analysis →
calculate metrics → model analysis (mock analysis model) → generate and
verify recommendations → audit report and plan → approval →
experiment → evaluation run → learning → display evidence. This runs from the
dashboard's onboarding screen, in-process or through the worker, and was
checked both locally and in the Docker Compose stack.

## Agents

| Agent | Status | Notes |
|---|---|---|
| Orchestrator (step engine) | Tested | checkpoints, resume, cancel, budgets, heartbeats; inline or worker mode |
| Discovery | Tested | brand, category, services, locations from pages and structured data |
| Crawler | Tested | SSRF-safe fetcher, robots.txt, sitemap, rate limit, page and size limits |
| Crawler JavaScript rendering (Playwright) | Built, untested | off by default (`CITEMIND_CRAWL_RENDER_JS`) |
| Website audit (25 checks) | Tested | |
| Prompt research | Tested | five intents, benchmark prompts, user prompts, injection filter |
| AI search: mock provider | Tested | deterministic, labelled "mock" on every run and response |
| AI search: OpenAI, Gemini, Perplexity | Contract-tested only | never called with a real key |
| Competitor intelligence | Tested | |
| Citation intelligence | Tested | classification and support checks against cited pages |
| Optimisation | Tested | robots.txt, JSON-LD, FAQ and content-gap recommendations from site facts only |
| Verification | Tested | |
| Analysis model: NVIDIA NIM client | Tested against a mocked endpoint only | request shape, retries and backoff, `Retry-After`, timeouts, 401/403/404/202 handling, `response_format` fallback, reasoning and `<think>` handling, streaming, tool calls, key redaction. **No real NVIDIA call has been made from here** |
| Analysis tasks (entities, query suggestions, content gaps, citation sources, audit report, tool-calling plan) | Tested (mocked NVIDIA endpoint and labelled mock model) | schema validation with one repair, grounding checks, cache, per-run request and token limits, usage records |
| NVIDIA smoke test (script and GitHub Actions workflow) | Script tested against a mocked endpoint; **workflow not run yet** | `.github/workflows/nvidia-smoke-test.yml`, manual trigger |
| Memory and learning | Tested | strategy scores, outcomes, failed approaches, pgvector recall |
| Scheduled monitoring | Tested (scheduling logic) | the worker's timed loop was exercised only by the stack running; no long-running test |

## Metrics

Brand mention rate, citation rate, recommendation rate, AI share of voice,
competitor visibility, citation accuracy, brand information accuracy,
content coverage, visibility over time and API cost per audit are computed
per run, with their formulas returned by the API and shown on the overview.
Cost per audit shows "unknown" unless `CITEMIND_PRICE_TABLE` is set, because
CiteMind does not guess prices. Tested.

## Dashboard screens

All 12 screens from the brief, plus a Model analysis screen, exist and load (HTTP 200) and their data calls
are covered by the smoke check: onboarding, overview, agent run workspace
(live events), website audit, AI response explorer, prompt intelligence,
competitor analysis, citation explorer and network, recommendations,
experiments and history, agent memory, provider configuration and settings.
**No clicking test has run** (Playwright could not be installed here), and
light/dark theme and mobile layout were not checked visually.

## Infrastructure

| Item | Status |
|---|---|
| Postgres + pgvector schema, Alembic migration | Tested |
| FastAPI REST API and SSE stream | Tested |
| Worker with Postgres queue | Tested in Docker Compose |
| Docker Compose stack | Tested (images built with a sandbox proxy workaround, see TEST_REPORT.md) |
| GitHub Actions CI | Written, not run yet |
| NVIDIA smoke-test workflow | Written, not run yet (needs the `NVIDIA_API_KEY` secret, which only GitHub can read) |
| Redis | Not used: Postgres handles the queue and events, so Redis was not required |

## Not built

* Polling NVIDIA results that come back as HTTP 202 (pending). CiteMind reports
  these as an error instead.
* Limits for the future Nemotron models (Super VL 120B, Ultra 550B) are not
  checked; they run without an output cap and without tool calling until
  they are.

See phase 6 in [ROADMAP.md](ROADMAP.md): DNS pinning, multi-user accounts,
strict dashboard CSP, pull request or CMS integrations, a real embedding
model, hosted deployment guide.

## Needs the project owner

* **Provider keys.** Add `OPENAI_API_KEY`, `GEMINI_API_KEY` and/or
  `PERPLEXITY_API_KEY` to `.env` to try the real adapters. With the default budget each audit
  makes up to 36 requests per enabled provider (12 prompts × 3 trials),
  which costs money. A price table is needed for cost figures.
* **Run the NVIDIA smoke test.** In GitHub, open Actions, choose *NVIDIA
  smoke test* and press *Run workflow* on `develop`. It makes about four short
  requests with the `NVIDIA_API_KEY` secret. Then add the key to the server
  `.env` to switch analysis on.
* **Run CI.** Push to GitHub with Actions enabled; the first run is the first
  browser test.
* **Licence.** No licence file is included yet; choose one before publishing.
* **Merge.** All work is on `develop`. `main` holds a single empty commit
  and is otherwise untouched.
