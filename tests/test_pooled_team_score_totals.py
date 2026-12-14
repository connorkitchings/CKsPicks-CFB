import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.forecast.heads import _design
from cks_picks_cfb.ratings_lab import ledger
from scripts.research import pooled_team_score_totals as runner
from scripts.research.verify_v5_total_replay import KEYS, Baseline

SEASONS = (2015, 2016, 2017, 2018, 2019, 2021)


def synthetic_frame(seed: int = 7, games_per_season: int = 80) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    teams = [f"T{i}" for i in range(120)]
    rows = []
    for season in SEASONS:
        for g in range(games_per_season):
            home, away = rng.choice(teams, 2, replace=False)
            ratings = rng.normal(0, 7, 4)
            offset_total = rng.uniform(0, 7)
            offset_margin = rng.uniform(-offset_total, offset_total)
            home_points = max(0, round(30 + ratings[0] - ratings[3] + rng.normal(0, 9)))
            away_points = max(0, round(26 + ratings[2] - ratings[1] + rng.normal(0, 9)))
            rows.append(
                {
                    "season": season,
                    "week": 1 + g % 12,
                    "game_id": season * 1000 + g,
                    "home_team": home,
                    "away_team": away,
                    "home_points": home_points,
                    "away_points": away_points,
                    "actual_total": home_points + away_points,
                    "actual_margin": home_points - away_points,
                    "offset_total": offset_total,
                    "offset_margin": offset_margin,
                    "home_host": float(g % 10 != 0),
                    "venue_unknown": float(g % 17 == 0),
                    "home_offense": ratings[0],
                    "home_defense": ratings[1],
                    "away_offense": ratings[2],
                    "away_defense": ratings[3],
                    "home_fbs": True,
                    "away_fbs": g % 6 != 0,
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return synthetic_frame()


@pytest.fixture(scope="module")
def selection(frame):
    return runner.score_window(frame, runner.WINDOWS["selection"])


def test_long_rows_two_per_game_with_role_sign_and_own_ratings(frame):
    games = frame.head(5)

    rows = runner.long_rows(games)

    assert rows.groupby(KEYS).size().eq(2).all()
    home = rows.loc[rows.role.eq(1.0)].set_index(KEYS)
    away = rows.loc[rows.role.eq(-1.0)].set_index(KEYS)
    indexed = games.set_index(KEYS)
    assert home.points.equals(indexed.home_points)
    assert home.own_offense.equals(indexed.home_offense)
    assert home.opp_defense.equals(indexed.away_defense)
    assert away.points.equals(indexed.away_points)
    assert away.own_offense.equals(indexed.away_offense)
    assert away.opp_defense.equals(indexed.home_defense)


def test_long_rows_offsets_reconstruct_total_and_margin(frame):
    rows = runner.long_rows(frame)
    home = rows.loc[rows.role.eq(1.0)].set_index(KEYS).offset
    away = rows.loc[rows.role.eq(-1.0)].set_index(KEYS).offset
    indexed = frame.set_index(KEYS)

    np.testing.assert_allclose(home + away, indexed.offset_total, atol=1e-12)
    np.testing.assert_allclose(home - away, indexed.offset_margin, atol=1e-12)


def test_s1_swapped_home_and_away_ratings_give_equal_totals(frame):
    train = frame.loc[frame.season.lt(2021)]
    game = frame.loc[frame.season.eq(2021)].head(1)
    swapped = game.assign(
        game_id=game.game_id + 1_000_000,
        home_offense=game.away_offense.to_numpy(),
        home_defense=game.away_defense.to_numpy(),
        away_offense=game.home_offense.to_numpy(),
        away_defense=game.home_defense.to_numpy(),
        offset_margin=-game.offset_margin.to_numpy(),
    )

    games, info = runner.candidate_fold(pd.concat([train, game, swapped]), 2021)

    assert abs(info["s1_role_coef"]) > 0.1
    assert games.s1_home.iloc[0] != pytest.approx(games.s1_away.iloc[0])
    assert games.s1_total.iloc[0] == pytest.approx(games.s1_total.iloc[1], abs=1e-9)


def test_standardized_role_terms_cancel_within_each_game(frame):
    rows = runner.long_rows(frame)

    x, _, varying = _design(
        rows, rows, floor=runner.FLOOR, features=runner.TEAM_FEATURES
    )

    role = (
        pd.Series(x[:, varying.index("role")])
        .groupby([rows.season, rows.game_id])
        .sum()
    )
    np.testing.assert_allclose(role, 0.0, atol=1e-12)


def test_s2_shutout_fixture_converges_with_positive_finite_predictions(frame):
    shutouts = frame.copy()
    shutouts.loc[shutouts.index % 4 == 0, "home_points"] = 0
    shutouts.loc[shutouts.index % 5 == 0, "away_points"] = 0
    shutouts["offset_total"] = 0.0
    shutouts["offset_margin"] = 0.0

    games, info = runner.candidate_fold(shutouts, 2021)

    values = games[["s2_home", "s2_away"]].to_numpy()
    assert np.isfinite(values).all() and (values > 0).all()
    assert info["iterations"] > 0 and np.isfinite(info["objective"])


def test_perturbed_test_season_leaves_train_derived_quantities_unchanged(
    frame, selection
):
    results, folds = selection
    target = frame.season.eq(2021)
    perturbed = frame.copy()
    perturbed.loc[target, ["home_points", "away_points"]] += 40
    perturbed.loc[target, "actual_total"] += 80
    first = perturbed.index[target][0]
    perturbed.loc[first, "home_offense"] += 50.0

    again, again_folds = runner.score_window(perturbed, runner.WINDOWS["selection"])

    others = ~again.game_id.eq(perturbed.game_id[first])
    for column in (
        "train_mean_total",
        "slice_threshold",
        "v5_total",
        "s1_total",
        "s2_total",
    ):
        np.testing.assert_allclose(
            again.loc[others, column], results.loc[others, column]
        )
    for before, after in zip(folds, again_folds):
        assert after["slice_threshold"] == before["slice_threshold"]
        assert max(after["training_seasons"]) < after["season"]


def test_folds_train_only_on_earlier_seasons(selection):
    _, folds = selection

    assert [fold["training_seasons"] for fold in folds] == [
        [2015, 2016, 2017],
        [2015, 2016, 2017, 2018],
        [2015, 2016, 2017, 2018, 2019],
    ]


def test_score_window_covers_identical_unique_keys_for_every_arm(frame, selection):
    results, _ = selection
    expected = frame.loc[frame.season.isin(runner.WINDOWS["selection"]), KEYS]

    assert not results.duplicated(KEYS).any()
    assert (
        results[KEYS]
        .sort_values(KEYS)
        .reset_index(drop=True)
        .equals(expected.sort_values(KEYS).reset_index(drop=True))
    )
    assert results[[f"{arm}_total" for arm in runner.ARMS]].notna().all().all()


def test_totals_equal_sum_of_team_scores(selection):
    results, _ = selection

    for arm in ("v5", "s1", "s2"):
        np.testing.assert_allclose(
            results[f"{arm}_home"] + results[f"{arm}_away"],
            results[f"{arm}_total"],
            atol=1e-9,
        )
    np.testing.assert_allclose(results.v5_home - results.v5_away, results.v5_margin)


def test_team_scores_unpaired_row_raises():
    rows = pd.DataFrame(
        {
            "season": [2021] * 3,
            "week": [1] * 3,
            "game_id": [1, 1, 2],
            "role": [1.0, -1.0, 1.0],
            "s1": [20.0, 21.0, 30.0],
        }
    )

    with pytest.raises(ValueError, match="exactly one home and one away"):
        runner.team_scores(rows, "s1")


def test_score_dirty_working_tree_refuses_before_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", lambda *args: " M scripts/x.py\n")
    monkeypatch.setattr(
        runner, "open_research_storage", lambda: pytest.fail("storage opened")
    )

    with pytest.raises(RuntimeError, match="not clean"):
        runner.score("selection", tmp_path)


def test_score_clean_tree_registers_look_and_writes_once(monkeypatch, tmp_path, frame):
    commit = runner.subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ledger.REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    monkeypatch.setattr(
        runner, "_git", lambda *args: commit if args[0] == "rev-parse" else ""
    )
    for prefix in ("CFB_R2_LAB", "CFB_R2_LAB_SOURCE"):
        for name in ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY"):
            monkeypatch.delenv(f"{prefix}_{name}", raising=False)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(
        runner, "load_baseline_frame", lambda root: Baseline(frame, [], tmp_path)
    )

    summary = runner.score("selection", tmp_path)

    storage = runner.open_research_storage()
    entries = ledger.read_all(storage, "offseason_2027_v1")
    assert [entry["run_id"] for entry in entries] == [summary["identity"]]
    metrics = json.loads(
        (tmp_path / "output" / summary["outputs"][1]["key"]).read_bytes()
    )
    assert set(metrics["populations"]) == {"fbs_fbs", "fbs_fcs"}
    assert metrics["populations"]["fbs_fbs"]["games"] == sum(
        metrics["populations"]["fbs_fbs"]["games_by_season"].values()
    )
    with pytest.raises(ValueError, match="already registered"):
        runner.score("selection", tmp_path)
