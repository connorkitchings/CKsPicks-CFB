"""Tests for the E2 measurement layer (contract sections 3, 12 and 14), synthetic data only."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_measurements as m
from cks_picks_cfb.ratings_lab.predictive_distributions import (
    assert_no_candidate_metric_keys,
)

SEASONS = (2015, 2016, 2017, 2018, 2019, 2020, 2021)
SMALL = {"min_team_seasons": 10, "min_pairs": 10}
BASE_KICKOFF = pd.Timestamp("2015-08-29 17:00", tz="UTC")


# ------------------------------------------------------------------ fixtures
def make_world(seasons=SEASONS, seed=11, n_teams=16, weeks=9, plays_per_side=40):
    """Random FBS-only world with persistent team skills; returns (plays, games)."""
    rng = np.random.default_rng(seed)
    teams = np.array([f"T{i:02d}" for i in range(n_teams)])
    base = rng.normal(0.0, 0.08, (n_teams, 4))  # off pass, off rush, def pass, def rush
    pass_rate = rng.uniform(0.35, 0.65, n_teams)
    x20_base = rng.normal(0.0, 0.02, (n_teams, 2))
    games, plays = [], []
    gid = 1000
    for season in seasons:
        skill = base * 0.8 + rng.normal(0.0, 0.04, base.shape)
        for week in range(1, weeks + 1):
            order = rng.permutation(n_teams)
            kickoff = (
                BASE_KICKOFF
                + pd.DateOffset(years=season - 2015)
                + pd.Timedelta(days=7 * week)
            )
            for h, a in zip(order[: n_teams // 2], order[n_teams // 2 :], strict=True):
                gid += 1
                games.append((season, week, gid, kickoff, teams[h], teams[a], h, a))
        season_games = [g for g in games if g[0] == season]
        for _s, _w, g_id, _k, _home, _away, h, a in season_games:
            for off, de in ((h, a), (a, h)):
                n = plays_per_side
                down = rng.integers(1, 5, n)
                distance = np.where(down == 1, 10, rng.integers(1, 16, n))
                ytg = rng.integers(10, 91, n)
                is_pass = rng.random(n) < np.clip(
                    pass_rate[off] + 0.15 * ((down == 2) & (distance > 7)), 0.05, 0.95
                )
                p_succ = 0.45 + np.where(
                    is_pass, skill[off, 0] - skill[de, 2], skill[off, 1] - skill[de, 3]
                )
                needed = np.where(distance >= ytg, ytg, distance).astype(float)
                success = rng.random(n) < np.clip(p_succ, 0.05, 0.95)
                big = rng.random(n) < np.clip(
                    0.06 + x20_base[off, 0] - x20_base[de, 1], 0.01, 0.2
                )
                yards = np.where(
                    big, 25.0, np.where(success, needed * 1.2, needed * 0.2)
                )
                diff = rng.integers(-20, 21, n)
                neutral = np.abs(diff) <= 14
                ambiguous = rng.random(n) < 0.01
                sack = is_pass & ~ambiguous & (rng.random(n) < 0.05)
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
                            "rush_attempt": np.where(
                                ambiguous, 0, (~is_pass).astype(int)
                            ),
                            "dropback": np.where(ambiguous, 0, is_pass.astype(int)),
                            "play_type": np.where(is_pass, "Pass Reception", "Rush"),
                            "kneel": False,
                            "spike": False,
                            "scramble_text": False,
                            "sack_text": sack,
                            "neutral": neutral,
                            "diff_clip": np.where(
                                neutral, np.clip(diff, -14, 14), np.nan
                            ).astype(float),
                        }
                    )
                )
    games_df = pd.DataFrame(
        [g[:6] for g in games],
        columns=["season", "week", "game_id", "kickoff_utc", "home_team", "away_team"],
    )
    games_df["neutral_site"] = False
    games_df["home_fbs"] = True
    games_df["away_fbs"] = True
    games_df["home_points"] = rng.integers(0, 50, len(games_df)).astype(float)
    games_df["away_points"] = rng.integers(0, 50, len(games_df)).astype(float)
    return pd.concat(plays, ignore_index=True), games_df


def make_cutoffs(games, seasons, weeks):
    rows = games[games["season"].isin(seasons) & games["week"].isin(weeks)]
    out = rows.groupby(["season", "week"], as_index=False)["kickoff_utc"].first()
    return out.rename(columns={"kickoff_utc": "cutoff_utc"})


@pytest.fixture(scope="module")
def world():
    return make_world()


@pytest.fixture(scope="module")
def cutoffs(world):
    return make_cutoffs(world[1], (2018, 2019, 2021), (1, 3, 6, 9))


@pytest.fixture(scope="module")
def built(world, cutoffs):
    plays, games = world
    start = time.perf_counter()
    result = m.build_profiles(plays, games, cutoffs=cutoffs, **SMALL)
    return result, time.perf_counter() - start


def _is_before_week(plays, games, season, week):
    weeks = games.set_index("game_id")["week"]
    return (plays["season"] == season) & (plays["game_id"].map(weeks) >= week)


def _poison(plays, mask, seed=5):
    rng = np.random.default_rng(seed)
    out = plays.copy()
    n = int(mask.sum())
    flip = rng.random(n) < 0.5
    out.loc[mask, "yards_gained"] = rng.uniform(0, 30, n)
    out.loc[mask, "dropback"] = flip.astype(int)
    out.loc[mask, "rush_attempt"] = (~flip).astype(int)
    return out


# ------------------------------------------------------------ eligible plays
def _hand_plays():
    base = {
        "season": 2018, "game_id": 1, "offense": "A", "defense": "B", "quarter": 1,
        "down": 1, "distance": 10.0, "yards_to_goal": 60.0, "yards_gained": 5.0,
        "st": 0, "penalty": 0, "twopoint": 0, "garbage": 0, "garbage_check": 0,
        "rush_attempt": 1, "dropback": 0, "play_type": "Rush", "kneel": False,
        "spike": False, "scramble_text": False, "sack_text": False,
        "neutral": True, "diff_clip": 0.0,
    }  # fmt: skip
    cases = [
        {},  # 0 success (5 >= 0.5 * 10)
        {"yards_gained": 4.9},  # 1 not a success
        {"penalty": 1},  # 2 out
        {"st": 1},  # 3 out
        {"garbage": 1, "garbage_check": 1},  # 4 out
        {"kneel": True},  # 5 out
        {"spike": True},  # 6 out
        {"quarter": 5},  # 7 overtime, out
        {"game_id": 2},  # 8 non-FBS game, out
        {"play_type": "Punt"},  # 9 kicking, out
        {"play_type": "Timeout"},  # 10 dead, out
        {"rush_attempt": 0, "dropback": 0},  # 11 ambiguous, kept and flagged
        {"down": 2, "distance": 10.0, "yards_gained": 7.0},  # 12 down-2 success at 0.7
        {"down": 3, "distance": 8.0, "yards_gained": 7.9},  # 13 down 3 needs 100%
        {
            "down": 3,
            "distance": 12.0,
            "yards_to_goal": 5.0,
            "yards_gained": 5.0,
        },  # 14 needed = ytg
        {"down": 0},  # 15 fail closed
        {"yards_gained": 25.0, "dropback": 1, "rush_attempt": 0},  # 16 20+ pass
        {"season": 2020},  # 17 excluded season
    ]
    return pd.DataFrame([{**base, **c} for c in cases])


def _hand_games():
    return pd.DataFrame(
        {
            "season": [2018, 2018, 2020], "game_id": [1, 2, 1],
            "home_fbs": [True, True, True], "away_fbs": [True, False, True],
        }
    )  # fmt: skip


def test_eligible_plays_applies_filters_success_and_flags():
    plays, games = _hand_plays(), _hand_games()
    kept, counts = m.eligible_plays(plays, games)
    assert list(kept.index) == [0, 1, 11, 12, 13, 14, 16]
    flags = kept.set_index(kept.index)
    assert flags.loc[0, "success"] == 1 and flags.loc[1, "success"] == 0
    assert flags.loc[12, "success"] == 1 and flags.loc[13, "success"] == 0
    assert flags.loc[14, "success"] == 1
    assert flags.loc[16, "x20"] == 1 and flags.loc[0, "x20"] == 0
    assert bool(flags.loc[11, "ambiguous"]) and not bool(flags.loc[0, "ambiguous"])
    assert bool(flags.loc[16, "is_pass"]) and bool(flags.loc[0, "is_rush"])
    season = counts["seasons"][2018]
    assert season["n_eligible"] == 7 and season["n_ambiguous"] == 1
    assert season["ambiguous_share"] == pytest.approx(1 / 7)
    assert season["kneel_share"] > 0 and season["spike_share"] > 0


def test_eligible_plays_garbage_agreement_covers_all_plays():
    plays, games = _hand_plays(), _hand_games()
    plays.loc[1, "garbage_check"] = 1  # one disagreement among 17 plays of 2018
    _, counts = m.eligible_plays(plays, games)
    assert counts["seasons"][2018]["garbage_agreement_share"] == pytest.approx(16 / 17)


def test_check_play_counts_flags_each_violation():
    good = {"n_eligible": 1000, "n_ambiguous": 10, "ambiguous_share": 0.01,
            "garbage_agreement_share": 1.0, "sack_dropback_share": 1.0}  # fmt: skip
    assert m.check_play_counts({"seasons": {2018: good}})["all_ok"]
    for patch in (
        {"n_ambiguous": 40, "ambiguous_share": 0.04},
        {"garbage_agreement_share": 0.998},
        {"sack_dropback_share": 0.99},
    ):
        assert not m.check_play_counts({"seasons": {2018: {**good, **patch}}})["all_ok"]
    # pooled cap: each season under 3.0% but pooled above 2.0%
    mid = {**good, "n_ambiguous": 25, "ambiguous_share": 0.025}
    verdict = m.check_play_counts({"seasons": {2018: mid, 2019: mid}})
    assert verdict["ambiguous_season_ok"] == {2018: True, 2019: True}
    assert not verdict["ambiguous_pooled_ok"]


def test_play_counts_of_world_pass_the_section_12_checks(world):
    _, counts = m.eligible_plays(*world)
    verdict = m.check_play_counts(counts)
    assert verdict["all_ok"]
    assert all(
        0 < c["ambiguous_share"] < 0.03
        for c in counts["seasons"].values()
        if "ambiguous_share" in c
    )


# ------------------------------------------------------------ expected pass
def test_expected_pass_estimator_settings_are_frozen():
    estimator = m.make_expected_pass_estimator()
    params = estimator.get_params()
    for key, value in {
        "penalty": "l2", "C": 1.0, "solver": "lbfgs", "fit_intercept": True,
        "max_iter": 1000, "tol": 1e-8,
    }.items():  # fmt: skip
        assert params[key] == value


def test_expected_pass_basis_matches_the_hand_computed_row():
    row = pd.DataFrame(
        {
            "down": [2],
            "distance": [30.0],
            "yards_to_goal": [45.0],
            "diff_clip": [-3.0],
            "quarter": [3],
        }
    )
    features = m.expected_pass_features(row)[0]
    expected = [
        1, 25, 22, 18, 15, 10,  # down2, clipped distance and hinges 3, 7, 10, 15
        45, 35, 25, 5, 0, 0,  # yards to goal and hinges 10, 20, 40, 60, 80
        -3, 4, 0, 0,  # diff and hinges -7, 0, 7
        0, 1, 25,  # q2, q3, down2 x distance
    ]  # fmt: skip
    assert len(m.EXPECTED_PASS_FEATURE_NAMES) == len(expected) == features.size
    assert features == pytest.approx(expected)


@pytest.mark.parametrize(
    ("u", "expected"),
    [(2016, (2015,)), (2017, (2015, 2016)), (2018, (2015, 2016, 2017)),
     (2021, (2015, 2016, 2017, 2018, 2019)), (2022, (2015, 2016, 2017, 2018, 2019, 2021))],
)  # fmt: skip
def test_expected_pass_training_schedule_excludes_2020(u, expected):
    assert m.expected_pass_training_seasons(u) == expected


@pytest.fixture(scope="module")
def eligible(world):
    return m.eligible_plays(*world)[0]


def test_expected_pass_model_for_2017_trains_on_2015_and_2016_only(eligible):
    model = m.fit_expected_pass(eligible, 2017)
    domain = (
        eligible["neutral"]
        & ~eligible["ambiguous"]
        & eligible["down"].isin([1, 2])
        & eligible["quarter"].isin([1, 2, 3])
    )
    assert model.train_seasons == (2015, 2016)
    assert model.n_train == int((domain & eligible["season"].isin([2015, 2016])).sum())
    assert model.converged and model.n_iter < 1000
    assert model.estimator.get_params()["C"] == 1.0
    assert abs(model.calibration_offset(eligible)) < 0.1  # on the season-2017 plays
    assert model.calibration_offset(eligible[eligible["season"] == 2016]) is None
    probs = model.predict(
        eligible[eligible["season"] == 2017].head(50).query("neutral")
    )
    assert ((probs > 0) & (probs < 1)).all()


def test_expected_pass_2015_has_no_model(eligible):
    with pytest.raises(m.InputUnavailable) as caught:
        m.fit_expected_pass(eligible, 2015)
    assert caught.value.reason == "no_expected_pass_training_data"


def test_expected_pass_ignores_later_seasons_and_2020(eligible):
    clean = m.fit_expected_pass(eligible, 2021)
    poisoned = eligible.copy()
    mask = poisoned["season"].isin([2020, 2021])
    poisoned.loc[mask, "is_pass"] = ~poisoned.loc[mask, "is_pass"]
    again = m.fit_expected_pass(poisoned, 2021)
    assert np.array_equal(clean.coef, again.coef)


def test_expected_pass_nonconvergence_is_a_stop(eligible, monkeypatch):
    monkeypatch.setitem(m.EXPECTED_PASS_ESTIMATOR_PARAMS, "max_iter", 1)
    with pytest.raises(m.ExpectedPassNotConverged):
        m.fit_expected_pass(eligible, 2018)


# ----------------------------------------------- construction formula tests
class _Stub:
    """A season stand-in exposing only what construction needs."""

    def __init__(self, a, n, league, series=None):
        comps = m.COMPONENTS
        self.end = m._Evaluation(
            a={c: a for c in comps}, n={c: n for c in comps}, g={},
            league={c: league for c in comps},
        )  # fmt: skip
        self._series = series

    def team_series(self, comp):
        return self._series


def _paired_series(odd_rates, even_rates, den=20.0):
    """Six games per team whose odd/even halves have exactly the given rates."""
    series = {}
    for i, (o, e) in enumerate(zip(odd_rates, even_rates, strict=True)):
        num = np.array([o * den, e * den] * 3)
        series[f"T{i}"] = (num, np.full(6, den))
    return series


def test_pseudo_count_formula_and_guards():
    assert m.pseudo_count(100.0, 0.5) == pytest.approx(100.0)
    assert m.pseudo_count(60.0, 0.05) == pytest.approx(60.0 * 0.95 / 0.05)
    assert (
        np.isfinite(m.pseudo_count(60.0, 1e-12)) and m.pseudo_count(60.0, 1e-12) > 1e13
    )
    assert m.pseudo_count(60.0, 1.0) == 0.0
    for bad in (0.0, -0.1, float("nan")):
        with pytest.raises(ValueError):
            m.pseudo_count(60.0, bad)


def test_reliability_matches_season_demeaned_pearson_and_median_exposure():
    rng = np.random.default_rng(3)
    data, oracle_odd, oracle_even = {}, [], []
    for season in (2015, 2016):
        odd = rng.uniform(0.3, 0.6, 8)
        even = odd + rng.normal(0, 0.05, 8)
        data[season] = _Stub({}, {}, (0, 0), _paired_series(odd, even))
        oracle_odd.append(odd - odd.mean())
        oracle_even.append(even - even.mean())
    r, m_bar, n = m.construction_reliability(
        data, "pass_sr_off", 2017, min_team_seasons=16
    )
    assert r == pytest.approx(
        np.corrcoef(np.concatenate(oracle_odd), np.concatenate(oracle_even))[0, 1]
    )
    assert m_bar == 60.0 and n == 16


def test_reliability_minimum_team_seasons_defaults_to_the_contract_number():
    assert m.MIN_TEAM_SEASONS == 200 and m.MIN_LAMBDA_PAIRS == 100
    assert m.ACCEPTANCE_MIN_TEAM_SEASONS == 300 and m.ACCEPTANCE_RESAMPLES == 2000
    data = {
        2015: _Stub(
            {},
            {},
            (0, 0),
            _paired_series(np.linspace(0.3, 0.6, 8), np.linspace(0.31, 0.61, 8)),
        )
    }
    with pytest.raises(m.InputUnavailable) as caught:
        m.construction_reliability(data, "pass_sr_off", 2016)  # contract default 200
    assert (
        caught.value.reason == "fewer_than_minimum_team_seasons"
        and caught.value.value == 8
    )


def test_reliability_excludes_short_seasons_and_thin_halves():
    series = _paired_series([0.4, 0.5, 0.6], [0.4, 0.5, 0.6])
    series["short"] = (np.ones(5), np.full(5, 20.0))  # 5 games < 6
    series["thin"] = (np.ones(6), np.full(6, 5.0))  # halves of 15 plays < 40
    data = {2015: _Stub({}, {}, (0, 0), series)}
    _, _, n = m.construction_reliability(data, "pass_sr_off", 2016, min_team_seasons=3)
    assert n == 3


def test_reliability_exactly_zero_is_a_stop_with_value_recorded():
    # exactly representable rates 0.25/0.75 with orthogonal sign patterns: r == 0.0
    odd = [0.75, 0.25, 0.75, 0.25]
    even = [0.75, 0.75, 0.25, 0.25]
    data = {2015: _Stub({}, {}, (0, 0), _paired_series(odd, even))}
    with pytest.raises(m.InputUnavailable) as caught:
        m.construction_reliability(data, "x20_off", 2016, min_team_seasons=4)
    assert caught.value.reason == "r_nonpositive" and caught.value.value == 0.0


def test_reliability_negative_is_a_stop_with_value_recorded():
    odd = [0.75, 0.25, 0.75, 0.25]
    data = {2015: _Stub({}, {}, (0, 0), _paired_series(odd, [0.25, 0.75, 0.25, 0.75]))}
    with pytest.raises(m.InputUnavailable) as caught:
        m.construction_reliability(data, "x20_off", 2016, min_team_seasons=4)
    assert (
        caught.value.reason == "r_nonpositive"
        and caught.value.value == pytest.approx(-1.0)
    )


def test_lambda_pairs_follow_the_lag_rules():
    assert m.lambda_pairs(2018, "pass_sr_off") == [(2015, 2016), (2016, 2017)]
    assert m.lambda_pairs(2019, "pass_sr_off") == [
        (2015, 2016),
        (2016, 2017),
        (2017, 2018),
    ]
    assert m.lambda_pairs(2021, "pass_sr_off") == [
        (2015, 2017),
        (2016, 2018),
        (2017, 2019),
    ]
    assert m.lambda_pairs(2021, "proe_off") == [(2016, 2018), (2017, 2019)]
    assert m.lambda_pairs(2022, "pass_sr_off") == [
        (2015, 2016),
        (2016, 2017),
        (2017, 2018),
        (2018, 2019),
    ]
    assert (2021, 2022) in m.lambda_pairs(2023, "x20_off") and (
        2019,
        2020,
    ) not in m.lambda_pairs(2023, "x20_off")
    assert m.lambda_pairs(2018, "proe_off") == [(2016, 2017)]
    assert (
        m.prior_season(2021) == 2019
        and m.prior_season(2022) == 2021
        and m.prior_season(2018) == 2017
    )


def test_prior_regression_recovers_known_coefficient_and_truncates():
    teams = [f"T{i}" for i in range(12)]
    x = np.linspace(-0.1, 0.1, 12)
    profiles = {
        2015: dict(zip(teams, 0.5 + x, strict=True)),
        2017: dict(zip(teams, 0.5 + 0.4 * x, strict=True)),
    }
    leagues = {2015: 0.5, 2017: 0.5}
    lam, n = m.prior_regression_coefficient(
        profiles, leagues, [(2015, 2017)], "c", 2021, min_pairs=12
    )
    assert lam == pytest.approx(0.4) and n == 12
    profiles[2017] = dict(zip(teams, 0.5 + 3 * x, strict=True))
    assert (
        m.prior_regression_coefficient(
            profiles, leagues, [(2015, 2017)], "c", 2021, min_pairs=12
        )[0]
        == 1.0
    )
    profiles[2017] = dict(zip(teams, 0.5 - 3 * x, strict=True))
    assert (
        m.prior_regression_coefficient(
            profiles, leagues, [(2015, 2017)], "c", 2021, min_pairs=12
        )[0]
        == 0.0
    )
    with pytest.raises(
        m.InputUnavailable
    ) as caught:  # no lambda = 0 fallback below the minimum
        m.prior_regression_coefficient(
            profiles, leagues, [(2015, 2017)], "c", 2021, min_pairs=13
        )
    assert caught.value.reason == "fewer_than_minimum_pairs"


def _season_stub(season, teams, rng):
    a = {t: float(rng.uniform(0.35, 0.55)) for t in teams}
    n = {t: float(rng.integers(150, 400)) for t in teams}
    return _Stub(a, n, (sum(a[t] * n[t] for t in teams), sum(n.values())))


def test_construction_for_2021_uses_2019_prior_with_lag_two_pairs(monkeypatch):
    monkeypatch.setattr(m, "construction_reliability", lambda *a, **k: (0.5, 100.0, 99))
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(15)]
    data = {u: _season_stub(u, teams, rng) for u in (2015, 2016, 2017, 2018, 2019)}
    con = m.construct_component(data, "pass_sr_off", 2021, min_pairs=10)
    k = 100.0
    league = {
        u: data[u].end.league["pass_sr_off"][0] / data[u].end.league["pass_sr_off"][1]
        for u in data
    }
    profile = {
        u: {t: (data[u].end.n["pass_sr_off"][t] * data[u].end.a["pass_sr_off"][t] + k * league[u])
            / (data[u].end.n["pass_sr_off"][t] + k) for t in teams}
        for u in data
    }  # fmt: skip
    assert con.f_prev == pytest.approx(profile[2019]) and con.l_prev == pytest.approx(
        league[2019]
    )
    xs = np.array(
        [profile[u][t] - league[u] for u in (2015, 2016, 2017) for t in teams]
    )
    ys = np.array(
        [profile[u + 2][t] - league[u + 2] for u in (2015, 2016, 2017) for t in teams]
    )
    expected = np.polyfit(xs, ys, 1)[0]
    assert con.n_pairs == 45
    assert con.lambda_coef == pytest.approx(float(np.clip(expected, 0, 1)))
    assert con.k_s == pytest.approx(k) and not con.prior_only_branch
    # for 2018 the source is 2017 with its own end-of-season reference
    con18 = m.construct_component(data, "pass_sr_off", 2018, min_pairs=10)
    assert con18.f_prev == pytest.approx(profile[2017]) and con18.n_pairs == 30


def test_construction_minimum_pairs_stop_has_no_zero_fallback(monkeypatch):
    monkeypatch.setattr(m, "construction_reliability", lambda *a, **k: (0.5, 100.0, 99))
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(15)]
    data = {u: _season_stub(u, teams, rng) for u in (2015, 2016, 2017)}
    with pytest.raises(m.InputUnavailable) as caught:
        m.construct_component(data, "pass_sr_off", 2018, min_pairs=31)
    assert (
        caught.value.reason == "fewer_than_minimum_pairs" and caught.value.value == 30
    )


# ------------------------------------------------------------- build_profiles
def test_profiles_cover_every_team_at_every_cutoff(built, cutoffs):
    result, _ = built
    profiles = result.profiles
    per_cutoff = profiles.groupby(["season", "week", "cutoff_utc"]).size()
    assert (per_cutoff == 16).all() and len(per_cutoff) == len(cutoffs)
    assert set(profiles["season"]) == {2018, 2019, 2021}
    assert list(profiles.columns) == m._profile_columns()


def test_profiles_use_only_games_available_before_the_cutoff(built):
    profiles = built[0].profiles
    first = profiles[profiles["week"] == 1]
    assert (first["games_played"] == 0).all() and first[
        "inputs_available_at"
    ].isna().all()
    later = profiles[profiles["week"] == 6]
    assert (later["games_played"] == 5).all()
    assert (later["inputs_available_at"] < later["cutoff_utc"]).all()
    assert (
        later["inputs_available_at"]
        == later["cutoff_utc"] - pd.Timedelta(days=7) + pd.Timedelta(hours=6)
    ).all()


def test_week_one_profiles_equal_the_prior_and_other_weeks_follow_the_shrinkage_formula(
    built, world
):
    result, _ = built
    plays, games = world
    elig = m.eligible_plays(plays, games)[0]
    data, _ = m._build_seasons(elig, games, [2015, 2016, 2017, 2018])
    con = m.construct_component(data, "pass_sr_off", 2018, **SMALL)
    comp = "pass_sr_off"
    league_prev = m._league_rate(data[2017], comp)
    f_prev = m.season_profile(data[2017], comp, con.k_s)
    prof = result.profiles
    week1 = prof[(prof["season"] == 2018) & (prof["week"] == 1)].set_index("team")
    for team, value in week1[comp].items():
        assert value == pytest.approx(
            league_prev + con.lambda_coef * (f_prev[team] - league_prev)
        )
    assert (week1[f"{comp}_state"] == "prior_only").all() and (
        week1[f"{comp}_prior_source"] == "history"
    ).all()
    # week 6: x_hat = (n a + k pi) / (n + k) with league reference pooled over 2017 and 2018 plays so far
    sd = data[2018]
    idx = [i for i in range(len(sd.games)) if sd.weeks[i] < 6]
    ev = sd.evaluate(idx)
    cur_num, cur_den = ev.league[comp]
    prev_num, prev_den = data[2017].end.league[comp]
    league_now = (cur_num + prev_num) / (cur_den + prev_den)
    week6 = prof[(prof["season"] == 2018) & (prof["week"] == 6)].set_index("team")
    for team, value in week6[comp].items():
        pi = league_now + con.lambda_coef * (f_prev[team] - league_prev)
        n, a = ev.n[comp][team], ev.a[comp][team]
        assert value == pytest.approx((n * a + con.k_s * pi) / (n + con.k_s))
    assert (week6[f"{comp}_state"] == "data_informed").all()


def test_proe_profile_uses_the_season_model_and_2018_models_are_reported(built):
    result, _ = built
    by_season = {r["season"]: r for r in result.models}
    assert by_season[2016]["train_seasons"] == [2015]
    assert by_season[2017]["train_seasons"] == [2015, 2016]
    assert by_season[2021]["train_seasons"] == [2015, 2016, 2017, 2018, 2019]
    assert 2015 not in by_season and 2020 not in by_season
    assert all(r["converged"] and isinstance(r["n_iter"], int) for r in result.models)
    assert by_season[2018]["calibration_offset"] is not None
    prior_season_models = {r["season"]: r["train_seasons"] for r in result.models}
    assert all(2020 not in seasons for seasons in prior_season_models.values())


def test_construction_records_every_quantity(built):
    construction = built[0].construction
    assert len(construction) == 3 * len(m.COMPONENTS)
    sample = next(
        c for c in construction if c["input"] == "pass_sr_off" and c["season"] == 2021
    )
    assert {
        "r_s",
        "m_bar_s",
        "k_s",
        "n_team_seasons",
        "lambda_coef",
        "n_pairs",
        "branch",
    } <= sample.keys()
    assert sample["n_pairs"] == 3 * 16 and sample["prior_season"] == 2019
    proe = next(
        c for c in construction if c["input"] == "proe_off" and c["season"] == 2021
    )
    assert proe["n_pairs"] == 2 * 16
    assert all(c["k_s"] > 0 and 0 <= c["lambda_coef"] <= 1 for c in construction)


def test_profiles_are_deterministic(world, cutoffs, built):
    again = m.build_profiles(*world, cutoffs=cutoffs, **SMALL)
    pd.testing.assert_frame_equal(again.profiles, built[0].profiles, check_exact=True)
    assert again.construction == built[0].construction


def test_future_plays_scores_and_games_do_not_change_earlier_cutoffs(
    world, cutoffs, built
):
    plays, games = world
    base = built[0].profiles
    poisoned_plays = _poison(plays, _is_before_week(plays, games, 2021, 6))
    poisoned_games = games.copy()
    poisoned_games[["home_points", "away_points"]] = 99.0
    result = m.build_profiles(
        poisoned_plays, poisoned_games, cutoffs=cutoffs, **SMALL
    ).profiles
    early = lambda f: f[(f["season"] < 2021) | (f["week"] <= 6)].reset_index(drop=True)  # noqa: E731
    pd.testing.assert_frame_equal(early(result), early(base), check_exact=True)
    late = result[(result["season"] == 2021) & (result["week"] == 9)]
    assert not late.reset_index(drop=True).equals(
        base[(base["season"] == 2021) & (base["week"] == 9)].reset_index(drop=True)
    )


def test_later_season_plays_do_not_change_earlier_season_profiles(
    world, cutoffs, built
):
    plays, games = world
    poisoned = _poison(plays, plays["season"] == 2021)
    result = m.build_profiles(poisoned, games, cutoffs=cutoffs, **SMALL).profiles
    pick = lambda f: f[f["season"] < 2021].reset_index(drop=True)  # noqa: E731
    pd.testing.assert_frame_equal(
        pick(result), pick(built[0].profiles), check_exact=True
    )


def test_2020_data_never_enters_any_measurement(world, cutoffs, built):
    plays, games = world
    poisoned = _poison(plays, plays["season"] == 2020)
    result = m.build_profiles(poisoned, games, cutoffs=cutoffs, **SMALL).profiles
    pd.testing.assert_frame_equal(result, built[0].profiles, check_exact=True)
    without = m.build_profiles(
        plays[plays["season"] != 2020],
        games[games["season"] != 2020],
        cutoffs=cutoffs,
        **SMALL,
    )
    pd.testing.assert_frame_equal(without.profiles, built[0].profiles, check_exact=True)
    bad = pd.DataFrame({"season": [2020], "week": [3], "cutoff_utc": [BASE_KICKOFF]})
    with pytest.raises(ValueError):
        m.build_profiles(plays, games, cutoffs=bad, **SMALL)


def test_warmup_seasons_cannot_be_requested(world):
    plays, games = world
    with pytest.raises(ValueError):
        m.build_profiles(
            plays, games, cutoffs=make_cutoffs(games, (2017,), (3,)), **SMALL
        )


def test_construction_minimums_apply_to_modeled_seasons_with_contract_defaults(world):
    plays, games = world
    with pytest.raises(m.InputUnavailable) as caught:
        m.build_profiles(plays, games, cutoffs=make_cutoffs(games, (2018,), (3,)))
    assert caught.value.reason == "fewer_than_minimum_team_seasons"


def test_missing_prior_season_team_gets_league_prior(world):
    plays, games = world
    teams = sorted(set(games["home_team"]))
    rookie = teams[0]
    kept = games[
        ~(
            (games["season"] == 2017)
            & ((games["home_team"] == rookie) | (games["away_team"] == rookie))
        )
    ]
    kept_plays = plays[plays["game_id"].isin(kept["game_id"])]
    result = m.build_profiles(
        kept_plays, kept, cutoffs=make_cutoffs(kept, (2018,), (1,)), **SMALL
    ).profiles
    row = result.set_index("team").loc[rookie]
    assert row["pass_sr_off_prior_source"] == "league"
    others = result.set_index("team").drop(rookie)
    assert (others["pass_sr_off_prior_source"] == "history").all()


# ------------------------------------------------ prior-only / r clarification
def _profiles_with_r(world, monkeypatch, r, weeks=(1, 6)):
    plays, games = world
    monkeypatch.setattr(m, "construction_reliability", lambda *a, **k: (r, 60.0, 99))
    return m.build_profiles(
        plays, games, cutoffs=make_cutoffs(games, (2018,), weeks), **SMALL
    )


@pytest.mark.parametrize("r", [1e-12, 0.05])
def test_small_positive_reliability_gives_finite_k_and_prior_only_rows(
    world, monkeypatch, r
):
    result = _profiles_with_r(world, monkeypatch, r)
    record = next(c for c in result.construction if c["input"] == "pass_sr_off")
    assert (
        np.isfinite(record["k_s"])
        and record["k_s"] > 0
        and record["branch"] == "prior_only"
    )
    assert 0 <= record["lambda_coef"] <= 1
    week6 = result.profiles[result.profiles["week"] == 6]
    assert (week6["pass_sr_off_state"] == "prior_only").all()
    week1 = result.profiles[result.profiles["week"] == 1]
    assert (
        week6["pass_sr_off_n"].gt(0).all() and np.isfinite(week6["pass_sr_off"]).all()
    )
    assert np.isfinite(week1["pass_sr_off"]).all()


def test_prior_only_rows_equal_the_prior_without_current_data(world, monkeypatch):
    # x_hat == pi, so adding the current weeks changes x_hat only through L_{S,w}, never through a
    result = _profiles_with_r(world, monkeypatch, 0.05)
    prof = result.profiles.set_index(["week", "team"])
    league_shift = (prof.loc[6, "pass_sr_off"] - prof.loc[1, "pass_sr_off"]).round(12)
    assert (
        league_shift.nunique() == 1
    )  # the same shift for every team: only L_{S,w} moved


def test_reliability_just_above_threshold_takes_the_standard_branch(world, monkeypatch):
    result = _profiles_with_r(world, monkeypatch, 0.05 + 1e-12)
    record = next(c for c in result.construction if c["input"] == "pass_sr_off")
    assert record["branch"] == "standard"
    week6 = result.profiles[result.profiles["week"] == 6]
    assert (week6["pass_sr_off_state"] == "data_informed").all()


# --------------------------------------------------- states and game inputs
@pytest.mark.parametrize(
    ("games_with_plays", "exposure", "kwargs", "expected"),
    [(5, 100.0, {}, "data_informed"), (2, 10.0, {}, "data_informed"), (1, 10.0, {}, "thin"),
     (0, 0.0, {}, "prior_only"), (3, 0.0, {}, "prior_only"),
     (5, 100.0, {"prior_only_branch": True}, "prior_only"),
     (5, 100.0, {"prior_available": False}, "unavailable")],
)  # fmt: skip
def test_classify_state_follows_section_3_5(
    games_with_plays, exposure, kwargs, expected
):
    assert m.classify_state(games_with_plays, exposure, **kwargs) == expected


def test_weaker_state_orders_strong_to_weak():
    assert m.weaker_state("data_informed", "thin") == "thin"
    assert m.weaker_state("prior_only", "thin") == "prior_only"
    assert m.weaker_state("unavailable", "prior_only") == "unavailable"
    assert m.weaker_state("thin", "thin") == "thin"


def _hand_profile_frame():
    cutoff = BASE_KICKOFF
    row = lambda team, played, states, vals: {  # noqa: E731
        "season": 2022, "week": 3, "cutoff_utc": cutoff, "team": team, "games_played": played,
        "inputs_available_at": cutoff - pd.Timedelta(hours=1),
        **{c: v for c, v in zip(("pass_sr_def", "rush_sr_def"), vals, strict=True)},
        **{f"{c}_state": s for c, s in zip(("pass_sr_def", "rush_sr_def"), states, strict=True)},
        "pass_sr_off": 0.5, "rush_sr_off": 0.4, "pass_sr_off_state": "data_informed",
        "rush_sr_off_state": "thin", "proe_off": 0.02, "proe_off_state": "data_informed",
        "x20_off": 0.07, "x20_off_state": "data_informed", "x20_def": 0.06,
        "x20_def_state": "prior_only",
    }  # fmt: skip
    return pd.DataFrame(
        [
            row("A", 2, ("data_informed", "data_informed"), (0.45, 0.40)),
            row("B", 5, ("thin", "data_informed"), (0.50, 0.42)),
            row("C", 9, ("data_informed", "unavailable"), (0.44, np.nan)),
        ]
    )


def test_contrast_state_is_the_weaker_component_state_and_values_are_differences():
    rows = pd.DataFrame(
        {"season": 2022, "week": 3, "game_id": [1, 1], "kickoff_utc": BASE_KICKOFF,
         "team": ["A", "B"], "opponent": ["B", "A"]}
    )  # fmt: skip
    x = m.game_row_inputs(_hand_profile_frame(), rows)
    a_row, b_row = x.iloc[0], x.iloc[1]  # A faces B's defense; B faces A's defense
    assert a_row["C_O"] == pytest.approx(0.5 - 0.4) and a_row["C_O_state"] == "thin"
    assert a_row["V_D"] == pytest.approx(0.50 - 0.42) and a_row["V_D_state"] == "thin"
    assert (
        b_row["V_D"] == pytest.approx(0.45 - 0.40)
        and b_row["V_D_state"] == "data_informed"
    )
    assert (
        a_row["PROE_O_state"] == "data_informed"
        and a_row["X20_D_state"] == "prior_only"
    )
    assert (a_row["games_played_off"], a_row["games_played_def"]) == (2, 5)
    assert (a_row["band_off"], a_row["band_def"], a_row["band_opp"]) == (
        "2-3",
        "4-5",
        "4-5",
    )
    assert a_row["inputs_available_at"] < BASE_KICKOFF


def test_unavailable_component_makes_the_contrast_unavailable_and_missing_cutoff_too():
    rows = pd.DataFrame(
        {"season": [2022, 2022], "week": [3, 4], "game_id": [1, 2],
         "kickoff_utc": [BASE_KICKOFF, BASE_KICKOFF + pd.Timedelta(days=7)],
         "team": ["A", "A"], "opponent": ["C", "C"]}
    )  # fmt: skip
    x = m.game_row_inputs(_hand_profile_frame(), rows)
    assert x.loc[0, "V_D_state"] == "unavailable" and np.isnan(x.loc[0, "V_D"])
    assert x.loc[1, "PROE_O_state"] == "unavailable" and np.isnan(x.loc[1, "PROE_O"])
    assert x.loc[0, "band_def"] == "8+" and x.loc[1, "band_off"] == "0-1"


def test_coverage_counts_only_data_informed_and_keeps_others_in_denominators():
    states = [
        "data_informed",
        "data_informed",
        "thin",
        "prior_only",
        "data_informed",
        "unavailable",
    ]
    bands = ["8+", "8+", "0-1", "0-1", "2-3", "2-3"]
    rows = pd.DataFrame({"season": 2022, "game_id": range(6), "team": list("abcdef")})
    x = rows.copy()
    for name in m.INPUTS:
        x[f"{name}_state"] = states
    x["band_off"] = x["band_def"] = bands
    # a row missing from x still sits in the denominator
    out = m.coverage(x.iloc[:5], rows, seasons=[2022])
    pooled = out[(out["input"] == "PROE_O") & (out["scope"] == "pooled")].iloc[0]
    assert pooled["n_rows"] == 6 and pooled["n_data_informed"] == 3
    assert pooled["covered_share"] == pytest.approx(0.5) and not pooled["meets_floor"]
    band = out.set_index(["input", "scope"]).loc[("V_D", "8+")]
    assert band["covered_share"] == 1.0 and band["meets_floor"] and band["floor"] == 0.5
    low = out.set_index(["input", "scope"]).loc[("V_D", "0-1")]
    assert (
        low["covered_share"] == 0.0
        and bool(low["meets_floor"])
        and np.isnan(float(low["floor"]) if low["floor"] is not None else np.nan)
    )
    assert out[(out["scope"] == "2-3")]["n_rows"].eq(1).all()
    assert m.coverage(x, rows, seasons=[1999])["n_rows"].eq(0).all()


def test_game_row_inputs_on_the_world_cover_headline_style_rows(built, world):
    profiles = built[0].profiles
    games = world[1]
    sub = games[(games["season"] == 2021) & games["week"].isin([3, 6, 9])]
    rows = pd.concat(
        [
            sub.rename(columns={"home_team": "team", "away_team": "opponent"}),
            sub.rename(columns={"away_team": "team", "home_team": "opponent"}),
        ]
    )[["season", "week", "game_id", "kickoff_utc", "team", "opponent"]].reset_index(
        drop=True
    )
    x = m.game_row_inputs(profiles, rows)
    assert len(x) == len(rows) and x["PROE_O"].notna().all()
    assert (x["inputs_available_at"] < rows["kickoff_utc"]).all()
    report = m.coverage(x, rows, seasons=[2021])
    pooled = report[report["scope"] == "pooled"].set_index("input")["covered_share"]
    assert (pooled > 0.6).all()  # weeks 3, 6 and 9 are data informed


# -------------------------------------------------------------- acceptance
@pytest.fixture(scope="module")
def acceptance_world():
    return make_world(seasons=(2015, 2016, 2017), seed=21, weeks=10, plays_per_side=70)


def test_acceptance_leave_focal_team_out_keeps_segment_one_independent_of_later_games(
    acceptance_world,
):
    plays, games = acceptance_world
    base = m.segment_input_table(plays, games, seasons=[2015, 2016])
    focal = "T03"
    focal_games = games[
        (games["season"] == 2016)
        & ((games["home_team"] == focal) | (games["away_team"] == focal))
    ]
    later = focal_games.sort_values(["week", "game_id"])["game_id"].iloc[
        m.ACCEPTANCE_SEGMENT1_GAMES :
    ]
    poisoned = _poison(plays, plays["game_id"].isin(later))
    changed = m.segment_input_table(poisoned, games, seasons=[2015, 2016])
    pick = lambda f: f[(f["season"] == 2016) & (f["team"] == focal)].set_index("input")  # noqa: E731
    before, after = pick(base), pick(changed)
    assert before["segment1"].notna().all()
    pd.testing.assert_series_equal(
        before["segment1"], after["segment1"], check_exact=True
    )
    assert not np.allclose(before["segment2"], after["segment2"], equal_nan=True)


def test_acceptance_requires_eight_games_and_forty_plays_per_segment(acceptance_world):
    plays, games = acceptance_world
    table = m.segment_input_table(plays, games, seasons=[2016])
    assert set(table["team"]) == set(games["home_team"])  # 10 games each
    assert m.segment_input_table(plays, games, seasons=[2016], min_games=11).empty
    strict = m.segment_input_table(plays, games, seasons=[2016], min_plays=10_000)
    assert strict[["segment1", "segment2"]].isna().all().all()
    assert "PROE_O" not in set(
        m.segment_input_table(plays, games, seasons=[2015])["input"]
    )


def test_acceptance_reliability_bootstrap_is_seeded_and_gated_by_sample_size(
    acceptance_world,
):
    plays, games = acceptance_world
    kwargs = {"seasons": [2016, 2017], "resamples": 200}
    gated = m.acceptance_reliability(plays, games, **kwargs)
    assert all(
        e["stop"] and e["status"] == "unavailable" for e in gated.values()
    )  # n < 300
    first = m.acceptance_reliability(plays, games, min_team_seasons=10, **kwargs)
    second = m.acceptance_reliability(plays, games, min_team_seasons=10, **kwargs)
    assert first == second
    for entry in first.values():
        assert (
            entry["reliability_lower"]
            <= entry["correlation"]
            <= entry["reliability_upper"]
        )
        assert entry["n_team_seasons"] == 32
    assert any(e["status"] == "ok" for e in first.values())
    assert m.ACCEPTANCE_SEED == 20260928 and m.ACCEPTANCE_SEGMENT1_GAMES == 4


# ------------------------------------------------------------------- guards
def test_reports_contain_no_candidate_metric_keys(built, world, acceptance_world):
    result, _ = built
    assert_no_candidate_metric_keys(result.construction)
    assert_no_candidate_metric_keys(result.models)
    assert_no_candidate_metric_keys(result.counts)
    assert_no_candidate_metric_keys(result.reconstruction)
    assert_no_candidate_metric_keys(m.check_play_counts(result.counts))
    assert_no_candidate_metric_keys(
        m.acceptance_reliability(*acceptance_world, resamples=50, seasons=[2016])
    )
    rows = pd.DataFrame({"season": [2022], "game_id": [1], "team": ["a"]})
    x = rows.assign(band_off="8+", band_def="8+")
    for name in m.INPUTS:
        x[f"{name}_state"] = "data_informed"
    assert_no_candidate_metric_keys(
        m.coverage(x, rows, seasons=[2022]).to_dict("records")
    )


def test_report_performance_per_cutoff(built, cutoffs):
    result, seconds = built
    per_cutoff = seconds / len(cutoffs)
    print(
        f"build_profiles: {seconds:.2f}s total, {per_cutoff:.3f}s per cutoff (fixture)"
    )
    assert per_cutoff < 5
