"""Synthetic tests for descriptive EPA aggregation."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.aggregate import (
    PossessionMappingError,
    check_mirror,
    field_position_bin,
    play_components,
    possession_components,
    possession_play_map,
    silver_field_position,
    team_game_components,
)


def test_field_position_bin_boundaries():
    y = pd.Series([1, 20, 21, 49, 50, 79, 80, 99, 0, 100, -1, 101, 50.5, np.nan])
    assert field_position_bin(y).tolist() == [
        "opponent_red_zone",
        "opponent_red_zone",
        "opponent_territory",
        "opponent_territory",
        "own_territory",
        "own_territory",
        "own_deep",
        "own_deep",
        "invalid",
        "invalid",
        "invalid",
        "invalid",
        "invalid",
        "unknown",
    ]


def _ledger() -> pd.DataFrame:
    def row(drive, offense, defense, ids):
        return {
            "season": 2021,
            "game_id": 1,
            "drive_id": drive,
            "offense": offense,
            "defense": defense,
            "source_play_ids": json.dumps([f"2021:1:{i}" for i in ids]),
        }

    return pd.DataFrame(
        [
            row("d1", "A", "B", ["p1", "p2"]),  # complete
            row("d2", "B", "A", ["p3", "p4"]),  # incomplete (p4 missing)
            row("d3", "A", "B", ["p5"]),  # zero eligible (kick with EPA)
        ]
    )


def _companion() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "season": 2021,
            "game_id": 1,
            "source_play_id": ["p1", "p2", "p3", "p4", "p5"],
            "epa": [1.0, 0.5, 2.0, np.nan, 7.0],
            "epa_eligible": [True, True, True, True, False],
            "epa_missing_reason": [None, None, None, "no_state", None],
        }
    )


def _plays() -> pd.DataFrame:
    return play_components(_companion(), possession_play_map(_ledger()))


def test_incomplete_possession_excluded_but_rows_and_reason_survive():
    plays = _plays().set_index("source_play_id")
    assert plays.loc["p3", "possession_status"] == "incomplete"
    assert not plays.loc[["p3", "p4"], "retained"].any()
    assert plays.loc["p3", "contribution"] == 0
    assert plays.loc["p3", "epa"] == 2.0
    assert plays.loc["p4", "epa_missing_reason"] == "no_state"
    assert len(plays) == 5


def test_ineligible_kick_with_epa_contributes_zero():
    plays = _plays().set_index("source_play_id")
    assert plays.loc["p5", "epa"] == 7.0
    assert plays.loc["p5", "possession_status"] == "zero_eligible"
    assert not plays.loc["p5", "retained"]
    assert plays.loc["p5", "contribution"] == 0


def test_possession_components_counts_and_status():
    comp = possession_components(_plays()).set_index("drive_id")
    assert comp["status"].to_dict() == {
        "d1": "complete",
        "d2": "incomplete",
        "d3": "zero_eligible",
    }
    assert comp.loc[
        "d2", ["eligible_plays", "valued_plays", "missing_plays"]
    ].tolist() == [2, 1, 1]
    assert comp.loc["d1", "epa_sum"] == 1.5
    assert comp.loc["d3", "eligible_plays"] == 0


def test_team_game_components_and_mirror():
    tg = team_game_components(_plays(), _ledger())
    check_mirror(tg)
    a = tg[(tg["team"] == "A") & (tg["role"] == "offense")].iloc[0]
    assert (a["retained_plays"], a["epa_sum"], a["eligible_plays"]) == (2, 1.5, 2)
    assert (a["complete_possessions"], a["zero_eligible_possessions"]) == (1, 1)
    b_off = tg[(tg["team"] == "B") & (tg["role"] == "offense")].iloc[0]
    assert (b_off["retained_plays"], b_off["incomplete_possessions"]) == (0, 1)
    b_def = tg[(tg["team"] == "B") & (tg["role"] == "defense")].iloc[0]
    assert (b_def["opponent"], b_def["retained_plays"], b_def["epa_sum"]) == (
        "A",
        2,
        1.5,
    )


def test_check_mirror_fails_when_defense_row_differs():
    tg = team_game_components(_plays(), _ledger())
    tg.loc[(tg["team"] == "B") & (tg["role"] == "defense"), "epa_sum"] += 1
    with pytest.raises(ValueError, match="differ"):
        check_mirror(tg)


def test_unmapped_play_raises():
    companion = pd.concat(
        [_companion(), _companion().iloc[[0]].assign(source_play_id="p99")]
    )
    with pytest.raises(PossessionMappingError, match="p99"):
        play_components(companion, possession_play_map(_ledger()))


def test_duplicate_mapping_raises():
    ledger = _ledger()
    extra = ledger.iloc[[0]].assign(drive_id="d9")  # replays p1, p2 under another drive
    with pytest.raises(PossessionMappingError, match="several"):
        play_components(_companion(), possession_play_map(pd.concat([ledger, extra])))


def _silver(rows):
    return pd.DataFrame(rows, columns=["season", "game_id", "play_id", "yards_to_goal"])


def test_silver_field_position_joins_by_string_play_id():
    companion = _companion().iloc[:2].assign(source_play_id=["1", "2"])
    silver = _silver([(2021, 1, 1, 10), (2021, 1, 2, 90), (2021, 1, 2, 90)])
    out = silver_field_position(companion, silver)
    assert out["epa_field_position_bin"].tolist() == ["opponent_red_zone", "own_deep"]


def test_silver_duplicate_conflict_raises():
    companion = _companion().iloc[:1].assign(source_play_id="1")
    silver = _silver([(2021, 1, 1, 10), (2021, 1, 1, 11)])
    with pytest.raises(ValueError, match="conflicting"):
        silver_field_position(companion, silver)
