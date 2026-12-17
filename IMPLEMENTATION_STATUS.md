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
| Crawler | Tested, and live on 8 real websites | SSRF-safe fetcher, robots.txt, sitemap, rate limit, page and size limits; starts at the page given, so a path such as `/psf/about/` is kept |
| Crawler JavaScript rendering (Playwright) | Built, untested | off by default (`CITEMIND_CRAWL_RENDER_JS`) |
| Website audit (25 checks) | Tested | |
| Prompt research | Tested | five intents, benchmark prompts, user prompts, injection filter |
| AI search: mock provider | Tested | deterministic, labelled "mock" on every run and response |
| AI search: OpenAI, Gemini, Perplexity | Contract-tested; live only with a rejected key | never called with a working key (no keys in the repository secrets). Live calls with a deliberately invalid key return 401 / 400 / 401 and are reported as non-retryable authentication errors |
| AI answers: NVIDIA model without search (`nvidia_chat`) | Tested live on 8 real websites | real model answers, labelled **Model only**: written from the model's own knowledge with no web search, so they are not search results and their links are not retrieved pages. See [VALIDATION_REPORT.md](VALIDATION_REPORT.md) |
| Competitor intelligence | Tested | |
| Citation intelligence | Tested | classification and support checks against cited pages |
| Optimisation | Tested | robots.txt, JSON-LD, FAQ and content-gap recommendations from site facts only |
| Verification | Tested | |
| Analysis model: NVIDIA NIM client | Tested live (GitHub Actions) and against a mocked endpoint | live: authentication, model listed, inference, streaming with usage and time to first token, JSON mode, rejected key, unknown model (404), timeout. Mocked: retries and backoff, `Retry-After`, 202 handling, `response_format` and `stream_options` fallbacks, `<think>` handling, tool calls, key redaction |
| Analysis tasks (entities, query suggestions, content gaps, citation sources, audit report, tool-calling plan) | Tested live on the fictional demo site, and offline | live: all six schema-valid, every kept quote re-found on its page, every cited source observed, report references real, tool calls then JSON plan, cache reuse on a second audit, usage recorded. Answers analysed were simulated (mock provider) |
| NVIDIA smoke and live pipeline tests (GitHub Actions) | Run on `develop`: smoke 5/5, full pipeline 19/19 | `.github/workflows/nvidia-smoke-test.yml`, manual trigger, `suite` smoke, full, validation or benchmark |
| Real-website validation, fault tests and model benchmark | Run on `develop` | `suite` validation (8 real sites, fault tests, browser QA on the real audits) and benchmark (Nemotron models on identical inputs). Results in [VALIDATION_REPORT.md](VALIDATION_REPORT.md) |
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
One browser test (Playwright, in CI) clicks through onboarding, the run
workspace, metrics, website audit, responses with raw evidence,
recommendations and experiments, and passes. A second browser test (`frontend/e2e/realdata.spec.ts`) runs on real-website audits in the validation suite and measures the dark mobile layout; see VALIDATION_REPORT.md.

## Infrastructure

| Item | Status |
|---|---|
| Postgres + pgvector schema, Alembic migration | Tested |
| FastAPI REST API and SSE stream | Tested |
| Worker with Postgres queue | Tested in Docker Compose |
| Docker Compose stack | Tested (images built with a sandbox proxy workaround, see TEST_REPORT.md) |
| GitHub Actions CI | Runs on every push to `develop`; backend, frontend and end-to-end jobs pass |
| NVIDIA smoke-test workflow | Run; passes with `suite` smoke and full |
| Redis | Not used: Postgres handles the queue and events, so Redis was not required |

## Not built

* Polling NVIDIA results that come back as HTTP 202 (pending). CiteMind reports
  these as an error instead.
* Tool calling and output limits for Nemotron Super VL 120B are not
  checked, so it runs the plan task without tool calling. Nemotron Ultra 550B
  timed out on every request in the benchmark and was not measured.

See phase 6 in [ROADMAP.md](ROADMAP.md): DNS pinning, multi-user accounts,
strict dashboard CSP, pull request or CMS integrations, a real embedding
model, hosted deployment guide.

## Needs the project owner

* **Provider keys.** Add `OPENAI_API_KEY`, `GEMINI_API_KEY` and/or
  `PERPLEXITY_API_KEY` to `.env` (and as repository secrets for the
  validation suite) to try the real adapters. With the default budget each audit
  makes up to 36 requests per enabled provider (12 prompts × 3 trials),
  which costs money. A price table is needed for cost figures.
* **Switch analysis on for a deployment.** Put `NVIDIA_API_KEY` in the
  server's `.env` (never in the dashboard's environment). The live tests run
  in Actions only.
* **Re-run the live tests after changes** that touch the analysis model: in
  GitHub, Actions > *NVIDIA smoke test* > *Run workflow* > `develop`, suite
  `full` (about 25 requests).
* **Licence.** No licence file is included yet; choose one before publishing.
* **Merge.** All work is on `develop`. `main` holds a single empty commit
  and is otherwise untouched.
