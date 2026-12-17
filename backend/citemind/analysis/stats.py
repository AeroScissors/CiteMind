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


# --------------------------------------------------------------------------- repeated measurements
# Answers to the same prompt are not independent: a model that names a brand
# for one wording tends to name it again on the next trial. Treating every
# answer as an independent sample overstates certainty, so the functions below
# resample whole prompts (cluster bootstrap) and report the spread between
# measurement rounds.

MIN_ROUNDS = 3
MIN_PROMPTS = 8


def mean_sd(values: list[float]) -> tuple[float | None, float | None]:
    vals = [v for v in values if v is not None]
    if not vals:
        return None, None
    m = sum(vals) / len(vals)
    if len(vals) < 2:
        return m, None
    return m, math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def _rng(seed: int):
    import random

    return random.Random(seed)


def cluster_bootstrap(clusters: list[tuple[float, float]], *, reps: int = 2000, seed: int = 7,
                      level: float = 0.95) -> tuple[float | None, float | None]:
    """Percentile interval for sum(x)/sum(n), resampling clusters (prompts)."""
    clusters = [(x, n) for x, n in clusters if n > 0]
    if not clusters:
        return None, None
    if len(clusters) == 1:
        return wilson_interval(*clusters[0])
    rng = _rng(seed)
    k = len(clusters)
    est = []
    for _ in range(reps):
        sx = sn = 0.0
        for _ in range(k):
            x, n = clusters[rng.randrange(k)]
            sx += x
            sn += n
        est.append(sx / sn)
    est.sort()
    a = (1 - level) / 2
    return est[int(a * reps)], est[min(reps - 1, int((1 - a) * reps))]


def paired_cluster_difference(pairs: list[tuple[float, float, float, float]], *, reps: int = 2000, seed: int = 11,
                              level: float = 0.95) -> dict[str, float | None]:
    """Difference p2 - p1 where each entry is one prompt seen in both
    measurements: (x1, n1, x2, n2). Resamples prompts, keeping each prompt's
    two measurements together. Returns the estimate and a percentile interval."""
    pairs = [p for p in pairs if p[1] > 0 and p[3] > 0]
    if not pairs:
        return {"difference": None, "ci_low": None, "ci_high": None}
    def diff(sample):
        x1 = sum(p[0] for p in sample)
        n1 = sum(p[1] for p in sample)
        x2 = sum(p[2] for p in sample)
        n2 = sum(p[3] for p in sample)
        return x2 / n2 - x1 / n1
    d = diff(pairs)
    if len(pairs) == 1:
        return {"difference": d, "ci_low": None, "ci_high": None}
    rng = _rng(seed)
    k = len(pairs)
    est = sorted(diff([pairs[rng.randrange(k)] for _ in range(k)]) for _ in range(reps))
    a = (1 - level) / 2
    return {"difference": d, "ci_low": est[int(a * reps)], "ci_high": est[min(reps - 1, int((1 - a) * reps))]}


def newcombe_difference(x1: float, n1: float, x2: float, n2: float) -> tuple[float | None, float | None]:
    """Newcombe's hybrid score interval for p2 - p1 (independent samples)."""
    if n1 <= 0 or n2 <= 0:
        return None, None
    p1, p2 = x1 / n1, x2 / n2
    l1, u1 = wilson_interval(x1, n1)
    l2, u2 = wilson_interval(x2, n2)
    d = p2 - p1
    lo = d - math.sqrt((p2 - l2) ** 2 + (u1 - p1) ** 2)
    hi = d + math.sqrt((u2 - p2) ** 2 + (p1 - l1) ** 2)
    return max(-1.0, lo), min(1.0, hi)


def sample_warnings(*, rounds: int, prompts: int, responses: int) -> list[str]:
    out = []
    if rounds < MIN_ROUNDS:
        out.append(f"only {rounds} measurement round(s); at least {MIN_ROUNDS} are needed to see run-to-run variation")
    if prompts < MIN_PROMPTS:
        out.append(f"only {prompts} prompt(s); at least {MIN_PROMPTS} are needed for a stable rate")
    if responses < 30:
        out.append(f"only {responses} answer(s); intervals are wide")
    return out


def compare_measurements(base: dict[int, tuple[float, float]], new: dict[int, tuple[float, float]], *,
                         base_rounds: int, new_rounds: int) -> dict:
    """Compare two measurements of one rate. ``base`` and ``new`` map prompt
    id -> (hits, answers). The verdict uses only prompts present in both and
    the prompt-cluster interval; the z-test is reported for reference."""
    common = sorted(set(base) & set(new))
    pairs = [(*base[p], *new[p]) for p in common]
    x1 = sum(p[0] for p in pairs)
    n1 = sum(p[1] for p in pairs)
    x2 = sum(p[2] for p in pairs)
    n2 = sum(p[3] for p in pairs)
    boot = paired_cluster_difference(pairs)
    z = two_proportion_test(x1, n1, x2, n2)
    nlo, nhi = newcombe_difference(x1, n1, x2, n2)
    warnings = sample_warnings(rounds=min(base_rounds, new_rounds), prompts=len(common), responses=int(min(n1, n2)))
    lo, hi = boot["ci_low"], boot["ci_high"]
    if boot["difference"] is None:
        verdict = "not_comparable"
    elif warnings and (len(common) < MIN_PROMPTS or min(base_rounds, new_rounds) < 2):
        verdict = "insufficient_data"
    elif lo is not None and lo > 0:
        verdict = "higher"
    elif hi is not None and hi < 0:
        verdict = "lower"
    else:
        verdict = "no_clear_change"
    return {"baseline": x1 / n1 if n1 else None, "followup": x2 / n2 if n2 else None, "baseline_n": n1,
            "followup_n": n2, "common_prompts": len(common), "difference": boot["difference"],
            "ci_low": lo, "ci_high": hi, "ci_method": "prompt-cluster bootstrap, 95%",
            "newcombe_low": nlo, "newcombe_high": nhi, "z": z["z"], "p_value": z["p_value"],
            "p_value_note": "z-test assumes independent answers; repeated trials of one prompt are not, so use the interval",
            "rounds": {"baseline": base_rounds, "followup": new_rounds}, "warnings": warnings, "verdict": verdict}
