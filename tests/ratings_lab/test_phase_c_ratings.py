"""Synthetic checks of weekly Phase C ratings and paired uncertainty."""

import numpy as np
import pandas as pd
import pytest

from scripts.research import f3_possession as f3
from scripts.research import phase_c_ratings as ratings
from scripts.research import simple_benchmark_models as ridge


def _fixture():
    rows = []
    for year in (2018, 2019, 2021, 2022):
        for i, (home, away) in enumerate(((1, 2), (2, 3), (2, 1), (1, 3))):
            rows.append(
                dict(
                    season=year,
                    week=i,
                    game_id=year * 10 + i,
                    home_id=home,
                    away_id=away,
                    home_team=str(home),
                    away_team=str(away),
                    home_fbs=True,
                    away_fbs=away != 3,
                    home_points=21 + i,
                    away_points=29 - 2 * i,
                    neutral=i == 1,
                    season_type="regular",
                    kickoff_utc=pd.Timestamp(f"{year}-08-01", tz="UTC")
                    + pd.Timedelta(days=i * 7),
                )
            )
    games = pd.DataFrame(rows)
    fits, _ = f3.ridge_coefficients(games)
    records = []
    for (season, week), fit in fits.items():
        if season != 2022:
            continue
        theta, k = fit["theta"], fit["size"]
        off = theta[3 : 2 + k]
        allowed = theta[3 + k :]
        for i, name in enumerate(fit["fbs"]):
            o = off[i] - off.mean()
            d = allowed.mean() - allowed[i]
            for arm in ratings.ARMS:
                records.append(
                    dict(
                        season=season,
                        week=week,
                        team=name,
                        arm=arm,
                        O=o,
                        D=d,
                        R=o + d,
                        mu=theta[0] + off.mean() + allowed.mean(),
                        h=theta[1],
                    )
                )
    return games, pd.DataFrame(records)


def test_parity_and_replay():
    games, components = _fixture()
    snapshots, metadata = ratings.build(games, components, draws=20)
    assert metadata["margin_only_max_gap"] < 1e-10
    assert metadata["component_max_gap"] < 1e-10
    assert len(snapshots) == 16
    assert snapshots.sd_R.gt(0).all()
    assert snapshots.loc[snapshots.week.eq(0), "prior_weight"].eq(1).all()
    assert (
        snapshots.loc[snapshots.week.eq(2) & snapshots.team.eq("2"), "completed_games"]
        .eq(2)
        .all()
    )
    pd.testing.assert_frame_equal(
        snapshots,
        ratings.build(games.iloc[::-1], components, draws=20)[0],
        check_exact=True,
    )


def test_future_evidence_is_excluded():
    games, components = _fixture()
    expected, _ = ratings.build(games, components, draws=8)
    games.loc[games.game_id.eq(20223), "away_points"] = 99
    actual, _ = ratings.build(games, components, draws=8)
    pd.testing.assert_frame_equal(expected, actual, check_exact=True)


@pytest.mark.parametrize("column,value", [("R", 100), ("D", np.nan), ("mu", 0)])
def test_reject_invalid_frozen_snapshot(column, value):
    games, components = _fixture()
    components.loc[0, column] = value
    with pytest.raises(ValueError, match="parity"):
        ratings.build(games, components, draws=4)


def test_missing_team_and_duplicate_rejected():
    games, components = _fixture()
    with pytest.raises(ValueError, match="Incomplete"):
        ratings.build(games, components.iloc[1:], draws=4)
    with pytest.raises(ValueError, match="population"):
        ratings.build(games, pd.concat([components, components]), draws=4)


def test_refit_same_shock_for_both_sides_and_carried_prior():
    games, _ = _fixture()
    rows = ridge._prepare(games.iloc[:3])
    index = {ridge.FCS: 0, 1: 1, 2: 2}
    prior = np.arange(24, dtype=float).reshape(8, 3)
    signs = np.array([[1, -1], [1, 1], [-1, 1]])
    result = ratings._fit(rows, index, prior, signs)
    x = ridge._design(rows, index)
    e = np.r_[rows.home_points, rows.away_points] - x @ result[:, 0]
    for i in (1, 2):
        shifted = rows.copy()
        shifted["home_points"] += signs[:, i - 1] * e[: len(rows)]
        shifted["away_points"] += signs[:, i - 1] * e[len(rows) :]
        expected = ridge._ridge_fit(shifted, index, prior[:, i], ridge.RIDGE.alpha)
        np.testing.assert_allclose(result[:, i], expected, atol=1e-12)


def test_correction_only_sees_earlier_folds():
    records = []
    for season in (2018, 2019, 2021, 2022):
        for i in range(6):
            records.append(
                dict(
                    season=season,
                    game_id=season * 10 + i // 2,
                    population="fbs_fbs",
                    actual=i + 20,
                    r0=23,
                    x_ppp_offense=i,
                    x_ppp_defense=i**2,
                    w_ppp_offense=1,
                    w_ppp_defense=1,
                )
            )
    train = pd.DataFrame(records)
    ids = train[["season", "game_id"]].drop_duplicates()
    signs = pd.DataFrame(
        np.random.default_rng(10).choice([-1, 1], size=(len(ids), 10)),
        index=pd.MultiIndex.from_frame(ids),
    )
    _, beta = ratings._correction(train, 2022, signs)
    assert beta.shape == (2, 11)
    assert np.std(beta[1]) > 0
    train.loc[train.season.eq(2022), "actual"] = 0
    np.testing.assert_array_equal(beta, ratings._correction(train, 2022, signs)[1])
    with pytest.raises(ValueError, match="Incomplete"):
        ratings._correction(train.loc[train.season.ne(2019)], 2022, signs)
