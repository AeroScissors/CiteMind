# Roadmap

Status as of 2026-12-17. "Done" means built and covered by an automated test
or the end-to-end smoke check. "Built, untested" means the code exists but
no automated check exercises it yet. See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
for the detail behind each line.

## Phase 1: Foundation (done)

* Data model (22 tables), Alembic migration, Postgres 16 with pgvector
* Configuration through environment variables, `.env.example`
* Safe fetcher (SSRF checks, redirect checks, size and time limits), robots.txt
  and sitemap support, crawl authorisation and allow-list
* Website audit with 25 documented checks, including AI-crawler access in robots.txt
* Deterministic, clearly labelled mock provider and demo site
* Docker Compose stack and GitHub Actions CI

## Phase 2: AI visibility monitoring (done, real providers untested)

* Discovery of brand, category, services and locations from the site
* Prompt research by intent (commercial, informational, comparison, local, brand),
  stable benchmark prompts, user-added prompts
* Provider interface with OpenAI (Responses API with web search), Gemini
  (generateContent with Google Search grounding) and Perplexity (Agent API)
  adapters, written against the official docs and tested against recorded
  request and response shapes. **No real key has been used yet.**
* Repeated trials per prompt, raw answers, citations, model ids, timestamps
  and cost (when a price table is configured) stored for every request
* Mention, ranking and recommendation detection; documented metrics

## Phase 3: Competitor and citation intelligence (done)

* Competitor visibility and share of voice, candidate competitors found in answers
* Citation classification (own, competitor, third party) and support checks
  against the cited page
* Citation explorer and prompt / domain / brand network view

## Phase 4: Optimisation with verification and approval (done)

* Evidence-backed recommendations (robots.txt rules, JSON-LD, FAQ sections,
  content gaps) that use only facts found on the site or given by the user
* Verification: no invented numbers, quoted text must exist, JSON-LD values
  must be sourced, robots syntax, no instruction-like text
* Human approval before anything is treated as implemented; CiteMind never
  changes an external website itself

## Phase 5: Experiments and learning loop (done)

* Approving a recommendation creates an experiment with a baseline
* Evaluation run re-asks the same benchmark prompts; two-proportion test,
  outcome improved / worse / inconclusive with caveats (no causal claims)
* Strategy scores and memory (observations, outcomes, failed approaches),
  semantic recall with pgvector
* Scheduled monitoring runs (opt-in, interval and run cap)

## Analysis model on NVIDIA NIM (done, live calls untested)

* Nemotron 3.5 Lightning through NVIDIA NIM's OpenAI-compatible API, model set
  by `NVIDIA_MODEL`, key on the server only
* Entity extraction, query suggestions, content gaps, citation-source reading,
  audit report and a tool-calling plan, each with schema validation and
  grounding against stored evidence
* Retries, backoff, rate and concurrency limits, per-run request and token
  budgets, caching of identical requests, token and latency records
* Manual GitHub Actions tests: connection checks (5/5) and a full live
  pipeline test on the demo site (19/19), both passing on `develop`
* Next: measure how often each task needs a repair or is flagged for review
  on real, authorised sites; check limits for Nemotron 3.5 Super
  VL and Nemotron 3 Ultra before switching; poll pending (202) results;
  optionally use the model for brand-mention and claim-support checks, with
  the current deterministic checks kept as the reference

## Phase 6: Production hardening and integrations (not started)

* DNS pinning between the SSRF check and the connection (today the check
  resolves the name, then the HTTP client resolves it again)
* Multi-user accounts and roles (today a single shared API token)
* Strict Content-Security-Policy for the dashboard
* Optional integrations that open a pull request or CMS draft for an approved
  recommendation, always behind approval
* Embedding model option (today a deterministic hashed embedding)
* Hosted deployment guide, backups, observability
* Browser end-to-end tests running in CI (the Playwright spec exists, see TEST_REPORT.md)
