from __future__ import annotations

import numpy as np
import pytest
from scipy.linalg import lstsq

from cks_picks_cfb.ratings_lab import e2_layer as layer
from cks_picks_cfb.ratings_lab.predictive_distributions import (
    assert_no_candidate_metric_keys,
)


def make_data(n: int = 200, seed: int = 0, missing: float = 0.1):
    rng = np.random.default_rng(seed)
    inputs = rng.normal([1, 2, 3, 4, 5], [1, 2, 0.5, 3, 1], size=(n, 5))
    inputs[rng.random(inputs.shape) < missing] = np.nan
    r = rng.normal(0, 7, size=n)
    return inputs, r


def test_ridge_closed_form_matches_augmented_least_squares():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="int")
    x, w = layer.transform(fit.params, inputs)
    design = np.hstack([x, w])
    sigma2 = np.var(r, ddof=1)
    scale = np.sqrt(sigma2) * np.concatenate(
        [np.full(5, 1 / 0.5), np.full(3, 1 / 0.25)]
    )
    augmented = np.vstack([design, np.diag(scale)])
    target = np.concatenate([r, np.zeros(8)])
    expected = lstsq(augmented, target)[0]
    got = np.concatenate([fit.ridge.beta, fit.ridge.gamma])
    assert np.allclose(got, expected, atol=1e-10)
    assert fit.ridge.sigma2 == pytest.approx(sigma2)


def test_ridge_units_scale_with_target_and_penalty_blocks_differ():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(300, 5))
    w = rng.normal(size=(300, 3))
    r = x[:, 0] * 2.0 + w[:, 0] * 2.0 + rng.normal(size=300)
    base = layer.fit_arm(x, w, r, sigma2=4.0)
    scaled = layer.fit_arm(x, w, 10 * r, sigma2=4.0)
    assert np.allclose(scaled.beta, 10 * base.beta)
    assert np.allclose(scaled.gamma, 10 * base.gamma)
    # tighter interaction prior shrinks gamma more than beta, relative to OLS
    ols = np.linalg.lstsq(np.hstack([x, w]), r, rcond=None)[0]
    assert abs(base.gamma[0] / ols[5]) < abs(base.beta[0] / ols[0])


def test_add_arm_has_no_interaction_coefficients():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="add")
    assert fit.ridge.gamma.size == 0
    assert fit.training_column_means.shape == (5,)


def test_sigma2_is_fixed_from_training_target_before_fitting():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="add")
    assert fit.ridge.sigma2 == np.var(r, ddof=1)
    explicit = layer.fit_arm(
        *layer.transform(fit.params, inputs)[:1], None, r, sigma2=1e6
    )
    assert explicit.sigma2 == 1e6
    assert np.abs(explicit.beta).max() < np.abs(fit.ridge.beta).max()


@pytest.mark.parametrize("arm", ["add", "int"])
def test_training_column_means_are_zero_with_unavailable_inputs(arm):
    inputs, r = make_data(missing=0.25)
    fit = layer.fit_fold(inputs, r, arm=arm)
    assert np.abs(fit.training_column_means).max() <= 1e-12
    report = layer.training_fit_report(fit)
    assert report["training_column_means_within_tolerance"]


def test_training_column_means_are_zero_for_placebo_arms():
    inputs, r = make_data()
    rng = np.random.default_rng(5)
    deranged = inputs.copy()
    deranged[:, 3:] = inputs[rng.permutation(len(inputs)), 3:]
    add_plc = layer.fit_fold(deranged, r, arm="add")
    int_plc = layer.fit_fold(inputs, r, arm="int", interaction_inputs=deranged)
    assert np.abs(add_plc.training_column_means).max() <= 1e-12
    assert np.abs(int_plc.training_column_means).max() <= 1e-12
    # deranged interactions are re-centered with their own m_k, not the true ones
    true_fit = layer.fit_fold(inputs, r, arm="int")
    assert not np.allclose(
        int_plc.params.interaction_means, true_fit.params.interaction_means
    )
    assert np.array_equal(int_plc.params.means, true_fit.params.means)


def test_prediction_rows_do_not_change_frozen_parameters():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="int")
    snapshot = (
        fit.params.means.copy(),
        fit.params.sds.copy(),
        fit.params.interaction_means.copy(),
        fit.ridge.beta.copy(),
        fit.ridge.gamma.copy(),
    )
    pred = make_data(50, seed=9)[0] * 100 + 1e3
    layer.layer_adjustment(fit, pred)
    layer.mean_contribution(fit, pred)
    after = (
        fit.params.means,
        fit.params.sds,
        fit.params.interaction_means,
        fit.ridge.beta,
        fit.ridge.gamma,
    )
    assert all(np.array_equal(a, b) for a, b in zip(snapshot, after))
    # prediction uses the training statistics unchanged
    x, _ = layer.transform(fit.params, pred)
    ok = ~np.isnan(pred)
    assert np.allclose(x[ok], ((pred - fit.params.means) / fit.params.sds)[ok])


def test_rows_outside_training_set_cannot_change_fold_parameters():
    inputs, r = make_data(300)
    train = slice(0, 200)
    clean = layer.fit_fold(inputs[train], r[train], arm="int")
    poisoned_inputs = inputs.copy()
    poisoned_inputs[200:] = 1e9
    poisoned_r = r.copy()
    poisoned_r[200:] = 1e9
    poisoned = layer.fit_fold(poisoned_inputs[train], poisoned_r[train], arm="int")
    assert np.array_equal(clean.params.means, poisoned.params.means)
    assert np.array_equal(
        clean.params.interaction_means, poisoned.params.interaction_means
    )
    assert np.array_equal(clean.ridge.beta, poisoned.ridge.beta)
    assert np.array_equal(clean.ridge.gamma, poisoned.ridge.gamma)


def test_unavailable_input_zeroes_main_column_and_its_interactions_after_centering():
    inputs, r = make_data(missing=0.0)
    fit = layer.fit_fold(inputs, r, arm="int")
    row = np.array([[np.nan, 1.0, 2.0, 3.0, 4.0]])  # PROE_O unavailable
    x, w = layer.transform(fit.params, row)
    assert x[0, 0] == 0.0
    assert w[0, 0] == 0.0  # I1 = PROE_O x V_D
    assert w[0, 1] != 0.0 and w[0, 2] != 0.0
    row_vd = np.array([[0.5, 1.0, 2.0, np.nan, 4.0]])  # V_D unavailable
    x, w = layer.transform(fit.params, row_vd)
    assert x[0, 3] == 0.0
    assert w[0, 0] == 0.0 and w[0, 1] == 0.0 and w[0, 2] != 0.0


def test_interaction_center_uses_only_rows_with_both_factors():
    inputs, r = make_data(missing=0.3)
    params = layer.fit_params(inputs)
    z = (inputs - params.means) / params.sds
    both = ~np.isnan(inputs[:, 0]) & ~np.isnan(inputs[:, 3])
    assert params.interaction_means[0] == pytest.approx(
        (z[both, 0] * z[both, 3]).mean()
    )
    assert params.n_interaction_zeroed[0] == (~both).sum()


def test_constant_training_column_raises_zero_variance_naming_column():
    inputs, r = make_data(missing=0.0)
    inputs[:, 2] = 3.0
    with pytest.raises(layer.ZeroVariance, match="X20_O"):
        layer.fit_fold(inputs, r)


def test_column_constant_on_available_rows_raises_zero_variance():
    inputs, r = make_data()
    inputs[:, 4] = np.where(np.isnan(inputs[:, 4]), np.nan, 2.0)
    with pytest.raises(layer.ZeroVariance, match="X20_D"):
        layer.fit_fold(inputs, r)


def test_fit_is_deterministic():
    inputs, r = make_data()
    a = layer.fit_fold(inputs, r, arm="int")
    b = layer.fit_fold(inputs, r, arm="int")
    assert np.array_equal(a.ridge.beta, b.ridge.beta)
    assert np.array_equal(a.ridge.gamma, b.ridge.gamma)
    blend = np.full(len(inputs), 24.0)
    assert np.array_equal(
        layer.predict(a, blend, inputs), layer.predict(b, blend, inputs)
    )


def test_predict_is_blend_plus_adjustment():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="int")
    x, w = layer.transform(fit.params, inputs)
    blend = np.linspace(10, 40, len(inputs))
    expected = blend + x @ fit.ridge.beta + w @ fit.ridge.gamma
    assert np.allclose(layer.predict(fit, blend, inputs), expected)


def test_difference_report_rms_and_quantiles_pooled_and_by_season():
    a = np.array([1.0, 2.0, 3.0, 4.0])
    b = np.array([0.0, 0.0, 0.0, 0.0])
    seasons = np.array([2022, 2022, 2023, 2023])
    report = layer.difference_report(a, b, seasons)
    assert report["pooled"]["rms"] == pytest.approx(np.sqrt(7.5))
    assert report["by_season"]["2022"]["rms"] == pytest.approx(np.sqrt(2.5))
    assert set(report["pooled"]["quantiles"]) == {
        "p01",
        "p05",
        "p25",
        "p50",
        "p75",
        "p95",
        "p99",
    }
    assert report["pooled"]["quantiles"]["p50"] == pytest.approx(2.5)


def test_home_away_correlation_pairs_rows_by_game():
    game_id = np.array([3, 1, 2, 1, 2, 3, 9])
    is_home = np.array([True, True, True, False, False, False, True])
    diff = np.array([3.0, 1.0, 2.0, 2.0, 4.0, 6.0, 5.0])  # game 9 has no away row
    out = layer.home_away_correlation(diff, is_home, game_id)
    assert out["n_games"] == 3
    assert out["rho"] == pytest.approx(1.0)


def test_mean_contribution_equals_coefficients_times_prediction_row_means():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="int")
    pred = make_data(80, seed=4)[0] + 0.7
    x, w = layer.transform(fit.params, pred)
    out = layer.mean_contribution(fit, pred)
    assert out["total"] == pytest.approx(
        fit.ridge.beta @ x.mean(axis=0) + fit.ridge.gamma @ w.mean(axis=0)
    )
    train_out = layer.mean_contribution(fit, inputs)
    assert abs(train_out["total"]) <= 1e-12


def test_reports_pass_real_stage_metric_key_guard():
    inputs, r = make_data()
    fit = layer.fit_fold(inputs, r, arm="int")
    rng = np.random.default_rng(2)
    preds = {
        k: rng.normal(size=60)
        for k in ("blend", "add", "int", "int_plc_m", "add_plc_m")
    }
    seasons = np.repeat([2022, 2023], 30)
    assert_no_candidate_metric_keys(layer.training_fit_report(fit))
    assert_no_candidate_metric_keys(layer.pregame_difference_reports(preds, seasons))
    assert_no_candidate_metric_keys(layer.mean_contribution(fit, inputs))
    assert_no_candidate_metric_keys(
        layer.home_away_correlation(
            preds["int"], np.arange(60) % 2 == 0, np.arange(60) // 2
        )
    )
