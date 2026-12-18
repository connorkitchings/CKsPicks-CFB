from __future__ import annotations

import itertools
from functools import cmp_to_key

import numpy as np
import pytest
from scipy import stats

from cks_picks_cfb.ratings_lab import predictive_distributions as pdist
from cks_picks_cfb.ratings_lab import scoring as sc


# --------------------------------------------------------------- fixtures
def _weighted_sample(rng, mu, sigma, log_weights, key_magnitudes, n):
    """Draw regulation margins from a unit-bin PMF with key-number weights."""
    k = np.arange(-120, 121)
    out = np.empty(n, dtype=int)
    for i in range(n):
        lp = pdist._log_bin_masses(mu[i], sigma[i], k)
        for m, lw in zip(key_magnitudes, log_weights):
            lp[np.abs(k) == m] += lw
        p = np.exp(lp - lp.max())
        out[i] = rng.choice(k, p=p / p.sum())
    return out


@pytest.fixture(scope="module")
def d_model():
    return pdist.DModel(
        key_magnitudes=pdist.KEY_MAGNITUDES_D,
        log_weights=np.array([0.3, 0.2, 0.1]),
        ot_magnitudes=np.array([1, 3, 7]),
        ot_probs=np.array([0.3, 0.5, 0.2]),
    )


# --------------------------------------------------------------- PMFs / CRPS
def test_rounded_gaussian_pmf_has_unit_mass_mean_and_win_probability():
    pmf = pdist.rounded_gaussian_pmf(6.0, 14.0)

    assert pmf.probs.sum() == pytest.approx(1.0, abs=1e-12)
    assert pmf.mean() == pytest.approx(6.0, abs=1e-6)
    assert pmf.home_win_probability() == pytest.approx(
        stats.norm.cdf((6.0 - 0.5) / 14.0), abs=1e-9
    )


def test_rounded_gaussian_pmf_mirrored_margins_give_mirrored_pmf():
    up = pdist.rounded_gaussian_pmf(9.0, 13.0)
    down = pdist.rounded_gaussian_pmf(-9.0, 13.0)

    np.testing.assert_allclose(up.probs, down.probs[::-1], atol=1e-15)


def test_rounded_gaussian_pmf_extreme_margin_stays_normalised():
    pmf = pdist.rounded_gaussian_pmf(70.0, 25.0)

    assert pmf.probs.sum() == pytest.approx(1.0, abs=1e-12)
    assert pmf.mean() == pytest.approx(70.0, abs=1e-6)
    assert pmf.support[-1] >= 70 + 8 * 25


@pytest.mark.parametrize("y", [-5, 3, 4, 12])
def test_crps_integer_support_point_mass_equals_absolute_error(y):
    pmf = pdist.MarginPmf(np.arange(-10, 11), np.eye(21)[14])  # all mass at 4

    assert pdist.crps_integer_support(pmf, y) == pytest.approx(abs(y - 4))


def test_crps_integer_support_charges_distance_beyond_the_support():
    pmf = pdist.MarginPmf(np.array([0, 1]), np.array([0.5, 0.5]))

    assert pdist.crps_integer_support(pmf, 5) == pytest.approx(0.25 + 4)


def test_integer_crps_of_rounded_gaussian_is_close_to_analytic():
    pmf = pdist.rounded_gaussian_pmf(3.0, 15.0)

    integer = pdist.crps_integer_support(pmf, 10)
    analytic = float(sc.gaussian_crps(3.0, 15.0, 10.0))

    assert integer == pytest.approx(analytic, abs=0.05)


def test_pmf_rejects_gappy_support_and_bad_mass():
    with pytest.raises(ValueError):
        pdist.MarginPmf(np.array([0, 2]), np.array([0.5, 0.5]))
    with pytest.raises(ValueError):
        pdist.MarginPmf(np.array([0, 1]), np.array([0.5, 0.6]))


def test_pmf_interval_matches_gaussian_percentiles_closely():
    pmf = pdist.rounded_gaussian_pmf(4.0, 16.0)

    lo, hi = pmf.interval()
    g_lo, g_hi = pdist.gaussian_interval(4.0, 16.0)

    assert abs(lo - g_lo) <= 1 and abs(hi - g_hi) <= 1


def test_score_rows_reports_every_metric_on_the_same_rows():
    rng = np.random.default_rng(1)
    mu = rng.normal(0, 10, 400)
    y = mu + rng.normal(0, 15, 400)
    p = pdist.gaussian_home_win_probability(mu, 15.0)
    lo, hi = pdist.gaussian_interval(mu, 15.0)

    out = pdist.score_rows(p, (y > 0).astype(float), lo, hi, y)

    assert out["n"] == 400
    assert 0.85 <= out["coverage"] <= 0.95
    assert out["mean_width"] == pytest.approx(float((hi - lo).mean()))
    assert 0.7 < out["recalibration_slope"] < 1.4
    assert set(out) >= {"log_loss", "brier", "recalibration_intercept"}


# --------------------------------------------------------------- arms A and B
def test_constant_sigma_is_root_of_outcome_variance():
    assert pdist.constant_sigma(324.0) == 18.0
    with pytest.raises(ValueError):
        pdist.constant_sigma(0.0)


def test_fit_scale_model_recovers_slopes_on_variable_data():
    rng = np.random.default_rng(2)
    n = 20000
    mu = rng.normal(0, 12, n)
    g = rng.integers(0, 12, n).astype(float)
    truth = pdist.ScaleModel(2.5, 0.4, 0.3)
    r = rng.normal(0, 1, n) * truth.sigma(mu, g)

    fit = pdist.fit_scale_model(mu, g, r)

    assert fit.b1 == pytest.approx(0.4, abs=0.08)
    assert fit.b2 == pytest.approx(0.3, abs=0.08)
    assert fit.b1 >= 0 and fit.b2 >= 0


def test_fit_scale_model_clamps_negative_true_slopes_to_zero():
    rng = np.random.default_rng(3)
    n = 8000
    mu = rng.normal(0, 12, n)
    g = rng.integers(0, 12, n).astype(float)
    sigma = np.exp(2.8 - 0.5 / (1 + g) - 0.2 * np.log1p(np.abs(mu) / 7))

    resid = rng.normal(0, 1, n) * sigma
    fit = pdist.fit_scale_model(mu, g, resid)

    assert fit.b1 == 0.0 and fit.b2 == 0.0
    assert np.exp(fit.b0) == pytest.approx(float(np.sqrt(np.mean(resid**2))), rel=1e-4)


def test_scale_model_week_zero_uses_full_gap_term():
    model = pdist.ScaleModel(np.log(10.0), 0.5, 0.0)

    assert model.sigma(0.0, 0.0) == pytest.approx(10.0 * np.exp(0.5))
    assert model.sigma(0.0, 3.0) == pytest.approx(10.0 * np.exp(0.5 / 4))
    with pytest.raises(ValueError):
        model.sigma(0.0, -1.0)


# --------------------------------------------------------------- scale control
def _sigma_with_cv(cv, n=1000, mean=17.0):
    pattern = np.where(np.arange(n) % 2 == 0, 1.0, -1.0)
    return mean * (1 + cv * pattern)


@pytest.mark.parametrize(
    ("cv", "expected"), [(0.0, False), (0.02, False), (0.04, True), (0.15, True)]
)
def test_scale_control_discriminating_follows_cv_against_tau(cv, expected):
    sigma = _sigma_with_cv(cv)

    assert pdist.scale_cv(sigma) == pytest.approx(cv, abs=1e-12)
    assert pdist.scale_control_discriminating(sigma) is expected


def test_d_perm_equals_d_exactly_when_scale_is_constant(d_model):
    seasons = np.repeat([2022, 2023], 6)
    g = np.tile(np.arange(6.0), 2)
    sigma = np.full(12, 17.0)
    mu = np.linspace(-14, 14, 12)

    g_perm, sigma_perm = pdist.permute_shape_inputs(seasons, g, sigma)

    for m, s, s_perm in zip(mu, sigma, sigma_perm):
        a, b = pdist.d_pmf(d_model, m, s), pdist.d_pmf(d_model, m, s_perm)
        assert np.array_equal(a.probs, b.probs)
    assert not pdist.scale_control_discriminating(sigma)


# --------------------------------------------------------------- controls
def test_permute_shape_inputs_is_seeded_within_season_and_keeps_pairs():
    seasons = np.repeat([2022, 2023, 2024], 20)
    g = np.tile(np.arange(20.0), 3)
    sigma = 10 + g + 100 * (seasons - 2022)

    g1, s1 = pdist.permute_shape_inputs(seasons, g, sigma, seed=5)
    g2, s2 = pdist.permute_shape_inputs(seasons, g, sigma, seed=5)
    g3, _ = pdist.permute_shape_inputs(seasons, g, sigma, seed=6)

    assert np.array_equal(g1, g2) and np.array_equal(s1, s2)
    assert not np.array_equal(g1, g3)
    assert not np.array_equal(g1, g)
    for season in (2022, 2023, 2024):
        rows = seasons == season
        assert sorted(g1[rows]) == sorted(g[rows])
        assert (s1[rows] == 10 + g1[rows] + 100 * (season - 2022)).all()


# --------------------------------------------------------------- arm D
def test_ot_magnitude_distribution_uses_only_verified_ot_games():
    margin = np.array([3, -3, 7, 1, 14, 3, 20])
    status = np.array(
        [
            "verified_ot",
            "verified_ot",
            "verified_ot",
            "quarantined_ot",
            "regulation",
            "verified_ot",
            "quarantined_ot",
        ]
    )

    mags, probs = pdist.ot_magnitude_distribution(margin, status)

    assert list(mags) == [3, 7]
    np.testing.assert_allclose(probs, [0.75, 0.25])


def test_missing_ot_sample_blocks_d():
    margin = np.array([3, -10, 14, 7])
    status = np.array(["regulation", "regulation", "quarantined_ot", "regulation"])

    with pytest.raises(pdist.MissingOvertimeSampleError):
        pdist.fit_arm_d(np.zeros(4), np.full(4, 15.0), margin, status)


def test_regulation_labels_zero_verified_ot_and_drop_quarantined():
    margin = np.array([3, -10, 2, 7])
    status = np.array(["verified_ot", "regulation", "quarantined_ot", "regulation"])

    labels, keep = pdist.regulation_labels(margin, status)

    assert list(labels) == [0, -10, 7]
    assert list(keep) == [True, True, False, True]
    with pytest.raises(ValueError):
        pdist.regulation_labels(margin, np.array(["x"] * 4))


def test_fit_key_weights_recovers_boosted_key_numbers():
    rng = np.random.default_rng(7)
    n = 4000
    mu = rng.normal(0, 8, n)
    sigma = np.full(n, 14.0)
    truth = np.array([-0.5, 0.6, 0.4])
    labels = _weighted_sample(rng, mu, sigma, truth, pdist.KEY_MAGNITUDES_D, n)

    fitted = pdist.fit_key_weights(mu, sigma, labels)

    assert fitted[0] == pytest.approx(-0.5, abs=0.35)
    assert fitted[1] == pytest.approx(0.6, abs=0.3)
    assert fitted[2] == pytest.approx(0.4, abs=0.3)


def test_fit_key_weights_penalty_pulls_to_zero_without_signal():
    rng = np.random.default_rng(8)
    n = 600
    mu = rng.normal(0, 8, n)
    sigma = np.full(n, 14.0)
    labels = _weighted_sample(rng, mu, sigma, np.zeros(3), pdist.KEY_MAGNITUDES_D, n)

    assert np.abs(pdist.fit_key_weights(mu, sigma, labels)).max() < 0.5


def test_fit_arm_d_ignores_quarantined_games():
    rng = np.random.default_rng(9)
    n = 500
    mu = rng.normal(0, 8, n)
    sigma = np.full(n, 14.0)
    margin = np.round(mu + rng.normal(0, 14, n)).astype(int)
    status = np.array(["regulation"] * n, dtype=object)
    status[:30] = "verified_ot"
    margin[:30] = rng.choice([-3, 3, 7, -7, 1], 30)
    status[30:60] = "quarantined_ot"
    changed = margin.copy()
    changed[30:60] += 11

    a = pdist.fit_arm_d(mu, sigma, margin, status)
    b = pdist.fit_arm_d(mu, sigma, changed, status)

    np.testing.assert_array_equal(a.log_weights, b.log_weights)
    np.testing.assert_array_equal(a.ot_probs, b.ot_probs)


@pytest.mark.parametrize("mu", [-45.0, -10.5, 0.0, 0.4, 3.0, 17.2, 45.0])
def test_d_pmf_has_no_ties_unit_mass_and_mean_mu(d_model, mu):
    pmf = pdist.d_pmf(d_model, mu, 16.0)

    assert pmf.tie_mass() == 0.0
    assert pmf.probs.sum() == pytest.approx(1.0, abs=1e-12)
    assert pmf.mean() == pytest.approx(mu, abs=1e-8)


def test_d_pmf_mirrored_margins_give_mirrored_pmf(d_model):
    up = pdist.d_pmf(d_model, 8.5, 15.0)
    down = pdist.d_pmf(d_model, -8.5, 15.0)

    np.testing.assert_allclose(up.probs, down.probs[::-1], atol=1e-12)


def test_d_pmf_moves_zero_mass_onto_ot_magnitudes(d_model):
    plain = pdist.d_pmf(
        pdist.DModel((0,), np.zeros(1), np.array([1]), np.array([1.0])), 0.0, 15.0
    )
    with_ot = pdist.d_pmf(d_model, 0.0, 15.0)
    s = with_ot.support

    assert with_ot.probs[s == 0][0] == 0.0
    assert plain.probs[plain.support == 1][0] > 0.0
    assert with_ot.probs[s == 3][0] == pytest.approx(with_ot.probs[s == -3][0])
    assert (
        with_ot.probs[s == 7][0]
        > pdist.rounded_gaussian_pmf(0.0, 15.0).probs[
            pdist.rounded_gaussian_pmf(0.0, 15.0).support == 7
        ][0]
    )


def test_d_pmf_tilt_failure_raises(monkeypatch, d_model):
    monkeypatch.setattr(pdist, "CONVERGENCE_TOL", -1.0)

    with pytest.raises(pdist.DistributionError):
        pdist.d_pmf(d_model, 5.0, 15.0)


def test_key_weight_variants_differ_in_the_expected_places():
    rng = np.random.default_rng(10)
    n = 800
    mu = rng.normal(0, 8, n)
    sigma = np.full(n, 14.0)
    margin = np.round(mu + rng.normal(0, 14, n)).astype(int)
    status = np.array(["regulation"] * n, dtype=object)
    status[:40] = "verified_ot"
    margin[:40] = rng.choice([-3, 3, 7, -7], 40)

    d = pdist.fit_arm_d(mu, sigma, margin, status)
    plc = pdist.fit_arm_d(mu, sigma, margin, status, pdist.KEY_MAGNITUDES_PLACEBO)
    no_key = pdist.fit_arm_d(mu, sigma, margin, status, pdist.KEY_MAGNITUDES_NOKEY)

    assert d.key_magnitudes == (0, 3, 7)
    assert plc.key_magnitudes == (0, 5, 9)
    assert no_key.key_magnitudes == (0,) and no_key.log_weights.shape == (1,)
    for model in (d, plc, no_key):
        pmf = pdist.d_pmf(model, 4.0, 14.0)
        assert pmf.tie_mass() == 0.0
        assert pmf.mean() == pytest.approx(4.0, abs=1e-8)


# --------------------------------------------------------------- bootstrap / Holm
def test_bootstrap_pvalue_is_one_for_non_positive_gain():
    reps = np.linspace(0.19, 0.21, 2000)

    assert pdist.bootstrap_pvalue(-0.1, reps) == 1.0
    assert pdist.bootstrap_pvalue(0.0, reps) == 1.0


def test_bootstrap_pvalue_is_capped_at_one_when_every_replicate_exceeds():
    assert pdist.bootstrap_pvalue(0.2, np.full(2000, 0.5)) == 1.0


def test_bootstrap_pvalue_minimum_attainable_is_one_in_a_thousand():
    reps = np.linspace(0.0999, 0.1001, 2000)  # Z* <= 1e-4 < G: no exceedance

    assert pdist.bootstrap_pvalue(0.1, reps) == pytest.approx(2 / 2001)
    assert 2 / 2001 == pytest.approx(0.001, abs=1e-6)


def test_bootstrap_pvalue_counts_exceedances_with_add_one():
    reps = np.concatenate([np.full(40, 0.5), np.full(1960, 0.0)])

    # G = 0.2; Z* = G* - G >= G  <=>  G* >= 0.4: the 40 high replicates.
    assert pdist.bootstrap_pvalue(0.2, reps) == pytest.approx(2 * 41 / 2001)


def test_max_p_takes_the_largest_component():
    assert pdist.max_p(0.01, 0.2, 0.05) == 0.2


def test_holm_adjust_matches_the_two_claim_formulas():
    out = pdist.holm_adjust({"B": 0.03, "D": 0.01})

    assert out["D"] == pytest.approx(0.02)
    assert out["B"] == pytest.approx(0.03)
    both = pdist.holm_adjust({"B": 0.4, "D": 0.3})
    assert both["D"] == pytest.approx(0.6) and both["B"] == pytest.approx(0.6)


def test_holm_adjust_single_claim_is_unadjusted_and_capped():
    assert pdist.holm_adjust({"B": 0.03}) == {"B": 0.03}
    assert pdist.holm_adjust({"B": 0.7, "D": 0.9})["D"] == 1.0
    assert pdist.holm_adjust({}) == {}


def test_holm_sensitivity_runs_over_three_claims():
    out = pdist.holm_sensitivity(0.01, 0.02, 0.03)

    assert out == {
        "A": pytest.approx(0.03),
        "B": pytest.approx(0.04),
        "D": pytest.approx(0.04),
    }


# --------------------------------------------------------------- V5 gates
def test_v5_gates_checks_each_registered_threshold():
    ok = dict(
        crps_gain=0.03,
        crps_gain_lb=0.01,
        slope=1.0,
        coverage=0.9,
        margin_mae_ok=True,
        total_mae_ok=True,
    )

    assert pdist.v5_gates(**ok)["eligible"] is True
    assert pdist.v5_gates(**{**ok, "crps_gain": 0.02})["crps_gain"] is False
    assert pdist.v5_gates(**{**ok, "crps_gain_lb": 0.0})["crps_gain"] is False
    assert pdist.v5_gates(**{**ok, "slope": 1.16})["slope"] is False
    assert pdist.v5_gates(**{**ok, "slope": 0.85})["slope"] is True
    assert pdist.v5_gates(**{**ok, "coverage": 0.86})["coverage"] is False
    assert pdist.v5_gates(**{**ok, "total_mae_ok": False})["eligible"] is False


# --------------------------------------------------------------- decision table
def _oracle_holm(elig_b, elig_d, p_b, p_d, family="fixed"):
    """Independent Holm over {B, D} written as threshold tests.

    `fixed`: both claims always in the family. `dropped`: an ineligible arm
    leaves the family (its own pass flag is then irrelevant to advancement).
    """
    if family == "fixed" or (elig_b and elig_d):
        small, large = min(p_b, p_d), max(p_b, p_d)
        smaller_passes = 2 * small < 0.05
        larger_passes = smaller_passes and large < 0.05
        if p_b < p_d:
            return smaller_passes, larger_passes
        if p_d < p_b:
            return larger_passes, smaller_passes
        return smaller_passes, smaller_passes and large < 0.05
    return elig_b and p_b < 0.05, elig_d and p_d < 0.05


def _oracle_finalists(advancing, gains):
    def compare(x, y):
        if abs(gains[x] - gains[y]) <= 1e-9:
            return "ABD".index(x) - "ABD".index(y)
        return -1 if gains[x] > gains[y] else 1

    return tuple(sorted(advancing, key=cmp_to_key(compare))[:2])


GAIN_CASES = [
    {"A": 0.10, "B": 0.12, "D": 0.14},
    {"A": 0.14, "B": 0.12, "D": 0.10},
    {"A": 0.12, "B": 0.14, "D": 0.10},
    {"A": 0.10, "B": 0.14, "D": 0.12},
    {"A": 0.12, "B": 0.10, "D": 0.14},
    {"A": 0.14, "B": 0.10, "D": 0.12},
    {"A": 0.12, "B": 0.12 + 5e-10, "D": 0.10},
    {"A": 0.12, "B": 0.12, "D": 0.12 - 5e-10},
]
P_GRID = [0.001, 0.02, 0.026, 0.2]


@pytest.mark.parametrize("family", ["fixed", "dropped"])
def test_decide_matches_independent_truth_table_for_every_combination(family):
    bools = (True, False)
    count = 0
    for s_a, s_b, s_d in itertools.product(bools, repeat=3):
        for lbs in itertools.product(bools, repeat=5):
            lower = {
                k: (0.01 if v else 0.0) for k, v in zip(pdist.LOWER_BOUND_KEYS, lbs)
            }
            lb_ba, lb_bperm, lb_dan, lb_dbu, lb_dplc = lbs
            for p_b, p_d in itertools.product(P_GRID, repeat=2):
                h_b, h_d = _oracle_holm(s_b, s_d, p_b, p_d, family)
                exp_b = s_b and lb_ba and lb_bperm and h_b
                exp_d = s_d and lb_dan and lb_dbu and lb_dplc and h_d
                advancing = [
                    a for a, on in (("A", s_a), ("B", exp_b), ("D", exp_d)) if on
                ]
                for gains in GAIN_CASES:
                    got = pdist.decide(
                        {"A": s_a, "B": s_b, "D": s_d},
                        gains,
                        lower,
                        {"B": p_b, "D": p_d},
                        holm_family=family,
                    )
                    assert got.arms["B"].advances == exp_b
                    assert got.arms["D"].advances == exp_d
                    assert got.arms["A"].advances == s_a
                    assert got.arms["E"].advances is False
                    assert got.finalists == _oracle_finalists(advancing, gains)
                    count += 1
    assert count == 8 * 32 * 16 * len(GAIN_CASES)


def test_decide_reports_unresolved_d_vs_b_and_lets_d_advance_alone():
    lower = {
        "B>A": -0.01,
        "B>B_perm": 0.01,
        "D>A_unitbin": 0.01,
        "D>B_unitbin": 0.01,
        "D>D_plc": 0.01,
    }
    elig = {"A": False, "B": True, "D": True}
    gains = {"A": 0.0, "B": 0.1, "D": 0.2}

    alone = pdist.decide(elig, gains, lower, {"B": 0.001, "D": 0.001})
    unresolved = pdist.decide(
        elig, gains, {**lower, "D>B_unitbin": -0.01}, {"B": 0.001, "D": 0.001}
    )

    assert alone.finalists == ("D",)
    assert alone.arms["B"].advances is False and "LB(B>A)" in alone.arms["B"].reason
    assert unresolved.finalists == ()
    assert pdist.D_VS_B_UNRESOLVED in unresolved.notes
    assert "does not establish" in unresolved.notes[0]


def test_decide_caps_finalists_at_two_and_never_fills_slots():
    lower = dict.fromkeys(pdist.LOWER_BOUND_KEYS, 0.01)
    gains = {"A": 0.1, "B": 0.2, "D": 0.3}

    three = pdist.decide(
        {"A": True, "B": True, "D": True}, gains, lower, {"B": 0.001, "D": 0.001}
    )
    one = pdist.decide(
        {"A": False, "B": False, "D": True}, gains, lower, {"B": 0.5, "D": 0.001}
    )

    assert three.finalists == ("D", "B")
    assert one.finalists == ("D",)


def test_decide_fixed_family_keeps_ineligible_arm_in_holm_and_dropped_does_not():
    lower = dict.fromkeys(pdist.LOWER_BOUND_KEYS, 0.01)
    gains = {"A": 0.0, "B": 0.1, "D": 0.1}
    elig = {"A": False, "B": True, "D": False}
    p = {"B": 0.03, "D": 0.2}

    fixed = pdist.decide(elig, gains, lower, p)
    dropped = pdist.decide(elig, gains, lower, p, holm_family="dropped")

    assert set(fixed.holm_adjusted) == {"B", "D"}
    assert fixed.holm_adjusted["B"] == pytest.approx(0.06)
    assert fixed.arms["B"].advances is False and "Holm guard" in fixed.arms["B"].reason
    assert fixed.arms["D"].reason == "fails: not V5-eligible; Holm guard"
    assert set(dropped.holm_adjusted) == {"B"}
    assert dropped.arms["B"].advances is True
    with pytest.raises(ValueError, match="holm_family"):
        pdist.decide(elig, gains, lower, p, holm_family="other")


def test_finalist_pool_follows_owner_clarification():
    lower = dict.fromkeys(pdist.LOWER_BOUND_KEYS, 0.01)
    gains = {"A": 0.12, "B": 0.30, "D": 0.20}
    lower_b_fail = {**lower, "B>A": -0.01}
    ps = {"B": 0.001, "D": 0.001}

    with_a = pdist.decide({"A": True, "B": True, "D": True}, gains, lower_b_fail, ps)
    without_a = pdist.decide(
        {"A": False, "B": True, "D": True}, gains, lower_b_fail, ps
    )
    d_ineligible = pdist.decide({"A": True, "B": True, "D": False}, gains, lower, ps)

    assert with_a.finalists == ("D", "A")  # B failed, so {A, D}
    assert without_a.finalists == ("D",)  # {D}
    assert d_ineligible.finalists == ("B", "A")  # D never enters when ineligible


# --------------------------------------------------------------- power
@pytest.mark.parametrize(
    ("se", "expected"), [(0.029, 0.932), (0.037, 0.771), (0.046, 0.585)]
)
def test_power_table_pins_single_comparison_clearance_at_effect_point_one(se, expected):
    row = next(r for r in pdist.power_table() if r["effect"] == 0.10 and r["se"] == se)

    assert row["p_clear"] == pytest.approx(expected, abs=5e-4)
    assert row["mde"] == pytest.approx(2.8016 * se)


def test_power_table_at_projected_gain_clears_above_ninety_eight_percent():
    rows = [r for r in pdist.power_table() if r["effect"] == 0.19]

    assert len(rows) == 3
    assert all(r["p_clear"] > 0.98 for r in rows)


def test_power_clearance_uses_floor_when_it_exceeds_the_significance_bar():
    assert pdist.power_clearance(0.05, 0.005) == pytest.approx(
        stats.norm.cdf((0.05 - 0.025) / 0.005)
    )


def test_pilot_se_projection_and_blend_proxies():
    assert pdist.project_pilot_se(0.05) == pytest.approx(0.05 * np.sqrt(2264 / 2998))
    proxies = pdist.blend_vs_v5_proxy_ses(0.1)
    assert proxies == {
        "crps": pytest.approx(0.0639),
        "log_loss": pytest.approx(0.004),
        "brier": pytest.approx(0.00172),
    }


def test_expected_gaussian_truth_gain_matches_closed_form():
    def closed(sigma, truth_sd):
        return np.sqrt(2 / np.pi * (sigma**2 + truth_sd**2)) - sigma / np.sqrt(np.pi)

    out = pdist.expected_crps_gain_sensitivity(
        rmse_v5=18.0, sigma_v5=18.0, rmse_a=17.0, sigma_a=17.0, n=100_000
    )

    assert out["gaussian"] == pytest.approx(closed(18, 18) - closed(17, 17), abs=2e-3)
    assert set(out) == {"gaussian", "t8", "t5"}
    assert all(v > 0 for v in out.values())


# --------------------------------------------------------------- convention offset
def test_convention_offset_study_is_deterministic_and_small():
    first = pdist.convention_offset_study(mus=(0.0, 7.0), sigmas=(12.0, 18.0))
    second = pdist.convention_offset_study(mus=(0.0, 7.0), sigmas=(12.0, 18.0))

    assert first == second
    assert len(first["grid"]) == 4
    assert first["max_abs_offset"] < 0.2
    row = first["grid"][0]
    assert row["integer_support"] == pytest.approx(
        sum(
            p
            * pdist.crps_integer_support(pdist.rounded_gaussian_pmf(0.0, 12.0), int(k))
            for k, p in zip(
                pdist.rounded_gaussian_pmf(0.0, 12.0).support,
                pdist.rounded_gaussian_pmf(0.0, 12.0).probs,
            )
        ),
        abs=1e-9,
    )
    assert row["continuous_truth"] == pytest.approx(12.0 / np.sqrt(np.pi))


# --------------------------------------------------------------- advancement simulation
def _scenario(effect, se=0.03):
    return {name: (effect, se) for name in pdist.STAT_NAMES}


@pytest.mark.parametrize("family", ["fixed", "dropped"])
def test_simulation_flags_match_decide_draw_by_draw(family):
    rng = np.random.default_rng(11)
    se = np.full(7, 0.03)
    z = rng.normal(2.0, 1.2, (300, 7))

    adv_b, adv_d = pdist._advancement_flags(z, se, family)

    for row, b, d in zip(z, adv_b, adv_d):
        gains = row * se
        got = pdist.decide(
            {
                "A": False,
                "B": bool(row[0] > 1.96 and gains[0] >= 0.025),
                "D": bool(row[3] > 1.96 and gains[3] >= 0.025),
            },
            {"A": 0.0, "B": gains[0], "D": gains[3]},
            {
                "B>A": row[1] - 1.96,
                "B>B_perm": row[2] - 1.96,
                "D>A_unitbin": row[4] - 1.96,
                "D>B_unitbin": row[5] - 1.96,
                "D>D_plc": row[6] - 1.96,
            },
            {
                "B": float(pdist._z_pvalue(row[1])),
                "D": float(pdist._z_pvalue(min(row[4], row[5]))),
            },
            holm_family=family,
        )
        assert got.arms["B"].advances == b
        assert got.arms["D"].advances == d


def test_simulation_reports_both_holm_rules_and_fixed_never_exceeds_dropped():
    row = pdist.advancement_simulation(
        {"mid": _scenario(0.06)}, draws=2000, rho_in=(0.6,), rho_btw=(0.3,)
    )[0]

    for key in ("p_B", "p_D", "p_any", "p_both"):
        assert row[key] <= row[f"{key}_dropped"]
    assert (row["p_B_dropped"], row["p_D_dropped"]) == REGRESSION_DROPPED


def test_null_fwer_comparison_fixed_is_no_larger_than_dropped_and_small():
    rows = pdist.null_fwer_comparison(draws=4000)

    assert len(rows) == 9
    assert {(r["rho_in"], r["rho_btw"]) for r in rows} == {
        (a, b) for a in (0.3, 0.6, 0.9) for b in (0, 0.3, 0.6)
    }
    for r in rows:
        assert 0 <= r["fwer_fixed"] <= r["fwer_dropped"] <= 0.05
    assert pdist.null_fwer_comparison(draws=500) == pdist.null_fwer_comparison(
        draws=500
    )


def test_simulation_extreme_effects_bracket_the_probabilities():
    strong = pdist.advancement_simulation(
        {"strong": _scenario(0.5)}, draws=400, rho_in=(0.3,), rho_btw=(0.0,)
    )[0]
    null = pdist.advancement_simulation(
        {"null": _scenario(0.0)}, draws=400, rho_in=(0.3,), rho_btw=(0.0,)
    )[0]

    assert strong["p_B"] == strong["p_D"] == strong["p_both"] == strong["p_any"] == 1.0
    assert null["p_any"] < 0.05


def test_simulation_flags_infeasible_correlations_as_psd_adjusted():
    rows = pdist.advancement_simulation(
        {"s": _scenario(0.1)}, draws=50, rho_in=(0.3, 0.9), rho_btw=(0.0, 0.6)
    )
    flags = {(r["rho_in"], r["rho_btw"]): r["psd_adjusted"] for r in rows}

    assert flags[(0.3, 0.6)] is True
    assert flags[(0.9, 0.6)] is False
    assert len(rows) == 4


def test_simulation_is_reproducible_for_a_fixed_seed():
    scenario = {"mid": _scenario(0.06)}
    a = pdist.advancement_simulation(scenario, draws=500, rho_in=(0.6,), rho_btw=(0.3,))
    b = pdist.advancement_simulation(scenario, draws=500, rho_in=(0.6,), rho_btw=(0.3,))

    assert a == b
    assert a[0]["p_both"] <= min(a[0]["p_B"], a[0]["p_D"]) <= a[0]["p_any"]


def test_simulation_fixed_seed_regression():
    row = pdist.advancement_simulation(
        {"mid": _scenario(0.06)}, draws=2000, rho_in=(0.6,), rho_btw=(0.3,)
    )[0]

    assert (row["p_B"], row["p_D"], row["p_any"], row["p_both"]) == REGRESSION_ROW


REGRESSION_ROW = (0.274, 0.2095, 0.3665, 0.117)
REGRESSION_DROPPED = (0.281, 0.2225)


# --------------------------------------------------------------- guard
@pytest.mark.parametrize(
    "key",
    [
        "crps",
        "mean_CRPS_gain",
        "log_loss",
        "brier_score",
        "coverage90",
        "mean_width",
        "recal_slope",
        "gain",
        "block_interval",
    ],
)
def test_guard_rejects_metric_keys_at_any_depth(key):
    with pytest.raises(ValueError, match="forbidden"):
        pdist.assert_no_candidate_metric_keys({"ok": 1, "nested": [{"deep": {key: 1}}]})


def test_guard_allows_verification_keys():
    pdist.assert_no_candidate_metric_keys(
        {
            "n_rows": 3483,
            "outcome_variance": {"2022": 324.0},
            "hash": "abc",
            "fold_counts": [3, 4, 5, 6],
        }
    )


# --------------------------------------------------------------- scale-control status
@pytest.mark.parametrize(
    ("cv", "status", "discriminating"),
    [
        (0.0, "constant", False),
        (0.02, "non_discriminating", False),
        (0.04, "discriminating", True),
        (0.15, "discriminating", True),
    ],
)
def test_scale_control_status_separates_identical_from_non_discriminating(
    cv, status, discriminating
):
    sigma = _sigma_with_cv(cv)

    assert pdist.scale_control_status(sigma) == status
    assert pdist.scale_control_discriminating(sigma) is discriminating
    assert pdist.TAU == 0.03


def test_non_discriminating_scale_permutation_changes_the_forecast(d_model):
    seasons = np.repeat([2022], 20)
    g = np.arange(20.0)
    sigma = _sigma_with_cv(0.02, n=20)

    _, sigma_perm = pdist.permute_shape_inputs(seasons, g, sigma)

    assert pdist.scale_control_status(sigma) == "non_discriminating"
    i = int(np.flatnonzero(sigma != sigma_perm)[0])
    assert not np.array_equal(
        pdist.d_pmf(d_model, 3.0, sigma[i]).probs,
        pdist.d_pmf(d_model, 3.0, sigma_perm[i]).probs,
    )


# --------------------------------------------------------------- scoring convergence
@pytest.mark.parametrize("mu", [-100.0, -70.0, 0.0, 70.0, 100.0])
@pytest.mark.parametrize("arm", ["rounded", "d"])
def test_builders_reproduce_the_frozen_forecasts_bit_for_bit(mu, arm, d_model):
    if arm == "rounded":
        frozen = pdist.rounded_gaussian_pmf(mu, 14.0)
        rebuilt = pdist.rounded_gaussian_builder(mu, 14.0)
    else:
        frozen = pdist.d_pmf(d_model, mu, 14.0)
        rebuilt = pdist.d_builder(d_model, mu, 14.0)
    h = int(frozen.support[-1])

    again = rebuilt(h)

    assert np.array_equal(again.support, frozen.support)
    assert np.array_equal(again.probs, frozen.probs)


@pytest.mark.parametrize("mu", [-100.0, -70.0, 70.0, 100.0])
@pytest.mark.parametrize("arm", ["rounded", "d"])
def test_scoring_convergence_extreme_margins_are_converged(mu, arm, d_model):
    if arm == "rounded":
        frozen = pdist.rounded_gaussian_pmf(mu, 14.0)
        build = pdist.rounded_gaussian_builder(mu, 14.0)
    else:
        frozen = pdist.d_pmf(d_model, mu, 14.0)
        build = pdist.d_builder(d_model, mu, 14.0)

    out = pdist.scoring_convergence(build, frozen, int(round(mu)))

    assert out["abs_crps_difference"] < 1e-8
    assert out["tail_mass_outside_frozen_support"] < 1e-8
    assert out["expanded_half_width"] >= 2 * out["frozen_half_width"]
    assert out["y_outside_frozen_support"] is False


@pytest.mark.parametrize("y", [-250, 250, 400])
def test_scoring_convergence_covers_observation_beyond_the_frozen_support(y):
    frozen = pdist.rounded_gaussian_pmf(0.0, 10.0)
    build = pdist.rounded_gaussian_builder(0.0, 10.0)
    before = frozen.probs.copy()

    out = pdist.scoring_convergence(build, frozen, y)

    assert out["y_outside_frozen_support"] is True
    assert out["expanded_half_width"] >= 2 * abs(y)
    assert out["abs_crps_difference"] < 1e-8
    assert out["crps_frozen"] > abs(y) - out["frozen_half_width"]
    assert np.array_equal(frozen.probs, before)  # forecast untouched


def test_scoring_convergence_detects_a_truncated_support():
    build = pdist.rounded_gaussian_builder(0.0, 15.0)
    truncated = build(10)

    out = pdist.scoring_convergence(build, truncated, 0)

    assert out["tail_mass_outside_frozen_support"] > 0.3
    assert out["abs_crps_difference"] > 0.1


# --------------------------------------------------------------- key-weight gradient
def _gradient_cases():
    rng = np.random.default_rng(3)
    return {
        "representative": (
            rng.uniform(-14, 14, 200),
            rng.uniform(10, 20, 200),
            rng.integers(-30, 31, 200),
        ),
        "extreme": (
            np.r_[rng.uniform(-60, 60, 100), [60.0, -60.0]],
            np.r_[rng.uniform(5, 40, 100), [5.0, 5.0]],
            np.r_[rng.integers(-80, 81, 100), [-80, 80]],
        ),
    }


@pytest.mark.parametrize("case", ["representative", "extreme"])
def test_key_weight_gradient_einsum_matches_scalar_log_sum_exp_loop(case):
    import math

    from scipy.special import logsumexp

    mu, sigma, labels = _gradient_cases()[case]
    magnitudes = pdist.KEY_MAGNITUDES_D
    half = max(
        pdist._initial_half_width(float(np.abs(mu).max()), float(sigma.max())),
        int(np.abs(labels).max()),
        max(magnitudes),
    )
    k = np.arange(-half, half + 1)
    log_bins = np.vstack([pdist._log_bin_masses(m, s, k) for m, s in zip(mu, sigma)])
    cls = np.array([(np.abs(k) == m) for m in magnitudes], dtype=float)

    for lw in (np.zeros(3), np.array([-0.5, 0.6, 0.4]), np.array([3.0, -4.0, 2.0])):
        lp = log_bins + np.einsum("k,kc->c", lw, cls)
        weights = np.exp(lp - logsumexp(lp, axis=1)[:, None])
        einsum_grad = np.einsum("ij,kj->k", weights, cls)
        loop_grad = np.zeros(len(magnitudes))
        for row in lp:
            vals = [float(v) for v in row]
            top = max(vals)
            lse = top + math.log(sum(math.exp(v - top) for v in vals))
            for j in range(len(magnitudes)):
                loop_grad[j] += sum(
                    math.exp(vals[c] - lse) for c in range(len(vals)) if cls[j, c]
                )
        assert np.isfinite(einsum_grad).all()
        assert np.abs(einsum_grad - loop_grad).max() < 1e-10


def test_fit_key_weights_and_scale_fit_raise_no_floating_point_warnings():
    import warnings

    mu, sigma, labels = _gradient_cases()["extreme"]
    g = np.arange(len(mu), dtype=float) % 7
    residual = np.random.default_rng(1).normal(0, 15, len(mu))

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        lw = pdist.fit_key_weights(mu, sigma, labels)
        pdist.fit_scale_model(mu, g, residual)
        pdist.rounded_gaussian_pmf(3.0, 14.0).mean()

    assert np.isfinite(lw).all()
