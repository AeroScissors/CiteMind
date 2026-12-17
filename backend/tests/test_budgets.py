"""Per-provider request and token budgets (Phase 3)."""
import json

import pytest

from citemind.config import Settings
from citemind.providers import budgets


def test_defaults_cover_paid_providers_only():
    s = Settings()
    assert budgets.limits_for(s, "mock") == {}
    assert budgets.limits_for(s, "perplexity")["max_requests_per_run"] == 36
    assert "max_requests_per_run" not in budgets.limits_for(s, "nvidia_chat")


def test_configured_limits_and_run_override_can_only_tighten():
    s = Settings(provider_budgets=json.dumps({"openai": {"max_requests_per_run": 10, "max_tokens_per_run": 5000}}))
    lim = budgets.limits_for(s, "openai", {"provider_limits": {"openai": {"max_requests_per_run": 50}}})
    assert lim["max_requests_per_run"] == 10
    lim = budgets.limits_for(s, "openai", {"provider_limits": {"openai": {"max_requests_per_run": 4}}})
    assert lim["max_requests_per_run"] == 4
    with pytest.raises(ValueError):
        budgets.configured_limits(json.dumps({"openai": {"max_request": 1}}))


def test_check_stops_before_a_limit_is_crossed():
    lim = {"max_requests_per_run": 3, "max_tokens_per_run": 10_000, "expected_tokens_per_request": 2000}
    assert budgets.check(lim, budgets.Used(2, 4000), budgets.Used()) is None
    assert "requests this run" in budgets.check(lim, budgets.Used(3, 4000), budgets.Used())
    # Average so far is 4500 tokens per request: a third would cross 10,000.
    assert "tokens this run" in budgets.check(lim, budgets.Used(2, 9000), budgets.Used())
    assert budgets.check({"max_requests_per_day": 0}, budgets.Used(), budgets.Used()) is not None
    assert "cost" in budgets.check({"max_cost_usd_per_day": 1.0}, budgets.Used(), budgets.Used(cost_usd=1.0))


def test_record_accumulates_per_provider():
    u = budgets.record({}, "gemini", tokens=100, search_calls=2, cost=0.01)
    u = budgets.record(u, "gemini", tokens=50, search_calls=1, cost=None)
    assert budgets.used_in_run(u, "gemini").to_dict() == {"requests": 2, "tokens": 150, "search_calls": 3,
                                                          "cost_usd": 0.01}
