from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd
import pytest
from scipy import integrate, stats

from cks_picks_cfb.ratings_lab import scoring as sc


def _gauss_pmf(mu, sigma, lo=-150, hi=150):
    support = np.arange(lo, hi + 1)
    edges = np.arange(lo, hi + 2) - 0.5
    cdf = stats.norm.cdf(edges, mu, sigma)
    pmf = np.diff(cdf)
    return support, pmf / pmf.sum()


# --------------------------------------------------------------- CRPS
@pytest.mark.parametrize("y", [-3, 0, 4, 9, 20])
def test_integer_crps_point_mass_equals_absolute_error(y):
    support = np.arange(0, 8)
    pmf = np.zeros(8)
    pmf[4] = 1.0
    assert sc.integer_crps(support, pmf, y) == pytest.approx(abs(y - 4))
    assert sc.integer_crps([4], [1.0], y) == pytest.approx(abs(y - 4))


def test_integer_crps_matches_brute_force_over_wide_range():
    rng = np.random.default_rng(1)
    support = np.arange(-4, 6)
    pmf = rng.random(10)
    pmf /= pmf.sum()
    for y in (-9, -4, 0, 5, 12):
        ks = np.arange(-50, 50)
        cdf = np.array([pmf[support <= k].sum() for k in ks])
        brute = ((cdf - (y <= ks)) ** 2).sum()
        assert sc.integer_crps(support, pmf, y) == pytest.approx(brute, abs=1e-12)


def test_integer_crps_of_discretised_gaussian_converges_to_closed_form():
    support, pmf = _gauss_pmf(3.0, 10.0)
    expected = sc.gaussian_crps(3.0, 10.0, 7.0)
    assert sc.integer_crps(support, pmf, 7) == pytest.approx(expected, abs=0.02)


@pytest.mark.parametrize(
    "pmf",
    [np.array([0.5, 0.6]), np.array([-0.1, 1.1]), np.array([0.5, 0.4])],
)
def test_integer_crps_rejects_bad_pmf(pmf):
    with pytest.raises(ValueError):
        sc.integer_crps([0, 1], pmf, 0)


def test_integer_crps_rejects_noninteger_y_and_gappy_support():
    with pytest.raises(ValueError):
        sc.integer_crps([0, 1], [0.5, 0.5], 0.5)
    with pytest.raises(ValueError):
        sc.integer_crps([0, 2], [0.5, 0.5], 0)


def test_gaussian_crps_matches_numerical_integration():
    mu, sigma, y = 2.0, 3.0, -1.5
    cdf = lambda x: stats.norm.cdf(x, mu, sigma)  # noqa: E731
    below = integrate.quad(lambda x: cdf(x) ** 2, -60, y)[0]
    above = integrate.quad(lambda x: (1 - cdf(x)) ** 2, y, 60)[0]
    assert sc.gaussian_crps(mu, sigma, y) == pytest.approx(below + above, abs=1e-7)


@pytest.mark.parametrize(
    "mu,sigma,y",
    [(0, 0, 1), (0, -1, 1), (np.nan, 1, 1), (0, 1, np.inf)],
)
def test_gaussian_crps_rejects_invalid(mu, sigma, y):
    with pytest.raises(ValueError):
        sc.gaussian_crps(mu, sigma, y)


# --------------------------------------------------------------- probability scores
def test_win_probability_sign_convention():
    assert sc.win_probability(0.0, 10.0) == pytest.approx(0.5)
    assert sc.win_probability(10.0, 10.0) == pytest.approx(stats.norm.cdf(1))
    assert sc.win_probability(-10.0, 10.0) < 0.5


def test_log_loss_clips_at_both_bounds():
    ones, zeros = np.array([1.0, 1.0]), np.array([0.0, 0.0])
    p = np.array([0.0, 1.0])
    ll = sc.log_loss(p, np.array([1.0, 0.0]))
    assert ll == pytest.approx(-np.log(0.001))
    assert sc.log_loss(p, np.array([0.0, 1.0])) == pytest.approx(-np.log(0.999))
    # scalar clip means [eps, 1 - eps]
    assert sc.log_loss(np.array([0.0]), np.array([1.0]), clip=1e-9)[0] == pytest.approx(
        -np.log(1e-9)
    )
    assert sc.log_loss(ones * 0.5, ones)[0] == pytest.approx(np.log(2))
    assert sc.log_loss(zeros + 0.5, zeros)[0] == pytest.approx(np.log(2))


def test_brier_uses_unclipped_probability():
    assert sc.brier(np.array([0.0]), np.array([1.0]))[0] == 1.0


def test_recalibration_recovers_known_intercept_and_slope():
    rng = np.random.default_rng(7)
    x = rng.normal(0, 1.5, 40_000)
    p = stats.logistic.cdf(x)
    y = (rng.random(x.size) < stats.logistic.cdf(0.3 + 0.8 * x)).astype(float)
    a, b = sc.recalibration(p, y)
    assert a == pytest.approx(0.3, abs=0.05)
    assert b == pytest.approx(0.8, abs=0.05)


# --------------------------------------------------------------- intervals
def test_gaussian_interval_and_coverage_of_known_interval():
    lo, hi = sc.equal_tail_interval(np.zeros(100_000), np.ones(100_000), 0.9)
    assert hi[0] == pytest.approx(stats.norm.ppf(0.95))
    y = np.random.default_rng(3).normal(size=100_000)
    out = sc.interval_coverage_width(lo, hi, y, 0.9)
    assert out["coverage"] == pytest.approx(0.9, abs=0.005)
    assert out["mean_width"] == pytest.approx(2 * stats.norm.ppf(0.95))


def test_integer_interval_is_equal_tail_on_a_pmf():
    support = np.arange(1, 11)
    pmf = np.full(10, 0.1)
    assert sc.integer_equal_tail_interval(support, pmf, 0.8) == (1, 9)
    coverage = sc.interval_coverage_width([1.0, 1.0], [9.0, 9.0], [5.0, 10.0], 0.8)
    assert coverage["coverage"] == 0.5


# --------------------------------------------------------------- bootstrap
def _blocks(n_blocks=12, per=8):
    return np.repeat(np.arange(n_blocks), per)


def test_block_index_matrix_is_deterministic_and_shared_across_arms():
    blocks = _blocks()
    first = sc.block_index_matrix(blocks, replicates=50, seed=5)
    second = sc.block_index_matrix(blocks, replicates=50, seed=5)
    assert np.array_equal(first.matrix, second.matrix)
    assert first.matrix.shape == (50, 12)
    rng = np.random.default_rng(11)
    arm_a, arm_b = rng.normal(size=len(blocks)), rng.normal(size=len(blocks))
    # identical picks: perfectly correlated inputs give identical replicates
    boot_a = sc.block_bootstrap(arm_a, blocks, first)["replicates"]
    boot_2a = sc.block_bootstrap(2 * arm_a, blocks, first)["replicates"]
    assert np.allclose(boot_2a, 2 * boot_a)
    assert not np.allclose(
        sc.block_bootstrap(arm_b, blocks, first)["replicates"], boot_a
    )


def test_block_index_matrix_draws_one_call_per_replicate_from_shared_rng():
    blocks = _blocks()
    rng = np.random.default_rng(9)
    sc.block_index_matrix(blocks, replicates=3, rng=rng)
    ref = np.random.default_rng(9)
    for _ in range(3):
        ref.integers(0, 12, 12)
    assert rng.integers(0, 1000) == ref.integers(0, 1000)


def test_block_bootstrap_matches_manual_weighted_replicates():
    blocks = np.array([0, 0, 0, 1, 2, 2])
    diff = np.array([1.0, 2.0, 3.0, 10.0, -1.0, -3.0])
    index = sc.block_index_matrix(blocks, replicates=20, seed=2)
    out = sc.block_bootstrap(diff, blocks, index)
    sums, counts = np.array([6.0, 10.0, -4.0]), np.array([3.0, 1.0, 2.0])
    manual = [sums[p].sum() / counts[p].sum() for p in index.matrix]
    assert np.allclose(out["replicates"], manual)
    assert out["se"] == pytest.approx(np.std(manual))


def test_block_bootstrap_rejects_a_different_block_set():
    index = sc.block_index_matrix(_blocks(12), replicates=10)
    with pytest.raises(ValueError, match="blocks differ"):
        sc.block_bootstrap(np.ones(80), _blocks(10), index)


def test_mde_projection_falls_with_target_and_equals_observed_at_n():
    assert sc.mde(0.1, 500) == pytest.approx(sc.Z_POWER * 0.1)
    assert sc.mde(0.1, 500, 500) == sc.mde(0.1, 500)
    assert sc.mde(0.1, 500, 2000) < sc.mde(0.1, 500, 1000) < sc.mde(0.1, 500)
    assert sc.mde(0.1, 500, 2000) == pytest.approx(sc.Z_POWER * 0.1 * 0.5)


# --------------------------------------------------------------- dyadic SE
def test_dyadic_se_equals_game_level_when_no_team_is_shared():
    rng = np.random.default_rng(4)
    diff = rng.normal(size=200)
    home, away = np.arange(200), np.arange(200, 400)
    out = sc.dyadic_team_se(diff, home, away)
    assert out["se"] == pytest.approx(diff.std(ddof=0) / np.sqrt(200))
    assert not out["floored"]


def test_dyadic_se_exceeds_game_level_with_positive_shared_team_correlation():
    rng = np.random.default_rng(5)
    teams = 30
    effect = rng.normal(size=teams)
    home = rng.integers(0, teams, 600)
    away = (home + rng.integers(1, teams, 600)) % teams
    diff = effect[home] + effect[away] + rng.normal(0, 0.3, 600)
    out = sc.dyadic_team_se(diff, home, away)
    assert out["se"] > 2 * diff.std(ddof=0) / np.sqrt(600)
    assert not out["floored"]


def test_dyadic_se_counts_a_rematch_once():
    diff = np.array([1.0, -1.0])
    out = sc.dyadic_team_se(diff, np.array([1, 2]), np.array([2, 1]))
    # S is all ones: V = (sum e)^2 / n^2 = 0, floored at sum(e^2)/n^2 = 0.5
    e = diff - diff.mean()
    assert out["floored"]
    assert out["se"] == pytest.approx(np.sqrt((e**2).sum()) / 2)


def test_dyadic_se_negative_shared_team_correlation_triggers_floor():
    # games alternate sign among shared-team pairs: V < game-level variance
    diff = np.array([1.0, -1.0, 1.0, -1.0])
    home = np.array([1, 1, 2, 2])
    away = np.array([3, 4, 5, 6])
    out = sc.dyadic_team_se(diff, home, away)
    assert out["floored"]
    assert out["se"] == pytest.approx(np.sqrt(4) / 4)


def test_paired_summary_reports_all_fields_and_projected_mde():
    rng = np.random.default_rng(8)
    n = 96
    blocks = np.repeat(np.arange(12), 8)
    diff = rng.normal(0.2, 1.0, n)
    home, away = rng.integers(0, 20, n), rng.integers(20, 40, n)
    index = sc.block_index_matrix(blocks, replicates=200, seed=1)
    s = sc.paired_summary(diff, blocks, index, home, away, n_target=4 * n)
    assert s["n"] == n
    assert s["per_game_sd"] == pytest.approx(diff.std(ddof=1))
    assert s["game_level_se"] == pytest.approx(diff.std(ddof=1) / np.sqrt(n))
    assert s["mde_observed"] == pytest.approx(sc.Z_POWER * s["season_week_block_se"])
    assert s["mde_projected"] == pytest.approx(s["mde_observed"] / 2)
    assert s["design_effect_se_ratio"] == pytest.approx(
        s["season_week_block_se"] / s["game_level_se"]
    )
    assert sc.paired_summary(diff, blocks, index, home, away)["mde_projected"] == (
        pytest.approx(s["mde_observed"])
    )


def test_paired_summary_zero_variance_reports_nan_ratio_without_warning():
    rng = np.random.default_rng(8)
    n = 96
    blocks = np.repeat(np.arange(12), 8)
    diff = np.zeros(n)
    home, away = rng.integers(0, 20, n), rng.integers(20, 40, n)
    index = sc.block_index_matrix(blocks, replicates=200, seed=1)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        s = sc.paired_summary(diff, blocks, index, home, away)
    assert math.isnan(s["design_effect_se_ratio"])


# --------------------------------------------------------------- permutation
def _frame():
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "season": np.repeat([2021, 2022, 2023], 40),
            "mu": rng.normal(size=120),
            "shape_a": rng.normal(size=120),
            "shape_b": rng.normal(size=120),
        }
    )


def test_within_season_permutation_stays_in_season_and_keeps_frozen_means():
    frame = _frame()
    out = sc.within_season_permutation(frame, ["shape_a", "shape_b"], seed=3)
    assert out["mu"].equals(frame["mu"])
    assert not out["shape_a"].equals(frame["shape_a"])
    for _, g in frame.groupby("season"):
        for col in ("shape_a", "shape_b"):
            assert np.allclose(
                np.sort(out.loc[g.index, col]), np.sort(g[col]), atol=0, rtol=0
            )


def test_within_season_permutation_is_seed_deterministic():
    frame = _frame()
    one = sc.within_season_permutation(frame, ["shape_a"], seed=3)
    two = sc.within_season_permutation(frame, ["shape_a"], seed=3)
    other = sc.within_season_permutation(frame, ["shape_a"], seed=4)
    assert one.equals(two)
    assert not one.equals(other)


def test_recenter_pmf_hits_target_mean():
    support, pmf = _gauss_pmf(2.0, 12.0, -60, 60)
    out = sc.recenter_pmf(support, pmf, -3.5)
    assert out.sum() == pytest.approx(1.0, abs=1e-12)
    assert float(out @ support) == pytest.approx(-3.5, abs=1e-8)
    with pytest.raises(ValueError):
        sc.recenter_pmf(support, pmf, 100.0)
