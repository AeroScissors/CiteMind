"""Failure handling: malformed provider responses, outages, partial audits,
the labelled no-search model provider and data-origin labels. No network."""
import json

import httpx
import pytest
import respx
from conftest import make_project

from citemind.api import serializers as S
from citemind.config import reset_settings_cache
from citemind.models import AgentRun, AIResponse, MetricSnapshot
from citemind.orchestrator import engine
from citemind.providers.base import ProviderError, ProviderNotConfigured
from citemind.providers.http_adapters import GeminiProvider, OpenAIProvider, PerplexityProvider
from citemind.providers.nvidia_answer import NvidiaAnswerProvider
from citemind.providers.registry import build_provider, provider_statuses

BASE = "https://nim.test.invalid/v1"
KEY = "nvapi-test-0000000000000000000000000000"
OPENAI = "https://api.openai.com/v1/responses"
GEMINI = r"https://generativelanguage\.googleapis\.com/v1beta/models/.*:generateContent"
PPLX = "https://api.perplexity.ai/v1/agent"


def completion(content, finish_reason="stop", **extra):
    msg = {"role": "assistant", "content": content}
    return {"id": "c1", "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "choices": [{"index": 0, "finish_reason": finish_reason, "message": msg}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 22, "total_tokens": 33}, **extra}


# ----------------------------------------------------------------- malformed answers from search providers
@respx.mock
@pytest.mark.parametrize("body,retryable", [
    ({}, True),                                                    # no output at all
    ({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []}, False),
    ({"output": [{"type": "message", "content": [{"type": "output_text", "text": "  "}]}]}, True),
])
def test_openai_empty_answer_is_an_error_not_a_miss(body, retryable):
    respx.post(OPENAI).mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(ProviderError) as e:
        OpenAIProvider("sk-test-key-000000000000", "m").search("x")
    assert "no answer text" in str(e.value) and e.value.retryable is retryable


@respx.mock
@pytest.mark.parametrize("resp", [httpx.Response(200, text="<html>gateway</html>"), httpx.Response(200, json=[1, 2])])
def test_non_json_or_non_object_bodies_are_provider_errors(resp):
    respx.post(OPENAI).mock(return_value=resp)
    with pytest.raises(ProviderError) as e:
        OpenAIProvider("sk-test-key-000000000000", "m").search("x")
    assert e.value.retryable is True


@respx.mock
def test_gemini_blocked_candidate_is_not_retried():
    respx.post(url__regex=GEMINI).mock(return_value=httpx.Response(200, json={
        "candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}))
    with pytest.raises(ProviderError) as e:
        GeminiProvider("AIzaTestKey000000000000000", "gemini-x").search("x")
    assert "SAFETY" in str(e.value) and e.value.retryable is False


@respx.mock
def test_perplexity_empty_output_is_an_error():
    respx.post(PPLX).mock(return_value=httpx.Response(200, json={"output": [], "usage": {}}))
    with pytest.raises(ProviderError):
        PerplexityProvider("pplx-testkey0000000000000", "perplexity/sonar").search("x")


@respx.mock
def test_outage_and_timeout_are_retryable():
    respx.post(OPENAI).mock(side_effect=[httpx.Response(503), httpx.ReadTimeout("slow")])
    p = OpenAIProvider("sk-test-key-000000000000", "m")
    for _ in range(2):
        with pytest.raises(ProviderError) as e:
            p.search("x")
        assert e.value.retryable is True


# ----------------------------------------------------------------- NVIDIA model answers without web search
def _nvidia(handler, **kw):
    from citemind.llm.client import NvidiaChat

    chat = NvidiaChat(api_key=KEY, model="nvidia/nemotron-3.5-lightning-30b-a3b", base_url=BASE, max_retries=1,
                      requests_per_minute=600000, transport=httpx.MockTransport(handler), sleep=lambda s: None)
    return NvidiaAnswerProvider(KEY, chat.model, base_url=BASE, chat=chat, **kw)


def test_nvidia_answer_provider_is_genuine_but_not_search():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=completion("Try Northwind Cycle Works (https://northwind.example/)."))

    p = _nvidia(handler)
    res = p.search("best bike repair in Lakeside?", trial_index=1)
    assert p.result_source == "model_only" and p.is_mock is False
    assert res.citations == [] and res.search_calls == 0 and res.raw["web_search"] is False
    assert res.input_tokens == 11 and res.output_tokens == 22
    body = seen[0]
    assert body["messages"][0]["role"] == "system" and "do not have web access" in body["messages"][0]["content"]
    assert "tools" not in body and body["seed"] == 1001
    assert KEY not in json.dumps(res.raw)


@pytest.mark.parametrize("resp,retryable,text", [
    (httpx.Response(401, json={"detail": "bad key"}), False, "auth"),
    (httpx.Response(429, json={}), True, "rate_limited"),
    (httpx.Response(200, json=completion("")), True, "empty answer"),
    (httpx.Response(200, json={"id": "x", "choices": []}), False, "no choices"),
    (httpx.Response(200, text="not json"), False, "not JSON"),
])
def test_nvidia_answer_errors_are_classified(resp, retryable, text):
    p = _nvidia(lambda req: resp)
    with pytest.raises(ProviderError) as e:
        p.search("x")
    assert e.value.retryable is retryable and text in str(e.value)
    assert KEY not in str(e.value)


def test_nvidia_answer_provider_needs_the_key(monkeypatch):
    monkeypatch.setenv("CITEMIND_PROVIDERS", "nvidia_chat")
    reset_settings_cache()
    from citemind.config import get_settings

    s = get_settings()
    with pytest.raises(ProviderNotConfigured):
        build_provider(s, "nvidia_chat")
    st = {x.id: x for x in provider_statuses(s)}["nvidia_chat"]
    assert st.result_source == "model_only" and not st.configured and "NVIDIA_API_KEY" in st.reason


# ----------------------------------------------------------------- data-origin labels
def test_origin_labels():
    assert S.data_origin(True) == "simulated"
    assert S.data_origin(False, "model_only") == "model_only"
    assert S.data_origin(False, "api") == "observed"
    assert S.answers_origin(["mock"]) == "simulated"
    assert S.answers_origin(["nvidia_chat"]) == "model_only"
    assert S.answers_origin(["mock", "openai"]) == "mixed"
    # Stored answers win over the planned providers.
    assert S.answers_origin(["mock", "openai"], {"simulated": 4, "observed": 0}) == "simulated"
    assert S.answers_origin(["openai"], {}) == "none"


# ----------------------------------------------------------------- partial audits
def test_audit_survives_a_provider_outage(db, demo_site, monkeypatch):
    """One provider answers, the other is down for every request: the run
    finishes, failures are recorded per request, and the run is labelled by
    the answers it actually holds."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key-000000000000")
    reset_settings_cache()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="127.0.0.1").pass_through()
        route = mock.post(OPENAI).mock(return_value=httpx.Response(503))
        p = make_project(db, demo_site)
        run = engine.create_run(db, p, "audit", providers=["mock", "openai"],
                                budget_overrides={"max_prompts": 3, "trials_per_prompt": 1, "max_retries": 0})
        status = engine.execute_run(run.id)
    db.expire_all()
    run = db.get(AgentRun, run.id)
    assert status == "succeeded", run.error
    rows = db.query(AIResponse).filter(AIResponse.run_id == run.id).all()
    failed = [r for r in rows if r.error]
    assert len(failed) == 3 and all(r.provider == "openai" for r in failed) and route.call_count == 3
    assert all(r.is_mock for r in rows if not r.error)
    assert run.usage["answers_by_origin"] == {"simulated": 3}
    assert S.run(run)["answers_origin"] == "simulated"
    m = db.query(MetricSnapshot).filter(MetricSnapshot.run_id == run.id).all()
    assert m and {x.details.get("data_origin") for x in m} == {"simulated"}
    assert not [x for x in m if x.provider == "openai"]


def test_audit_with_every_provider_down_has_no_answers_label(db, demo_site, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key-000000000000")
    reset_settings_cache()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="127.0.0.1").pass_through()
        mock.post(OPENAI).mock(return_value=httpx.Response(500))
        p = make_project(db, demo_site)
        run = engine.create_run(db, p, "audit", providers=["openai"],
                                budget_overrides={"max_prompts": 2, "trials_per_prompt": 1, "max_retries": 0})
        status = engine.execute_run(run.id)
    db.expire_all()
    run = db.get(AgentRun, run.id)
    assert status == "succeeded", run.error
    assert S.run(run)["answers_origin"] == "none"
    assert run.usage["answers_by_origin"] == {}
