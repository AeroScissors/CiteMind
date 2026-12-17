"""Cost estimates from a user-supplied price table.

CiteMind does not ship prices: vendors change them. Configure
CITEMIND_PRICE_TABLE as JSON keyed by "provider:model" or "provider:*", e.g.
{"openai:*": {"input_per_mtok": 0, "output_per_mtok": 0, "per_search": 0}}.
Unconfigured costs are reported as unknown (None), never as zero.
"""
from __future__ import annotations


def estimate_cost(prices: dict[str, dict[str, float]], provider: str, model: str, *,
                  input_tokens: int | None, output_tokens: int | None, search_calls: int | None,
                  is_mock: bool = False) -> float | None:
    if is_mock:
        return 0.0
    table = prices.get(f"{provider}:{model}") or prices.get(f"{provider}:*")
    if not table:
        return None
    cost = 0.0
    cost += (input_tokens or 0) / 1_000_000 * float(table.get("input_per_mtok", 0))
    cost += (output_tokens or 0) / 1_000_000 * float(table.get("output_per_mtok", 0))
    cost += (search_calls or 0) * float(table.get("per_search", 0))
    return round(cost, 6)
