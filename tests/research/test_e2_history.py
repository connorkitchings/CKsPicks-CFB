"""Tests for `scripts.research.e2_history` on small synthetic fixtures only.

No lab data is read: Part 1 runs on miniature frames with Phase E's generator replaced
by a stub that returns known values; Part 2 runs the real measurement builder on a
small random world and shows that a deliberately leaky builder is caught.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_measurements as m
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2f
from scripts.research import e2_history as h

SEASONS = (2015, 2016, 2017, 2018, 2019, 2021)
SMALL = {"min_team_seasons": 10, "min_pairs": 10}
BASE_KICKOFF = pd.Timestamp("2015-08-29 17:00", tz="UTC")
KEYS = ["season", "week", "game_id"]


# ------------------------------------------------------------------ Part 1 fixtures
def stored_history(shift: float = 0.0) -> pd.DataFrame:
    rows = []
    for season, train in h.d.HISTORY_FOLDS.items():
        for week in (1, 2):
            for g in range(3):
                base = season + week + g
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": season * 100 + week * 10 + g,
                        "fold": season,
                        "fit_through_season": max(train),
                        "training_seasons": ",".join(map(str, train)),
                        "f3a_home": 20.0 + base + shift,
                        "f3a_away": 17.0 + base + shift,
                        "v5_home": 22.0 + base,
                        "v5_away": 19.0 + base,
                    }
                )
    frame = pd.DataFrame(rows)
    frame["blend_f3a_v5_home"] = (frame.f3a_home + frame.v5_home) / 2
    frame["blend_f3a_v5_away"] = (frame.f3a_away + frame.v5_away) / 2
    return frame


def stub_generator(stored: pd.DataFrame):
    """A `historical_generator` stand-in that reproduces `stored` from its inputs."""

    def make(early: pd.DataFrame):
        def generate(games, values):
            keyed = stored.set_index(KEYS)
            f3a = keyed[["f3a_home", "f3a_away"]]
            v5 = early.set_index(KEYS)[["v5_home", "v5_away"]]
            blend = pd.DataFrame(
                {
                    "blend_margin": (
                        f3a.f3a_home - f3a.f3a_away + v5.v5_home - v5.v5_away
                    )
                    / 2,
                    "blend_total": (
                        f3a.f3a_home + f3a.f3a_away + v5.v5_home + v5.v5_away
                    )
                    / 2,
                }
            )
            r0 = early.set_index(KEYS)[["ridge_home", "ridge_away"]].rename(
                columns={"ridge_home": "r0_home", "ridge_away": "r0_away"}
            )
            return {"f3a": f3a, "blend": blend, "r0": r0}

        return generate

    return make


def early_frame(stored: pd.DataFrame) -> pd.DataFrame:
    early = stored[[*KEYS, "v5_home", "v5_away"]].copy()
    early["ridge_home"], early["ridge_away"] = 21.0, 18.0
    return early


def receipt_for(stored: pd.DataFrame, games: int) -> bytes:
    folds = {
        str(s): {"training_seasons": list(t)} for s, t in h.d.HISTORY_FOLDS.items()
    }
    return json.dumps(
        {
            "passed": True,
            "leakage_annual_coefficient_fitting": {
                "historical_folds": folds,
                "origin_extension": {
                    "seasons_with_new_f3a_forecasts": sorted(set(stored.season))
                },
            },
            "r0_replay": {
                "games": games,
                "home_max_absolute_difference": 0.0,
                "away_max_absolute_difference": 0.0,
            },
        }
    ).encode()


@pytest.fixture
def inputs(monkeypatch) -> h.HistoryInputs:
    stored = stored_history()
    early = early_frame(stored)
    receipt = receipt_for(stored, len(early))
    monkeypatch.setattr(h, "VERIFY_RECEIPT_SHA256", sha256(receipt))
    monkeypatch.setattr(h.pe, "historical_generator", stub_generator(stored))
    games = stored[KEYS].assign(home_points=30.0, away_points=20.0)
    return h.HistoryInputs(
        games=games,
        targets=games[["season", "game_id", "home_points", "away_points"]],
        values=stored[KEYS],
        early=early,
        stored=stored,
        receipt_bytes=receipt,
    )


# ------------------------------------------------------------------ Part 1 tests
def test_recomputation_equal_to_stored_history_passes_with_per_season_report(inputs):
    report = h.verify_earlier_folds(inputs)

    assert report["passed"] is True
    comparison = report["forecast_comparison"]
    assert comparison["max_abs_difference"] <= 1e-9
    assert set(comparison["by_season"]) == {"2018", "2019", "2021"}
    columns = comparison["by_season"]["2019"]["columns"]
    assert set(columns) == set(h.STORED_COLUMNS)
    assert report["max_season_seen_in_scored_frames"] == 2021
    assert report["verify_history_receipt"]["passed"] is True
    e2f.assert_e2_guard(report)  # no real-stage metric tokens in any key


def test_difference_above_tolerance_fails_the_comparison(inputs):
    recomputed, _ = h.recompute_earlier_forecasts(
        inputs.games, inputs.values, inputs.early
    )
    drifted = recomputed.assign(blend_f3a_v5_home=recomputed.blend_f3a_v5_home + 1e-6)

    comparison = h.compare_with_stored(drifted, inputs.stored)

    assert comparison["passed"] is False
    assert comparison["by_season"]["2018"]["columns"]["blend_f3a_v5_home"][
        "max_abs_difference"
    ] == pytest.approx(1e-6, rel=1e-3)


def test_difference_below_tolerance_passes_the_comparison(inputs):
    recomputed, _ = h.recompute_earlier_forecasts(
        inputs.games, inputs.values, inputs.early
    )
    near = recomputed.assign(f3a_home=recomputed.f3a_home + 5e-10)

    assert h.compare_with_stored(near, inputs.stored)["passed"] is True


def test_mismatched_game_keys_refuse_the_comparison(inputs):
    recomputed, _ = h.recompute_earlier_forecasts(
        inputs.games, inputs.values, inputs.early
    )

    with pytest.raises(h.HistoryMismatchError):
        h.compare_with_stored(recomputed.iloc[1:], inputs.stored)


def test_fold_trained_on_a_later_season_fails_out_of_fold_provenance():
    stored = stored_history()
    stored.loc[stored.season.eq(2019), "training_seasons"] = "2015,2016,2019,2021"

    with pytest.raises(h.OutOfFoldError):
        h.check_out_of_fold(stored)


def test_fit_through_the_forecast_season_fails_out_of_fold_provenance():
    stored = stored_history()
    stored.loc[stored.season.eq(2018), "fit_through_season"] = 2018

    with pytest.raises(h.OutOfFoldError):
        h.check_out_of_fold(stored)


def test_out_of_fold_history_reports_the_frozen_fold_schedule():
    report = h.check_out_of_fold(stored_history())

    assert report["passed"] is True
    assert report["training_seasons_by_fold"]["2021"] == [2015, 2016, 2017, 2018, 2019]


def test_frame_with_a_2022_season_is_refused_before_any_computation(inputs):
    leaked = inputs.games.copy()
    leaked.loc[leaked.index[0], "season"] = 2022

    with pytest.raises(h.OutcomeIsolationError):
        h.verify_earlier_folds(h.HistoryInputs(**{**inputs.__dict__, "games": leaked}))


def test_refusal_names_every_later_season_present():
    frame = pd.DataFrame({"season": [2021, 2022, 2025]})

    with pytest.raises(h.OutcomeIsolationError, match=r"\[2022, 2025\]"):
        h.assert_no_later_seasons(frame, "scores")
    assert h.assert_no_later_seasons(frame.iloc[:1], "scores") == 2021


def test_receipt_with_a_different_hash_fails_the_receipt_binding(inputs, monkeypatch):
    monkeypatch.setattr(h, "VERIFY_RECEIPT_SHA256", "0" * 64)

    report = h.verify_earlier_folds(inputs)

    assert (
        report["verify_history_receipt"]["checks"]["receipt_sha256_matches_pin"]
        is False
    )
    assert report["passed"] is False


def test_run_history_returns_allowlisted_children_that_pass_the_stage_validation(
    inputs,
):
    env = None  # the stub loader never touches the environment
    out = h.run_history(env, load=lambda _: inputs)

    assert set(out) == {"history_reproduction.json", "receipt.json"}
    assert out["receipt.json"]["passed"] is True
    assert out["receipt.json"]["leakage_receipts_run"] is False
    e2f.validate_export("history", out, e2f.stage_identity("history", "a" * 40))


# ------------------------------------------------------------------ Part 2 fixtures
def make_world(seed=11, n_teams=16, weeks=9, plays_per_side=40):
    rng = np.random.default_rng(seed)
    teams = np.array([f"T{i:02d}" for i in range(n_teams)])
    base = rng.normal(0.0, 0.08, (n_teams, 4))
    pass_rate = rng.uniform(0.35, 0.65, n_teams)
    x20_base = rng.normal(0.0, 0.02, (n_teams, 2))
    games, plays, gid = [], [], 1000
    for season in SEASONS:
        skill = base * 0.8 + rng.normal(0.0, 0.04, base.shape)
        for week in range(1, weeks + 1):
            order = rng.permutation(n_teams)
            kickoff = (
                BASE_KICKOFF
                + pd.DateOffset(years=season - 2015)
                + pd.Timedelta(days=7 * week)
            )
            for hm, aw in zip(
                order[: n_teams // 2], order[n_teams // 2 :], strict=True
            ):
                gid += 1
                games.append((season, week, gid, kickoff, teams[hm], teams[aw], hm, aw))
        for _s, _w, g_id, _k, _home, _away, hm, aw in (
            g for g in games if g[0] == season
        ):
            for off, de in ((hm, aw), (aw, hm)):
                n = plays_per_side
                down = rng.integers(1, 5, n)
                distance = np.where(down == 1, 10, rng.integers(1, 16, n))
                ytg = rng.integers(10, 91, n)
                is_pass = rng.random(n) < np.clip(pass_rate[off], 0.05, 0.95)
                needed = np.where(distance >= ytg, ytg, distance).astype(float)
                p_succ = 0.45 + np.where(
                    is_pass, skill[off, 0] - skill[de, 2], skill[off, 1] - skill[de, 3]
                )
                success = rng.random(n) < np.clip(p_succ, 0.05, 0.95)
                big = rng.random(n) < np.clip(
                    0.06 + x20_base[off, 0] - x20_base[de, 1], 0.01, 0.2
                )
                yards = np.where(
                    big, 25.0, np.where(success, needed * 1.2, needed * 0.2)
                )
                diff = rng.integers(-20, 21, n)
                neutral = np.abs(diff) <= 14
                plays.append(
                    pd.DataFrame(
                        {
                            "season": season,
                            "game_id": g_id,
                            "offense": teams[off],
                            "defense": teams[de],
                            "quarter": rng.integers(1, 5, n),
                            "down": down,
                            "distance": distance.astype(float),
                            "yards_to_goal": ytg.astype(float),
                            "yards_gained": yards,
                            "st": 0,
                            "penalty": 0,
                            "twopoint": 0,
                            "garbage": 0,
                            "garbage_check": 0,
                            "rush_attempt": (~is_pass).astype(int),
                            "dropback": is_pass.astype(int),
                            "play_type": np.where(is_pass, "Pass Reception", "Rush"),
                            "kneel": False,
                            "spike": False,
                            "scramble_text": False,
                            "sack_text": False,
                            "neutral": neutral,
                            "diff_clip": np.where(
                                neutral, np.clip(diff, -14, 14), np.nan
                            ).astype(float),
                        }
                    )
                )
    frame = pd.DataFrame(
        [g[:6] for g in games],
        columns=["season", "week", "game_id", "kickoff_utc", "home_team", "away_team"],
    )
    frame["neutral_site"] = False
    frame["home_fbs"] = frame["away_fbs"] = True
    frame["home_points"] = frame["away_points"] = np.nan
    return pd.concat(plays, ignore_index=True), frame


def leaky_build(plays, games, *, cutoffs, **kwargs):
    """A builder that reads three weeks past every cutoff (a deliberate leak)."""
    ahead = cutoffs.assign(
        week=cutoffs.week + 3, cutoff_utc=cutoffs.cutoff_utc + pd.Timedelta(days=21)
    )
    result = m.build_profiles(plays, games, cutoffs=ahead, **kwargs)
    result.profiles["week"] -= 3
    result.profiles["cutoff_utc"] -= pd.Timedelta(days=21)
    return result


def treats_2020_as_2019(plays, games, **kwargs):
    """A builder that folds 2020 into 2019 instead of excluding it."""
    relabel = lambda f: f.assign(season=f.season.replace({2020: 2019}))  # noqa: E731
    return m.build_profiles(relabel(plays), relabel(games), **kwargs)


@pytest.fixture(scope="module")
def world():
    return make_world()


@pytest.fixture(scope="module")
def cutoffs(world):
    rows = world[1].loc[world[1].season.isin((2018, 2019, 2021))]
    out = rows.groupby(["season", "week"], as_index=False)["kickoff_utc"].min()
    return out.rename(columns={"kickoff_utc": "cutoff_utc"})


def leakage_inputs(world, cutoffs, build=m.build_profiles) -> h.LeakageInputs:
    plays, games = world
    clean = build(plays, games, cutoffs=cutoffs, **SMALL)
    return h.LeakageInputs(plays, games, cutoffs, clean, SMALL)


@pytest.fixture(scope="module")
def clean_inputs(world, cutoffs):
    return leakage_inputs(world, cutoffs)


@pytest.fixture(scope="module")
def leaky_inputs(world, cutoffs):
    return leakage_inputs(world, cutoffs, leaky_build)


# ------------------------------------------------------------------ Part 2 tests
def test_poison_changes_only_masked_rows_and_keeps_identity(world):
    plays, _ = world
    mask = plays.game_id.lt(1010).to_numpy()

    poisoned = h.poison_plays(plays, mask)

    identity = ["season", "game_id", "offense", "defense"]
    pd.testing.assert_frame_equal(poisoned[identity], plays[identity])
    pd.testing.assert_frame_equal(poisoned.loc[~mask], plays.loc[~mask])
    assert (poisoned.loc[mask, "yards_gained"] != plays.loc[mask, "yards_gained"]).all()
    assert (poisoned.loc[mask, "dropback"] != plays.loc[mask, "dropback"]).all()


@pytest.mark.parametrize("season,week", [(2018, 3), (2021, 4)])
def test_clean_builder_is_unchanged_by_poisoned_target_week_and_later_data(
    clean_inputs, season, week
):
    receipt = h.profile_poison_receipt(clean_inputs, season, week)

    assert receipt["passed"] is True
    assert receipt["profiles_unchanged"] and receipt["construction_unchanged"]
    assert receipt["expected_pass_models_unchanged"] is True
    assert receipt["values_compared"] > 0 and receipt["poisoned_play_rows"] > 0
    assert receipt["control_cutoff_moves"] is True  # the poison does reach week + 1


def test_leaky_builder_is_caught_by_the_poison_receipt(leaky_inputs):
    receipt = h.profile_poison_receipt(leaky_inputs, 2019, 3, build=leaky_build)

    assert receipt["profiles_unchanged"] is False
    assert receipt["passed"] is False


def test_future_season_plays_alone_cannot_change_an_earlier_season(clean_inputs):
    receipt = h.profile_poison_receipt(clean_inputs, 2018, 6, future_seasons=2)

    assert receipt["kept_later_seasons"] == [2019, 2021]
    assert receipt["profiles_unchanged"] is True


def test_junk_2020_data_changes_nothing_with_the_clean_builder(clean_inputs):
    receipt = h.exclusion_2020_receipt(clean_inputs, 2021)

    assert receipt["passed"] is True
    assert receipt["poisoned_2020_play_rows"] > 0
    assert receipt["no_model_trains_on_2020"] is True


def test_builder_that_folds_2020_into_2019_fails_the_exclusion_receipt(clean_inputs):
    receipt = h.exclusion_2020_receipt(clean_inputs, 2021, build=treats_2020_as_2019)

    assert receipt["profiles_unchanged"] is False
    assert receipt["passed"] is False


def test_expected_pass_models_ignore_plays_of_seasons_not_before_u(world):
    eligible, _ = m.eligible_plays(*world)

    receipt = h.expected_pass_temporal_receipt(eligible, (2018, 2021))

    assert receipt["passed"] is True
    assert receipt["by_season"]["2021"]["trained_through"] == 2019  # 2020 excluded
    assert receipt["by_season"]["2018"]["predictions_compared"] > 0


def test_expected_pass_trainer_that_reads_later_seasons_fails_the_receipt(world):
    eligible, _ = m.eligible_plays(*world)

    def leaky_fit(plays, u):
        return m.fit_expected_pass(plays, u + 2)

    receipt = h.expected_pass_temporal_receipt(eligible, (2018,), fit=leaky_fit)

    assert receipt["passed"] is False


def test_fold_parameters_ignore_rows_outside_the_training_fold():
    rng = np.random.default_rng(3)
    seasons = np.repeat([2018, 2019, 2021, 2022, 2023], 40)
    matrix = rng.normal(size=(len(seasons), 5))
    matrix[rng.random(matrix.shape) < 0.1] = np.nan

    receipt = h.layer_temporal_receipt(matrix, seasons)

    assert receipt["passed"] is True
    assert receipt["by_fold"]["2022"]["poisoned_rows_outside_fold"] == 80
    assert receipt["by_fold"]["2022"]["values_compared"] > 0


def test_fold_parameters_that_standardize_on_all_rows_fail_the_receipt():
    rng = np.random.default_rng(4)
    seasons = np.repeat([2018, 2019, 2021, 2022], 40)
    matrix = rng.normal(size=(len(seasons), 5))

    def uses_every_row(inputs, row_seasons, train):
        return h.layer.fit_params(inputs)

    receipt = h.layer_temporal_receipt(matrix, seasons, fit_parameters=uses_every_row)

    assert receipt["passed"] is False


def test_leakage_receipts_pass_on_the_clean_implementation_and_guard_their_keys(
    clean_inputs,
):
    rng = np.random.default_rng(5)
    seasons = np.repeat([2018, 2019, 2021, 2022], 30)
    clean_inputs.layer_inputs = rng.normal(size=(len(seasons), 5))
    clean_inputs.layer_seasons = seasons

    receipt = h.leakage_receipts(
        clean_inputs, ((2018, 3), (2019, 3)), expected_pass_seasons=(2018, 2021)
    )

    assert receipt["passed"] is True
    assert set(receipt["profile_poison"]) == {"2018-week-3", "2019-week-3"}
    e2f.assert_e2_guard(receipt)
