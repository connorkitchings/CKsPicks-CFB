"""E2 look 13 scoring: truth table, Amendment 16 counting, outcome vector, bytes."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_decisions, e2_layer
from scripts.research import e2_look13_scoring as scoring
from scripts.research import e2_supplement_worker as sup
from scripts.research import e2_synthetic_worker as core

RESAMPLES = 500
SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)


# ------------------------------------------------------------------ toy world
def toy_structure() -> core.StudyStructure:
    """Seven seasons of 5 weeks x 2 games among 8 teams per season."""
    rng = np.random.default_rng(1)
    cols: dict[str, list] = {
        k: [] for k in ("season", "week", "game", "home", "team", "opp")
    }
    game = 0
    for season in SEASONS:
        for week in range(1, 6):
            order = rng.permutation(8)
            for pair in range(2):
                a, b = order[2 * pair], order[2 * pair + 1]
                game += 1
                for team, opp, home in ((a, b, True), (b, a, False)):
                    for key, value in zip(
                        cols, (season, week, game, home, team, opp), strict=True
                    ):
                        cols[key].append(value)
    c = {k: np.array(v) for k, v in cols.items()}
    n = len(c["season"])
    inputs = rng.normal(size=(n, 5))
    inputs[rng.random((n, 5)) < 0.03] = np.nan
    plc_int = np.stack([inputs.copy() for _ in range(20)])
    plc_add = np.stack([inputs.copy() for _ in range(20)])
    for m in range(20):
        plc_int[m][:, 3:] = np.roll(inputs[:, 3:], m + 1, axis=0)
        plc_add[m] = np.roll(inputs, 3 * (m + 1), axis=0)
    return core.StudyStructure(
        season=c["season"],
        week=c["week"],
        game_id=c["game"],
        is_home=c["home"],
        inputs=inputs,
        blend=27 + rng.normal(0, 3, n),
        plc_int=plc_int,
        plc_add=plc_add,
        geo_week=c["season"] * 100 + c["week"],
        geo_game=c["game"],
        geo_offense=c["season"] * 100 + c["team"],
        geo_defense=c["season"] * 100 + c["opp"],
        resamples=RESAMPLES,
    )


@pytest.fixture(scope="module")
def structure() -> core.StudyStructure:
    return toy_structure()


def synthetic_y(s, add_rms: float, int_rms: float, seed: int) -> np.ndarray:
    def unit(basis):
        return basis / np.sqrt(np.mean(basis[s.headline] ** 2))

    rng = np.random.default_rng(seed)
    return (
        s.arrays["blend"]
        + add_rms * unit(s.add_basis)
        + int_rms * unit(s.int_basis)
        + rng.normal(0, 1, s.n_rows)
    )


@pytest.fixture(scope="module")
def v5_offsets(structure) -> np.ndarray:
    """Strictly positive per-row V5 errors with home and away of different size."""
    rng = np.random.default_rng(9)
    n = len(structure.table)
    home = structure.table["is_home"].to_numpy()
    return np.where(home, rng.uniform(1, 2, n), rng.uniform(0.2, 0.5, n))


@pytest.fixture(scope="module")
def interaction_look(structure):
    y = synthetic_y(structure, 3, 8, 11)
    return y, scoring.compute_look(structure, y, None)


# ------------------------------------------------------------------ 1. truth table
def test_no_signal_gives_a_null_disposition_and_no_support():
    s = toy_structure()
    result = scoring.compute_look(s, synthetic_y(s, 0, 0, 21), None)
    decision = result["decision"]
    assert decision["status"] == "ok"
    assert decision["disposition"].startswith(("Inconclusive", "Close"))
    assert decision["additive_label"] in ("ruled out", "inconclusive")
    assert decision["S_int"] is False and decision["S_add"] is False


def test_strong_interaction_gives_the_supported_interaction_disposition(
    interaction_look,
):
    decision = interaction_look[1]["decision"]
    assert decision["S_int"] is True
    assert decision["disposition"].startswith("Interaction supported above delta")
    assert decision["record"] is None


def test_additive_only_signal_gives_the_additive_label_and_record(structure):
    result = scoring.compute_look(structure, synthetic_y(structure, 6, 0, 22), None)
    decision = result["decision"]
    assert decision["S_add"] is True and decision["S_int"] is False
    assert decision["additive_label"] == "supported above delta"
    assert decision["disposition"].startswith("Close")
    assert decision["record"] == "additive-only improvement; no interaction claim"


# ------------------------------------------------------------------ 2. Amendment 16
def _perfect_and_bad(structure, v5_offsets):
    """actual, V5 predictions, a perfect fit, and a fit five times worse than V5."""
    actual = np.random.default_rng(3).normal(27, 5, len(structure.table))
    return actual, actual + v5_offsets, actual.copy(), actual - 5 * v5_offsets


def test_n_clear_counts_exactly_the_fits_that_clear_the_gates(structure, v5_offsets):
    actual, v5, perfect, bad = _perfect_and_bad(structure, v5_offsets)
    preds = {
        "int_plc": np.stack([perfect] * 7 + [bad] * 13),
        "add_plc": np.stack([perfect] * 20),
    }
    out = scoring._amendment16(structure, actual, preds, v5)
    assert out["int_plc"]["n_fits"] == 20
    assert out["int_plc"]["n_clear"] == 7
    assert [f["team"]["passed"] for f in out["int_plc"]["fits"]] == [True] * 7 + [
        False
    ] * 13
    assert out["add_plc"]["n_clear"] == 20
    assert out["add_plc"]["aggregate"]["clears"] is True
    assert out["int_plc"]["aggregate"]["clears"] is False


def test_aggregate_control_is_the_mean_of_variant_losses_not_the_loss_of_the_mean(
    structure, v5_offsets
):
    actual, v5, _, _ = _perfect_and_bad(structure, v5_offsets)
    # Variants err by +-1 on every row: each has team loss 1, their average has loss 0.
    signs = np.where(np.arange(20) % 2 == 0, 1.0, -1.0)[:, None]
    plc = actual + signs
    assert np.allclose(plc.mean(axis=0), actual)
    out = scoring._amendment16(structure, actual, {"int_plc": plc, "add_plc": plc}, v5)
    games = e2_decisions._games(structure.table)
    v5_team_loss = e2_decisions._metrics(games, actual, v5)["team"].mean()
    team = out["int_plc"]["aggregate"]["team"]
    assert team["gain"] == pytest.approx(v5_team_loss - 1.0)
    assert team["gain"] != pytest.approx(v5_team_loss)  # loss of the mean would be 0


# ------------------------------------------------------------------ 3. integrity
def test_invalid_evaluation_item_gives_no_disposition(structure):
    result = scoring.compute_look(
        structure, synthetic_y(structure, 0, 0, 5), None, integrity={"outcomes"}
    )
    decision = result["decision"]
    assert decision["status"] == "invalid_evaluation"
    assert decision["disposition"] is None and decision["additive_label"] is None
    assert result["evaluation"]["status"] == "invalid_evaluation"
    assert result["by_season"] == {} and result["early_weeks"] == {}


def test_missing_v5_makes_amendment16_unavailable_and_flags_v5_integrity(
    interaction_look,
):
    result = interaction_look[1]
    assert result["amendment16"] == {"status": "unavailable"}
    assert "v5" in result["decision"]["integrity_failures"]
    assert result["decision"]["status"] == "ok"
    assert result["predictions"]["v5"].isna().all()


def test_v5_team_points_produce_a_populated_amendment16(
    structure, interaction_look, v5_offsets
):
    y = interaction_look[0]
    v5 = y[structure.headline] + v5_offsets
    result = scoring.compute_look(structure, y, v5)
    assert result["amendment16"]["status"] == "ok"
    assert "v5" not in result["decision"]["integrity_failures"]
    assert result["amendment16"]["int_plc"]["n_fits"] == 20


@pytest.mark.parametrize("bad", [np.full(3, 1.0), None])
def test_outcome_vector_of_the_wrong_shape_or_non_finite_is_rejected(structure, bad):
    y = np.zeros(structure.n_rows + 1) if bad is None else bad
    with pytest.raises(ValueError, match="y must be finite"):
        scoring.compute_look(structure, y, None)
    y = np.zeros(structure.n_rows)
    y[0] = np.nan
    with pytest.raises(ValueError, match="y must be finite"):
        scoring.compute_look(structure, y, None)


# ------------------------------------------------------------------ 4. supplement equality
def test_compute_look_equals_the_supplement_record_for_procedure_e_on_the_same_synthetic_y():
    s = toy_structure()
    scenario = sup.SupplementScenario("R", 0.8, 0.8, "D3", "gaussian", "eq")
    calibration = {
        "settings": {
            scenario.setting: core.calibrate_setting(
                scenario.error, scenario.dependence, draws=4000
            )
        },
        "signals": core.signal_coefficients(s.add_basis, s.int_basis, s.headline),
    }
    signals = sup.signal_table(s, calibration)
    record, _ = sup.simulate_supplement(
        s, calibration, signals, scenario, 1, oracle_draws=2, procedures=("E",)
    )
    mean = (
        s.arrays["blend"]
        + signals.coefficients["additive"]["0.8"] * signals.add_basis
        + signals.coefficients["interaction"]["eq"]["0.8"] * signals.int_bases["eq"]
    )
    rng = np.random.default_rng(record["seed"])
    y = mean + core.draw_noise(
        rng,
        s.geometry,
        calibration["settings"][scenario.setting]["sigma"],
        scenario.dependence,
        scenario.error,
    )
    result = scoring.compute_look(s, y, None)
    shared = record["E"]
    assert set(shared) >= {"comparisons", "disposition", "stability_detail", "folds"}
    for key, value in shared.items():
        assert result["evaluation"][key] == value, key
    decision = result["decision"]
    assert decision["disposition"] == shared["disposition"]
    assert decision["additive_label"] == shared["additive_label"]
    assert decision["record"] == shared["record"]
    assert decision["classes"] == shared["classes"]


# ------------------------------------------------------------------ 5. outcome vector
def frames(s, y):
    """Training and headline game frames carrying the points implied by `y`."""
    a = s.arrays
    rows = pd.DataFrame({k: a[k] for k in ("season", "game_id", "is_home")})
    rows["points"] = y
    wide = (
        rows.pivot(index=["season", "game_id"], columns="is_home", values="points")
        .rename(columns={True: "home_points", False: "away_points"})
        .reset_index()
    )
    headline = wide["season"] >= core.SEASONS_HEADLINE[0]
    return wide[~headline].reset_index(drop=True), wide[headline].reset_index(drop=True)


@pytest.fixture(scope="module")
def targets(structure):
    y = np.random.default_rng(4).normal(27, 7, structure.n_rows)
    return (y, *frames(structure, y))


def test_outcome_vector_covers_every_structure_row_from_both_frames(structure, targets):
    y, training, headline = targets
    built = scoring.build_outcome_vector(structure, training, headline)
    assert built.shape == (structure.n_rows,)
    assert np.array_equal(built, y)
    coverage = scoring.outcome_coverage(structure, training, headline)
    assert coverage["unmatched_structure_rows"] == 0
    assert coverage["extra_frame_games"] == 0
    assert sum(coverage["matched_rows_by_season"].values()) == structure.n_rows
    assert set(coverage["matched_rows_by_season"]) == set(SEASONS)


def test_headline_only_input_raises(structure, targets):
    _, training, headline = targets
    with pytest.raises(ValueError, match="wrong season range"):
        scoring.build_outcome_vector(structure, headline, headline)
    with pytest.raises(ValueError, match="no outcome"):
        scoring.build_outcome_vector(structure, training.iloc[0:0], headline)


def test_swapped_frames_raise(structure, targets):
    _, training, headline = targets
    with pytest.raises(ValueError, match="wrong season range"):
        scoring.build_outcome_vector(structure, headline, training)


def test_duplicated_games_raise(structure, targets):
    _, training, headline = targets
    doubled = pd.concat([training, training.iloc[:1]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicated"):
        scoring.build_outcome_vector(structure, doubled, headline)


def test_unmatched_structure_rows_raise_and_extra_games_are_counted(structure, targets):
    _, training, headline = targets
    with pytest.raises(ValueError, match="2 structure rows have no outcome"):
        scoring.build_outcome_vector(structure, training.iloc[1:], headline)
    extra = training.assign(game_id=training["game_id"] + 10_000)
    both = pd.concat([training, extra], ignore_index=True)
    coverage = scoring.outcome_coverage(structure, both, headline)
    assert coverage["extra_frame_games"] == len(extra)


def test_non_finite_or_missing_columns_raise(structure, targets):
    _, training, headline = targets
    broken = training.copy()
    broken.loc[0, "home_points"] = np.nan
    with pytest.raises(ValueError, match="non-finite"):
        scoring.build_outcome_vector(structure, broken, headline)
    with pytest.raises(ValueError, match="needs columns"):
        scoring.build_outcome_vector(
            structure, training.drop(columns="season"), headline
        )


def test_2022_fold_trains_on_exactly_the_training_rows(structure, targets):
    _, training, headline = targets
    y = scoring.build_outcome_vector(structure, training, headline)
    folds = scoring.compute_look(structure, y, None)["folds"]
    train_rows = int(np.isin(structure.arrays["season"], (2018, 2019, 2021)).sum())
    assert folds[0]["season"] == 2022
    assert folds[0]["n_train"] == train_rows
    assert folds[1]["n_train"] > train_rows


# ------------------------------------------------------------------ V5 alignment
def test_v5_team_points_are_total_plus_signed_margin_over_two(structure):
    t = structure.table
    games = t.drop_duplicates(["season", "game_id"])[["season", "game_id"]]
    long = pd.concat(
        [
            games.assign(target="margin", prediction=7.0),
            games.assign(target="total", prediction=50.0),
        ]
    )
    team = scoring.align_v5_team_points(structure, long)
    assert np.allclose(team, np.where(t["is_home"], 28.5, 21.5))
    with pytest.raises(ValueError, match="lacks"):
        scoring.align_v5_team_points(structure, long[long["target"] == "total"])


# ------------------------------------------------------------------ 6. serialisation
def test_serialize_is_deterministic_and_keys_are_the_output_names(interaction_look):
    result = interaction_look[1]
    first = scoring.serialize_outputs(result)
    second = scoring.serialize_outputs(result)
    assert tuple(first) == scoring.OUTPUT_NAMES
    assert first == second
    assert all(isinstance(b, bytes) and b for b in first.values())


def test_predictions_and_outcomes_are_separate_frames(interaction_look):
    result = interaction_look[1]
    predictions, outcomes = result["predictions"], result["outcomes"]
    assert "points" not in predictions.columns
    assert list(outcomes.columns) == ["season", "game_id", "is_home", "points"]
    assert not {"blend", "add", "int", "v5"} & set(outcomes.columns)
    assert len(predictions) == len(outcomes)


def test_recomputing_the_look_gives_identical_bytes(structure, interaction_look):
    y, result = interaction_look
    again = scoring.compute_look(structure, y, None)
    assert scoring.serialize_outputs(again) == scoring.serialize_outputs(result)


# ------------------------------------------------------------------ 7. frozen constants
def test_frozen_constants_are_unchanged():
    assert e2_decisions.DELTA == 0.03
    assert e2_decisions.ALPHA == 0.05
    assert e2_decisions.SEASON_TOLERANCE == 0.10
    assert e2_decisions.EARLY_WEEK_MAX == 4
    assert e2_decisions.FAMILY == ("H_int", "H_add")
    assert e2_decisions.STABILITY_METRICS == ("team", "margin", "total")
    assert e2_layer.TAU_MAIN == 0.50
    assert e2_layer.TAU_INTERACTION == 0.25
    assert scoring.METRICS == e2_decisions.STABILITY_METRICS
    assert scoring.FAMILY == "v6_e2_matchup_interaction"
    assert scoring.ARM == "e2_matchup_interaction"
    assert scoring.EXPECTED_LOOK == 13
    assert core.SEASONS_TRAIN == (2018, 2019, 2021)
    assert core.SEASONS_HEADLINE == (2022, 2023, 2024, 2025)
