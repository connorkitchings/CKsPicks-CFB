"""Synthetic-only tests for the scores-only ridge and Elo reference forecasters."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts.research import simple_benchmark_models as sbm

T0 = pd.Timestamp("2018-09-01 16:00", tz="UTC")


def _game(
    game_id, week, kickoff, home, away, hp, ap, *, neutral=False, season=2018, **extra
):
    row = {
        "season": season,
        "week": week,
        "game_id": game_id,
        "kickoff_utc": kickoff,
        "home_id": home,
        "away_id": away,
        "home_fbs": True,
        "away_fbs": True,
        "neutral": neutral,
        "home_points": float(hp),
        "away_points": float(ap),
        "season_type": "regular",
    }
    row.update(extra)
    return row


def _frame(*rows):
    return pd.DataFrame(list(rows))


def _base_rows():
    return [
        _game(1, 1, T0, 1, 2, 30, 20),
        _game(2, 2, T0 + pd.Timedelta(days=7), 3, 4, 21, 14),
    ]


def test_synthetic_schedule_future_result_leaves_earlier_forecasts_identical():
    counts = sbm.synthetic_invariance_check()

    assert set(counts) == {"ridge", "elo", "ridge_permuted"}
    assert all(n > 0 for n in counts.values())


def test_usable_availability_boundary_excludes_late_and_includes_exact():
    cutoff = T0 + pd.Timedelta(days=7)
    games = _frame(
        _game(1, 1, cutoff - pd.Timedelta(hours=6), 1, 2, 30, 20),
        _game(2, 1, cutoff - pd.Timedelta(hours=5, minutes=59), 3, 4, 24, 17),
        _game(3, 2, cutoff, 1, 3, 10, 7),
    )

    rows = sbm.usable(games, 2018, 2)

    assert list(rows["game_id"]) == [1]


@pytest.mark.parametrize(
    "change",
    [
        {"season_type": "postseason"},
        {"season": 2020},
        {"home_fbs": False, "away_fbs": False},
    ],
)
def test_refused_rows_raise(change):
    rows = _base_rows()
    rows[1].update(change)

    with pytest.raises(ValueError):
        sbm.validate_games(_frame(*rows))


def test_non_increasing_week_cutoffs_raise():
    games = _frame(
        _game(1, 1, T0 + pd.Timedelta(days=7), 1, 2, 30, 20),
        _game(2, 2, T0, 3, 4, 21, 14),
    )

    with pytest.raises(ValueError):
        sbm.week_cutoffs(games)


def test_empty_fold_returns_priors_exactly():
    games = _frame(*_base_rows())

    forecasts, fits = sbm.ridge_forecasts(games)

    first = forecasts.iloc[0]
    assert (first["home"], first["away"]) == (24.0, 24.0)
    week_one = fits.iloc[0]
    assert (week_one["games"], week_one["b0"], week_one["h"]) == (0, 24.0, 0.0)
    prior = np.arange(6.0)
    empty = sbm._prepare(games).iloc[:0]
    assert np.array_equal(sbm._ridge_fit(empty, {sbm.FCS: 0, 1: 1}, prior, 10.0), prior)


def test_ridge_rollover_seeds_promoted_team_and_reverts_per_offseason():
    _, _, states = sbm._ridge_chain(sbm._synthetic_games(), sbm.RIDGE, None)
    end_2018, end_2019, prior_2021 = (
        states[2018]["end"],
        states[2019]["end"],
        states[2021]["prior"],
    )
    fbs_2019 = [t for t in end_2019 if t != sbm.FCS]
    mean_2019 = np.mean([end_2019[t] for t in fbs_2019], axis=0)

    promoted = prior_2021[101]
    new_in_2019 = states[2019]["prior"][9]
    returning = prior_2021[1]
    after_gap = prior_2021[8]

    assert np.array_equal(promoted, end_2019[sbm.FCS])
    assert np.array_equal(new_in_2019, end_2018[sbm.FCS])
    np.testing.assert_allclose(returning, mean_2019 + 0.25 * (end_2019[1] - mean_2019))
    np.testing.assert_allclose(after_gap, mean_2019 + 0.125 * (end_2018[8] - mean_2019))


def test_ridge_home_role_sign_and_score_identities():
    week2 = T0 + pd.Timedelta(days=7)
    games = _frame(
        _game(1, 1, T0, 1, 2, 35, 20),
        _game(2, 1, T0 + pd.Timedelta(hours=1), 2, 1, 31, 24),
        _game(3, 1, T0 + pd.Timedelta(hours=2), 3, 1, 28, 14),
        _game(4, 2, week2, 1, 2, 0, 0),
        _game(5, 2, week2, 1, 2, 0, 0, neutral=True),
        _game(6, 2, week2, 2, 1, 0, 0),
    )

    forecasts, fits = sbm.ridge_forecasts(games)

    h = fits.loc[fits["week"] == 2, "h"].item()
    week = forecasts.set_index("game_id")
    total = week["home"] + week["away"]
    margin = week["home"] - week["away"]
    assert h > 0
    np.testing.assert_allclose(total[[4, 5, 6]], total[5])
    np.testing.assert_allclose(margin[4] - margin[5], 2 * h)
    np.testing.assert_allclose(margin[6], -margin[5] + 2 * h)


def test_elo_slopes_use_earlier_seasons_only():
    games = sbm._synthetic_games()
    altered = games.copy()
    altered.loc[altered["season"] == 2021, "home_points"] += 30.0

    forecasts, slopes = sbm.elo_forecasts(games)
    _, altered_slopes = sbm.elo_forecasts(altered)

    early = forecasts[forecasts["season"] == 2018].merge(games, on=sbm.KEYS)
    d, margin = (
        early["d"].to_numpy(),
        (early["home_points"] - early["away_points"]).to_numpy(),
    )
    assert np.isnan(slopes["slope"].iloc[0]) and slopes["games"].iloc[0] == 0
    assert slopes.loc[1, "slope"] == pytest.approx(d @ margin / (d @ d))
    assert slopes.loc[1, "games"] == len(early)
    pd.testing.assert_frame_equal(slopes, altered_slopes)


def test_permutation_keeps_identities_and_score_pairs():
    rows = sbm._prepare(sbm._synthetic_games())
    rows = rows[rows["season"] == 2018]

    permuted = sbm._permute_scores(rows, sbm.PERMUTATION_SEED, 2018, 3)
    again = sbm._permute_scores(rows, sbm.PERMUTATION_SEED, 2018, 3)

    identity = sbm.KEYS + ["home_id", "away_id", "neutral"]
    pd.testing.assert_frame_equal(
        permuted[identity], rows[identity].reset_index(drop=True)
    )
    assert sorted(map(tuple, permuted[sbm.POINTS].to_numpy())) == sorted(
        map(tuple, rows[sbm.POINTS].to_numpy())
    )
    assert not np.array_equal(permuted[sbm.POINTS], rows[sbm.POINTS])
    pd.testing.assert_frame_equal(permuted, again)


def test_permuted_control_deterministic_per_seed_and_differs_across_seeds():
    games = sbm._synthetic_games()

    first, _ = sbm.ridge_forecasts(games, permutation_seed=sbm.PERMUTATION_SEED)
    repeat, _ = sbm.ridge_forecasts(games, permutation_seed=sbm.PERMUTATION_SEED)
    other, _ = sbm.ridge_forecasts(games, permutation_seed=1)

    pd.testing.assert_frame_equal(first, repeat)
    assert not np.array_equal(first[["home", "away"]], other[["home", "away"]])


def test_elo_tie_uses_undamped_multiplier():
    rows = sbm._prepare(_frame(_game(1, 1, T0, 1, 2, 20, 20, neutral=True)))
    ratings = {1: 1600.0, 2: 1500.0}

    sbm._elo_advance(ratings, rows, sbm.ELO)

    delta = 20.0 * (0.5 - 1 / (1 + 10 ** (-100 / 400)))
    assert ratings[1] == pytest.approx(1600.0 + delta)
    assert ratings[2] == pytest.approx(1500.0 - delta)


def test_elo_neutral_game_gets_zero_home_advantage():
    games = _frame(
        _game(1, 1, T0, 1, 2, 30, 20, neutral=True),
        _game(2, 1, T0, 3, 4, 30, 20),
    )

    forecasts, _ = sbm.elo_forecasts(games)

    assert list(forecasts["d"]) == [0.0, 55.0]
    assert forecasts["p"].iloc[0] == 0.5
    assert forecasts["margin"].isna().all()
