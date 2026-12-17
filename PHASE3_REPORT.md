# CiteMind Phase 3 report: accuracy and reliability

Branch `develop`. `main` was not touched. Date of all runs: 2026-12-17 (UTC).

**What these numbers are.** Every answer measured here came from an NVIDIA
Nemotron model answering from its own training, with no web search. CiteMind
labels these answers "Model only". They are not measurements of visibility in
ChatGPT, Gemini, Perplexity or any other AI search product. No OpenAI, Gemini or
Perplexity key was available or used, and nothing was bought.

## 1. Headline: before and after on the holdout set

The holdout set (`backend/citemind/validation/holdout.json`, version
`holdout-1`) is eight public websites that were not used in Phase 2, each from
a different industry and each chosen because its name is easy to confuse:
curl, Electronic Frontier Foundation, Met Office, The Open University, Wise,
Pret A Manger, Patagonia and The Conversation. Its four questions per site
were written by hand before any Phase 3 code was changed and before any
holdout answer existed. Live run: **NVIDIA smoke test run 50132855691**
(commit `8ba9898`): 8 sites × 4 questions × 3 rounds = 96 answers from
`nvidia/nemotron-3.5-lightning-30b-a3b`, 0 request errors.

"Before" is the Phase 2 detector code, kept unchanged in
`backend/citemind/validation/legacy/`. "After (frozen)" is the Phase 3 code as
it stood when the holdout answers were collected (`8ba9898`). Both were run on
the same 96 answers and scored against my hand labels.

| Measure (holdout, 96 answers, 159 true brand mentions) | Before (Phase 2) | After, frozen code |
|---|---|---|
| Brand mention precision / recall | 1.000 / 0.906 | 1.000 / 0.956 |
| Own-brand "recommended" precision / recall | 0.965 / 0.724 | 0.977 / **0.553** |
| Competitor "recommended" precision / recall | 0.889 / 0.232 | 0.950 / 0.275 |
| All brands "recommended" precision / recall | 0.947 / 0.490 | 0.968 / 0.421 |
| Mention class, exact match | 0.528 (2 classes) | 0.414 (4 classes) |
| Citations judged correctly (sample of 43, weighted) | 0.947 | 0.88 |
| Offerings: share of proposed items that are real offerings | 0.31 (22/72) | **0.24 (9/38)** |
| Offerings: share of true offerings found | 0.41 (9/22) | 0.14 (3/22) |
| Generated questions a real customer would ask (my judgement) | 0.63 (53/84) | 0.45 (35/78) |

The frozen Phase 3 code was better at finding brands and more precise when it
said "recommended", but on new websites it **missed many genuine
recommendations, proposed worse offerings and wrote worse questions** than
Phase 2. Its tuning-set gains did not carry over. This is the honest result of
the holdout test.

### 1.1 After fixes made from the holdout errors (post-hoc, not an independent test)

I then read every holdout error, found the general causes and fixed them
(commit `bf95098`). Re-running the fixed code on the **same** 96 answers gives
the numbers below. Because I looked at these answers before fixing, they show
that the fixes work on the cases that exposed them; they do not show how the
code does on new sites. `holdout-1` is now spent for that purpose and a fresh
holdout set is needed (section 5).

| Measure (same holdout answers) | Before (Phase 2) | After, frozen | After fixes (post-hoc) |
|---|---|---|---|
| Brand mention precision / recall | 1.000 / 0.906 | 1.000 / 0.956 | 1.000 / 1.000 |
| Own-brand "recommended" precision / recall | 0.965 / 0.724 | 0.977 / 0.553 | 0.986 / 0.961 |
| Competitor "recommended" precision / recall | 0.889 / 0.232 | 0.950 / 0.275 | 0.954 / 0.899 |
| All brands "recommended" precision / recall | 0.947 / 0.490 | 0.968 / 0.421 | 0.971 / 0.931 |
| Mention class, exact match (4 classes) | n/a | 0.414 (n=152) | 0.792 (n=159) |

The causes, each with a regression test:

* Answers often present each option as a bold heading (`**2. HTTPie**`,
  `**Wise (formerly TransferWise)**`) or a paragraph that opens with the bold
  name (`**Patagonia** is the industry leader ...`). The classifier skipped
  heading lines and only treated bullet items as options.
* Requests for ways or providers were not seen as asking for a choice: "How
  can a small business pay ...", "Who can help me ...", "Can I study ...",
  "What are the most sustainable ... brands?". A bare "or" ("for free or
  cheaply") was read as a head-to-head comparison.
* Tools written in lower case ("wget" for Wget) were missed. The lower-case
  form now counts only in code, in bold or before a command option, so the
  word "wise" is still not read as Wise.
* Section headings repeated on every page ("Resources", "Company and team",
  "Thank you", "How likely are you to recommend us") were proposed as
  offerings. Headings found on most pages, site-furniture words and questions
  are now dropped. This removes the worst junk; it does not make offering
  extraction good (section 3).
* Words such as "Linux", "Accreditation" and "Editorial Rigor" were added as
  discovered competitors. They are now filtered.

The tuning-set numbers did not get worse with these fixes (section 2).

## 2. Tuning set (Phase 2 sites and answers)

These are the eight Phase 2 sites (`ground_truth.json`) and their 192
recorded Phase 2 answers, with the Phase 2 hand labels. All Phase 3 tuning
was done on this set, so these numbers are expected to look good.

| Measure (tuning) | Before (Phase 2 code) | Phase 3 at `8ba9898` | Phase 3 at `bf95098` |
|---|---|---|---|
| Mention precision / recall (768 brand-answer pairs) | 0.996 / 0.970 | 0.992 / 1.000 | 0.992 / 1.000 |
| Own-brand recommended precision / recall (n=125) | 0.906 / 0.917 | 0.987 / 0.929 | 0.988 / 0.952 |

A fresh live run on the tuning sites with the final code (**run 50142671971**,
commit `bf95098`, 2 rounds) produced 30 new answers with 0 errors, all
labelled "Model only". The tuning questions are factual ("In which city is
Monzo's team based?"), so no brand should be classed as recommended, and none
was. Two of 45 mentions were wrongly classed as negative comparisons
("Unlike MySQL or PostgreSQL, ... SQLite embeds the engine"); a sentence that
only states a difference is now descriptive (fixed after that run, with a
test; the tuning scores above are unchanged by it). Two Dishoom links were
correctly marked broken (404).

## 3. What each priority delivered

1. **Entity resolution** (`analysis/resolution.py`). Each brand becomes a set
   of forms (full name, aliases, short forms, acronym, domain), each strong
   or weak. Weak forms (acronyms, lower-case names, one word at the start of
   a sentence) need support from the brand's own context in the answer, and
   are rejected when the answer spells the acronym out as something else
   ("Ohio University (OU)"), uses the word as a place ("hiking in
   Patagonia"), or names a longer organisation ("NHS England"). Every accepted
   and rejected occurrence is stored with its reason and shown in the
   dashboard. Competitors take aliases at onboarding.
2. **Evidence-grounded offerings** (`agents/offerings.py`). Offerings come
   from structured data, sentences that say what the business offers,
   section pages and section headings, each with the page and quote it came
   from. Nothing is used until confirmed: the dashboard shows "Confirm your
   offerings", and confirmed offerings drive the questions. **Weak:** on the
   holdout sites this extractor did worse than the Phase 2 heading list
   (table in section 1). The confirmation step is the safeguard, and the
   model-based extraction did better in the benchmark (section 4).
3. **Customer questions** (`agents/prompt_research.py`). Questions are built
   from confirmed offerings, category and location, mostly without the brand
   name, and checked for site jargon. Their quality depends on the
   offerings: with bad proposed offerings they came out worse than Phase 2
   ("Where can I find reliable thank you?"). Not yet measured with offerings
   a user has confirmed.
4. **Mention classes** (`analysis/mention_types.py`): recommended,
   conditional (for a stated need only), negative comparison (advised
   against or ranked below another), descriptive. Results in section 1.
   Most remaining errors are recommended read as conditional (14 of 159).
5. **Citation verification** (`analysis/verification.py`): verified,
   unsupported, broken, inaccessible, unchecked. A page that loads is not
   evidence: the claim's words and numbers must be on the page. On the
   holdout, of 148 cited URLs (placeholders left out), 68 verified,
   15 unsupported, 27 broken, 38 inaccessible. Phase 2 code would have
   counted 88 of these as fine because they answered HTTP 200. Correctly
   caught "200 but not evidence" cases include a Postman page cited for a
   feature it does not describe, and a Brookings blog link that now redirects
   to an unrelated events page.
6. **Deterministic provenance** (`analysis/provenance.py`). The data-origin
   label ("Simulated", "Model only", "AI search", "Mixed sources") and the
   source sentence are built from stored provider metadata, never from model
   text; origin claims in model text are stripped. The browser QA run showed
   "Data origin: Model only" on every holdout project.
7. **Repeated measurements** (`analysis/stats.py`). Each audit can run
   several rounds; rates are shown per round with spread and a 95% interval
   from a bootstrap over questions, with warnings when there are fewer than
   8 questions. Experiments are judged by the interval of the paired
   difference, not by a single p-value. Example from the holdout run:
   Met Office recommendation rate was 1.00, 0.50 and 0.25 over three rounds
   of the same four questions (interval 0.33 to 0.83), so a single run can
   mislead badly.
8. **Tuning and holdout separation** (`validation/phase3.py`). The harness
   refuses to run if the two splits share a site or domain, and records which
   split each result came from.
9. **Model benchmark** (section 4). Lightning 30B stays the default.
10. **Search budgets** (`providers/budgets.py`). Per provider, per run and per
    UTC day: requests, tokens, web search calls and dollars, set by
    `CITEMIND_PROVIDER_BUDGETS` and lowerable per run. The next request is
    not sent if its expected tokens would cross a limit. Defaults for each
    paid provider: 36 requests and 150,000 tokens per run, $5 per day. Tested
    against a mocked provider only, since no paid key exists.
11. **Regression, live and browser QA**: section 6.

## 4. Lightning 30B and Super 120B under equal conditions

**Run 50132955132** (commit `8ba9898`): the same three tuning sites (SQLite,
Monzo, London Review of Books), the same pages, the same six analysis tasks
per site, and the same six tool-calling probe requests per model.

| | Lightning 30B (default) | Super 120B |
|---|---|---|
| Analysis tasks with valid output | 17/18 (0.94) | 18/18 (1.00) |
| Tasks failed | 1 (entity schema: a quote over 400 characters) | 0 |
| Median / p90 latency | 3.5 s / 6.6 s | 3.5 s / 12.5 s |
| Tokens used | 81,103 | 68,806 |
| Offerings found by the model (mean recall, 3 sites) | 0.51 | 1.00 |
| Tool probe: called the tool with right arguments and used the result | 5/6 | 6/6 |
| Planner runs using native tool calls | 3/3 | 3/3 (2 also fell back to inline JSON) |

Super was more reliable and better at naming offerings on these three sites,
at about twice the tail latency. Three sites and six probes are too few to
decide a default; Lightning stays the default as asked. Super 120B is a
reasonable choice for the onboarding offering step if a larger run confirms
this. Ultra 550B was not retested (it timed out in Phase 2).

## 5. Limitations and what is still weak

* **All answers are model-only.** AI search visibility is untested.
* **Offering extraction is weak on new sites**, and question quality follows
  it. The user confirmation step must stay in front of both.
* **`holdout-1` is spent.** Post-hoc numbers in 1.1 are not independent. A
  new holdout set of unseen sites and questions is needed to measure the
  fixes honestly.
* **Small samples.** 8 holdout sites, 4 questions each, 3 rounds; 43 hand
  checked citations; 3 benchmark sites. Intervals are wide.
* **Labels are mine**, using the Phase 2 rule (a brand offered as an answer
  or option counts as recommended). Another reader may split recommended
  and conditional differently.
* **Two holdout crawls were thin:** The Open University answered 403 to the
  crawler (0 pages) and Patagonia gave 1 page, so their offerings were not
  scored.
* **Citation sample errors at the frozen code** (10 of 43) fell into four
  patterns now covered by rules and tests: lists of domains read as
  statements, an organisation's home page cited for a description of it, a
  move to another host (torproject.org/donate to donate.torproject.org) read
  as a dead link, and example.com placeholders counted as broken. I did not
  re-fetch the pages, so no new citation accuracy figure is claimed. A home
  page cited for a description is now "verified" with a note that the
  description itself was not checked word by word.
* **Recommended versus conditional** is still the most common class error.
* The last small fix ("unlike" states a difference) came after the final
  live run. It is covered by tests and the CI run on the final commit, not by
  a live run.

## 6. Test and CI runs

| What | Run | Commit | Result |
|---|---|---|---|
| CI (backend tests, frontend build, browser tests on demo data) | 50132822640 | `8ba9898` | passed |
| Live holdout run with browser QA on real data | 50132855691 | `8ba9898` | passed, 96 answers, 0 errors |
| Live Lightning vs Super benchmark with tool probe | 50132955132 | `8ba9898` | passed |
| CI after post-hoc fixes | 50142610687 | `bf95098` | passed |
| CI on the final commit (this report) | 50146509891 | `c35a611` | passed |
| Live tuning run, 2 rounds, with browser QA on real data | 50142671971 | `bf95098` | passed, 30 answers, 0 errors |

Locally at the final commit: 177 backend tests pass, `ruff` clean, `tsc` and
`next build` pass. Playwright browser tests run in CI only.

Raw results, hand labels and scoring scripts' outputs are in the project
folder `citemind/phase3/` (holdout run, labels, citation sample with how each
one was checked, benchmark logs).

## 7. Needs the project owner

* Search API keys (OpenAI, Gemini, Perplexity) to measure real AI search
  visibility. Budgets default to 36 paid requests per provider per run.
* A decision on a fresh holdout set (new sites and questions) before the
  next round of tuning.
* Review of `develop`. Nothing was merged into `main`.
