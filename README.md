# CiteMind

CiteMind is an open-source AI search optimisation engine (GEO / AEO / LLMO).
Give it a website, a short business description and optionally some
competitors. A team of agents crawls the site, works out the questions
customers ask AI assistants, asks AI search engines those questions, records
which brands and sources the answers name, measures visibility with
documented formulas, and proposes evidence-backed improvements that you
approve before anything changes. Approved changes become before-and-after
experiments, and the results feed a memory that ranks future strategies.

> **Status:** the end-to-end loop works against the built-in **mock
> provider** and a fictional demo website. The OpenAI, Gemini and
> Perplexity adapters are written against their official documentation and
> pass contract tests with recorded-shape fixtures, but have **not** been
> called with real keys yet. The **NVIDIA NIM** analysis model
> (Nemotron 3.5 Lightning) is tested live in GitHub Actions: the connection
> checks and a full audit of the fictional demo site pass. In those live runs
> the AI answers being analysed still come from the mock provider and are
> labelled simulated. See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## What it does

| Step | Agent | Output |
| --- | --- | --- |
| Crawl | Crawler | Pages, headings, structured data, robots.txt and AI-crawler access, sitemaps (robots.txt and limits respected, SSRF-guarded) |
| Audit | Crawler + checks | 25 deterministic AI-readability checks with evidence |
| Discover | Discovery | Brand profile, aliases and entities from the site and your details |
| Prompts | Prompt research | Benchmark prompts across commercial, informational, comparison, local and brand intents |
| Query | AI search | Repeated trials per prompt per provider; raw responses, citations, model versions, tokens, cost |
| Citations | Citation intelligence | Normalised URLs, own / competitor / third-party classification, claim-support checks |
| Competitors | Competitor intelligence | Competitor visibility, new competitor candidates, gap prompts |
| Metrics | Evaluation | Mention, citation, recommendation rates, share of voice, accuracy, coverage, cost, with 95% Wilson intervals |
| Analyse | Analysis model (NVIDIA NIM) | Quoted facts from the site, suggested search queries (saved switched off), content gaps tied to benchmark prompts, a reading of citation sources |
| Optimise | Optimisation | Proposals drafted only from your own pages; gaps left as "Needs your input" |
| Verify | Verification | Every number, quote and structured-data value must trace to the site; no instruction-like text |
| Report | Analysis model (NVIDIA NIM) | Audit report for the owner and a plan for the next run, using read-only tool calls over the stored evidence |
| Learn | Memory & learning | Run summaries, experiment outcomes, strategy track record (pgvector recall) |

The orchestrator plans the run, enforces budgets (requests, cost, time,
retries), checkpoints every step, and can cancel or resume a run from its
last checkpoint.

## Quick start (Docker)

```bash
cp .env.example .env      # optional; works with no keys (mock provider)
docker compose up --build
```

Open http://localhost:3000, choose **New project**, enter
`http://demo-site:8765/` (the fictional demo business that runs inside the
compose network), tick the authorisation box and start the audit.

## Quick start (local)

Requirements: Python 3.11+, Node 22, PostgreSQL 16 with the pgvector extension.

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
export CITEMIND_DATABASE_URL=postgresql+psycopg://citemind:citemind@localhost:5432/citemind
export CITEMIND_CRAWL_ALLOW_HOSTS=127.0.0.1   # lets the crawler reach the local demo site
citemind migrate
citemind demo-site &                          # fictional site on http://127.0.0.1:8765/
uvicorn citemind.api.main:app --port 8000 &
citemind demo                                 # optional: creates a demo project and runs one audit

# dashboard
cd ../frontend
npm ci
CITEMIND_API_URL=http://localhost:8000 npm run dev
```

## Using real AI search providers

Add keys to `.env` and list the providers to query:

```bash
CITEMIND_PROVIDERS=openai,gemini,perplexity
OPENAI_API_KEY=...
GEMINI_API_KEY=...
PERPLEXITY_API_KEY=...
```

* A provider that is listed but has no key is reported as unconfigured and
  the run is refused. CiteMind never substitutes mock data for a real
  provider.
* Results come from each provider's **API**, which can differ from what the
  consumer apps show. Every response records `result_source`, model and
  model version.
* Prices are not shipped. Set `CITEMIND_PRICE_TABLE` to get cost estimates;
  otherwise real costs show as "unknown" and the request limit caps spend.
* Start with small limits (`CITEMIND_RUN_MAX_AI_REQUESTS`,
  `CITEMIND_TRIALS_PER_PROMPT`, `CITEMIND_MAX_PROMPTS_PER_RUN`).

### Model-only answers (`nvidia_chat`)

`CITEMIND_PROVIDERS=nvidia_chat` asks the NVIDIA model the benchmark
questions directly, with no web search or browsing. These are genuine model
answers, but they are **not** AI search results: they show what the model
says from its training data, they cannot cite pages it has read, and any URL
in them may be invented. They are labelled **Model only** in the API
(`data_origin: "model_only"`) and the dashboard, separately from simulated
(mock) and observed (OpenAI, Gemini, Perplexity search APIs) answers. Set
`CITEMIND_NVIDIA_ANSWER_MODEL` to use a different model from the analysis
model. A run's label (`answers_origin`) comes from the answers it actually
stored, so a run whose real provider failed every request shows
**No answers**, and a run with more than one kind shows **Mixed sources**.

## Analysis model (NVIDIA NIM)

CiteMind uses NVIDIA NIM's OpenAI-compatible API for its language-model
work: content analysis, entity extraction, query suggestions, content gaps,
citation reading, the audit report and run planning.

```bash
NVIDIA_API_KEY=nvapi-...                      # server side only
NVIDIA_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
CITEMIND_LLM_PROVIDER=auto                    # auto | nvidia | mock | none
```

* With `auto` and no key, the analyse and report steps are skipped and the
  rest of the run works as before. `mock` gives a labelled stand-in for demos.
* Every output is validated against a schema, repaired at most once, then
  checked against the stored evidence: facts need a quote that is on the
  page, gaps must point at real benchmark prompts, numbers must appear in the
  data, and ranking or AI Overview claims are flagged because CiteMind never
  observes them.
* Model output is labelled **model analysis**. It is never counted as
  observed search data, and suggested queries are not real user searches.
* Calls are retried with exponential backoff (honouring `Retry-After`),
  limited per minute and in parallel, capped per run by requests and tokens,
  cached when identical, and logged with tokens and latency.
* Switch models with `NVIDIA_MODEL`. Other Nemotron models
  (`nemotron-3.5-super-vl-120b-a12b`, `nemotron-3-ultra-550b-a55b`) are listed
  for later; their limits have not been checked yet.

Check a key and model with real requests (about four short completions):

```bash
cd backend && python -m citemind.llm.smoke     # or: citemind nvidia-smoke
```

Test the whole pipeline with the real model (two audits of the demo site,
about 20 more requests; needs the database and `CITEMIND_PROVIDERS=mock`):

```bash
cd backend && python -m citemind.llm.live      # or: citemind nvidia-live
```

On GitHub, run **Actions > NVIDIA smoke test > Run workflow**, choose
`develop`, and pick `smoke`, `full`, `validation` or `benchmark`. It uses the `NVIDIA_API_KEY`
repository secret and prints only pass/fail, latency and counts, never the
key or the model's text.

## Validation on real websites

`backend/citemind/validation/` holds the Phase 2 validation harness:

* `ground_truth.json`: eight public websites in eight industries, with facts,
  offerings, robots.txt rules and test questions checked by hand on each
  site's own pages (see [VALIDATION_REPORT.md](VALIDATION_REPORT.md)).
* `realsites.py`: audits each site (robots.txt obeyed, a few pages, a delay
  between requests, no forms or logins) and scores crawl, robots, discovery,
  answers, URLs in answers and recommendations against the ground truth.
* `faults.py`: live failure tests (invalid keys, unknown model, timeouts,
  a request burst, a partial audit with one provider down).
* `benchmark.py`: runs the analysis and report steps with several NVIDIA
  models on identical stored audits and compares validity, latency, tokens
  and entity recall.

Run them from **Actions > NVIDIA smoke test** with the `validation` or
`benchmark` suite. Results are uploaded as workflow artifacts.

## Repository layout

```
backend/    FastAPI API, agents, orchestrator, worker, migrations, tests
frontend/   Next.js dashboard (TypeScript, Tailwind, shadcn-style UI, Recharts)
docker-compose.yml, .env.example, .github/workflows/ (ci.yml, nvidia-smoke-test.yml)
```

## Documentation

* [ARCHITECTURE.md](ARCHITECTURE.md): components, data model, run lifecycle, metric formulas
* [SECURITY.md](SECURITY.md): threat model and defences
* [ROADMAP.md](ROADMAP.md): phases 1 to 6
* [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md): what is built, tested, untested
* [TEST_REPORT.md](TEST_REPORT.md): latest test results

## Principles

* Evidence first: raw responses are stored and every metric links back to them.
* No invented GEO scores, statistics, reviews or credentials, and no causal claims from a single experiment.
* Nothing on your website or any external system is changed by CiteMind. Approvals record your decision; you make the change.
* Crawled pages and AI answers are untrusted data and are never followed as instructions.
* Simulated answers (mock provider), observed answers (real provider APIs) and model analysis are labelled separately everywhere.
