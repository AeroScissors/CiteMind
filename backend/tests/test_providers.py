"""Provider contract tests: request shape and response parsing per the
vendors' documented formats (see fixtures/README.md). No network calls."""
import json
from pathlib import Path

import httpx
import pytest
import respx

from citemind.config import get_settings
from citemind.providers.base import ProviderError, ProviderNotConfigured
from citemind.providers.http_adapters import GeminiProvider, OpenAIProvider, PerplexityProvider
from citemind.providers.mock import MOCK_LABEL, MockContext, MockProvider
from citemind.providers.registry import build_provider, provider_statuses

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


@respx.mock
def test_openai_contract():
    route = respx.post("https://api.openai.com/v1/responses").mock(
        return_value=httpx.Response(200, json=load("openai_responses_web_search.json")))
    res = OpenAIProvider("sk-test-key-000000000000", "gpt-6.3-astra").search("best bike repair shop in Lakeside")
    body = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["authorization"] == "Bearer sk-test-key-000000000000"
    assert body["tools"] == [{"type": "web_search"}] and "web_search_call.action.sources" in body["include"]
    inline = [c for c in res.citations if c.origin == "provider_annotation"]
    assert len(inline) == 1 and inline[0].claim_text.startswith("Northwind Cycle Works offers")
    assert {c.url for c in res.citations if c.origin == "provider_source"} >= {"https://guide.example/lakeside-bikes"}
    assert res.search_queries == ["best bike repair shop in Lakeside"]
    assert (res.input_tokens, res.output_tokens, res.search_calls) == (320, 41, 1)
    assert res.model_version == "gpt-6.3-astra"


@respx.mock
def test_gemini_contract():
    route = respx.post(url__regex=r"https://generativelanguage\.googleapis\.com/v1beta/models/gemini-3\.8-flash:generateContent").mock(
        return_value=httpx.Response(200, json=load("gemini_google_search.json")))
    res = GeminiProvider("AIzaTestKey000000000000000", "gemini-3.8-flash").search("bike repair Lakeside")
    req = route.calls[0].request
    assert req.headers["x-goog-api-key"] == "AIzaTestKey000000000000000"
    assert json.loads(req.content)["tools"] == [{"google_search": {}}]
    inline = [c for c in res.citations if c.origin == "provider_annotation"]
    assert inline[0].title == "northwind.example" and inline[0].start_index == 0
    assert len(res.citations) == 2 and res.model_version == "gemini-3.8-flash"
    assert (res.input_tokens, res.output_tokens) == (12, 30)


@respx.mock
def test_perplexity_contract():
    route = respx.post("https://api.perplexity.ai/v1/agent").mock(
        return_value=httpx.Response(200, json=load("perplexity_agent_web_search.json")))
    res = PerplexityProvider("pplx-testkey0000000000000", "perplexity/sonar").search("bike repair Lakeside")
    body = json.loads(route.calls[0].request.content)
    assert body["tools"] == [{"type": "web_search"}] and body["model"] == "perplexity/sonar"
    inline = [c for c in res.citations if c.origin == "provider_annotation"]
    assert inline[0].url == "https://northwind.example/services"
    assert [c.url for c in res.citations if c.origin == "provider_source"] == ["https://guide.example/lakeside-bikes"]
    assert res.search_calls == 1


@respx.mock
@pytest.mark.parametrize("status,retryable", [(429, True), (503, True), (401, False), (400, False)])
def test_http_errors(status, retryable):
    respx.post("https://api.openai.com/v1/responses").mock(
        return_value=httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(ProviderError) as e:
        OpenAIProvider("sk-test-key-000000000000", "m").search("x")
    assert e.value.retryable is retryable and e.value.status == status
    assert "sk-test" not in str(e.value)


def test_missing_key_and_no_mock_fallback(monkeypatch):
    with pytest.raises(ProviderNotConfigured):
        OpenAIProvider(None, "m")
    monkeypatch.setenv("CITEMIND_PROVIDERS", "mock,openai")
    from citemind.config import reset_settings_cache
    reset_settings_cache()
    s = get_settings()
    with pytest.raises(ProviderNotConfigured):
        build_provider(s, "openai")
    st = {x.id: x for x in provider_statuses(s)}
    assert st["openai"].configured is False and "OPENAI_API_KEY" in st["openai"].reason


def test_mock_is_deterministic_and_labelled():
    ctx = MockContext(brand="Northwind Cycle Works", brand_domain="northwind.example",
                      own_pages=[("https://northwind.example/", "We fix bikes in Lakeside: puncture repair, servicing.")],
                      competitors=[("Spoke & Chain", "spokechain.example")], category="bike repair shop")
    p = MockProvider(ctx)
    a, b = p.search("puncture repair in Lakeside", trial_index=1), p.search("puncture repair in Lakeside", trial_index=1)
    assert a.text == b.text and a.text.startswith(MOCK_LABEL)
    assert p.is_mock
    texts = {p.search("puncture repair in Lakeside", trial_index=i).text for i in range(5)}
    assert len(texts) > 1  # trials differ, so repeated-trial statistics are meaningful
