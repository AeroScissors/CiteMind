# CiteMind validation report (phase 2)

Date: 2026-12-17. Branch: `develop`. All runs were made in GitHub Actions
with the `NVIDIA_API_KEY` repository secret, from the *NVIDIA smoke test*
workflow (`suite` validation or benchmark). Nothing in this report comes from
the mock provider unless it says so.

**What kind of AI answers were measured.** The repository has no OpenAI,
Gemini or Perplexity key, so no AI *search* answer was collected. The answers
analysed here come from `nvidia_chat`: the real Nemotron model answering
each prompt from its own knowledge, with no web search. CiteMind labels them
**Model only** everywhere (API `result_source: model_only`, dashboard badge,
run-level `answers_origin`). They show what this model says about a brand,
not what an AI search engine shows; the links in them are written from
memory, not retrieved pages.

## 1. Measured results

### 1.1 Sites and how the ground truth was built

Eight public sites, one per industry:

| Site | Industry | Start page |
|---|---|---|
| SQLite | software (open-source database) | sqlite.org |
| Python Software Foundation | non-profit | python.org/psf/about/ |
| NHS website | public-sector health information | nhs.uk |
| MIT | higher education | mit.edu |
| Monzo | financial services | monzo.com |
| Dishoom | hospitality | dishoom.com |
| Allbirds | retail | allbirds.com |
| London Review of Books | media and publishing | lrb.co.uk |

Ground truth (`backend/citemind/validation/ground_truth.json`): for each site
I read the brand name, category, main offerings, locations and robots.txt
rules by hand on the site's own pages, with a web reader independent of
CiteMind's crawler, on 2026-12-17. Each fact records the page it came from.
Some pages were read from the reader's stored copy, and that copy's date is
recorded too.

The sites were crawled as a public visitor would see them, not with their
owners' authorisation; the validation script sets CiteMind's crawl
authorisation flag itself. The crawl was polite: robots.txt obeyed, user agent `CiteMindBot/0.1`, 2
seconds between requests to a site, at most 8 pages and depth 1, no sign-in
and no forms.

Per site, each validation run makes 6 prompts × 2 trials = 12 answers.

### 1.2 Run 1 (commit `257b8a4`, run 50089928017)

All 8 audits succeeded (142 to 195 seconds each). 96 answers, 0 request
errors, all labelled Model only.

**Crawling and robots.txt**

| Check | Result |
|---|---|
| robots.txt decisions match the hand-read rules | 9 of 9 on every site |
| Sitemap found from robots.txt | correct on all 8 |
| Pages fetched | 8 of 8 with status 200 on every site |

**Headline metrics (detector as it was in run 1)**

| Site | Brand mention rate | Recommendation rate | Share of voice | Citation rate | Links that did not resolve | Links checked | Recommendations |
|---|---|---|---|---|---|---|---|
| SQLite | 0.83 | 0.50 | 0.53 | 0.50 | 2 | 12 | 4 |
| PSF | 0.58 | 0.42 | 0.47 | 0.33 | 1 (bug, see 1.4) | 10 | 5 |
| NHS | 0.83 | 0.42 | 0.67 | 0.33 | 0 | 4 | 4 |
| MIT | 0.58 | 0.25 | 0.50 | 0.25 | 0 | 6 | 7 |
| Monzo | 0.92 | 0.67 | 0.48 | 0.50 | 0 | 3 | 0 |
| Dishoom | 0.83 | 0.42 | 0.83 | 0.58 | 7 | 13 | 2 |
| Allbirds | 0.50 | 0.25 | 0.24 | 0.08 | 0 | 4 | 3 |
| LRB | 0.33 | 0.08 | 0.67 | 0.08 | 4 | 7 | 6 |

These rates describe the model's own knowledge, not AI search visibility.

**Hallucinated links.** Of the 59 links the checker could settle, 13 (22%)
pointed to a domain that does not exist or a page that returns 404, after
removing one false alarm caused by a CiteMind bug. Examples: invented
restaurant sites in the Dishoom answers, invented literary magazines in the
LRB answers, two missing SQLite pages and a Dishoom location page
(`/locations/covent-garden`, 404). Links on sites that refuse automated
checks (403) were counted as unsettled, not as hallucinated.

**Discovery against the ground truth**

| Check | Result |
|---|---|
| Brand name, with the name hint the onboarding form sends | 8 of 8 |
| Brand name, with no hint | 7 of 8 (PSF came out as "Python.org", the name its pages give the site; the same in run 2 after the crawl was fixed to start at the PSF page). The check is lenient: "SQLite Home Page" counts as correct |
| Main offerings found, with hint | mean 0.73 (0.5, 0, 1, 1, 0.86, 0.5, 1, 1) |
| Main offerings found, no hint | mean 0.44 |

**Analysis model (Nemotron 3.5 Lightning 30B)**

90 requests, 78 succeeded, 231,345 tokens. All 12 failures were outputs that
did not fit CiteMind's schema: a source role outside the allowed list
(citation analysis failed on 4 of 8 sites), a gap explanation over 400
characters, and a brand name returned as a list. No request failed at the
HTTP level. Fixed in `8b07599` (see 1.4).

| Task | Median latency | Slowest |
|---|---|---|
| Entities (brand facts with quotes) | 18.6 s | 63.6 s |
| Audit report | 10.4 s | 57.6 s |
| Citation analysis | 6.0 s | |
| Suggested queries | 4.1 s | |
| Content gaps | 4.0 s | |
| Plan | 1.9 s | |
| Answers (`nvidia_chat`) | 4.0 s (p90 8.8 s) | 45.4 s |

Entities analysis finished as "needs review" on 7 sites (some quotes were not
found on the page and were dropped, which is the intended check) and failed
on 1 (NHS, the schema failure above).

**Factual questions.** Each site has two or three questions with an answer
read from the site. The automatic keyword grade passed 15 of 15. Reading the
answers by hand, the core answers were right, but two added wrong detail
that the keyword grade cannot catch:

* Dishoom: the answer listed Liverpool, Oxford, Cambridge and Brighton
  restaurants. dishoom.com/locations lists Leeds, Birmingham, Edinburgh,
  Glasgow and Manchester outside London; the answer also gave invented
  addresses and left out Glasgow.
* Monzo: the answer gave "1 Little Britain" as the head office. monzo.com/about
  gives Broadwalk House, 5 Appold St, London EC2A 2AG.

The keyword grade is too lenient to use as a hallucination measure on its own.

### 1.3 Detection accuracy against hand labels

I read every brand context CiteMind extracted from the 96 run-1 answers (449
contexts) and labelled, for each answer and each tracked brand, whether the
brand is really mentioned, and for each own-brand mention whether the answer
recommends it. The labelling scripts and labels are in
`/mnt/project-files/citemind/phase2/labels/`.

**Mentions** (384 answer and brand pairs, 120 real mentions)

| Detector | Precision | Recall |
|---|---|---|
| Run 1 (all brands) | 0.891 | 0.958 |
| Run 1, competitors only | 0.812 | 0.912 |
| Run 1, own brand only | 0.969 | 1.000 |
| After the fixes (all brands) | 0.991 | 0.958 |
| After the fixes, competitors only | 1.000 | |

The false positives in run 1 were page headings taken for competitors
("Website", "Performance", "Verdict", "What", "Getting Started", "Author
Credentials") and one-word competitor names matched as ordinary words ("On",
"Patient"). The remaining misses are short forms the answers used
("Starling", "Stanford", "TLS"), which need aliases. The one remaining false
positive is an NHS answer that names NHS Inform and NHS England, which the
alias "NHS" also matches.

**Own-brand recommendations** (62 labelled mentions)

| Detector | Precision | Recall |
|---|---|---|
| Run 1 | 0.912 | 0.705 |
| After the fixes | 0.953 | 0.932 |

The recall gain comes from new recommendation phrases ("verdict", "a good
choice", "start with", "go-to", "most trusted", "highly praised" and so on).
They were added after reading these same answers, so the second row is
optimistic; run 2 below is the check on fresh answers.

### 1.4 Fixes made from these results

| Commit | Change |
|---|---|
| `3e7af0b` | A one-word brand name matches only as written or in capitals ("On" no longer matches "on"); heading words are no longer competitors; more recommendation phrases; trailing `*` and similar punctuation are stripped from links (the PSF false alarm); the crawl starts at the page given and keeps its path; failed answers show "request failed" instead of an origin badge; fault-test projects are named "(fault test)"; injection flags are recorded per page; 7 new tests |
| `8b07599` | Analysis outputs are normalised instead of rejected: an unknown source role becomes "other", over-long explanations are shortened, a name given as a list or object becomes text. Quotes are still checked word for word against the page. 1 new test |
| `2f35fa0`, `fcd9a2d` | More list labels excluded from competitors ("Strengths", "Cross-platform", "Vibe", "Concurrency", phrases starting "Identify", "Choose" and similar); tabs and approval buttons on the recommendations page no longer push it wider than a phone screen; the browser test names screenshots by the theme actually shown and reports what overflows. 1 new test |
| `653182c` | The audit report model is told in words where the answers came from, instead of a `uses_mock_answers` flag. Caveats that call real data mock, simulated or synthetic are removed, and the report is marked for review when that happens (new check `data_origin_described_correctly`). 1 new test |
| `37ad5a1`, `63bfdf8`, `d6d3bf7` | Recommendations page fits a 390 px phone screen: raw JSON wraps, the page and card grids may shrink below their content width, long strategy names wrap. The overflow diagnostic ignores fixed and hidden elements |

### 1.5 Run 2 (commit `8b07599`)

Run 50101167244, with the fixes from `3e7af0b` and `8b07599`. New answers
from the same prompts, so this is the check on data the fixes were not tuned
on.

All 8 audits succeeded (118 to 220 seconds each). 96 answers, 0 request
errors, all Model only. robots.txt 9 of 9 and sitemap correct on every site;
8 of 8 pages fetched on every site.

| Site | Brand mention rate | Recommendation rate | Share of voice | Citation rate | Links that did not resolve | Links checked | Recommendations |
|---|---|---|---|---|---|---|---|
| SQLite | 0.83 | 0.83 | 0.62 | 0.58 | 2 | 11 | 4 |
| PSF | 0.58 | 0.00 | 0.47 | 0.33 | 0 | 7 | 4 |
| NHS | 0.83 | 0.83 | 0.77 | 0.58 | 0 | 4 | 4 |
| MIT | 0.83 | 0.33 | 0.56 | 0.17 | 0 | 4 | 5 |
| Monzo | 0.83 | 0.67 | 0.48 | 0.58 | 0 | 5 | 3 |
| Dishoom | 0.58 | 0.50 | 0.78 | 0.33 | 3 | 12 | 2 |
| Allbirds | 0.50 | 0.25 | 0.40 | 0.08 | 0 | 1 | 3 |
| LRB | 0.25 | 0.08 | 0.60 | 0.08 | 4 | 11 | 6 |

Recommendation rates are higher than in run 1 on some sites (SQLite 0.50 to
0.83, NHS 0.42 to 0.83) partly because the detector now recognises more
recommendation phrases and partly because the answers differ. Mention rates,
where the detector barely changed, still move by up to 0.25 on one site
(MIT, Dishoom) with the same prompts and model. With 12 answers per site,
one or two answers move a rate by 0.08 to 0.17, so a single audit is not
enough to compare two dates.

**Analysis model.** 86 requests, all succeeded, 237,364 tokens. No analysis
failed (12 schema failures in run 1). Five outputs were first returned in a
shape CiteMind could not use and were fixed by CiteMind's one repair request.
Entities finished "needs review" on 6 sites (quotes not found on the page
were dropped). Answer latency: median 3.9 s, p90 9.0 s, slowest 65.3 s.

**Hallucinated links.** 9 of 55 settled links (16%) did not resolve or
returned 404: invented restaurant domains in the Dishoom answers
(pizza-london.com, thepalomarlondon.com, theledbury.co.uk), invented
magazine domains in the LRB answers, a wrong GitHub path for TinyDB and a
moved Oracle page. 9 more links were on sites that refused the checker.

**Factual questions.** Auto-grade 15 of 15 again. By hand: the Dishoom
answer now names Glasgow, Leeds, Birmingham, Edinburgh and Manchester, but
also Liverpool, Bristol, Coventry, Sheffield, Mumbai and Abu Dhabi, none of
which dishoom.com/locations lists. The Monzo office answer said only
"London", which is right but not the address.

**Mentions against hand labels.** I applied the run-1 labelling rules to the
run-2 answers and read every hit for the ambiguous names ("Patient", "On").
384 answer and brand pairs, 114 real mentions: precision 1.000, recall 0.982
(competitors 1.000 and 0.961; own brand 1.000 and 1.000). The two misses
are "Starling" written without "Bank".

**Competitors CiteMind found by itself** (names not in the project setup):
in run 1, 12 of 52 such mentions were real companies (the rest were
headings such as "Website" and "Performance"); in run 2, 12 of 18 were real
(Chime, RocksDB, LMDB, TinyDB). The 6 wrong ones were list labels
("Strengths", "Cross-platform", "Vibe", "Identify Your Taste"), now excluded
in `2f35fa0`. Run 3 produced another ("Concurrency"), excluded in `fcd9a2d`.
This word list will keep needing additions; see section 2.

**Own-brand recommendations against fresh hand labels** (63 mentions,
labels in `phase2/labels/rec_labels_run2.json`): precision 0.857, recall
0.900. Lower than the 0.953 / 0.932 measured on the tuning answers, as
expected. Four of the six false positives are "What is X?" answers that
describe the brand in words the detector takes as praise ("excels in",
"aims to be a trusted source"); the other two are a comparison the brand
loses and a general description. The four misses are conditional
recommendations ("ideal if you are working in the Python ecosystem").

**Prompts built from page headings.** In both runs, 9 of the 48 prompts
used a page heading as the service: for example "SQLite vs PostgreSQL:
which is better for common links?", "MIT vs Stanford University: which is
better for spotlight: dec 17, 2026?" and "What should I know before paying
for the psf?". The answers to those prompts are still real, but the
prompts are not ones a customer would ask. Discovery takes service names
from headings; see section 2.

### 1.6 Fault and limit tests (live)

`python -m citemind.validation.faults`, run against the real endpoints.

| Test | Result |
|---|---|
| Invalid OpenAI key (all rows: runs 1, 2 and 3 agree) | 401, reported as a non-retryable authentication error |
| Invalid Gemini key | 400, reported as a non-retryable authentication error |
| Invalid Perplexity key | 401, reported as a non-retryable authentication error |
| Invalid NVIDIA key | 403, non-retryable authentication error |
| Unknown NVIDIA model | 404, reported as model unavailable |
| Request timeout | reported as a retryable timeout |
| Burst with CiteMind's limiter turned off (8 workers, 40 requests), run 1 | 32 succeeded in 24.6 s, 11 after a retry; the endpoint sent 34 HTTP 429 responses; the 8 failures were all reported as retryable rate-limit errors, none unclassified |
| Burst with the default limiter (30 requests a minute, 20 requests) | run 2: 20 of 20 succeeded, 3 after a retry; run 3: 20 of 20, no retries |
| Burst with the limiter off, repeated | run 2: 24 of 40 succeeded, every failure a retryable rate-limit error; run 3: 40 of 40 after 18 retries. NVIDIA's limit varies from minute to minute, so the default limiter is the setting to keep |
| Malformed model output | the 12 schema failures in run 1 were recorded per task without stopping the audit; see 1.4 |
| Partial audit failure (one provider with a bad key) | audit finished; 3 answers from the working provider, 3 failed; the run was labelled Model only, not mixed; the key did not appear in any stored error or log |

Provider outages were not tested beyond these: I cannot take a real
provider down, and the timeout and 5xx paths are covered by the mocked tests.

### 1.7 Model benchmark (run 50089981555, commit `257b8a4`)

`python -m citemind.validation.benchmark`: one base audit per site (SQLite,
Monzo, LRB; 6 pages, 5 Model only answers each), then the same analysis and
report tasks run on each model with identical inputs. Thinking off, JSON
output, 4,096-token output cap.

| | Nemotron 3.5 Lightning 30B (current) | Nemotron 3.5 Super VL 120B |
|---|---|---|
| Tasks with schema-valid output | 18 of 18 | 18 of 18 |
| Tasks fully passing checks | 15 (3 needs review) | 17 (1 needs review) |
| Requests | 30 | 18 |
| Request errors | 0 | 0 |
| Median request latency | 3.4 s | 4.5 s |
| p90 / slowest request | 10.0 s / 21.3 s | 12.9 s / 14.9 s |
| Total time for the 3 sites | 147 s | 108 s |
| Tokens | 63,948 | 48,476 |
| Brand name correct | 3 of 3 | 3 of 3 |
| Main offerings found (mean) | 0.84 | 0.78 |
| Quotes dropped as not on the page | 9 | 3 |
| Location correct (Monzo) | no | yes |

Per task, median latency (Lightning / Super): entities 10.0 s / 11.2 s,
suggested queries 8.4 s / 4.8 s, content gaps 2.7 s / 3.5 s, citation
analysis 3.8 s / 3.6 s, audit report 8.4 s / 9.0 s.

Super is not slower overall only because it runs the plan task without tool
calling (its tool support is not checked yet), which takes 1 request instead
of 5. Without the plan task the token counts are close (about 44,500 and
43,100). Super invented fewer quotes and got the Monzo location right; it
found fewer LRB offerings (1 of 3 against 2 of 3). Three sites are too few to
call either model better on quality.

**Nemotron 3 Ultra 550B** timed out on all 3 probe requests (each tried 3
times with a 120-second limit), so it was not measured. Whether that was
load or availability on NVIDIA's side I cannot tell from here.

**Cost.** CiteMind does not guess prices, and no NVIDIA price table was
provided, so cost is reported as tokens only: a full audit used about 29,000
analysis tokens per site in run 1 (231,345 for 8 sites), and the benchmark
tasks used about 21,000 (Lightning) and 16,000 (Super) per site.

### 1.8 Browser QA on real audit data

The Playwright test `e2e/realdata.spec.ts` runs after each validation suite,
against the real audits that suite just made (no mock data in the database
except the "(fault test)" project, which is labelled as such). It runs in
Actions only; the browsers cannot be downloaded where I work.

| Run | Commit | Sites | Result |
|---|---|---|---|
| 50101167244 (run 2) | `8b07599` | all 8 | Passed |
| 50107765213 (run 3) | `2f35fa0` | sqlite, lrb | Passed |
| 50110107491 (run 4) | `fcd9a2d` | lrb | **Failed**: "Mock analysis" text on a real audit (below) |
| 50112208107 (run 5) | `653182c` | sqlite, lrb | Passed |
| 50114336453 (run 6) | `37ad5a1` | lrb | Passed |
| 50115930846 (run 7) | `63bfdf8` | lrb | Passed |
| 50117296458 (run 8) | `d6d3bf7` | lrb | Passed |

What the test checks on every run, all passing from run 5 on:

* The overview lists every validation project, each with its latest run.
* Every AI response shows exactly one origin label. In run 2 all 12
  responses checked carried **Model only**; none showed a simulated or
  observed label. The three failed answers in the fault-test project show
  "request failed" instead of an origin.
* The crawler status is shown per site; the London Review of Books shows
  CCBot as blocked by its robots.txt, which matches the file.
* No page shows "Mock analysis" on a real audit. This is an exact match on
  the badge text since `653182c`.
* No console errors on any page (`errors: []` in every run).
* Theme switching: the dashboard starts dark, the toggle switches it to
  light and back to dark (runs 3 and 5 to 8). Before `2f35fa0` the test
  named its screenshots "dark" when the page was light; it now names them
  by the theme measured on the page.

**Phone width (390 px screen).** The overview, audit and responses pages
fitted from run 2 on. The recommendations page was 492 px wide in runs 2,
3 and 5, then 486 px in run 6 and 475 px in run 7, as each cause was found
and fixed (tab list, approval buttons, JSON view, the page grid, long
strategy names). In run 8 it is **390 px**, the same as the screen. The
mobile menu scrolls sideways inside its own strip ("AI responses" ends at
508 px inside it); that does not widen the page.

**What run 4 caught.** The audit report text is written by the model. In
every real-site audit before `653182c`, 19 of 19 reports (runs 1 to 4)
included a caveat saying the data was mock, simulated or synthetic, though
the answers were real Model only answers. The cause was the prompt: it told
the model to warn about mock data and passed a `uses_mock_answers` flag. The
browser test found the words on the report page. After the fix the model
is told in words where the answers came from, and any caveat that still
calls real data mock is removed and the report is marked for review. In
runs 5 to 8, 4 of 5 reports described the source correctly by themselves;
in run 8 the model still wrote one such caveat, which was removed, and the
report shows the failed check `data_origin_described_correctly`.

## 2. What could not be tested, and why

* **Real AI search (OpenAI, Gemini, Perplexity).** No keys are set as
  repository secrets, so no search answer, ranking or retrieved citation was
  collected. Only the error paths were tested live, with invalid keys. Every
  visibility figure in this report is from Model only answers.
* **Citation accuracy in the search sense.** With no search provider, there
  are no retrieved citations to check. The links measured in 1.2 are the
  model's own; the report treats them as a hallucination test, not as
  citation accuracy. The citation analysis prompt still calls these
  "observed citation domains", which overstates them for Model only answers.
* **Nemotron Ultra 550B.** Timed out on every request (1.7).
* **Screenshots.** The Actions artifact store is not reachable from where I
  work, so I read the browser test's own measurements from the job log, not
  the pictures. The screenshots are in the run's `validation-results`
  artifact for 30 days.
* **Recommendation phrases tuned on test data.** See 1.3; run 2 is the fresh
  check, and it is small.
* **Brand aliases.** Short forms such as "Starling" or "TLS" are missed
  unless added as aliases, and "NHS" over-matches NHS Inform and NHS England.
* **Category without a hint.** With no hint, discovery sometimes picks a
  heading as the category ("Common Links", "Spotlight: Dec 17, 2026"). Not
  fixed.
* **Larger samples.** 8 sites, 12 answers each, is enough to find bugs, not
  to give precise rates. The rates above have wide error margins.
* **Provider outages.** Not reproducible on real providers; covered by mocked
  tests only.
* **Audit report wording.** The model still sometimes calls real data mock
  (1 of 5 reports after the fix, 1.8). The filter removes it and marks the
  report for review, but it is a guard on the model's text, not a cure.

## 3. Release recommendations

**Ready on `develop` for review, not yet for release to customers as an AI
search visibility tool.**

1. **Do not present Model only figures as AI search visibility.** They
   measure what one model says from memory. The labels are in place and
   correct on every screen tested; keep them, and keep "AI search" claims
   off any marketing until a search provider has been validated.
2. **Before calling CiteMind an AI search tool, validate one search
   provider.** Add one key (Perplexity returns retrieved citations, which
   is the closest to what the product promises) and run the validation
   suite. That is the test this report could not do.
3. **Fix how services are found before the next validation.** 9 of 48
   prompts were built from page headings. Using the model's grounded
   entities (which found the right offerings on 7 of 8 sites in run 2), or
   asking the owner to confirm services at onboarding, would fix it.
4. **Treat recommendation rate as approximate.** Precision 0.86 and recall
   0.90 on fresh answers. Mentions are reliable (precision 1.00, recall 0.98
   on fresh answers).
5. **Average several audits before comparing dates.** One audit of 12
   answers moves by up to 0.25 between identical runs.
6. **Keep Nemotron 3.5 Lightning as the default for now.** Super 120B was
   as reliable, a little slower per request and dropped fewer invented
   quotes, but three sites are not enough to switch. Re-run the benchmark
   on all 8 sites, with tool calling checked for Super, if quality matters
   more than speed. Ultra 550B could not be reached.
7. **Keep the default rate limit (30 requests a minute).** Without it NVIDIA
   sent up to 34 "too many requests" replies for a burst of 40 requests,
   and up to 16 of the 40 failed; with it, 20 of 20 succeeded.
8. **Hallucinated links are common (16 to 22% of links that could be
   checked).** The link check is useful and should stay visible on the
   citations screen.
9. **Keep the report wording check.** Before it, every real audit report
   called its own data mock. Show reports that fail
   `data_origin_described_correctly` as needing review, as they are now.

## 4. Needs the project owner

* **Search provider keys.** To measure real AI search visibility, add
  `OPENAI_API_KEY`, `GEMINI_API_KEY` and/or `PERPLEXITY_API_KEY` as
  repository secrets. These are paid: each validation run makes up to 96
  answer requests per provider (8 sites × 12), and a normal audit up to 36.
  I did not add or ask for any.
* **NVIDIA price table** (`CITEMIND_PRICE_TABLE`) if you want cost in money
  rather than tokens.
* **Review and merge.** Everything is on `develop`. `main` still holds only
  the empty root commit and the smoke-test workflow.
