# Architecture

## Overview

```
 Dashboard (Next.js)  ──server-side proxy (adds API token)──▶  FastAPI  ──▶  PostgreSQL + pgvector
        ▲                                                       │   ▲
        └──────── live run events (server-sent events) ─────────┘   │
                                                                    │
                     Orchestrator ── runs inline in the API process, or
                     (step engine)   queued in Postgres for `citemind worker`
                          │
   crawl → audit → discovery → prompts → ai_search → citations → competitors
         → metrics → optimise → verify → learn
                          │
        AI search adapters: mock | OpenAI | Gemini | Perplexity
```

| Layer | Technology |
| --- | --- |
| API | FastAPI, Pydantic v2, pydantic-settings |
| Data | SQLAlchemy 2 (typed), Alembic, PostgreSQL 16, pgvector |
| Crawling | httpx with per-hop SSRF checks, BeautifulSoup + lxml, `urllib.robotparser`, optional Playwright rendering |
| Agents | Python step functions run by a durable step engine |
| Worker | Same codebase (`citemind worker`), Postgres queue with `SELECT … FOR UPDATE SKIP LOCKED` |
| Dashboard | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn-style components on Radix, Recharts, Lucide, SWR |
| Delivery | Docker Compose, GitHub Actions |

## Why a step engine instead of LangGraph

The brief suggested LangGraph or a justified alternative. CiteMind's
pipeline is a fixed, auditable sequence of deterministic steps whose state
already lives in PostgreSQL. No step needs an LLM to decide what happens
next, and every decision must be reproducible and testable without one.

The engine (`backend/citemind/orchestrator/engine.py`) gives what LangGraph
would have provided here:

* **Checkpoints:** each step's JSON output is stored in `agent_steps`; a
  resumed run skips finished steps and reads their outputs.
* **Retries:** a failing step retries up to `max_retries`, then the run fails
  with the error recorded.
* **Budgets:** AI requests, estimated cost and wall time are checked before
  every provider call; the run stops cleanly when a limit is reached.
* **Cancel and resume:** a cancel request is honoured between calls; resume
  restarts from the first unfinished step and resets the time budget.
* **Recovery:** the worker heartbeats each run and re-queues runs whose
  worker died.

Each step has the same interface (context in, JSON checkpoint out), so a step
can become a LangGraph node later if model-driven planning is added.

## Agents

| Agent | Step | Module |
| --- | --- | --- |
| Orchestrator | plans, budgets, checkpoints | `orchestrator/engine.py`, `orchestrator/context.py` |
| Crawler | `crawl`, `audit` | `crawler/*`, `audit/checks.py` |
| Discovery | `discovery` | `agents/discovery.py` |
| Prompt research | `prompts` | `agents/prompt_research.py` |
| AI search | `ai_search` | `providers/*` |
| Citation intelligence | `citations` | `analysis/citations.py` |
| Competitor intelligence | `competitors` | `analysis/competitors.py` |
| Evaluation | `metrics` | `analysis/metrics.py`, `analysis/stats.py` |
| Optimisation | `optimise` | `optimisation/recommender.py` |
| Verification | `verify` | `optimisation/verifier.py` |
| Memory & learning | `learn` | `memory/*` |

Workflows (`orchestrator/steps.py`):

* **audit:** all eleven steps.
* **evaluation:** an experiment follow-up; same prompts and providers as the
  baseline, then compares the two runs.
* **monitor:** scheduled re-measurement of the benchmark prompts.

Only audits reuse cached provider answers (24 h by default); evaluation and
monitoring runs always query afresh so a follow-up never replays its baseline.

## Provider adapters

All adapters implement `SearchProvider.search(prompt, trial_index)` and
return a `ProviderResult` (text, citations with character spans, search
queries, model and model version, tokens, latency, raw payload).

| Provider | Endpoint (checked against official docs, 17 Dec 2026) | Citations from |
| --- | --- | --- |
| mock | none; deterministic, seeded by prompt and trial | generated, labelled `is_mock` |
| OpenAI | `POST /v1/responses` with the `web_search` tool | `url_citation` annotations and `web_search_call.action.sources` |
| Gemini | `POST /v1beta/models/{model}:generateContent` with `google_search` | `groundingMetadata` chunks and supports |
| Perplexity | `POST /v1/agent` with the `web_search` tool (the Sonar chat-completions API ended 27 Sep 2026) | `search_results` and `[n]` markers |

Each response stores `result_source` ("api"), because API answers can
differ from the consumer apps. A listed provider without a key makes the run
fail validation; there is no silent fallback to mock.

## Metrics

All rates are computed over successful responses in a run, overall and per
provider, with 95% Wilson score intervals. Definitions are served at
`GET /api/metrics/definitions` and shown in the dashboard.

| Metric | Formula |
| --- | --- |
| Brand mention rate | responses that mention the brand (name or alias, whole word) / successful responses |
| Citation rate | responses citing at least one URL on the brand's own domain / successful responses |
| Recommendation rate | responses where the brand is recommended (recommendation cue in a sentence naming it, or first list item) / successful responses |
| AI share of voice | brand mentions / mentions of the brand and all tracked competitors (once per response per brand) |
| Competitor visibility | per competitor: responses mentioning the competitor / successful responses |
| Citation accuracy | supported citations / citations that could be checked (supported + partial + unsupported) |
| Brand information accuracy | checkable facts (years, percentages, phone numbers, URLs) in sentences about the brand that appear on the crawled site / all checkable facts found |
| Content coverage | benchmark prompts whose topic words are at least 60% present on one crawled page / benchmark prompts |
| Visibility over time | the metrics above per run, from `metric_snapshots` |
| API cost per audit | sum of estimated provider costs; "unknown" when any real call has no configured price |

Citation support is checked by fetching the cited page (same SSRF and size
limits, at most `max_citation_fetches` per run) and measuring how many of the
claim's content words appear in one three-sentence window: supported ≥ 0.6,
partial ≥ 0.3.

## Experiments and learning

1. A recommendation that passes verification creates an approval request.
2. Approving creates an experiment (`awaiting_implementation`). CiteMind does
   not change the website.
3. The user makes the change and marks it implemented.
4. After the discovery wait (14 days by default; an early evaluation is
   allowed but labelled), an evaluation run re-asks the same prompts.
5. Baseline and follow-up rates are compared with a two-proportion z-test.
   Outcome is `improved` or `worse` only when p < 0.05, otherwise
   `inconclusive`. Caveats always state that this is correlation, and note
   model-version changes, mock data and early evaluation.
6. The outcome updates a Beta(1,1) posterior per strategy and is stored as a
   memory record (with a 256-dimension feature-hash embedding in pgvector).
   Later recommendations are prioritised by impact × (0.5 + posterior mean),
   with a penalty when similar approaches failed before. Mock evidence never
   influences runs against real providers.

This is strategy adaptation from evidence. CiteMind does not modify its own
code or retrain models.

## Data model

22 tables (`backend/citemind/models.py`, migration `0001`): projects,
websites, pages, brands, benchmark_prompts, agent_runs, agent_steps,
agent_events, ai_responses, brand_mentions, citations, audit_findings,
recommendations, approval_requests, experiments, metric_snapshots,
memory_records, strategy_stats, usage_records, request_cache,
provider_configs and users (the last two are reserved for multi-user and
per-project provider settings).

Raw provider payloads are kept in `ai_responses.raw` (secrets redacted) so
every metric can be traced back to evidence.

## Dashboard

The browser only talks to `/api/proxy/*`, a Next.js route handler that
forwards an allow-listed set of API paths and adds `CITEMIND_API_TOKEN` on
the server. Live run progress is a server-sent event stream read with
`fetch`. Every rendered value comes from the API; untrusted text (pages, AI
answers) is rendered as plain text and links only when they are http(s).

## Execution modes

* **inline** (default for local development): runs execute in a thread pool
  inside the API process. Use a single API process.
* **worker** (Docker Compose): the API queues runs; `citemind worker` claims
  them, heartbeats, recovers stale runs and starts scheduled monitoring.
