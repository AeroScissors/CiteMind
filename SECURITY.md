# Security

CiteMind fetches arbitrary web pages and AI answers and turns them into
recommendations, so everything it reads is treated as untrusted. This file
lists the threats considered and what defends against each. Please report
vulnerabilities privately to the repository owner rather than in a public
issue.

## Threats and defences

| Threat | Defence | Where | Tested |
| --- | --- | --- | --- |
| SSRF (internal services, cloud metadata) | Only http(s), no credentials in URLs, ports 80/443 unless allow-listed; host resolved and every address checked against private, loopback, link-local, multicast, reserved and metadata ranges; private hosts only via `CITEMIND_CRAWL_ALLOW_HOSTS` | `security/ssrf.py` | yes |
| Malicious redirects | Redirects followed manually (max 5); every hop re-validated; crawl stays on the site's host | `crawler/fetcher.py`, `crawler/crawler.py` | yes |
| Oversized or slow responses | Byte cap (2 MB), timeouts, non-HTML skipped | `crawler/fetcher.py` | yes |
| Headless rendering fetching internal URLs | Every browser request goes through the same URL check and is aborted if unsafe | `crawler/render.py` | no (needs a browser) |
| Indirect prompt injection in pages or AI answers | Crawled text and AI answers are never used as instructions. Prompts are built from templates, your details and service names found in page headings or structured data; any generated prompt containing instruction-like text is dropped before it reaches a provider. Instruction-like text is detected, flagged on the page and response, and reported as an audit finding. Drafts containing it fail verification. User-added prompts that look like instructions are refused | `security/injection.py`, `orchestrator/steps.py`, `optimisation/verifier.py` | yes |
| Prompt injection against the analysis model | The analysis model (NVIDIA NIM) does read page text. Page text goes inside `<untrusted>` blocks (the tag is stripped from the content so a page cannot close the block), and the system rules say to treat it as data. The model cannot act: its only tools are four read-only functions over this run's stored evidence, unknown tools are refused, undeclared arguments dropped, and the loop is capped at four rounds. Its output is schema-validated and grounded before it is saved: facts need a quote found on the page, gaps must point at real prompts and pages, numbers must come from the input data, ranking claims are flagged, and instruction-like text is dropped. Suggested queries are saved switched off. The plan can only raise an existing recommendation's priority by 10%; every change still needs your approval | `llm/*`, `orchestrator/analysis_steps.py` | yes (mocked NVIDIA endpoint, including injected answers and a disallowed tool call) |
| Fabricated content | Drafts are quotes from your crawled pages; anything else is a visible "Needs your input" placeholder. Verification fails any number, quote or structured-data value not found on the site or in your details | `optimisation/*` | yes |
| Unauthorised website modification | CiteMind has no write access to any website or repository. Approving a recommendation records a decision and starts an experiment; you make the change yourself | design | yes (no write path exists) |
| Crawling sites you do not control | A project must be confirmed as authorised before any crawl; robots.txt is obeyed for CiteMind's user agent; delay between requests; page and depth limits | `api/routers/*`, `crawler/robots.py` | yes |
| Excessive spend | Per-run limits on AI requests, estimated cost, time and retries; per-run limits on analysis-model requests and tokens, a requests-per-minute and concurrency cap, and a cache for identical analysis requests; per-provider rate limit; scheduled monitoring capped per project (`CITEMIND_LOOP_MAX_ITERATIONS`); real costs shown as "unknown" without a price table, so the request limit is the hard cap | `orchestrator/context.py`, `worker.py` | yes |
| Uncontrolled loops | Fixed workflows with no self-scheduling; resume only on request; monitoring interval and cap | `orchestrator/*`, `worker.py` | yes |
| API key exposure | Keys only from environment variables, on the API and worker only (the web container never receives them); never stored in the database or returned by the API (`/api/llm` reports only whether `NVIDIA_API_KEY` is set); redacted from logs, errors and stored payloads, including `nvapi-` keys; the smoke-test workflow passes the secret only to the steps that need it and prints only pass/fail, latency and counts; the live pipeline test searches its own output and every stored table for the key and fails if it is found (it was not, in live runs); the dashboard's server adds the API token so the browser never sees it | `config.py`, `security/redact.py`, `frontend/app/api/proxy` | yes |
| Unauthenticated API use | Optional bearer token (`CITEMIND_API_TOKEN`, constant-time compare) on every endpoint except health; CORS restricted to configured origins; compose binds ports to 127.0.0.1 | `api/deps.py`, `api/main.py` | yes |
| XSS | React escapes all text; `dangerouslySetInnerHTML` is used once, for a constant theme script in the root layout, and never for fetched data; only http(s) links are rendered as links, with `rel="noopener noreferrer nofollow"`; API responses carry `Content-Security-Policy: default-src 'none'`, `nosniff`, `DENY` framing | `frontend/components/common/json-view.tsx`, `api/main.py`, `next.config.ts` | partly (headers tested; no browser test run yet) |
| Error leakage | Unhandled errors return a generic message; details are logged with secrets redacted | `api/main.py` | yes |

## Known limitations

* **DNS rebinding:** the crawler validates the resolved addresses, then
  httpx resolves the name again when connecting. A hostile DNS server could
  answer differently the second time. Pinning the connection to the checked
  address is planned (ROADMAP phase 6). Running the API in a network
  without access to internal services removes most of the risk.
* **Single-user:** there are no user accounts yet. Protect a shared
  deployment with `CITEMIND_API_TOKEN` and a reverse proxy.
* **Inline mode** runs work inside the API process; use one API process, or
  worker mode, in production.
* **The analysis model reads untrusted text.** Delimiting and grounding
  reduce the risk but cannot rule out a page steering the model's wording.
  Everything it writes is labelled model analysis, checked against the
  evidence, and has no effect without your approval. Query and citation
  prompts include short strings that came from pages or AI answers (service
  names, domains) without the untrusted wrapper; their outputs are filtered
  the same way.
* **Injection detection** is pattern-based and will miss novel phrasings. It
  is a reporting aid; the real defence is that untrusted text is never
  executed as instructions.
* The Next.js dashboard sets security headers but no strict CSP yet.

## Operating safely

* Use real provider keys with their own spend limits set at the provider.
* Keep `NVIDIA_API_KEY` in the server `.env` or a secret store; never in the
  frontend environment or in a file that is committed.
* Keep `CITEMIND_CRAWL_ALLOW_HOSTS` empty in production.
* Set `CITEMIND_API_TOKEN` to a long random value for any non-local deployment.
* Do not expose the database or API ports publicly.
