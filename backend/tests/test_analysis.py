import math

import pytest

from citemind.analysis.citations import citation_domain, classify, normalize_url, support_score, support_status
from citemind.analysis.competitors import candidates_from_responses
from citemind.analysis.mentions import BrandRef, detect_mentions
from citemind.analysis.stats import two_proportion_test, wilson_interval
from citemind.memory.embedding import cosine, embed
from citemind.providers.pricing import estimate_cost

BRANDS = [BrandRef(1, "Northwind Cycle Works", ["Northwind"]), BrandRef(2, "Spoke & Chain", [])]


def test_mentions_rank_and_recommendation():
    text = ("Here are good options:\n1. Spoke & Chain: solid choice.\n2. Northwind Cycle Works: I recommend it for "
            "fast repairs.\nNorthwind also sells parts.")
    res = {m.brand_id: m for m in detect_mentions(text, BRANDS)}
    assert res[1].count == 2 and res[1].list_rank == 2 and res[1].recommended
    assert res[2].list_rank == 1


def test_mentions_need_whole_words_and_negation():
    assert detect_mentions("The northwinds blew.", BRANDS) == []
    res = detect_mentions("I would not recommend Spoke & Chain.", BRANDS)
    assert res and not res[0].recommended


def test_normalize_and_classify():
    assert normalize_url("HTTPS://WWW.Example.com/a/?utm_source=x&b=2#frag") == "https://example.com/a?b=2"
    assert classify("blog.northwind.example", "northwind.example", {}) == ("own", None)
    assert classify("spokechain.example", "northwind.example", {"spokechain.example": 2}) == ("competitor", 2)
    assert classify("bbc.co.uk", "northwind.example", {})[0] == "third_party"
    # Gemini grounding URIs redirect via Google; the title carries the source domain.
    assert citation_domain("https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc", "example.org") == "example.org"


def test_support_score():
    src = "Northwind repairs bikes in Lakeside. Same-day puncture repair is available on weekdays."
    assert support_status(support_score("Same-day puncture repair is available on weekdays", src)) == "supported"
    assert support_status(support_score("They offer free helicopter delivery worldwide", src)) == "unsupported"
    assert support_status(None) == "unverifiable"


def test_competitor_candidates():
    rs = [(1, "1. Brightwheel Cycles: good\n2. Northwind Cycle Works: ok"), (2, "- Brightwheel Cycles is nearby")]
    names = [c.name for c in candidates_from_responses(rs, ["Northwind Cycle Works"])]
    assert names == ["Brightwheel Cycles"]


def test_stats():
    lo, hi = wilson_interval(5, 10)
    assert 0.23 < lo < 0.24 and 0.76 < hi < 0.77
    assert wilson_interval(0, 0) == (None, None)
    t = two_proportion_test(10, 100, 30, 100)
    assert t["difference"] == pytest.approx(0.2) and t["p_value"] < 0.001
    assert two_proportion_test(0, 0, 1, 2)["p_value"] is None


def test_embeddings_deterministic():
    a, b = embed("faq page for bike repairs"), embed("faq page for bike repairs")
    assert a == b and len(a) == 256 and math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-6)
    assert cosine(a, embed("bike repair faq")) > cosine(a, embed("quarterly tax filing"))


def test_cost_unknown_without_price_table():
    assert estimate_cost({}, "openai", "m", input_tokens=10, output_tokens=10, search_calls=1) is None
    assert estimate_cost({}, "mock", "m", input_tokens=1, output_tokens=1, search_calls=1, is_mock=True) == 0.0
    prices = {"openai:*": {"input_per_mtok": 2.0, "output_per_mtok": 8.0, "per_search": 0.01}}
    assert estimate_cost(prices, "openai", "m", input_tokens=1_000_000, output_tokens=0, search_calls=2) == pytest.approx(2.02)
