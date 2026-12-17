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
         → metrics → analyse → optimise → verify → report → learn
                          │                    │
        AI search adapters:            Analysis model:
        mock | OpenAI | Gemini |       NVIDIA NIM (Nemotron) | labelled mock
        Perplexity
```

| Layer | Technology |
| --- | --- |
| API | FastAPI, Pydantic v2, pydantic-settings |
| Data | SQLAlchemy 2 (typed), Alembic, PostgreSQL 16, pgvector |
| Crawling | httpx with per-hop SSRF checks, BeautifulSoup + lxml, `urllib.robotparser`, optional Playwright rendering |
| Agents | Python step functions run by a durable step engine |
| Analysis model | NVIDIA NIM, OpenAI-compatible chat completions over httpx, Pydantic-validated JSON |
| Worker | Same codebase (`citemind worker`), Postgres queue with `SELECT … FOR UPDATE SKIP LOCKED` |
| Dashboard | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn-style components on Radix, Recharts, Lucide, SWR |
| Delivery | Docker Compose, GitHub Actions |

## Why a step engine instead of LangGraph

The brief suggested LangGraph or a justified alternative. CiteMind's
pipeline is a fixed, auditable sequence of steps whose state already lives
in PostgreSQL. The order of steps never depends on a model, and every run
must be reproducible and testable without one. Where a model does plan (the
report step's tool-calling loop), the loop is small, bounded and local to
that step, so a graph framework would add a dependency without adding
control.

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
| Analysis (NVIDIA NIM) | `analyse` | `orchestrator/analysis_steps.py`, `llm/*` |
| Verification | `verify` | `optimisation/verifier.py` |
| Report and planning (NVIDIA NIM) | `report` | `orchestrator/analysis_steps.py`, `llm/service.py` |
| Memory & learning | `learn` | `memory/*` |

Workflows (`orchestrator/steps.py`):

* **audit:** all thirteen steps.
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

## Analysis model (NVIDIA NIM)

`backend/citemind/llm/` holds the language-model layer.

| Module | Role |
| --- | --- |
| `client.py` | `NvidiaChat`: chat completions, streaming, tool calls, `/models`; retries, backoff, rate and concurrency limits |
| `structured.py` | JSON extraction, Pydantic validation, one repair round |
| `tasks.py` | Schemas, prompts, grounding checks and labelled mock outputs for each task |
| `service.py` | Client selection, per-run budget, cache, usage records, tool-calling planner |
| `models.py` | Known model ids and the limits checked for each |
| `smoke.py` | Live connection check (key, model, inference, streaming, JSON) |
| `live.py` | Live test of the full pipeline: two audits of the demo site with the real model, independently re-checked |

**Checked against NVIDIA's documentation on 17 Dec 2026** (build.nvidia.com
model page, docs.api.nvidia.com API reference, NIM 2.0 get-started guide
for Nemotron 3.5 Lightning, NIM structured-generation guide):

* Base URL `https://integrate.api.nvidia.com/v1`, `POST /chat/completions`,
  `Authorization: Bearer $NVIDIA_API_KEY`.
* Model `nvidia/nemotron-3.5-lightning-30b-a3b`: 30B mixture-of-experts with
  3B active parameters, 1M-token context, tool calling and structured output
  listed as supported.
* Hosted request limits: `temperature` greater than 0 and at most 1,
  `max_tokens` up to 32768, `stream` defaults to true (so CiteMind always
  sends it), `seed` accepted.
* Thinking is on by default; CiteMind turns it off with
  `chat_template_kwargs: {"enable_thinking": false}` unless
  `CITEMIND_LLM_THINKING=true`. Reasoning arrives in
  `message.reasoning_content` (hosted) or `message.reasoning` (self-hosted)
  and is kept out of the answer; stray `<think>` blocks are stripped.
* JSON mode is `response_format: {"type": "json_object"}`; schema-guided
  decoding differs between NIM versions, so CiteMind validates with its own
  schemas and, if a server rejects `response_format`, retries once without it.
* HTTP 202 means the result is pending under an `NVCF-REQID`; CiteMind
  reports it as an error and does not poll or re-send. `GET /models` is not in
  the hosted reference, so the smoke test treats it as optional. Rate limits
  are not documented, so the client limits itself
  (`CITEMIND_LLM_REQUESTS_PER_MINUTE`, `CITEMIND_LLM_MAX_CONCURRENCY`).
* Streaming asks for usage with `stream_options: {"include_usage": true}`
  (dropped if a server rejects it), records time to first token and the
  number of pieces, and retries only before the first token arrives.

**Seen in live runs (17 Dec 2026, GitHub Actions).** The key, model listing,
inference, streaming and JSON mode all work as documented. A rejected key is
a 401 in about 0.1 s; an unknown model is a 404. Short answers stream in one
piece, longer ones in many (first token after about 2 s). A full audit of
the demo site uses about 10 requests and 14,000 tokens, and all six task
outputs were schema-valid on the first try.

**Tasks.** `analyse` runs entity extraction, query suggestion, content-gap
detection and citation-source reading. `report` writes the audit report and
then plans with tool calls to four read-only functions (`get_metrics`,
`get_findings`, `get_recommendations`, `get_content_gaps`). Unknown tools are
refused, undeclared or out-of-enum arguments are dropped, results are
truncated, and the loop stops after four rounds. If the last reply is not
valid JSON, or the rounds run out, one more request in the same conversation
asks for the JSON in JSON mode without tools; only if that fails is the model
given all tool outputs at once. The plan can only raise the
priority of existing recommendations by 10%; it cannot approve, change or
create anything.

**Grounding.** After schema validation each task's output is checked against
stored evidence and anything unsupported is removed or flagged
(`needs_review`): facts need a quote found on that page; gaps must cite real
benchmark prompt ids and crawled URLs; citation notes must name observed
domains; numbers must appear in the input data (rounding to three decimals and
fractions written as percentages are allowed); ranking, "top N" and AI Overview claims are flagged because
CiteMind never observes them; instruction-like text is dropped, unless it is
copied from the input data (such as a crawled page's own URL).

**Data origins.** Answers from the mock provider are `simulated`; answers
from real provider APIs are `observed`; anything the analysis model writes is
`model_analysis` (or `model_analysis_mock`). The API returns a `data_origin`
field on responses, metrics and analyses, and model suggestions are stored
as prompts with source `model_suggested`, switched off until you turn them on.

**Cost control and records.** Each run has `max_llm_requests` and
`max_llm_tokens`; reaching either stops the remaining analysis tasks while the
run itself finishes. Identical requests (same provider, model, task, schema
version and input) are cached for `CITEMIND_LLM_CACHE_TTL_HOURS`. Every call is
stored in `llm_calls` with status, attempts, prompt/completion/reasoning
tokens, latency and finish reason; run usage totals are on the run.

**Switching models.** `NVIDIA_MODEL` takes any model id the endpoint serves.
Known ids get their checked output cap; unknown ids run without a cap and the
settings screen says so. `NVIDIA_BASE_URL` can point at a self-hosted NIM.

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

24 tables (`backend/citemind/models.py`, migrations `0001` and `0002`):
analyses and llm_calls (model analysis output and every model call), projects,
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
