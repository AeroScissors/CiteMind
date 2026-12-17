"""Repeated measurements and uncertainty (Phase 3)."""
from citemind.analysis.stats import cluster_bootstrap, compare_measurements, mean_sd, sample_warnings


def test_mean_sd_and_bootstrap_are_deterministic():
    m, sd = mean_sd([0.5, 0.7, 0.6])
    assert abs(m - 0.6) < 1e-9 and abs(sd - 0.1) < 1e-9
    assert mean_sd([0.4]) == (0.4, None)
    clusters = [(1, 3), (0, 3), (2, 3), (3, 3)]
    lo, hi = cluster_bootstrap(clusters)
    assert (lo, hi) == cluster_bootstrap(clusters) and lo <= 0.5 <= hi


def test_small_samples_are_flagged_not_called_a_change():
    out = compare_measurements({1: (0, 3), 2: (1, 3)}, {1: (3, 3), 2: (3, 3)}, base_rounds=3, new_rounds=3)
    assert out["verdict"] == "insufficient_data"
    assert any("prompt" in w for w in out["warnings"])
    assert sample_warnings(rounds=1, prompts=20, responses=20)


def test_clear_change_across_many_prompts_and_rounds():
    base = {p: (0, 3) for p in range(12)}
    new = {p: (3, 3) for p in range(12)}
    out = compare_measurements(base, new, base_rounds=3, new_rounds=3)
    assert out["verdict"] == "higher" and out["ci_low"] > 0
    flat = compare_measurements({p: (1, 3) for p in range(12)}, {p: (1, 3) for p in range(12)},
                                base_rounds=3, new_rounds=3)
    assert flat["verdict"] == "no_clear_change"


def test_only_shared_prompts_are_compared():
    out = compare_measurements({1: (1, 2), 2: (2, 2)}, {2: (0, 2), 3: (2, 2)}, base_rounds=2, new_rounds=2)
    assert out["common_prompts"] == 1 and out["baseline_n"] == 2
    assert compare_measurements({1: (1, 2)}, {2: (1, 2)}, base_rounds=2, new_rounds=2)["verdict"] == "not_comparable"
