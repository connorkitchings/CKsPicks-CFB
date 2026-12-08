"""Tests for the cfbfastR state port (``cks_picks_cfb.epa.state``)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.state import PERIOD_MARKERS, build_states

FIXTURES = Path(__file__).parent / "fixtures" / "epa"
ID_COLUMNS = {"source_play_id": str, "play_id": str, "drive_id": str, "game_id": str}
KEYS = ["game_id", "source_play_id"]
NUMERIC_COLUMNS = [
    "play_order",
    "period",
    "TimeSecsRem",
    "down",
    "distance",
    "yards_to_goal",
    "pos_score_diff_start",
    "new_TimeSecsRem",
    "new_down",
    "new_distance",
    "new_yardline",
    "new_pos_score_diff_start",
    "TimeSecsRem_end",
    "down_end",
    "distance_end",
    "yards_to_goal_end",
    "pos_score_diff_start_end",
    "turnover",
    "turnover_vec",
    "downs_turnover",
    "change_of_pos_team",
    "end_of_half",
    "scoring_play",
    "kickoff_play",
    "kickoff_tb",
    "punt",
]
# cfbfastR writes 0 where the next clock is missing; the port keeps it null.
CLOCK_FILLED_IN_R = ["new_TimeSecsRem", "TimeSecsRem_end"]


# --- R parity -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def parity() -> pd.DataFrame:
    plays = pd.read_csv(FIXTURES / "epa_sequences_input.csv", dtype=ID_COLUMNS)
    expected = pd.read_csv(FIXTURES / "epa_sequences_expected.csv", dtype=ID_COLUMNS)
    states = build_states(plays, season=2021)
    assert len(states) == len(plays) == len(expected)
    assert not states.duplicated(KEYS).any()
    return expected.merge(states, on=KEYS, suffixes=("_r", ""), validate="one_to_one")


def _as_float(values: pd.Series) -> np.ndarray:
    return (
        pd.to_numeric(values, errors="raise")
        .astype("Float64")
        .to_numpy(dtype=float, na_value=np.nan)
    )


@pytest.mark.parametrize("column", NUMERIC_COLUMNS)
def test_fixture_state_column_matches_r_exactly(
    parity: pd.DataFrame, column: str
) -> None:
    r_values, py_values = _as_float(parity[f"{column}_r"]), _as_float(parity[column])
    same = (r_values == py_values) | (np.isnan(r_values) & np.isnan(py_values))
    if column in CLOCK_FILLED_IN_R:
        divergent = parity["TimeSecsRem_r"].isna().to_numpy()
        assert (r_values[divergent & ~same] == 0).all()
        assert np.isnan(py_values[divergent & ~same]).all()
        same |= divergent
    mismatches = parity.loc[~same, [*KEYS, f"{column}_r", column]]
    assert mismatches.empty, mismatches.to_string()


def test_fixture_play_type_matches_r_exactly(parity: pd.DataFrame) -> None:
    assert (parity["play_type_r"] == parity["play_type"]).all()


def test_fixture_rows_r_leaves_unscored_have_reasons(parity: pd.DataFrame) -> None:
    unscored = parity.loc[parity["EPA"].isna()]
    assert len(unscored) == 10
    assert unscored["epa_missing_reason"].notna().all()
    overtime = unscored["period_r"] > 4
    assert (unscored.loc[overtime, "epa_missing_reason"] == "overtime").all()
    markers = unscored["play_type_r"].isin(PERIOD_MARKERS) & ~overtime
    assert (unscored.loc[markers, "epa_missing_reason"] == "not_a_play").all()


def test_fixture_missing_clock_rows_get_clock_reason(parity: pd.DataFrame) -> None:
    clockless = parity["TimeSecsRem_r"].isna() & ~parity["play_type_r"].isin(
        PERIOD_MARKERS
    )
    assert clockless.sum() == 136
    assert (parity.loc[clockless, "epa_missing_reason"] == "missing_input:clock").all()


def test_fixture_reasons_appear_only_where_documented(parity: pd.DataFrame) -> None:
    documented = parity["EPA"].isna() | parity["TimeSecsRem_r"].isna()
    extra = parity.loc[parity["epa_missing_reason"].notna() & ~documented]
    assert extra.empty, extra.to_string()


def test_fixture_tied_collision_resolves_in_chained_order(parity: pd.DataFrame) -> None:
    # Drive 5 play 6 of 401310699 is shared by -217 and -218; only -217 first chains.
    tied = parity.loc[parity["game_id"] == "401310699"].set_index("source_play_id")
    tied = tied.loc[["-216", "-217", "-218", "-219"]]
    assert tied["play_order"].is_monotonic_increasing
    assert tied.loc[["-217", "-218"], "epa_missing_reason"].isna().all()


# --- Synthetic games ----------------------------------------------------------------

_DEFAULTS = {
    "game_id": "900",
    "season": 2021,
    "week": 1,
    "drive_id": "9001",
    "drive_number": 1,
    "offense": "Home",
    "offense_conference": "X",
    "defense": "Away",
    "defense_conference": "X",
    "home": "Home",
    "away": "Away",
    "offense_score": 0,
    "defense_score": 0,
    "period": 1,
    "clock_minutes": 10,
    "clock_seconds": 0,
    "offense_timeouts": 3,
    "defense_timeouts": 3,
    "yardline": None,
    "yards_to_goal": 75,
    "down": 1,
    "distance": 10,
    "scoring": False,
    "yards_gained": 0,
    "play_type": "Rush",
    "play_text": "Runner run for no gain",
    "ppa": None,
    "wallclock": None,
}


def _game(*rows: dict) -> pd.DataFrame:
    """A one-game play frame: ``rows`` override the defaults, ids follow row order."""
    records = []
    for number, row in enumerate(rows, start=1):
        play_id = str(1000 + number)
        record = {**_DEFAULTS, "play_number": number, **row}
        records.append({**record, "play_id": play_id, "source_play_id": play_id})
    return pd.DataFrame.from_records(records)


def _away(**row) -> dict:
    return {"offense": "Away", "defense": "Home", **row}


def _states(*rows: dict) -> pd.DataFrame:
    return build_states(_game(*rows), season=2021).set_index("source_play_id")


def test_rushing_touchdown_scores_and_hands_ball_to_receiver() -> None:
    states = _states(
        {
            "yards_to_goal": 30,
            "yards_gained": 30,
            "offense_score": 7,
            "play_type": "Rushing Touchdown",
            "play_text": "Runner run for 30 yds for a TD",
        },
        {
            "play_type": "Kickoff",
            "offense_score": 7,
            "yards_to_goal": 65,
            "down": 5,
            "play_text": "Kicker kickoff for 65 yds , Touchback",
        },
        _away(yards_to_goal=75, defense_score=7),
    )
    touchdown = states.loc["1001"]
    assert (touchdown["scoring_play"], touchdown["turnover"]) == (1, 0)
    assert touchdown["new_down"] == 1
    assert touchdown["change_of_pos_team"] == 1
    assert touchdown["new_pos_score_diff_start"] == -7
    assert pd.isna(touchdown["epa_missing_reason"])


def test_kickoff_touchback_starts_receiver_at_own_25() -> None:
    states = _states(
        {
            "play_type": "Kickoff",
            "yards_to_goal": 65,
            "down": 5,
            "play_text": "Kicker kickoff for 65 yds , Touchback",
        },
        _away(yards_to_goal=75),
    )
    kickoff = states.loc["1001"]
    assert (kickoff["kickoff_play"], kickoff["kickoff_tb"]) == (1, 1)
    assert (kickoff["down"], kickoff["distance"]) == (1, 10)
    assert (kickoff["new_down"], kickoff["new_distance"], kickoff["new_yardline"]) == (
        1,
        10,
        75,
    )
    assert kickoff["change_of_pos_team"] == 0


def test_kickoff_return_takes_next_snap_spot() -> None:
    states = _states(
        {
            "play_type": "Kickoff",
            "yards_to_goal": 65,
            "down": 5,
            "play_text": "Kicker kickoff for 62 yds , Returner return for 30 yds",
        },
        _away(yards_to_goal=67),
    )
    assert states.loc["1001", "kickoff_tb"] == 0
    assert states.loc["1001", "new_yardline"] == 67


def test_made_field_goal_is_offense_score_from_kick_distance() -> None:
    states = _states(
        {
            "play_type": "Field Goal Good",
            "yards_to_goal": 20,
            "down": 4,
            "offense_score": 3,
            "play_text": "Kicker 37 yd FG GOOD",
        },
        {
            "play_type": "Kickoff",
            "offense_score": 3,
            "yards_to_goal": 65,
            "down": 5,
            "play_text": "Kicker kickoff for 65 yds , Touchback",
        },
        _away(defense_score=3),
    )
    goal = states.loc["1001"]
    assert goal["yards_to_goal"] == 20  # 37-yard kick: spot 37 - 17
    assert (goal["scoring_play"], goal["turnover"], goal["new_down"]) == (1, 0, 1)


def test_missed_field_goal_is_turnover_at_next_spot() -> None:
    states = _states(
        {
            "play_type": "Field Goal Missed",
            "yards_to_goal": 30,
            "down": 4,
            "distance": 6,
            "play_text": "Kicker 47 yd FG MISSED",
        },
        _away(yards_to_goal=70),
    )
    miss = states.loc["1001"]
    assert miss["yards_to_goal"] == 30
    assert (miss["turnover"], miss["turnover_vec"], miss["scoring_play"]) == (1, 1, 0)
    assert (miss["new_down"], miss["new_distance"], miss["new_yardline"]) == (1, 10, 70)
    assert miss["change_of_pos_team"] == 1


def test_safety_on_rush_is_defensive_score() -> None:
    states = _states(
        {
            "yards_to_goal": 99,
            "yards_gained": -1,
            "defense_score": 2,
            "play_text": "Runner run for a loss of 1 yard, SAFETY",
        },
        {
            "play_type": "Kickoff",
            "yards_to_goal": 80,
            "down": 5,
            "defense_score": 2,
            "play_text": "Kicker kickoff for 50 yds , Returner return for 10 yds",
        },
        _away(yards_to_goal=60, offense_score=2),
    )
    safety = states.loc["1001"]
    assert safety["play_type"] == "Safety"
    assert (safety["scoring_play"], safety["turnover"], safety["new_down"]) == (1, 0, 1)


@pytest.mark.parametrize(
    ("play_type", "play_text"),
    [
        (
            "Pass Interception Return",
            "Passer pass intercepted Defender return for 5 yds",
        ),
        (
            "Fumble Recovery (Opponent)",
            "Runner run for 3 yds Runner fumbled, recovered by Away",
        ),
    ],
)
def test_turnover_gives_opponent_first_and_ten_at_next_spot(
    play_type: str, play_text: str
) -> None:
    states = _states(
        {
            "yards_to_goal": 50,
            "yards_gained": 3,
            "play_type": play_type,
            "play_text": play_text,
        },
        _away(yards_to_goal=55),
    )
    turnover = states.loc["1001"]
    assert (turnover["turnover"], turnover["turnover_vec"]) == (1, 1)
    assert (
        turnover["new_down"],
        turnover["new_distance"],
        turnover["new_yardline"],
    ) == (1, 10, 55)
    assert turnover["change_of_pos_team"] == 1


def test_turnover_on_downs_flips_spot() -> None:
    states = _states(
        {
            "down": 4,
            "distance": 5,
            "yards_to_goal": 40,
            "yards_gained": 2,
            "play_text": "Runner run for 2 yds",
        },
        _away(yards_to_goal=62),
    )
    downs = states.loc["1001"]
    assert (downs["downs_turnover"], downs["turnover"]) == (1, 1)
    assert (downs["new_down"], downs["new_distance"], downs["new_yardline"]) == (
        1,
        10,
        62,
    )


def test_punt_gives_receiver_first_and_ten() -> None:
    states = _states(
        {
            "play_type": "Punt",
            "down": 4,
            "yards_to_goal": 70,
            "play_text": "Punter punt for 45 yds, fair catch by Returner at the Away 25",
        },
        _away(yards_to_goal=75),
    )
    punt = states.loc["1001"]
    assert (punt["punt"], punt["change_of_pos_team"]) == (1, 1)
    assert (punt["new_down"], punt["new_distance"], punt["new_yardline"]) == (1, 10, 75)


def test_last_play_of_half_ends_possession() -> None:
    states = _states(
        {
            "period": 2,
            "clock_minutes": 0,
            "clock_seconds": 5,
            "yards_gained": 4,
            "play_text": "Runner run for 4 yds",
        },
        {
            "period": 3,
            "clock_minutes": 15,
            "play_type": "Kickoff",
            "down": 5,
            "yards_to_goal": 65,
            "play_text": "Kicker kickoff for 65 yds , Touchback",
        },
        _away(period=3, clock_minutes=14, yards_to_goal=75),
    )
    last = states.loc["1001"]
    assert last["end_of_half"] == 1
    assert (last["new_down"], last["new_distance"], last["new_yardline"]) == (
        4,
        100,
        100,
    )
    assert last["new_TimeSecsRem"] == 0
    assert states.loc["1002", "TimeSecsRem"] == 1800


def test_score_dip_changes_only_dependent_margins() -> None:
    rows = [
        {"offense_score": 7, "clock_minutes": 10},
        {"offense_score": 7, "clock_minutes": 9},
        {"offense_score": 7, "clock_minutes": 8},
    ]
    steady = _states(*rows)
    rows[1] = {**rows[1], "offense_score": 0}
    dipped = _states(*rows)
    assert dipped.loc["1002", "new_pos_score_diff_start"] == 0
    assert dipped.loc["1003", "pos_score_diff_start"] == 0
    changed = _changed_cells(steady, dipped)
    assert changed == {
        ("1002", "new_pos_score_diff_start"),
        ("1002", "pos_score_diff_start_end"),
        ("1003", "pos_score_diff_start"),
    }


def test_stale_period_label_is_read_as_given() -> None:
    states = _states(
        {"period": 1, "clock_minutes": 0, "clock_seconds": 10},
        {"period": 1, "clock_minutes": 14, "clock_seconds": 50},  # a 2nd-quarter snap
        {"period": 2, "clock_minutes": 14, "clock_seconds": 20},
    )
    assert states.loc["1002", "TimeSecsRem"] == 29 * 60 + 50
    assert states.loc["1001", "new_TimeSecsRem"] == 29 * 60 + 50
    assert states["epa_missing_reason"].isna().all()


def test_missing_clock_is_null_with_reason_never_zero() -> None:
    states = _states(
        {"clock_minutes": 10},
        {"clock_minutes": None, "clock_seconds": None},
        {"clock_minutes": 8},
    )
    assert pd.isna(states.loc["1002", "TimeSecsRem"])
    assert pd.isna(states.loc["1001", "new_TimeSecsRem"])
    assert pd.isna(states.loc["1001", "TimeSecsRem_end"])
    assert (
        states.loc[["1001", "1002"], "epa_missing_reason"] == "missing_input:clock"
    ).all()
    assert pd.isna(states.loc["1003", "epa_missing_reason"])
    assert states.loc["1003", "TimeSecsRem"] == 15 * 60 + 8 * 60


def test_overtime_plays_are_quarantined() -> None:
    states = _states(
        {"period": 4, "clock_minutes": 0, "clock_seconds": 3},
        {"period": 5, "clock_minutes": 0, "clock_seconds": 0, "yards_to_goal": 25},
    )
    assert states.loc["1002", "epa_missing_reason"] == "overtime"
    assert pd.isna(states.loc["1001", "epa_missing_reason"])
    assert states.loc["1001", "end_of_half"] == 1


def test_period_marker_is_not_a_play() -> None:
    states = _states(
        {"period": 2, "clock_minutes": 0, "clock_seconds": 4},
        {
            "period": 2,
            "clock_minutes": 0,
            "clock_seconds": 0,
            "play_type": "End of Half",
            "down": 0,
            "play_text": "End of 2nd Quarter",
        },
    )
    assert states.loc["1002", "epa_missing_reason"] == "not_a_play"


def _order(states: pd.DataFrame) -> list[str]:
    return list(states["play_order"].sort_values().index)


def test_tied_pair_resolves_to_the_only_chaining_order() -> None:
    # Provider ids put the 3rd-down snap (1002) before the 2nd-down snap (1003).
    states = _states(
        {"play_number": 1, "yards_to_goal": 75, "yards_gained": 5},
        {"play_number": 2, "down": 3, "distance": 2, "yards_to_goal": 67},
        {"play_number": 2, "down": 2, "yards_to_goal": 70, "yards_gained": 3},
        {"play_number": 3, "yards_to_goal": 67},
    )
    assert _order(states) == ["1001", "1003", "1002", "1004"]
    assert states["epa_missing_reason"].isna().all()
    assert states.loc["1003", "new_yardline"] == 67


def test_tied_pair_both_orders_chain_stays_unresolved() -> None:
    states = _states({"play_number": 1}, {"play_number": 1})
    assert (states["epa_missing_reason"] == "unresolved_order").all()


def test_tied_pair_ordered_by_clock_when_yardage_does_not_decide() -> None:
    states = _states({"play_number": 1, "clock_minutes": 9}, {"play_number": 1})
    assert _order(states) == ["1002", "1001"]
    assert states["epa_missing_reason"].isna().all()


def test_tied_pair_whose_only_yardage_chain_runs_the_clock_up_stays_unresolved() -> (
    None
):
    states = _states(
        {"play_number": 1, "yards_to_goal": 75, "yards_gained": 5},
        {"play_number": 2, "yards_to_goal": 70, "yards_gained": 3, "clock_minutes": 8},
        {"play_number": 2, "yards_to_goal": 67, "clock_minutes": 9},
    )
    tied = states.loc[["1002", "1003"], "epa_missing_reason"]
    assert (tied == "unresolved_order").all()


def test_tied_play_with_another_offense_neighbor_stays_unresolved() -> None:
    states = _states(
        _away(play_number=1),
        {"play_number": 2, "clock_minutes": 9},
        {"play_number": 2},
    )
    assert (
        states.loc[["1002", "1003"], "epa_missing_reason"] == "unresolved_order"
    ).all()


@pytest.mark.parametrize(("size", "resolved"), [(4, True), (5, False)])
def test_tie_group_resolves_only_up_to_four_plays(size: int, resolved: bool) -> None:
    rows = [
        {"play_number": 1, "yards_to_goal": 75 - n, "yards_gained": 1}
        for n in range(size)
    ]
    states = _states(*reversed(rows))  # ids run against the chain
    reasons = states["epa_missing_reason"]
    if resolved:
        assert reasons.isna().all()
        assert _order(states) == [str(1000 + n) for n in range(size, 0, -1)]
    else:
        assert (reasons == "unresolved_order").all()


def test_missing_period_play_stays_unresolved() -> None:
    states = _states({}, {"period": None})
    assert states.loc["1002", "epa_missing_reason"] == "unresolved_order"
    assert pd.isna(states.loc["1001", "epa_missing_reason"])


def test_missing_down_is_null_with_reason() -> None:
    states = _states({"down": None}, {"clock_minutes": 9})
    assert pd.isna(states.loc["1001", "down"])
    assert states.loc["1001", "epa_missing_reason"] == "missing_input:down"


def test_clock_change_moves_only_dependent_times() -> None:
    rows = [{"clock_minutes": m} for m in (10, 9, 8, 7)]
    base = _states(*rows)
    rows[2] = {**rows[2], "clock_seconds": 30}
    moved = _states(*rows)
    assert moved.loc["1003", "TimeSecsRem"] == base.loc["1003", "TimeSecsRem"] + 30
    assert _changed_cells(base, moved) == {
        ("1003", "TimeSecsRem"),
        ("1002", "new_TimeSecsRem"),
        ("1002", "TimeSecsRem_end"),
    }


def test_every_flag_is_zero_or_one(parity: pd.DataFrame) -> None:
    flags = [
        "turnover",
        "turnover_vec",
        "downs_turnover",
        "change_of_pos_team",
        "end_of_half",
        "scoring_play",
        "kickoff_safety",
    ]
    assert parity[flags].isin([0, 1]).all().all()


def test_missing_required_column_is_rejected() -> None:
    with pytest.raises(ValueError, match="play_text"):
        build_states(_game({}).drop(columns="play_text"), season=2021)


def _changed_cells(before: pd.DataFrame, after: pd.DataFrame) -> set[tuple[str, str]]:
    changed = set()
    for column in before.columns:
        old, new = before[column].astype(object), after[column].astype(object)
        for key in before.index:
            a, b = old[key], new[key]
            if not ((pd.isna(a) and pd.isna(b)) or a == b):
                changed.add((key, column))
    return changed
