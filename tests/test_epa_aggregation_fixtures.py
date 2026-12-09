"""Keyed reconciliation, direction and mirror fixtures for EPA aggregation (real 2021 plays).

The fixtures are COMPLETE games (the possession ledger finds scoring events from running-score
changes, so a mid-game excerpt would fabricate them). Expected values were derived by
``scripts/research/epa/select_aggregation_fixtures.py`` from each case's rule and the play
text, not from the aggregation module. A disagreement here is a stop gate: do not edit the
fixture to match the module.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.aggregate import (
    PLAY_KEY,
    check_mirror,
    field_position_bin,
    play_components,
    possession_play_map,
    silver_field_position,
    team_game_components,
)
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger
from tests.fixtures.epa.aggregation.harness import (
    FIXTURE_DIR,
    load_plays,
    load_population,
)

COMPANION = [
    "ppa",
    "ep_before",
    "ep_after",
    "epa",
    "epa_eligible",
    "epa_missing_reason",
    "epa_model_version",
]
NO_SCORING_EVENT = "no scoring event"
IDS = {"source_play_id": str, "drive_id": str}


def _expected() -> pd.DataFrame:
    return pd.read_csv(FIXTURE_DIR / "expected.csv", dtype=IDS, keep_default_na=False)


@pytest.fixture(scope="module")
def raw() -> pd.DataFrame:
    return load_plays()


@pytest.fixture(scope="module")
def ledger(raw):
    return build_possession_ledger(
        byplay=raw, population=load_population(), play_identity="byplay_v2"
    )


@pytest.fixture(scope="module")
def plays(raw, ledger) -> pd.DataFrame:
    companion = raw[[*PLAY_KEY, "ppa", *COMPANION[1:]]]
    return play_components(companion, possession_play_map(ledger[0]))


@pytest.fixture(scope="module")
def team_games(plays, ledger) -> pd.DataFrame:
    return team_game_components(plays, ledger[0])


def _play(plays: pd.DataFrame, row) -> pd.Series:
    found = plays[
        (plays["season"] == row.season)
        & (plays["game_id"] == row.game_id)
        & (plays["source_play_id"] == row.source_play_id)
    ]
    assert len(found) == 1, f"{row.case}: key matches {len(found)} plays"
    return found.iloc[0]


def test_fixture_games_are_complete_and_clean(raw, ledger):
    possessions, events = ledger
    assert possessions["quality_reason"].isna().all()
    assert events["quality_reason"].isna().all()
    assert (raw["quarter"].between(1, 4)).all(), "overtime would change eligibility"
    population = load_population()
    assert set(population["game_id"]) == set(raw["game_id"])
    # Both teams of every game appear as offense (a mid-game excerpt would not).
    for game_id, part in raw.groupby("game_id"):
        row = population[population["game_id"] == game_id].iloc[0]
        assert {row.home_team, row.away_team} <= set(
            possessions.loc[possessions["game_id"] == game_id, "offense"]
        )
        assert part["quarter"].min() == 1 and part["quarter"].max() == 4


def test_every_fixture_play_maps_to_exactly_one_possession(raw, plays):
    assert len(plays) == len(raw)
    assert plays["possession_id"].notna().all()
    assert not plays.duplicated(PLAY_KEY).any()


@pytest.mark.parametrize("case", list(_expected().itertuples()), ids=lambda r: r.case)
def test_case_possession_owner_is_exact(case, plays):
    play = _play(plays, case)
    assert play["possession_id"] == case.possession_id
    assert play["drive_id"] == case.drive_id
    assert play["offense"] == case.offense
    assert play["defense"] == case.defense


@pytest.mark.parametrize("case", list(_expected().itertuples()), ids=lambda r: r.case)
def test_case_retained_epa_is_separate_from_scoring(case, plays):
    play = _play(plays, case)
    assert bool(play["epa_eligible"]) is bool(case.epa_eligible)
    assert play["possession_status"] == case.possession_status
    assert bool(play["retained"]) is bool(case.retained)
    assert int(play["retained"]) == case.retained_plays_contribution
    assert play["contribution"] == pytest.approx(case.epa_contribution, abs=1e-9)
    # EPA exists for every case play, retained or not: ownership and inclusion differ.
    assert play["epa"] == pytest.approx(case.epa, abs=1e-9)


@pytest.mark.parametrize("case", list(_expected().itertuples()), ids=lambda r: r.case)
def test_case_ledger_scoring_category(case, ledger):
    _, events = ledger
    mine = events[
        (events["game_id"] == case.game_id)
        & (events["source_play_id"] == case.source_play_id)
    ]
    if case.scoring_category == NO_SCORING_EVENT:
        assert mine.empty
        return
    assert len(mine) == 1
    event = mine.iloc[0]
    assert event["team"] == case.scoring_team
    assert event["score_increment"] == case.scoring_points
    assert event["scoring_category"] == case.scoring_category


def test_kick_return_touchdown_has_owner_and_epa_but_contributes_nothing(plays):
    case = _expected().set_index("case").loc["kick_return_td"]
    play = plays[
        (plays["game_id"] == case["game_id"])
        & (plays["source_play_id"] == case["source_play_id"])
    ].iloc[0]
    assert play["offense"] == case["offense"] and pd.notna(play["epa"])
    assert not play["epa_eligible"] and not play["retained"]
    assert play["contribution"] == 0.0


def test_every_case_play_appears_once_in_its_team_game_totals(plays, team_games):
    for case in _expected().itertuples():
        game = plays[
            (plays["game_id"] == case.game_id) & (plays["offense"] == case.offense)
        ]
        row = team_games[
            (team_games["game_id"] == case.game_id)
            & (team_games["team"] == case.offense)
            & (team_games["role"] == "offense")
        ].iloc[0]
        assert row["retained_plays"] == game["retained"].sum()
        assert row["epa_sum"] == pytest.approx(game["contribution"].sum(), abs=1e-9)
        assert (game["source_play_id"] == case.source_play_id).sum() == 1


def test_team_game_counts_equal_the_independent_derivation(team_games):
    expected = pd.read_csv(FIXTURE_DIR / "team_game_expected.csv")
    key = ["game_id", "team", "role"]
    got = team_games.sort_values(key).reset_index(drop=True)
    assert len(got) == len(expected)
    pd.testing.assert_frame_equal(
        got[[*key, "opponent"]], expected[[*key, "opponent"]], check_dtype=False
    )
    for column in (
        "eligible_plays",
        "valued_plays",
        "retained_plays",
        "complete_possessions",
        "incomplete_possessions",
        "zero_eligible_possessions",
    ):
        assert got[column].tolist() == expected[column].tolist(), column
    np.testing.assert_allclose(got["epa_sum"], expected["epa_sum"], atol=1e-9)


def test_defense_rows_mirror_the_opponent_offense(team_games):
    check_mirror(team_games)
    offense = team_games[team_games["role"] == "offense"]
    defense = team_games[team_games["role"] == "defense"]
    assert len(offense) == len(defense) == 2 * load_population().shape[0]
    for row in defense.itertuples():
        opposing = offense[
            (offense["game_id"] == row.game_id) & (offense["team"] == row.opponent)
        ].iloc[0]
        assert row.retained_plays == opposing["retained_plays"]
        assert row.epa_sum == pytest.approx(opposing["epa_sum"], abs=1e-12)
    # Both sides of a game share one set of retained plays.
    game = team_games.groupby(["game_id", "role"])["retained_plays"].sum().unstack()
    assert (game["offense"] == game["defense"]).all()


def test_field_position_bin_boundaries():
    y = pd.Series([1, 20, 21, 49, 50, 79, 80, 99, 0, 100, -1, 101, 50.5, np.nan])
    assert field_position_bin(y).tolist() == [
        *["opponent_red_zone"] * 2,
        *["opponent_territory"] * 2,
        *["own_territory"] * 2,
        *["own_deep"] * 2,
        *["invalid"] * 5,
        "unknown",
    ]


def _direction() -> pd.DataFrame:
    return pd.read_csv(FIXTURE_DIR / "direction.csv", dtype=IDS)


def test_direction_plays_cover_both_sides_and_every_valid_bin():
    direction = _direction()
    assert set(direction["text_side"]) == {"own", "opponent"}
    assert set(direction["expected_bin"]) == {
        "opponent_red_zone",
        "opponent_territory",
        "own_territory",
        "own_deep",
    }


@pytest.mark.parametrize(
    "row",
    list(_direction().itertuples()),
    ids=lambda r: f"{r.text_side}-{r.expected_bin}",
)
def test_direction_play_bin_follows_the_text_yard_line(row, raw):
    # The text's yard line is on the named side; the bin, from Silver yards to goal, agrees.
    assert row.silver_yards_to_goal == row.expected_start_yards_to_goal
    silver = pd.DataFrame(
        {
            "season": [row.season],
            "game_id": [row.game_id],
            "play_id": [row.source_play_id],
            "yards_to_goal": [row.silver_yards_to_goal],
        }
    )
    key = pd.DataFrame(
        {
            "season": [row.season],
            "game_id": [row.game_id],
            "source_play_id": [row.source_play_id],
        }
    )
    bin_ = silver_field_position(key, silver)["epa_field_position_bin"].iloc[0]
    assert bin_ == row.expected_bin
    own = row.text_side == "own"
    assert bin_.startswith("own") is own
    assert bin_.startswith("opponent") is (not own)
    # The play is in the committed games, and its Silver value matches the fixture column.
    found = raw[
        (raw["game_id"] == row.game_id) & (raw["source_play_id"] == row.source_play_id)
    ]
    assert len(found) == 1
    assert found.iloc[0]["silver_yards_to_goal"] == row.silver_yards_to_goal


def test_silver_bin_red_zone_agrees_with_v2_red_zone(raw):
    keys = raw[PLAY_KEY]
    silver = raw.rename(columns={"source_play_id": "play_id"})[
        ["season", "game_id", "play_id"]
    ].assign(yards_to_goal=raw["silver_yards_to_goal"])
    bins = silver_field_position(keys, silver)["epa_field_position_bin"]
    valid = ~bins.isin(["invalid", "unknown"])
    assert valid.sum() > 0.99 * len(raw)
    assert (
        (bins[valid] == "opponent_red_zone") == (raw.loc[valid, "red_zone"] == 1)
    ).all()


def test_engine_versus_v2_flag_differences_are_categorized(raw):
    report = json.loads((FIXTURE_DIR / "engine_v2_flag_differences.json").read_text())
    assert report["games"] == sorted(raw["game_id"].unique().tolist())
    assert report["plays_compared"] == len(raw)
    keys = set(zip(raw["game_id"], raw["source_play_id"]))
    allowed = {
        "scoring": {"v2_scoring_not_engine", "engine_scoring_not_v2"},
        "turnover": {"v2_turnover_not_engine", "engine_turnover_not_v2"},
        "possession_change": {
            "v2_offense_change_not_engine",
            "engine_change_not_v2_offense",
        },
    }
    for name, categories in allowed.items():
        section = report[name]
        assert section["mismatches"] == len(section["list"])
        assert {r["category"] for r in section["list"]} <= categories
        counts = pd.Series([r["category"] for r in section["list"]], dtype=object)
        assert counts.value_counts().to_dict() == section["by_category"]
        assert {(r["game_id"], r["source_play_id"]) for r in section["list"]} <= keys
