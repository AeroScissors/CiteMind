"""Statistics used to report uncertainty honestly."""
from __future__ import annotations

import math


def wilson_interval(successes: float, n: float, z: float = 1.96) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def two_proportion_test(x1: float, n1: float, x2: float, n2: float) -> dict[str, float | None]:
    """Two-sided z-test for p2 - p1. Returns difference, z and p-value."""
    if n1 <= 0 or n2 <= 0:
        return {"difference": None, "z": None, "p_value": None}
    p1, p2 = x1 / n1, x2 / n2
    pooled = (x1 + x2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return {"difference": p2 - p1, "z": None, "p_value": None if p1 == p2 else 0.0}
    z = (p2 - p1) / se
    p = math.erfc(abs(z) / math.sqrt(2))
    return {"difference": p2 - p1, "z": z, "p_value": p}
