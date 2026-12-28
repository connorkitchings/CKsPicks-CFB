import functools
import io
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import f3_possession as f3
from scripts.research import phase_d_selection as runner

PROTOCOL_ID = "offseason_2027_v1"
EARLY = (2018, 2019, 2021)
HISTORY = (2015, 2016, 2017, *EARLY)
WEEKS, SLOTS = 6, 4  # per season; the last slot of each week is FBS-vs-FCS
FIXTURE_POPULATIONS = {"fbs_fbs": 72, "fbs_fcs": 24}
LOOK7_IDS = ["r1", "blend_eq", "p3_r1_composite", "control", "blend_control"]
LOOK7_IDS += ["p3_control_composite"]


@pytest.fixture(autouse=True)
def fixture_constants(monkeypatch):
    monkeypatch.setattr(runner, "POPULATIONS", FIXTURE_POPULATIONS)
    monkeypatch.setattr(runner, "MIN_ACTIVE_ROWS", 30)


# ------------------------------------------------------------------ synthetic inputs
def _kickoff(season, week, slot):
    start = pd.Timestamp(f"{season}-09-01", tz="UTC")
    return start + pd.Timedelta(days=7 * (week - 1), hours=3 * slot)


def make_inputs(placebo_error: float = 0.5, v5_from=(*EARLY, *runner.SCORED)) -> dict:
    """Pinned-shaped frames. F3-A halves V5's errors, so it wins.

    `placebo_error` scales V5's errors into `p_a`: 0.5 makes it equal to F3-A.
    """
    rng = np.random.default_rng(7)
    rows, games, p3, v5 = [], [], [], []
    for season in (*EARLY, *runner.SCORED):
        scored = season in runner.SCORED
        for week in range(1, WEEKS + 1):
            for slot in range(SLOTS):
                key = {
                    "season": season,
                    "week": week,
                    "game_id": season * 1000 + week * 10 + slot,
                }
                population = "fbs_fcs" if slot == SLOTS - 1 else "fbs_fbs"
                points = rng.integers(10, 40, 2).astype(float)
                error = rng.normal(0, 8, 2)
                v5_mean, r0 = points + error, points + 0.9 * error
                p3_margin = float(points[0] - points[1] + 30)
                for side, i in (("home", 0), ("away", 1)):
                    rows.append(
                        key
                        | {
                            "population": population,
                            "p3_margin": p3_margin,
                            "role": side,
                            "team": f"{side}{slot}",
                            "fbs": True,
                            "r0": r0[i],
                            "v5": v5_mean[i],
                            "actual": points[i],
                            "prior_games": week - 1,
                            "r1": points[i] + 0.8 * error[i] if scored else np.nan,
                            "a": points[i] + 0.5 * error[i] if scored else np.nan,
                            "p_a": points[i] + placebo_error * error[i]
                            if scored
                            else np.nan,
                        }
                    )
                games.append(
                    key
                    | {
                        "kickoff_utc": _kickoff(season, week, slot),
                        "home_id": 10 + slot,
                        "away_id": 20 + slot,
                        "home_fbs": True,
                        "away_fbs": population == "fbs_fbs",
                        "home_team": f"home{slot}",
                        "away_team": f"away{slot}",
                        "population": population,
                        "p3_margin": p3_margin,
                        "v5_home": v5_mean[0],
                        "v5_away": v5_mean[1],
                        "ridge_home": r0[0],
                        "ridge_away": r0[1],
                        "home_points": points[0],
                        "away_points": points[1],
                    }
                )
                for target, value in (
                    ("margin", v5_mean[0] - v5_mean[1]),
                    ("total", v5_mean[0] + v5_mean[1]),
                ):
                    v5.append(
                        key | {"target": target, "prediction": value, "variance": 100.0}
                    )
                if scored:
                    p3.append(
                        {
                            "season": season,
                            "game_id": key["game_id"],
                            "actual_margin": points[0] - points[1],
                            "fbs_vs_fbs": population == "fbs_fbs",
                            "p3": p3_margin,
                        }
                    )
    games, v5 = pd.DataFrame(games), pd.DataFrame(v5)
    rows = pd.DataFrame(rows)
    in_scored = rows.season.isin(runner.SCORED)
    return {
        "look8_rows": rows,
        "team_rows": rows.loc[in_scored, [*runner.KEYS, "role", "prior_games", "r1"]],
        "headline": games.loc[games.season.isin(runner.SCORED)].reset_index(drop=True),
        "p3": pd.DataFrame(p3),
        "early": games.loc[games.season.isin(EARLY)].reset_index(drop=True),
        "v5_early": v5.loc[v5.season.isin(EARLY) & v5.season.isin(v5_from)],
        "v5_headline": v5.loc[v5.season.isin(runner.SCORED)],
    }


def built(frames: dict) -> pd.DataFrame:
    games, _ = runner.build_games(
        frames["look8_rows"], frames["team_rows"], frames["headline"], frames["p3"]
    )
    return games


def write_pins(root, monkeypatch, frames: dict) -> None:
    pins = {}
    for name, frame in frames.items():
        buffer = io.BytesIO()
        frame.to_parquet(buffer, index=False)
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{name}.parquet").write_bytes(buffer.getvalue())
        pins[name] = {"path": f"{name}.parquet", "sha256": sha256(buffer.getvalue())}
    monkeypatch.setattr(runner, "PINS", pins)


def make_history_rows(
    seed: int = 3, seasons=(*HISTORY, *runner.SCORED)
) -> pd.DataFrame:
    """Team rows with `ppp` terms; the correction is 3 per standardized unit."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in seasons:
        for week in range(1, WEEKS + 1):
            for slot in range(SLOTS):
                population = "fbs_fcs" if slot == SLOTS - 1 else "fbs_fbs"
                r0 = rng.normal(27, 5, 2)
                for i, side in enumerate(("home", "away")):
                    w_o = 0.6 if rng.random() < 0.9 else 0.0
                    w_d = 0.6 if population == "fbs_fbs" and rng.random() < 0.9 else 0.0
                    x_o, x_d = rng.normal(0, 1, 2)
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + slot,
                            "population": population,
                            "role": side,
                            "team": f"{side}{slot}",
                            "opponent": f"{'away' if i == 0 else 'home'}{slot}",
                            "fbs": True,
                            "sign": 1.0 if i == 0 else -1.0,
                            "r0": r0[i],
                            "actual": r0[i]
                            + 3 * w_o * x_o
                            + 3 * w_d * x_d
                            + rng.normal(0, 2),
                            "w_ppp_offense": w_o,
                            "x_ppp_offense": x_o if w_o else np.nan,
                            "w_ppp_defense": w_d,
                            "x_ppp_defense": x_d if w_d else np.nan,
                        }
                    )
    return pd.DataFrame(rows)


def reference_from(rows: pd.DataFrame) -> dict:
    fold = runner.fit_fold(rows, 2021, runner.HISTORY_FOLDS[2021])
    held = rows.season.eq(2021) & rows.population.eq("fbs_fbs")
    correction = runner.forecast_fold(rows, fold)[held] - rows.loc[held, "r0"]
    return {
        "beta": {runner._term(t): fold.beta[i] for i, t in enumerate(runner.TERMS_A)},
        "correction": correction.to_numpy(float),
    }


# ------------------------------------------------------------------ input guards
def test_build_games_carries_population_and_both_prior_games():
    games = built(make_inputs())

    assert games.population.value_counts().to_dict() == FIXTURE_POPULATIONS
    assert games.prior_games_home.equals(games.week - 1)
    assert {"f3a_home", "p_a_away"} <= set(games)


def test_missing_away_row_is_refused():
    frames = make_inputs()
    rows = frames["look8_rows"]
    first = rows.index[rows.season.eq(2022) & rows.role.eq("away")][0]
    frames["look8_rows"] = rows.drop(first)

    with pytest.raises(ValueError, match="missing its home or away row"):
        built(frames)


@pytest.mark.parametrize("name", ["headline", "p3"])
def test_a_lost_game_key_is_refused(name):
    frames = make_inputs()
    frames[name] = frames[name].iloc[1:]

    with pytest.raises(ValueError, match="differ in keys"):
        built(frames)


@pytest.mark.parametrize("population", ["fbs_fbs", "fbs_fcs"])
def test_each_population_count_is_asserted(monkeypatch, population):
    monkeypatch.setattr(
        runner,
        "POPULATIONS",
        FIXTURE_POPULATIONS | {population: FIXTURE_POPULATIONS[population] + 1},
    )

    with pytest.raises(ValueError, match="Expected"):
        built(make_inputs())


@pytest.mark.parametrize(
    "name, column",
    [("headline", "v5_home"), ("p3", "p3"), ("team_rows", "r1")],
)
def test_unequal_values_across_inputs_are_refused(name, column):
    frames = make_inputs()
    frames[name].loc[frames[name].index[0], column] += 1e-6

    with pytest.raises(ValueError, match="Parity"):
        built(frames)


@pytest.mark.parametrize("season", [2020, 2026])
@pytest.mark.parametrize("name", ["look8_rows", "team_rows", "headline", "p3"])
def test_season_guard_refuses_excluded_seasons(name, season):
    frames = make_inputs()
    frames[name] = pd.concat([frames[name], frames[name].head(1).assign(season=season)])

    with pytest.raises(ValueError, match="refused"):
        built(frames)


@pytest.mark.parametrize("season", [2020, 2026])
def test_season_guard_covers_availability_files(monkeypatch, tmp_path, season):
    frames = make_inputs()
    frames["v5_early"].iloc[0, frames["v5_early"].columns.get_loc("season")] = season
    write_pins(tmp_path, monkeypatch, frames)

    with pytest.raises(ValueError, match="refused"):
        runner.qualification(tmp_path, EARLY)


def test_games_carry_one_home_and_one_away_row_each():
    _, parity = runner.build_games(
        *(make_inputs()[n] for n in ("look8_rows", "team_rows", "headline", "p3"))
    )

    assert parity["games"] == 96
    assert parity["one_home_and_one_away_row_per_game"] is True


# ------------------------------------------------------------------ identities
def test_blend_identities_and_parent_table():
    pairs = runner.build_pairs(built(make_inputs(placebo_error=1.5)))

    np.testing.assert_allclose(
        pairs.blend_f3a_v5_home, (pairs.f3a_home + pairs.v5_home) / 2
    )
    np.testing.assert_allclose(
        pairs.blend_pa_v5_away, (pairs.p_a_away + pairs.v5_away) / 2
    )
    result = {"retained_parent": "blend_f3a_v5", "outcome": "provisional_parent"}
    parent = runner.parent_table(pairs, result)
    np.testing.assert_allclose(parent.H - parent.A, parent.margin, atol=1e-9)
    np.testing.assert_allclose(parent.H + parent.A, parent.total, atol=1e-9)
    assert not {"actual_home", "actual_away"} & set(parent)
    checked = runner.check_identities(pairs)
    assert checked["blend_f3a_v5"]["margin"] <= 1e-9
    assert checked["blend_pa_v5"]["total"] <= 1e-9
    broken = pairs.assign(blend_f3a_v5_home=pairs.blend_f3a_v5_home + 1e-6)
    with pytest.raises(ValueError, match="identity failed"):
        runner.check_identities(broken)


# ------------------------------------------------------------------ rules
V5_ERRORS = (10.0, -2.0)  # team MAE 6, total 8, margin 12


def scored(**errors) -> pd.DataFrame:
    """Games whose arms miss by the given (home, away) errors; scalars or arrays."""
    games = pd.DataFrame(
        [
            {
                "season": season,
                "week": week,
                "home_team": f"H{slot}",
                "away_team": f"A{slot}",
                "population": "fbs_fbs",
                "actual_home": 30.0,
                "actual_away": 20.0,
            }
            for season in runner.SCORED
            for week in range(1, WEEKS + 1)
            for slot in range(3)
        ]
    )
    for arm, (home, away) in {"v5": V5_ERRORS, **errors}.items():
        games[f"{arm}_home"] = games.actual_home + home
        games[f"{arm}_away"] = games.actual_away + away
    return games


def check_gates(games: pd.DataFrame, **kwargs) -> dict:
    return runner.gates(games, "f3a", *runner.shared_index(games), **kwargs)


def test_e1_needs_a_lower_bound_above_zero():
    assert not check_gates(scored(f3a=V5_ERRORS))["E1"]["passed"]
    assert check_gates(scored(f3a=(9.99, -2.0)))["E1"]["passed"]


@pytest.mark.parametrize("excess, passed", [(0.0, True), (1e-6, False)])
def test_e2_boundary_is_a_tenth_of_a_point_in_any_season(excess, passed):
    season = scored().season.eq(2024).to_numpy()
    home = np.where(season, 10.1 + excess, 10.0)

    result = check_gates(scored(f3a=(home, -2.0)))["E2"]

    assert result["passed"] is passed
    assert result["worse_by"]["2024"]["margin"] == pytest.approx(0.1, abs=1e-5)


@pytest.mark.parametrize("excess, passed", [(0.0, True), (1e-6, False)])
def test_e3_boundary_is_no_worse_in_weeks_up_to_four(excess, passed):
    week = scored().week.to_numpy()
    home = np.where(week <= 4, 10.0 + excess, 10.05)  # later weeks do not count

    result = check_gates(scored(f3a=(home, -2.0)))["E3"]

    assert result["passed"] is passed
    assert result["games"] == 4 * 4 * 3


def test_e4_gates_eligibility_and_is_absent_without_a_qualification():
    games = scored(f3a=(3.0, -3.0))
    assert "E4" not in check_gates(games)
    eligible = {"f3a": {"status": "eligible", "fold_counts": {"2022": 3}}}
    blocked = {"f3a": {"status": "blocked", "fold_counts": {"2022": 2}}}

    assert check_gates(games, e4=eligible)["passed"] is True
    result = check_gates(games, e4=blocked)
    assert result["E1"]["passed"] and result["E4"]["passed"] is False
    assert result["passed"] is False


def test_e4_needs_three_earlier_folds_for_every_headline_season():
    full = runner.e4_status({2018, 2019, 2021, *runner.SCORED}, {2018, 2019, 2021})

    assert full["parents"]["f3a"]["status"] == "eligible"
    assert full["parents"]["f3a"]["fold_counts"] == {
        "2022": 3,
        "2023": 4,
        "2024": 5,
        "2025": 6,
    }
    assert full["parents"]["f3a"]["season_2022_checked"] is True
    two = runner.e4_status({2019, 2021, *runner.SCORED}, {2018, 2019, 2021})
    assert two["parents"]["f3a"]["status"] == "blocked"
    assert two["parents"]["f3a"]["fold_counts"]["2022"] == 2
    assert two["parents"]["f3a"]["season_2022_checked"] is False
    # The blend takes the intersection of both components' folds.
    assert two["parents"]["blend_f3a_v5"]["fold_counts"]["2022"] == 2
    thin_v5 = runner.e4_status({2018, 2019, 2021}, {2019, 2021})
    assert thin_v5["parents"]["v5"]["status"] == "blocked"
    assert thin_v5["parents"]["blend_f3a_v5"]["status"] == "blocked"


def test_qualification_blocks_challengers_without_history(monkeypatch, tmp_path):
    write_pins(tmp_path, monkeypatch, make_inputs())

    without = runner.qualification(tmp_path, [])
    with_history = runner.qualification(tmp_path, EARLY)

    assert without["components"]["f3a"] == list(runner.SCORED)
    for parent in runner.CANDIDATES:
        assert without["parents"][parent]["status"] == "blocked"
        assert with_history["parents"][parent]["status"] == "eligible"
    assert without["parents"]["f3a"]["fold_counts"]["2022"] == 0
    assert with_history["parents"]["f3a"]["earlier_seasons"]["2022"] == list(EARLY)
    assert without["parents"]["v5"]["earlier_seasons"]["2022"] == list(EARLY)


def test_historical_folds_outside_the_early_seasons_are_refused(monkeypatch, tmp_path):
    write_pins(tmp_path, monkeypatch, make_inputs())

    for bad in (2020, 2017, 2022):
        with pytest.raises(ValueError, match="outside 2018, 2019 and 2021"):
            runner.qualification(tmp_path, [bad])


def test_v5_is_blocked_when_2022_has_too_few_earlier_folds(monkeypatch, tmp_path):
    write_pins(tmp_path, monkeypatch, make_inputs(v5_from=(2019, 2021, *runner.SCORED)))

    result = runner.qualification(tmp_path, EARLY)["parents"]["v5"]

    assert result["status"] == "blocked"
    assert result["fold_counts"]["2022"] == 2


def choose(games: pd.DataFrame, arms=runner.CANDIDATES) -> dict:
    return runner.select(games, arms, *runner.shared_index(games))


def test_a_candidate_tied_with_the_leader_wins_on_margin():
    swing = np.where(scored().week % 2 == 1, 2.0, 4.2)  # team MAE 3.1 on average
    games = scored(f3a=(3.0, -3.0), blend_f3a_v5=(swing, swing))

    result = choose(games)

    assert result["leader"] == "f3a"
    assert result["tied"] == ["f3a", "blend_f3a_v5"]
    assert result["winner"] == "blend_f3a_v5"


def test_a_clearly_worse_team_score_cannot_win_on_margin():
    result = choose(scored(f3a=(3.0, -3.0), blend_f3a_v5=(4.0, 4.0)))

    assert result["tied"] == ["f3a"]
    assert result["winner"] == "f3a"


def test_total_breaks_a_margin_tie():
    result = choose(scored(f3a=(4.0, -2.0), blend_f3a_v5=(3.0, -3.0)))

    assert result["winner"] == "blend_f3a_v5"


def test_final_tie_break_is_the_fixed_order_f3a_first():
    same = (3.0, -3.0)
    every = scored(f3a=same, blend_f3a_v5=same)
    without_f3a = scored(f3a=V5_ERRORS, blend_f3a_v5=same)

    assert choose(every)["winner"] == "f3a"
    assert choose(without_f3a)["winner"] == "blend_f3a_v5"


def test_no_eligible_candidate_falls_back_to_v5():
    games = scored(f3a=V5_ERRORS, blend_f3a_v5=V5_ERRORS)

    result = choose(games)

    assert (result["winner"], result["eligible"]) == ("v5", [])
    blocks, index = runner.shared_index(games)
    assert runner.placebo_check(games, "v5", blocks, index)["passed"] is None


def test_a_blocked_challenger_is_ineligible_whatever_its_accuracy():
    games = scored(f3a=(3.0, -3.0), blend_f3a_v5=(4.0, -3.0))
    e4 = runner.e4_status(runner.SCORED, EARLY)["parents"]

    result = runner.select(games, runner.CANDIDATES, *runner.shared_index(games), e4)

    assert result["eligible"] == []
    assert result["winner"] == "v5"


def test_the_placebo_mapping_is_explicit_not_positional():
    assert runner.PLACEBO_OF == {"f3a": "p_a", "blend_f3a_v5": "blend_pa_v5"}
    assert runner.placebos_of(("blend_f3a_v5", "f3a")) == ("blend_pa_v5", "p_a")
    games = scored(
        f3a=V5_ERRORS, blend_f3a_v5=(3.0, -3.0), p_a=V5_ERRORS, blend_pa_v5=(5.0, -3.0)
    )
    blocks, index = runner.shared_index(games)

    check = runner.placebo_check(games, "blend_f3a_v5", blocks, index)

    assert check["counterpart"] == "blend_pa_v5"
    assert check["passed"] is True


@pytest.mark.parametrize("identifier", LOOK7_IDS)
def test_every_look7_identifier_is_refused_as_candidate_or_placebo(
    monkeypatch, identifier
):
    games = scored(**{identifier: (3.0, -3.0)})
    blocks, index = runner.shared_index(games)
    with pytest.raises(ValueError, match="Look 7"):
        runner.select(games, (identifier,), blocks, index)
    with pytest.raises(ValueError, match="Look 7"):
        runner.placebo_check(games, identifier, blocks, index)
    with pytest.raises(ValueError, match="Look 7"):
        runner.placebos_of((identifier,))
    monkeypatch.setitem(runner.PLACEBO_OF, "f3a", identifier)
    with pytest.raises(ValueError, match="Look 7"):
        runner.placebos_of()
    with pytest.raises(ValueError, match="Look 7"):
        runner.placebo_check(games, "f3a", blocks, index)


@pytest.mark.parametrize(
    "control, outcome, parent",
    [
        ((3.0, -3.0), "paused_for_diagnosis", "v5"),
        ((5.0, -3.0), "provisional_parent", "f3a"),
    ],
)
def test_the_winner_must_beat_its_placebo(control, outcome, parent):
    games = scored(
        f3a=(3.0, -3.0),
        blend_f3a_v5=V5_ERRORS,
        p_a=control,
        blend_pa_v5=V5_ERRORS,
    )
    blocks, index = runner.shared_index(games)
    selection = runner.select(games, runner.CANDIDATES, blocks, index)
    placebo = runner.select(games, runner.placebos_of(), blocks, index)
    check = runner.placebo_check(games, selection["winner"], blocks, index)

    result = runner.disposition(selection, placebo, check)

    assert check["counterpart"] == "p_a"
    assert (result["real_winner"], result["outcome"], result["retained_parent"]) == (
        "f3a",
        outcome,
        parent,
    )
    assert (result["statement"] is None) == (outcome == "provisional_parent")
    assert result["placebos_clearing_v5_gates"] == ["p_a"]
    assert result["amendment_16_blocks_adoption"] is True


def test_amendment_16_is_clear_when_no_placebo_passes_the_v5_gates():
    games = scored(
        f3a=(3.0, -3.0),
        blend_f3a_v5=V5_ERRORS,
        p_a=V5_ERRORS,
        blend_pa_v5=V5_ERRORS,
    )
    blocks, index = runner.shared_index(games)
    selection = runner.select(games, runner.CANDIDATES, blocks, index)
    placebo = runner.select(games, runner.placebos_of(), blocks, index)
    check = runner.placebo_check(games, selection["winner"], blocks, index)

    result = runner.disposition(selection, placebo, check)

    assert result["outcome"] == "provisional_parent"
    assert result["amendment_16_blocks_adoption"] is False
    assert result["placebos_clearing_v5_gates"] == []


# ------------------------------------------------------------------ historical folds
def test_fold_training_seasons_must_be_strictly_earlier_and_never_2020_or_2026():
    rows = make_history_rows()

    for bad in ([2015, 2018], [2015, 2019], [2018, 2020]):
        with pytest.raises(ValueError, match="not all before|refused"):
            runner.fit_fold(rows, 2018, bad)
    with pytest.raises(ValueError, match="refused"):
        runner.fit_fold(rows, 2026, [2025])
    with pytest.raises(ValueError, match="refused"):
        runner.fit_fold(rows, 2021, [2019, 2020])
    assert runner.HISTORY_FOLDS == {
        2018: (2015, 2016, 2017),
        2019: (2015, 2016, 2017, 2018),
        2021: (2015, 2016, 2017, 2018, 2019),
    }
    fold = runner.fit_fold(rows, 2021, runner.HISTORY_FOLDS[2021])
    assert fold.train_seasons == (2015, 2016, 2017, 2018, 2019)
    assert fold.valid and runner.TERMS_A == f3.TERMS["a"]


def test_historical_rows_refuse_2020_and_2026():
    games = pd.DataFrame({"season": [2020]})

    with pytest.raises(ValueError, match="refused"):
        runner.historical_rows(games, games)


def test_later_seasons_leave_earlier_fold_forecasts_unchanged():
    rows = make_history_rows()

    def forecast(frame, season):
        fold = runner.fit_fold(frame, season, runner.HISTORY_FOLDS[season])
        return runner.forecast_fold(frame, fold)[frame.season.eq(season)]

    for season, first_changed in ((2018, 2019), (2019, 2021)):
        changed = rows.copy()
        later = changed.season.ge(first_changed)  # outcomes and terms after the fold
        changed.loc[later, "actual"] += 25.0
        changed.loc[later, "x_ppp_offense"] *= -3.0
        changed.loc[later, "r0"] += 4.0

        np.testing.assert_array_equal(
            forecast(rows, season).to_numpy(), forecast(changed, season).to_numpy()
        )
    early_only = rows.loc[rows.season.le(2021)]  # appending 2022-2025 changes nothing
    for season in runner.HISTORY_FOLDS:
        np.testing.assert_array_equal(
            forecast(early_only, season).to_numpy(), forecast(rows, season).to_numpy()
        )


def test_the_frozen_rule_reproduces_look8_fit_arm_exactly():
    rows = make_history_rows(seed=5)
    rows = rows.loc[rows.season.isin([*EARLY, *runner.SCORED])].reset_index(drop=True)

    ours, folds = runner.refit_frozen(rows)
    theirs, fits = f3.fit_arm(rows, runner.TERMS_A)

    scored_rows = rows.season.isin(runner.SCORED)
    pd.testing.assert_series_equal(ours[scored_rows], theirs[scored_rows])
    for fit, fold in zip(fits, folds.values()):
        assert fold.training_rows == fit["training_rows"]
        for i, term in enumerate(runner.TERMS_A):
            assert fold.beta[i] == fit["terms"][runner._term(term)]["beta"]
    assert folds[2022].train_seasons == (*EARLY,)
    assert folds[2025].train_seasons == (*EARLY, 2022, 2023, 2024)


def test_historical_analysis_exports_means_without_outcomes():
    rows = make_history_rows()
    rows = rows.loc[rows.season.le(2021)].reset_index(drop=True)
    inputs = make_inputs()
    analysis = runner.analyze_history(rows, reference_from(rows))
    assert all(f.valid for f in analysis["folds"].values())

    exported = runner.earlier_fold_forecasts(
        rows,
        analysis["folds"],
        analysis["forecasts"],
        inputs["early"],
        "c" * 64,
        "d" * 64,
    )

    assert sorted(exported.season.unique()) == list(EARLY)
    assert len(exported) == 3 * WEEKS * SLOTS
    assert exported.groupby("fold").training_seasons.first().to_dict() == {
        2018: "2015,2016,2017",
        2019: "2015,2016,2017,2018",
        2021: "2015,2016,2017,2018,2019",
    }
    runner.assert_no_outcomes(exported)
    np.testing.assert_allclose(
        exported.blend_f3a_v5_home, (exported.f3a_home + exported.v5_home) / 2
    )
    assert np.isfinite(exported[["f3a_home", "f3a_away"]].to_numpy()).all()
    held = rows.season.eq(2018)
    expected = runner.forecast_fold(rows, analysis["folds"][2018])[held]
    games = exported.loc[exported.season.eq(2018)].set_index("game_id")
    home = rows.loc[held & rows.role.eq("home")].set_index("game_id")
    np.testing.assert_allclose(
        games.f3a_home.loc[home.index],
        expected[held & rows.role.eq("home")].to_numpy(),
    )


@pytest.mark.parametrize(
    "column", ["home_points", "actual_home", "residual", "margin_error", "mae", "loss"]
)
def test_an_outcome_like_column_is_refused_in_the_export(column):
    frame = pd.DataFrame({"season": [2018], "f3a_home": [1.0], column: [1.0]})

    with pytest.raises(ValueError, match="outcome-like"):
        runner.assert_no_outcomes(frame)


def test_stage_json_keys_name_no_loss_or_residual_statistic():
    runner.assert_no_outcome_keys({"D1": {"beta": {"a": 1}}, "flags": [{"fold": 1}]})
    for key in ("loss", "test_mae", "residual_sd", "outcome_variance", "rmse", "error"):
        with pytest.raises(ValueError, match="outcome statistic"):
            runner.assert_no_outcome_keys({"diagnostics": [{key: 1}]})
    runner.assert_no_outcome_keys({"mae": 1}, allowed=("mae",))


def test_the_history_stage_writes_only_clean_keys(monkeypatch, tmp_path):
    rows = make_history_rows()
    rows = rows.loc[rows.season.le(2021)].reset_index(drop=True)
    inputs = make_inputs()
    analysis = runner.analyze_history(rows, reference_from(rows))
    exported = runner.earlier_fold_forecasts(
        rows,
        analysis["folds"],
        analysis["forecasts"],
        inputs["early"],
        "c" * 64,
        "d" * 64,
    )
    coverage = runner.v5_coverage(inputs["early"], inputs["v5_early"])

    result = runner.feasibility(
        r0_parity={},
        ppp={},
        reproduction={"max_absolute_difference": {}, "bitwise_equal": True},
        analysis=analysis,
        coverage=coverage,
        exported=exported,
        v5_seasons=set(EARLY),
        look8_seasons=set(runner.SCORED),
    )

    runner.assert_no_outcome_keys(result)
    runner.assert_no_outcome_keys(analysis["diagnostics"])
    assert coverage["passed"] and coverage["games"] == 72
    assert result["historical_folds"]["2018"] == {"valid": True, "rows": 24}
    assert result["criteria"]["e4_earlier_folds"]["parents"]["f3a"]["status"] in (
        "eligible",
    )
    assert isinstance(result["recommendation"], str) and "blockers" in result


# ------------------------------------------------------------------ numerical validity
def checks_of(rows: pd.DataFrame, **kwargs) -> dict:
    return runner.fit_fold(rows, 2018, (2015, 2016, 2017), **kwargs).checks


def test_a_healthy_fold_passes_every_numerical_check():
    checks = checks_of(make_history_rows())

    assert all(checks.values()) and len(checks) == 6


def test_a_rank_deficient_design_blocks_the_fold():
    rows = make_history_rows()
    rows["x_ppp_defense"] = rows.x_ppp_offense
    rows["w_ppp_defense"] = rows.w_ppp_offense

    fold = runner.fit_fold(rows, 2018, (2015, 2016, 2017))

    assert fold.checks["full_rank"] is False and not fold.valid
    with pytest.raises(ValueError, match="no usable coefficients"):
        runner.forecast_fold(rows, fold)


def test_a_condition_number_of_ten_or_more_blocks_the_fold():
    rows = make_history_rows()
    rng = np.random.default_rng(0)
    rows["w_ppp_defense"] = rows.w_ppp_offense
    rows["x_ppp_defense"] = rows.x_ppp_offense + rng.normal(0, 0.05, len(rows))

    fold = runner.fit_fold(rows, 2018, (2015, 2016, 2017))

    assert fold.condition >= 10
    assert fold.checks["condition_below_10"] is False
    assert fold.checks["full_rank"] is True


def test_fewer_than_1000_active_rows_per_term_blocks_the_fold(monkeypatch):
    rows = make_history_rows()
    train = rows.loc[rows.season.le(2017) & rows.population.eq("fbs_fbs")]
    active = int(min(train.w_ppp_offense.gt(0).sum(), train.w_ppp_defense.gt(0).sum()))

    assert checks_of(rows, min_active=active)["active_rows_at_least_1000"] is True
    assert checks_of(rows, min_active=active + 1)["active_rows_at_least_1000"] is False


def test_a_nonpositive_coefficient_blocks_the_fold():
    rows = make_history_rows()
    rows["actual"] = 2 * rows.r0 - rows.actual  # flips the correction's sign

    checks = checks_of(rows)

    assert checks["coefficients_finite_and_positive"] is False


def test_a_zero_training_sd_blocks_the_fold():
    rows = make_history_rows()
    rows["w_ppp_offense"] = 0.0

    fold = runner.fit_fold(rows, 2018, (2015, 2016, 2017))

    assert fold.checks["positive_sds"] is False and not fold.valid


def test_the_frozen_active_row_threshold_is_one_thousand(monkeypatch):
    monkeypatch.undo()  # the module constants, not the fixture's
    assert runner.MIN_ACTIVE_ROWS == 1000
    assert runner.MAX_CONDITION == 10.0


# ------------------------------------------------------------------ material concern
def flags_for(ratios=(1.0, 1.0), change=(0.0, 0.0), sd=1.0) -> list:
    terms = ("ppp:offense", "ppp:defense")
    return runner.material_flags(
        2021, dict(zip(terms, ratios)), dict(zip(terms, change)), sd
    )


def test_coefficient_ratio_flags_sit_at_half_and_double_and_at_opposite_sign():
    assert flags_for(ratios=(0.5, 2.0)) == []
    assert len(flags_for(ratios=(0.4999, 1.0))) == 1
    assert len(flags_for(ratios=(1.0, 2.0001))) == 1
    assert len(flags_for(ratios=(-1.0, 1.0))) == 1


def test_cold_start_refit_flag_sits_at_a_quarter():
    assert flags_for(change=(0.25, -0.25)) == []
    assert len(flags_for(change=(0.2501, 0.0))) == 1
    assert len(flags_for(change=(0.0, -0.2501))) == 1
    assert len(flags_for(change=(None, 0.0))) == 1  # an invalid refit is flagged


def test_correction_sd_ratio_flag_sits_at_two_thirds_and_one_and_a_half():
    assert flags_for(sd=0.67) == [] and flags_for(sd=1.5) == []
    assert len(flags_for(sd=0.6699)) == 1
    assert len(flags_for(sd=1.5001)) == 1


def test_analysis_flags_a_historical_fold_that_departs_from_the_2022_reference():
    rows = make_history_rows()
    rows = rows.loc[rows.season.le(2021)].reset_index(drop=True)
    reference = reference_from(rows)
    quiet = runner.analyze_history(rows, reference)
    far = {**reference, "beta": {k: v / 4 for k, v in reference["beta"].items()}}

    flagged = runner.analyze_history(rows, far)

    assert not [f for f in quiet["flags"] if "coefficient" in f["rule"]]
    assert {f["fold"] for f in flagged["flags"] if "coefficient" in f["rule"]} == set(
        EARLY
    )
    d3 = quiet["diagnostics"]["D3_cold_start_refit_not_exported"]["2018"]
    assert d3["refit_training_seasons"] == [2016, 2017]
    assert d3["share_of_training_rows_from_2015"] == pytest.approx(1 / 3, abs=0.05)
    assert quiet["diagnostics"]["D4_2021_against_2022"][
        "correction_sd_ratio_2021_to_2022"
    ] == (pytest.approx(1.0))


# ------------------------------------------------------------------ variance estimator
def test_variance_is_an_expanding_game_weighted_mean_of_earlier_qualified_seasons():
    sizes = {2018: 2, 2019: 3, 2021: 5, 2022: 4, 2023: 2}
    errors = {2018: 1.0, 2019: 2.0, 2021: 3.0, 2022: 4.0, 2023: 5.0}
    forecasts, outcomes = [], []
    for season, n in sizes.items():
        for game in range(n):
            gid = season * 100 + game
            forecasts.append(
                {
                    "season": season,
                    "game_id": gid,
                    "population": "fbs_fbs",
                    "H": 30.0,
                    "A": 20.0,
                }
            )
            outcomes.append(
                {
                    "season": season,
                    "game_id": gid,
                    "home_points": 30.0 + errors[season],
                    "away_points": 20.0,
                }
            )
    forecasts.append(  # FBS-vs-FCS games never enter the pool
        {"season": 2021, "game_id": 1, "population": "fbs_fcs", "H": 0.0, "A": 0.0}
    )
    outcomes.append(
        {"season": 2021, "game_id": 1, "home_points": 99.0, "away_points": 0.0}
    )

    result = runner.outcome_variances(
        pd.DataFrame(forecasts), pd.DataFrame(outcomes)
    ).set_index("season")

    pool_2022 = (2 * 1 + 3 * 4 + 5 * 9) / 10
    pool_2023 = (2 * 1 + 3 * 4 + 5 * 9 + 4 * 16) / 14
    assert result.loc[2022, "margin_outcome_variance"] == pytest.approx(pool_2022)
    assert result.loc[2022, "total_outcome_variance"] == pytest.approx(pool_2022)
    assert result.loc[2022, "pool_seasons"] == [2018, 2019, 2021]
    assert result.loc[2023, "margin_outcome_variance"] == pytest.approx(pool_2023)
    assert result.loc[2023, "pool_games"] == 14


def test_a_season_with_fewer_than_three_earlier_qualified_seasons_has_no_row():
    forecasts = pd.DataFrame(
        {
            "season": [2018, 2019, 2022],
            "game_id": [1, 2, 3],
            "population": "fbs_fbs",
            "H": 30.0,
            "A": 20.0,
        }
    )
    outcomes = forecasts[["season", "game_id"]].assign(
        home_points=31.0, away_points=20.0
    )

    result = runner.outcome_variances(forecasts, outcomes)

    assert 2022 not in set(result.season)  # only 2018 and 2019 precede it


# ------------------------------------------------------------------ import graph
def test_module_hashes_cover_every_transitive_local_dependency():
    modules = runner.local_modules()

    assert modules == sorted(modules)
    for required in (
        "scripts/research/phase_d_selection.py",
        "scripts/research/f3_possession.py",
        "scripts/research/success_rate_ridge.py",
        "scripts/research/simple_benchmarks.py",
        "scripts/research/simple_benchmark_models.py",
        "scripts/research/repeatable_signals.py",
        "scripts/research/possession_preflight.py",
        "scripts/research/replay_frozen_p3.py",
        "scripts/research/expected_score_selection.py",
        "src/cks_picks_cfb/ratings_lab/forecast_parent.py",
        "src/cks_picks_cfb/ratings_lab/ledger.py",
        "src/cks_picks_cfb/ratings_lab/scoring.py",
        "src/cks_picks_cfb/ratings_lab/multiple_comparisons.py",
        "src/cks_picks_cfb/ratings_lab/artifacts.py",
    ):
        assert required in modules
    hashes = runner._module_sha256()
    assert set(hashes) == set(modules)
    assert hashes == runner._module_sha256()


# ------------------------------------------------------------------ parent readiness
def readiness_inputs(historical=EARLY):
    frames = make_inputs()
    pairs = runner.build_pairs(built(frames))
    schedule = runner.schedule_frame(frames["early"], frames["headline"])
    quals = runner.e4_status({*historical, *runner.SCORED}, {*EARLY, *runner.SCORED})
    return pairs, schedule, quals


def test_each_parent_is_ready_under_the_export_cutoff_convention():
    pairs, schedule, quals = readiness_inputs()
    inputs = {"x": "e" * 64}

    result = runner.readiness(pairs, schedule, quals, code="f" * 64, inputs=inputs)

    assert "SYNTHETIC" in result["variances"]
    first = WEEKS * len(runner.SCORED)  # slot 0 kicks off at its week's cutoff
    assert result["games_at_the_week_first_kickoff"] == first
    for arm, parent in result["parents"].items():
        assert parent["rows"] == 96, arm
        assert parent["seasons_with_rows"] == list(runner.SCORED)
        assert parent["violations_by_rule"] == {}
        assert parent["validate_ok"] is True
        assert parent["completed_counts_ok"] is True
        assert parent["completed_count_violations"] == 0
        assert parent["unverified_fcs_side_counts"] == 24
        assert parent["equivalence_to_model_cutoff"]["passed"] is True
    assert result["parents"]["v5"]["mean_components"] == ["v5"]
    assert result["parents"]["f3a"]["mean_components"] == [
        "possession_correction",
        "r0",
    ]
    assert result["parents"]["blend_f3a_v5"]["mean_components"] == [
        "f3a_half",
        "v5_half",
    ]


def test_parent_rows_are_additive_pregame_and_carry_no_outcome():
    pairs, schedule, quals = readiness_inputs()

    for arm in ("v5", "f3a", "blend_f3a_v5"):
        rows = runner.parent_rows(
            pairs, schedule, arm, quals, code="f" * 64, inputs={"x": "e" * 64}
        )
        assert len(rows) == 96
        forbidden = {"actual_home", "actual_away", "home_points", "away_points"}
        assert not forbidden & set(rows[0])
        for row in rows:
            assert sum(row["mean_components"].values()) == pytest.approx(
                row["mu_margin"], abs=1e-9
            )
            assert row["margin_outcome_variance"] == runner.SYNTHETIC_VARIANCE
            assert row["inputs_available_at"] <= row["cutoff_utc"] < row["kickoff_utc"]
            assert row["cutoff_utc"] == row["model_cutoff_utc"] - pd.Timedelta(
                microseconds=1
            )
            assert row["model_cutoff_utc"] <= row["kickoff_utc"]
            assert row["fit_through_season"] < row["season"]
            fcs = row["population"] == "fbs_fcs"
            assert row["away_classification"] == ("fcs" if fcs else "fbs")
            assert row["fcs_mean_term_applied"] == 0
            assert bool(row["fcs_suppressed_reason"]) == fcs
    f3a = runner.parent_rows(
        pairs, schedule, "f3a", quals, code="f" * 64, inputs={"x": "e" * 64}
    )
    first = pairs.iloc[0]
    row = next(r for r in f3a if r["game_id"] == int(first.game_id))
    assert row["mean_components"]["r0"] == pytest.approx(first.r0_home - first.r0_away)
    assert row["mu_total"] == pytest.approx(first.f3a_home + first.f3a_away)


def test_completed_counts_are_uncapped_and_match_the_schedule_rule():
    pairs, schedule, quals = readiness_inputs()
    rows = runner.parent_rows(
        pairs, schedule, "v5", quals, code="f" * 64, inputs={"x": "e" * 64}
    )

    # Home team 10 plays every slot-0 game: all earlier games of the season count.
    late = max(
        (r for r in rows if r["home_team_id"] == 10 and r["season"] == 2024),
        key=lambda r: r["kickoff_utc"],
    )
    assert late["home_completed_games"] == WEEKS - 1
    assert late["home_completed_games"] > 3  # nothing caps the count at k = 4 or less


def test_a_parent_without_three_earlier_folds_has_no_rows_in_the_blocked_season():
    pairs, schedule, quals = readiness_inputs(historical=(2019, 2021))

    result = runner.readiness(
        pairs, schedule, quals, code="f" * 64, inputs={"x": "e" * 64}
    )

    assert result["parents"]["f3a"]["rows"] == 72  # 2022 has only two earlier folds
    assert result["parents"]["f3a"]["seasons_with_rows"] == [2023, 2024, 2025]
    assert result["parents"]["v5"]["rows"] == 96


# ------------------------------------------------------------------ one look
_LOCAL_MODULES = runner.local_modules


@functools.cache
def _module_graph(entry: str) -> tuple[str, ...]:
    """Which files are imported; their contents are still hashed on every call."""
    return tuple(_LOCAL_MODULES(entry))


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """A history-staged, preflighted and declared run over synthetic pinned files."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    commit = runner.benchmarks._git("rev-parse", "HEAD").decode().strip()
    real_git = runner.benchmarks._git

    def git(*args):
        if args[0] == "show":  # the runner under test may be uncommitted
            path = args[1].split(":", 1)[1]
            if path == runner.CONFIG_IN_REPO:
                return runner.CONFIG.read_bytes()
            return (ledger.REPO_ROOT / path).read_bytes()
        return real_git(*args)

    monkeypatch.setattr(runner.benchmarks, "_git", git)
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: commit)
    monkeypatch.setattr(runner, "EXPECTED_LOOK", 1)
    monkeypatch.setattr(
        runner,
        "local_modules",
        lambda entry=runner.THIS_MODULE: list(_module_graph(entry)),
    )

    class Lab:
        def open(self, placebo_error: float):
            self.root = tmp_path / "lab"
            monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(self.root))
            monkeypatch.setattr(runner, "CONFIG", self.root / "config.json")
            frames = make_inputs(placebo_error)
            write_pins(self.root, monkeypatch, frames)
            monkeypatch.setattr(runner, "ALL_SEASONS", (*EARLY, *runner.SCORED))
            monkeypatch.setattr(
                runner,
                "equivalence_games",
                lambda root, storage: pd.concat(
                    [frames["early"], frames["headline"]], ignore_index=True
                ),
            )
            self.frames = frames
            self.storage = runner.benchmarks._local_storage()
            self.history = self.build_history(frames, commit)
            self.stage = runner.preflight(self.root, self.history.key)
            assert runner.preflight(self.root, self.history.key) == self.stage
            runner.declare(self.stage["stage_key"], authorized=True)
            return self

        def build_history(self, frames, commit):
            rows = make_history_rows()
            rows = rows.loc[rows.season.le(2021)].reset_index(drop=True)
            analysis = runner.analyze_history(rows, reference_from(rows))
            assert all(f.valid for f in analysis["folds"].values())
            exported = runner.earlier_fold_forecasts(
                rows,
                analysis["folds"],
                analysis["forecasts"],
                frames["early"],
                "c" * 64,
                "d" * 64,
            )
            feasible = runner.feasibility(
                r0_parity={},
                ppp={},
                reproduction={"max_absolute_difference": {}, "bitwise_equal": True},
                analysis=analysis,
                coverage=runner.v5_coverage(frames["early"], frames["v5_early"]),
                exported=exported,
                v5_seasons=set(EARLY),
                look8_seasons=set(runner.SCORED),
                equivalence=runner.cutoff_equivalence(
                    pd.concat([frames["early"], frames["headline"]], ignore_index=True)
                ),
            )
            return runner.publish_history(
                self.storage,
                commit=commit,
                exported=exported,
                feasible=feasible,
                diagnostics=analysis["diagnostics"],
                provenance={"folds": {}},
                metadata={"module_sha256": runner._module_sha256()},
            )

        def looks(self):
            return ledger.read_all(self.storage, PROTOCOL_ID)

        def output(self, name: str) -> bytes:
            run_id = f"phase-d-selection-{commit[:12]}"
            return self.storage.output.read(f"{runner.RUNS}/{run_id}/{name}")

    return Lab()


def test_preflight_is_deterministic_and_computes_no_candidate_metric(lab):
    lab.open(placebo_error=0.5)

    again = runner.preflight(lab.root, lab.history.key)

    assert again == lab.stage
    assert set(again["receipt_sha256"]) == {
        "parity.json",
        "identities.json",
        "qualification.json",
        "parent_readiness.json",
        "cutoff_equivalence.json",
        "readiness_gate.json",
        "history_stage.json",
        "input_hashes.json",
        "power.json",
    }
    assert lab.looks() == []
    names = " ".join(again["receipt_sha256"])
    assert "metrics" not in names and "scoring" not in names
    readiness = json.loads(
        lab.storage.output.read(
            f"{runner.RUNS}/phase-d-preflight-"
            f"{runner.benchmarks._require_clean()[:12]}/parent_readiness.json"
        )
    )
    assert "SYNTHETIC" in readiness["variances"]
    assert set(readiness["parents"]) == {"v5", "f3a", "blend_f3a_v5"}


def test_score_refuses_without_the_declaration_the_committed_copy_or_look_eleven(
    lab, monkeypatch
):
    lab.open(placebo_error=0.5)
    config = runner.CONFIG.read_text()

    runner.CONFIG.unlink()
    with pytest.raises(RuntimeError, match="Missing"):
        runner.run(lab.root, report=False)
    runner.CONFIG.write_text(config)
    monkeypatch.setattr(runner.benchmarks, "_git", lambda *a: b"not the declaration")
    with pytest.raises(ValueError, match="not committed at HEAD"):
        runner.run(lab.root, report=False)
    monkeypatch.undo()
    assert lab.looks() == []


def test_the_ledger_must_be_at_look_eleven(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    monkeypatch.setattr(runner, "EXPECTED_LOOK", 11)
    config = json.loads(runner.CONFIG.read_text())
    runner.CONFIG.write_text(json.dumps({**config, "expected_look": 11}))

    with pytest.raises(ValueError, match="Expected ledger look 11, next is 1"):
        runner.run(lab.root, report=False)  # an empty ledger is not at look 11

    assert lab.looks() == []


def test_paused_winner_saves_v5_and_report_reproduces_it(lab):
    lab.open(placebo_error=0.5)  # the placebo equals F3-A, so F3-A cannot beat it
    assert lab.looks() == []  # history, preflight and declare register nothing
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(lab.root, report=True)
    assert lab.looks() == []

    first = runner.run(lab.root, report=False)

    result = first["disposition"]
    assert result["real_winner"] == "f3a"
    assert result["outcome"] == "paused_for_diagnosis"
    assert result["retained_parent"] == "v5"
    assert result["statement"] == runner.PAUSE_STATEMENT
    assert result["amendment_16_blocks_adoption"] is True
    assert first["placebo"]["passed"] is False
    assert first["qualification"]["parent"] == "v5"
    assert first["qualification"]["real_winner_status"] == "eligible"

    parent = pd.read_parquet(io.BytesIO(lab.output("provisional_parent.parquet")))
    headline = pd.read_parquet(lab.root / "headline.parquet")
    assert len(parent) == len(headline)
    assert set(parent.candidate_id) == {"v5"}
    assert not {"actual_home", "actual_away"} & set(parent)
    pairs = pd.read_parquet(io.BytesIO(lab.output("pairs.parquet")))
    assert not {"actual_home", "actual_away"} & set(pairs)
    outcomes = pd.read_parquet(io.BytesIO(lab.output("outcomes.parquet")))
    assert {"actual_home", "actual_away"} <= set(outcomes)
    merged = parent.merge(headline, on=runner.KEYS, suffixes=("", "_ref"))
    np.testing.assert_array_equal(merged.H, merged.v5_home)
    sidecar = json.loads(lab.output("provisional_parent.json"))
    assert sidecar["formula"] == runner.FORMULAS["v5"]
    assert sidecar["control_outcome"]["placebo_check"]["passed"] is False

    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.run(lab.root, report=False)
    again = runner.run(lab.root, report=True)

    assert again == first  # same disposition and output hashes
    assert [(e["family"], e["look_count"]) for e in lab.looks()] == [(runner.FAMILY, 1)]


def test_winner_beating_its_placebo_is_saved_as_the_parent(lab):
    lab.open(placebo_error=1.5)

    result = runner.run(lab.root, report=False)

    assert result["disposition"]["outcome"] == "provisional_parent"
    assert result["disposition"]["retained_parent"] == "f3a"
    assert result["qualification"]["status"] == "eligible"
    parent = pd.read_parquet(io.BytesIO(lab.output("provisional_parent.parquet")))
    assert set(parent.candidate_id) == {"f3a"}
    metrics = json.loads(lab.output("metrics.json"))
    assert metrics["declared_power"]["blend_f3a_v5"]["vs_v5"]["mde"] == 0.095
    assert set(metrics["mcs"]) and "spa" in metrics


def test_interrupted_run_resumes_under_the_same_look(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    with monkeypatch.context() as patch:

        def fail(pairs, folds):
            raise KeyboardInterrupt

        patch.setattr(runner, "evaluate", fail)
        with pytest.raises(KeyboardInterrupt):
            runner.run(lab.root, report=False)
    assert len(lab.looks()) == 1

    runner.run(lab.root, report=False)

    assert len(lab.looks()) == 1


def test_parity_failure_registers_no_look(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    real = runner.assemble
    monkeypatch.setattr(
        runner, "assemble", lambda root: (*real(root)[:3], real(root)[3].iloc[1:])
    )

    with pytest.raises(ValueError, match="differ in keys"):
        runner.run(lab.root, report=False)

    assert lab.looks() == []


@pytest.mark.parametrize("change", ["config", "input"])
def test_a_changed_declaration_registers_no_look(lab, change):
    lab.open(placebo_error=0.5)
    if change == "config":
        config = json.loads(runner.CONFIG.read_text())
        runner.CONFIG.write_text(
            json.dumps({**config, "seeds": {"bootstrap": 1, "replicates": 2000}})
        )
        match = "not committed|CONFIG differs"
    else:
        (lab.root / "p3.parquet").write_bytes(b"changed")
        match = "checksum mismatch"

    with pytest.raises(ValueError, match=match):
        runner.run(lab.root, report=False)

    assert lab.looks() == []


# ------------------------------------------------------------------ declaration
def test_declare_refuses_without_authorization(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    runner.CONFIG.unlink()

    with pytest.raises(PermissionError, match="--authorized"):
        runner.declare(lab.stage["stage_key"])
    monkeypatch.setattr(sys, "argv", ["phase_d_selection", "declare"])
    with pytest.raises(SystemExit) as exit_info:
        runner.main()

    assert exit_info.value.code != 0
    assert not runner.CONFIG.exists()
    runner.declare(lab.stage["stage_key"], authorized=True)
    assert runner.CONFIG.exists()


def test_declaration_pins_the_history_stage_and_the_import_graph(lab):
    lab.open(placebo_error=0.5)

    config = json.loads(runner.CONFIG.read_text())

    assert config["history_stage"] == {
        "key": lab.history.key,
        "sha256": lab.history.sha256,
    }
    assert config["modules"] == runner._module_sha256()
    assert config["placebo_of"] == runner.PLACEBO_OF
    assert config["candidates"] == list(runner.CANDIDATES)
    assert config["family"] == runner.FAMILY == "v6_phase_d_expected_score_selection"
    assert config["seeds"] == {"bootstrap": 20260928, "replicates": 2000}


# ------------------------------------------------------------------ cutoff equivalence
def _tiny_games(extra_gap_hours: float) -> pd.DataFrame:
    """Week 1 game and week 2 game; week 1's result is available `gap` before week 2."""
    week2 = pd.Timestamp("2018-09-08 17:00", tz="UTC")
    week1 = week2 - pd.Timedelta(hours=6) - pd.Timedelta(hours=extra_gap_hours)
    frame = pd.DataFrame(
        {
            "season": 2018,
            "week": [1, 2],
            "game_id": [1, 2],
            "kickoff_utc": [week1, week2],
            "home_id": [1, 3],
            "away_id": [2, 4],
            "home_team": ["a", "c"],
            "away_team": ["b", "d"],
            "population": "fbs_fbs",
        }
    )
    return frame


def test_equivalence_passes_when_no_observation_sits_on_the_cutoff():
    result = runner.cutoff_equivalence(_tiny_games(1.0), expected_seasons=(2018,))

    assert result["passed"] is True
    assert result["mismatch_count"] == 0
    assert result["boundary_observations_at_the_model_cutoff"] == 0
    assert result["weeks_checked"] == 2


def test_equivalence_fails_and_lists_an_observation_available_exactly_at_the_cutoff():
    result = runner.cutoff_equivalence(_tiny_games(0.0), expected_seasons=(2018,))

    assert result["passed"] is False
    assert result["boundary_observations_at_the_model_cutoff"] == 1
    sources = {m["source"] for m in result["mismatches"]}
    assert sources == {"r0_usable_games", "possession_window"}
    for mismatch in result["mismatches"]:
        assert (mismatch["season"], mismatch["week"]) == (2018, 2)
        assert mismatch["admitted_by_model_cutoff_only"] == [1]
        assert mismatch["admitted_by_export_cutoff_only"] == []


def test_equivalence_fails_when_a_regular_season_is_not_covered():
    result = runner.cutoff_equivalence(_tiny_games(1.0), expected_seasons=(2018, 2019))

    assert result["passed"] is False
    assert result["missing_seasons"] == [2019]


def test_equivalence_refuses_the_cancelled_and_future_seasons():
    frame = _tiny_games(1.0).assign(season=2020)

    with pytest.raises(ValueError, match="outside"):
        runner.cutoff_equivalence(frame)


def test_the_export_cutoff_shift_is_one_microsecond():
    assert runner.EXPORT_CUTOFF_SHIFT == pd.Timedelta(microseconds=1)


def test_parent_equivalence_reports_unchanged_means_counts_and_coverage():
    pairs, schedule, quals = readiness_inputs()
    kwargs = {"code": "f" * 64, "inputs": {"x": "e" * 64}}
    rows = runner.parent_rows(pairs, schedule, "f3a", quals, **kwargs)
    original = runner._parent_rows(
        pairs, schedule, "f3a", quals, shift=pd.Timedelta(0), **kwargs
    )

    result = runner.parent_equivalence(rows, original, pairs, "f3a")

    assert result["passed"] is True
    assert result["forecast_means_equal_source"] is True
    assert result["completed_game_counts"] is True
    assert result["game_coverage"] is True
    assert [r["model_cutoff_utc"] for r in rows] == [r["cutoff_utc"] for r in original]
    assert (
        runner.parent_equivalence(rows, original[:-1], pairs, "f3a")["passed"] is False
    )


# ------------------------------------------------------------------ readiness gate
def _gate_entries(gate: dict) -> dict:
    return gate["entries"]


def _lab_gate(lab) -> dict:
    return json.loads(
        lab.storage.output.read(
            f"{runner.RUNS}/phase-d-preflight-"
            f"{runner.benchmarks._require_clean()[:12]}/readiness_gate.json"
        )
    )


def test_a_ready_gate_records_executed_and_passed_for_every_condition(lab):
    lab.open(placebo_error=0.5)

    gate = _lab_gate(lab)

    assert gate["ready"] is True and gate["failures"] == []
    assert set(gate["entries"]) >= {
        "history_blockers_empty",
        "history_material_concern_flags",
        "history_numerical_validity",
        "history_r0_and_ppp_parity",
        "cutoff_equivalence_history",
        "cutoff_equivalence_preflight",
        "parent_readiness",
        "identities",
        "pins_verified",
        "e4_evaluated",
        "module_list_current",
    }
    for entry in gate["entries"].values():
        assert entry["executed"] is True and entry["passed"] is True
    assert lab.stage["ready"] is True and lab.stage["failures"] == []


def test_a_challenger_failing_e4_is_ineligible_but_not_a_gate_failure(lab):
    lab.open(placebo_error=0.5)
    pairs, schedule, quals = readiness_inputs(historical=(2018, 2019))  # 2 folds
    parents = runner.readiness(pairs, schedule, quals, code="f" * 64, inputs={})
    feasible = json.loads(
        lab.storage.output.read(lab.history.key.rsplit("/", 1)[0] + "/feasibility.json")
    )

    gate = runner.readiness_gate(
        feasible=feasible,
        equivalence={
            "passed": True,
            "weeks_checked": 1,
            "mismatch_count": 0,
            "boundary_observations_at_the_model_cutoff": 0,
        },
        parents=parents,
        quals=quals,
        stale=[],
    )

    assert quals["parents"]["f3a"]["status"] != "eligible"
    assert gate["entries"]["e4_evaluated"]["passed"] is True
    assert "e4_evaluated" not in gate["failures"]


def test_the_gate_fails_for_failed_equivalence_and_stale_modules(lab):
    lab.open(placebo_error=0.5)
    pairs, schedule, quals = readiness_inputs()
    parents = runner.readiness(pairs, schedule, quals, code="f" * 64, inputs={})
    feasible = json.loads(
        lab.storage.output.read(lab.history.key.rsplit("/", 1)[0] + "/feasibility.json")
    )
    failed = {
        "passed": False,
        "weeks_checked": 1,
        "mismatch_count": 1,
        "boundary_observations_at_the_model_cutoff": 1,
    }

    gate = runner.readiness_gate(
        feasible=feasible,
        equivalence=failed,
        parents=parents,
        quals=quals,
        stale=["history: x.py"],
    )

    assert gate["ready"] is False
    assert {"cutoff_equivalence_preflight", "module_list_current"} <= set(
        gate["failures"]
    )


# ------------------------------------------------------------------ refusals
def _gate_with(monkeypatch, payload_change):
    real = runner._child_json

    def patched(storage, payload, name):
        value = real(storage, payload, name)
        return payload_change(value) if name == "readiness_gate.json" else value

    monkeypatch.setattr(runner, "_child_json", patched)


def _preflight_payload(lab):
    return runner.benchmarks.load_stage(lab.storage, lab.stage["stage_key"])[1]


def _history_with(monkeypatch, change):
    real = runner.load_history

    def patched(storage, key, expected=None):
        hist = real(storage, key, expected)
        change(hist)
        return hist

    monkeypatch.setattr(runner, "load_history", patched)


def test_a_ready_gate_is_accepted(lab):
    lab.open(placebo_error=0.5)

    hist = runner.verify_receipts(lab.storage, _preflight_payload(lab))

    assert hist["feasibility"]["blockers"] == []


def test_a_missing_gate_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    _gate_with(monkeypatch, lambda gate: None)

    with pytest.raises(ValueError, match="Readiness gate is missing"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_gate_that_is_not_ready_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    _gate_with(
        monkeypatch, lambda gate: gate | {"ready": False, "failures": ["identities"]}
    )

    with pytest.raises(ValueError, match="Readiness gate is not ready"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_an_executed_but_failed_check_does_not_satisfy_a_ready_gate(lab, monkeypatch):
    lab.open(placebo_error=0.5)

    def tamper(gate):
        gate["entries"]["identities"] = {
            "executed": True,
            "passed": False,
            "detail": "",
        }
        return gate  # `ready` still claims True

    _gate_with(monkeypatch, tamper)

    with pytest.raises(ValueError, match="executed but not passed"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_check_that_never_executed_does_not_satisfy_a_ready_gate(lab, monkeypatch):
    lab.open(placebo_error=0.5)

    def tamper(gate):
        gate["entries"]["identities"] = {
            "executed": False,
            "passed": None,
            "detail": "",
        }
        return gate

    _gate_with(monkeypatch, tamper)

    with pytest.raises(ValueError, match="executed but not passed"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_history_blockers_are_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    _history_with(
        monkeypatch, lambda h: h["feasibility"].update(blockers=["a blocker"])
    )

    with pytest.raises(ValueError, match="History blockers remain"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_material_concern_flag_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    _history_with(
        monkeypatch,
        lambda h: h["feasibility"]["criteria"]["material_concern_flags"].update(
            passed=False
        ),
    )

    with pytest.raises(ValueError, match="material-concern flags"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


@pytest.mark.parametrize(
    "criterion", ["numerical_validity", "cutoff_equivalence", "v5_coverage"]
)
def test_a_failed_history_integrity_check_is_refused(lab, monkeypatch, criterion):
    lab.open(placebo_error=0.5)

    def fail(hist):
        record = hist["feasibility"]["criteria"][criterion]
        if criterion == "numerical_validity":
            record["2018"]["passed"] = False
        else:
            record["passed"] = False

    _history_with(monkeypatch, fail)

    with pytest.raises(ValueError, match="History integrity checks failed"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_an_unexecuted_history_equivalence_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    _history_with(
        monkeypatch,
        lambda h: h["feasibility"]["criteria"].pop("cutoff_equivalence"),
    )

    with pytest.raises(ValueError, match="History integrity checks failed"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_stale_preflight_module_hash_is_refused(lab):
    lab.open(placebo_error=0.5)
    payload = _preflight_payload(lab)
    path = next(iter(payload["metadata"]["module_sha256"]))
    payload["metadata"]["module_sha256"][path] = "0" * 64

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(lab.storage, payload)


def test_a_changed_import_graph_is_refused(lab):
    lab.open(placebo_error=0.5)
    payload = _preflight_payload(lab)
    payload["metadata"]["module_sha256"].pop(
        next(iter(payload["metadata"]["module_sha256"]))
    )

    with pytest.raises(ValueError, match="import graph differs"):
        runner.verify_receipts(lab.storage, payload)


def test_a_stale_history_module_hash_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)

    def stale(hist):
        modules = hist["payload"]["metadata"]["module_sha256"]
        modules[next(iter(modules))] = "0" * 64

    _history_with(monkeypatch, stale)

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_module_that_differs_from_head_is_refused(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    real = runner.benchmarks._git
    monkeypatch.setattr(
        runner.benchmarks,
        "_git",
        lambda *a: b"other" if a[0] == "show" else real(*a),
    )

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(lab.storage, _preflight_payload(lab))


def test_a_different_history_stage_than_the_config_pin_is_refused(lab):
    lab.open(placebo_error=0.5)

    with pytest.raises(ValueError, match="different history stage"):
        runner.verify_receipts(
            lab.storage,
            _preflight_payload(lab),
            history_pin={"key": lab.history.key, "sha256": "0" * 64},
        )


def test_a_history_stage_with_a_wrong_sha_is_refused(lab):
    lab.open(placebo_error=0.5)
    payload = _preflight_payload(lab)
    payload["metadata"]["history_stage"] = {"key": lab.history.key, "sha256": "0" * 64}

    with pytest.raises(ValueError, match="SHA"):
        runner.verify_receipts(lab.storage, payload)


def test_declare_checks_the_gate_before_writing_the_config(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    runner.CONFIG.unlink()
    _gate_with(monkeypatch, lambda gate: gate | {"ready": False, "failures": ["x"]})

    with pytest.raises(ValueError, match="Readiness gate is not ready"):
        runner.declare(lab.stage["stage_key"], authorized=True)

    assert not runner.CONFIG.exists()


@pytest.mark.parametrize("report", [False, True])
def test_score_and_report_refuse_a_gate_that_is_not_ready(lab, monkeypatch, report):
    lab.open(placebo_error=0.5)
    _gate_with(monkeypatch, lambda gate: gate | {"ready": False, "failures": ["x"]})

    with pytest.raises(ValueError, match="Readiness gate is not ready"):
        runner.run(lab.root, report=report)

    assert lab.looks() == []


def test_score_refuses_stale_history_dependencies_without_registering_a_look(
    lab, monkeypatch
):
    lab.open(placebo_error=0.5)

    def stale(hist):
        modules = hist["payload"]["metadata"]["module_sha256"]
        modules[next(iter(modules))] = "0" * 64

    _history_with(monkeypatch, stale)

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.run(lab.root, report=False)

    assert lab.looks() == []


# ------------------------------------------------------------------ export
def _retain(monkeypatch, arm):
    real = runner.benchmarks.stage_child

    def child(storage, payload, name):
        data = real(storage, payload, name)
        if name == "provisional_parent.json":
            return json.dumps(json.loads(data) | {"candidate_id": arm}).encode()
        return data

    monkeypatch.setattr(runner.benchmarks, "stage_child", child)


def _exported(lab, name: str) -> bytes:
    commit = runner.benchmarks._require_clean()
    return lab.storage.output.read(f"{runner.RUNS}/phase-d-parent-{commit[:12]}/{name}")


def test_export_refuses_without_a_registered_look(lab):
    lab.open(placebo_error=0.5)

    with pytest.raises(ValueError, match="has 0 looks"):
        runner.export(lab.root)


def test_export_refuses_an_incomplete_look(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    with monkeypatch.context() as patch:
        patch.setattr(
            runner, "evaluate", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt)
        )
        with pytest.raises(KeyboardInterrupt):
            runner.run(lab.root, report=False)
    assert len(lab.looks()) == 1

    with pytest.raises(ValueError, match="not complete"):
        runner.export(lab.root)


def _v5_variance(frames, seasons):
    games = pd.concat([frames["early"], frames["headline"]])
    games = games.loc[games.season.isin(seasons) & games.population.eq("fbs_fbs")]
    residual = (games.v5_home - games.v5_away) - (games.home_points - games.away_points)
    total = (games.v5_home + games.v5_away) - (games.home_points + games.away_points)
    return float((residual**2).mean()), float((total**2).mean()), len(games)


def test_v5_fallback_export_uses_an_expanding_window_of_earlier_seasons(lab):
    lab.open(placebo_error=0.5)  # paused, so V5 is retained
    runner.run(lab.root, report=False)

    result = runner.export(lab.root)

    assert result["retained_candidate"] == "v5"
    rows = pd.read_parquet(io.BytesIO(_exported(lab, "forecast_parent.parquet")))
    estimator = json.loads(_exported(lab, "variance_estimator.json"))
    assert sorted(rows.season.unique()) == list(runner.SCORED)
    assert set(rows.season).isdisjoint({2018, 2019, 2021})
    pools = {s: v["pool_seasons"] for s, v in estimator["seasons"].items()}
    assert pools["2022"] == [2018, 2019, 2021]  # earlier qualified seasons only
    assert pools["2023"] == [2018, 2019, 2021, 2022]
    assert pools["2025"] == [2018, 2019, 2021, 2022, 2023, 2024]
    for season, pool in ((2022, EARLY), (2023, (*EARLY, 2022))):
        margin, total, games = _v5_variance(lab.frames, pool)
        record = estimator["seasons"][str(season)]
        assert record["margin_outcome_variance"] == pytest.approx(margin)
        assert record["total_outcome_variance"] == pytest.approx(total)
        assert record["pool_games"] == games  # game-weighted, not season-weighted
        part = rows.loc[rows.season.eq(season)]
        assert np.allclose(part.margin_outcome_variance, margin)
        assert np.allclose(part.total_outcome_variance, total)
    assert (rows.margin_outcome_variance > 0).all()
    assert (rows.total_outcome_variance > 0).all()
    assert (rows.margin_outcome_variance != runner.SYNTHETIC_VARIANCE).all()
    assert "v5_native_variance_reference_only" in estimator
    assert estimator["earlier_fold_dataset_sha256"]


def test_export_keeps_outcomes_apart_and_validates_with_zero_violations(lab):
    lab.open(placebo_error=0.5)
    runner.run(lab.root, report=False)
    result = runner.export(lab.root)

    rows = pd.read_parquet(io.BytesIO(_exported(lab, "forecast_parent.parquet")))
    outcomes = pd.read_parquet(io.BytesIO(_exported(lab, "outcomes.parquet")))
    manifest = json.loads(_exported(lab, "manifest.json"))
    handoff = json.loads(_exported(lab, "handoff.json"))

    forbidden = {"actual_home", "actual_away", "home_points", "away_points"}
    assert not forbidden & set(rows)
    assert {"season", "week", "game_id", "actual_home", "actual_away"} <= set(outcomes)
    assert len(outcomes) == len(rows)
    assert manifest["row_count"] == len(rows) == handoff["row_count"]
    assert handoff["validate_ok"] is True and handoff["completed_counts_ok"] is True
    assert handoff["retained_candidate"] == "v5"
    assert handoff["no_parent_rows_for_seasons"] == [2018, 2019, 2021]
    assert any("one value per season and parent" in t for t in handoff["limitations"])
    assert any("FCS mean term is suppressed" in t for t in handoff["limitations"])
    assert any("model_cutoff_utc" in t for t in handoff["limitations"])
    assert result["handoff"] == handoff
    assert pd.to_datetime(rows.cutoff_utc).lt(pd.to_datetime(rows.kickoff_utc)).all()
    assert (
        pd.to_datetime(rows.model_cutoff_utc) - pd.to_datetime(rows.cutoff_utc)
        == pd.Timedelta(microseconds=1)
    ).all()


def test_f3a_export_uses_the_parents_own_earlier_fold_forecasts(lab):
    lab.open(placebo_error=1.5)  # F3-A beats its placebo and is retained
    runner.run(lab.root, report=False)

    result = runner.export(lab.root)

    assert result["retained_candidate"] == "f3a"
    rows = pd.read_parquet(io.BytesIO(_exported(lab, "forecast_parent.parquet")))
    estimator = json.loads(_exported(lab, "variance_estimator.json"))
    earlier = runner.load_history(lab.storage, lab.history.key)["forecasts"]
    game = pd.concat([lab.frames["early"], lab.frames["headline"]])
    pool = earlier.merge(
        game[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
    ).query("population == 'fbs_fbs'")
    residual = (pool.f3a_home - pool.f3a_away) - (pool.home_points - pool.away_points)
    record = estimator["seasons"]["2022"]
    assert record["margin_outcome_variance"] == pytest.approx(
        float((residual**2).mean())
    )
    assert record["pool_games"] == len(pool)
    assert set(rows.columns) >= {"mean_components", "model_cutoff_utc"}


def test_blend_export_uses_the_blend_earlier_fold_forecasts(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    runner.run(lab.root, report=False)
    _retain(monkeypatch, "blend_f3a_v5")

    result = runner.export(lab.root)

    assert result["retained_candidate"] == "blend_f3a_v5"
    estimator = json.loads(_exported(lab, "variance_estimator.json"))
    earlier = runner.load_history(lab.storage, lab.history.key)["forecasts"]
    game = pd.concat([lab.frames["early"], lab.frames["headline"]])
    pool = earlier.merge(
        game[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
    ).query("population == 'fbs_fbs'")
    residual = (pool.blend_f3a_v5_home - pool.blend_f3a_v5_away) - (
        pool.home_points - pool.away_points
    )
    record = estimator["seasons"]["2022"]
    assert record["margin_outcome_variance"] == pytest.approx(
        float((residual**2).mean())
    )


def test_export_is_create_once_and_repeatable(lab):
    lab.open(placebo_error=0.5)
    runner.run(lab.root, report=False)

    first = runner.export(lab.root)
    second = runner.export(lab.root)

    assert second == first
    assert len(lab.looks()) == 1


def test_export_refuses_a_gate_that_is_not_ready(lab, monkeypatch):
    lab.open(placebo_error=0.5)
    runner.run(lab.root, report=False)
    _gate_with(monkeypatch, lambda gate: gate | {"ready": False, "failures": ["x"]})

    with pytest.raises(ValueError, match="Readiness gate is not ready"):
        runner.export(lab.root)


def test_outcome_variance_has_no_row_before_three_earlier_seasons():
    seasons = [2018, 2019, 2021, 2022]
    forecasts = pd.DataFrame(
        {
            "season": np.repeat(seasons, 2),
            "game_id": range(8),
            "population": "fbs_fbs",
            "H": 20.0,
            "A": 10.0,
        }
    )
    outcomes = forecasts[["season", "game_id"]].assign(
        home_points=24.0, away_points=10.0
    )

    table = runner.outcome_variances(forecasts, outcomes, seasons=(2021, 2022, 2023))

    assert list(table.season) == [2022, 2023]
    assert table.margin_outcome_variance.tolist() == [16.0, 16.0]
    assert table.pool_games.tolist() == [6, 8]
