"""Detection cases taken from real model answers in the Phase 2 validation."""
from citemind.analysis.competitors import candidates_from_responses
from citemind.analysis.mentions import BrandRef, detect_mentions


def _found(text, *brands):
    refs = [BrandRef(i, n, a) for i, (n, a) in enumerate(brands)]
    return {refs[m.brand_id].name: m for m in detect_mentions(text, refs)}


def test_one_word_brand_that_is_an_ordinary_word_is_matched_only_as_written():
    text = "The best shoes depend on your needs. Always try shoes on later in the day."
    assert "On" not in _found(text, ("On", []))
    assert "On" in _found("For running, **On** Cloudmonster is light.", ("On", []))
    assert "Patient" not in _found("A medical center providing patient education.", ("Patient", []))


def test_one_word_brand_in_capitals_still_counts_and_multi_word_names_ignore_case():
    assert "Monzo" in _found("MONZO is a UK bank.", ("Monzo", []))
    assert "London Review of Books" in _found("the london review of books is a magazine", ("London Review of Books", []))


def test_verdicts_and_start_with_count_as_recommendations():
    m = _found("**Verdict:** Use the **NHS website** for accuracy and official guidance.", ("NHS website", []))
    assert m["NHS website"].recommended
    m = _found("For a standard app, start with **SQLite**. Migrate later if needed.", ("SQLite", []))
    assert m["SQLite"].recommended


def test_description_without_a_cue_is_not_a_recommendation():
    m = _found("SQLite is a small, embedded relational database.", ("SQLite", []))
    assert not m["SQLite"].recommended


def test_list_headings_are_not_taken_for_competitors():
    answers = [(1, "*   **Website:** [apache.org](https://apache.org)\n*   **Performance:** fast\n"
                   "**Verdict:** pick one\n- **What:** a foundation\n- **Author Credentials:** shown"),
               (2, "*   **Website:** x\n*   **Performance:** y\n- **What:** z\n- **Author Credentials:** shown\n"
                   "- **RocksDB:** a key-value store\n- **RocksDB:** again")]
    names = {c.name for c in candidates_from_responses(answers, known_names=[])}
    assert "RocksDB" in names
    assert not names & {"Website", "Performance", "Verdict", "What", "Author Credentials"}


def test_markdown_emphasis_is_not_part_of_a_url():
    from citemind.providers.http_adapters import extract_text_urls

    assert extract_text_urls("*Rust: https://foundation.rust-lang.org/*") == ["https://foundation.rust-lang.org/"]
    assert extract_text_urls("See **https://www.nhs.uk**.") == ["https://www.nhs.uk"]


def test_analysis_outputs_seen_on_real_sites_are_normalised_not_rejected():
    from citemind.llm.tasks import CitationsOut, EntitiesOut, GapsOut

    c = CitationsOut.model_validate({"summary": "x", "sources": [{"domain": "nhs.uk", "role": "Official", "observation": "o"}]})
    assert c.sources[0].role == "other"
    g = GapsOut.model_validate({"gaps": [{"topic": "t", "why": "word " * 120, "suggestion": "faq"}]})
    assert len(g.gaps[0].why) <= 400
    e = EntitiesOut.model_validate({"business_name": ["NHS website"], "category": {"value": "health information"}})
    assert (e.business_name, e.category) == ("NHS website", "health information")


def test_list_labels_from_real_answers_are_not_competitors():
    from citemind.analysis.competitors import candidates_from_responses

    text = ("- **Strengths:** fast\n- **Cross-platform**: yes\n- **Vibe:** intense\n"
            "1. **Identify Your Taste:** read widely\n- **RocksDB:** an embedded store\n")
    names = {c.name for c in candidates_from_responses([(1, text), (2, text)], known_names=["SQLite"])}
    assert names == {"RocksDB"}


def test_report_origin_sentences_are_removed_and_replaced_by_the_disclosure():
    from citemind.llm.tasks import ReportOut, ground_report

    out = ReportOut(summary="Visibility is moderate. These are real AI search results.", priorities=[],
                    caveats=["Data comes from a mock provider; metrics are synthetic.", "Prices were not checked."])
    disclosure = {"origin": "model_only", "sentence": "fixed text"}
    content, checks = ground_report(out, set(), set(), "{}", answers_simulated=False, disclosure=disclosure)
    assert content["caveats"] == ["Prices were not checked."]
    assert content["summary"] == "Visibility is moderate."
    assert content["disclosure"] == disclosure
    assert len(content["removed_origin_sentences"]) == 2


def test_disclosure_is_decided_from_metadata():
    from types import SimpleNamespace as R

    from citemind.analysis.provenance import disclose

    rows = [R(provider="nvidia_chat", model="nemotron", is_mock=False, result_source="api", search_queries=[],
              provider_citations=[], trial_index=t, error=None) for t in range(3)]
    d = disclose(rows)
    # nvidia_chat never searches the web, whatever the row says.
    assert d["origin"] == "model_only" and "no web search" in d["sentence"] and d["sources"][0]["rounds"] == 3
    rows.append(R(provider="mock", model="mock", is_mock=True, result_source="api", search_queries=["q"],
                  provider_citations=[{}], trial_index=0, error=None))
    assert disclose(rows)["origin"] == "mixed"
    obs = [R(provider="perplexity", model="sonar", is_mock=False, result_source="api", search_queries=[],
             provider_citations=[], trial_index=0, error=None)]
    assert disclose(obs)["warnings"]
    assert disclose([])["origin"] == "none"
