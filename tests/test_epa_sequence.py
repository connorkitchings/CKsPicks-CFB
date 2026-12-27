"""Behavior and cfbfastR parity tests for sequence EPA (``.pbp_create_epa`` port)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa import EPModel, FGModel, sequence_epa, sequence_epa_trace
from cks_picks_cfb.epa.model import REPO_ROOT
from cks_picks_cfb.epa.sequence import (
    FG_ATTEMPT_SECONDS,
    PROB_COLUMNS,
    REQUIRED_COLUMNS,
)
from cks_picks_cfb.epa.state import build_states
from tests import real_lab

FIXTURES = REPO_ROOT / "tests/fixtures/epa"
SEASON = 2021
KEYS = ["game_id", "source_play_id"]
COMPARED = [*PROB_COLUMNS, "fg_make_prob", "ep_before", "ep_after", "epa"]
# Rows of the null-clock game R still scored (all but its two down-0 markers).
EXPECTED_CLOCK_DIVERGENCE_ROWS = 136


@pytest.fixture(scope="module")
def ep() -> EPModel:
    return EPModel.load()


@pytest.fixture(scope="module")
def fg() -> FGModel:
    return FGModel.load()


def _load_expected() -> pd.DataFrame:
    return pd.read_csv(
        FIXTURES / "epa_sequences_expected.csv",
        dtype={"game_id": str, "source_play_id": str},
    )


def _load_fixture_states() -> pd.DataFrame:
    """``sequence_epa`` input built from the R fixture's own state and flag columns.

    The expected fixture lacks two columns ``.pbp_create_epa`` reads:
    ``play_text`` is joined from the raw input fixture, and ``kickoff_safety``
    is taken as ``play_type == "Kickoff (Safety)"`` (cfbfastR retypes every
    kickoff safety to that type; the fixtures hold none).
    """
    expected = _load_expected()
    raw = pd.read_csv(
        FIXTURES / "epa_sequences_input.csv",
        dtype={"game_id": str, "source_play_id": str},
        usecols=["game_id", "source_play_id", "play_text"],
    )
    states = expected.merge(raw, on=KEYS, how="left", validate="one_to_one")
    states["kickoff_safety"] = (states["play_type"] == "Kickoff (Safety)").astype(int)
    return states[list(REQUIRED_COLUMNS)]


def _clock_divergence(expected: pd.DataFrame) -> pd.Series:
    return expected["TimeSecsRem"].isna() | expected["new_TimeSecsRem"].isna()


def _play(**overrides) -> dict:
    play = {
        "game_id": "g1",
        "source_play_id": "1",
        "play_order": 1,
        "period": 1,
        "play_type": "Rush",
        "play_text": "rush for 4 yards",
        "TimeSecsRem": 1500.0,
        "down": 1,
        "distance": 10,
        "yards_to_goal": 60,
        "pos_score_diff_start": 0,
        "new_TimeSecsRem": 1470.0,
        "new_down": 2,
        "new_distance": 6,
        "new_yardline": 56,
        "new_pos_score_diff_start": 0,
        "turnover": 0,
        "turnover_vec": 0,
        "downs_turnover": 0,
        "change_of_pos_team": 0,
        "end_of_half": 0,
        "scoring_play": 0,
        "kickoff_safety": 0,
    }
    play.update(overrides)
    return play


def _frame(*plays: dict) -> pd.DataFrame:
    rows = [
        {**p, "source_play_id": str(i), "play_order": i} for i, p in enumerate(plays)
    ]
    return pd.DataFrame(rows)


def _ep_of(ep: EPModel, **state) -> float:
    return float(ep.predict(pd.DataFrame([state]))["ep"].iloc[0])


@pytest.fixture(scope="module")
def parity(ep: EPModel, fg: FGModel) -> pd.DataFrame:
    actual = sequence_epa(_load_fixture_states(), ep, fg, SEASON)
    expected = _load_expected().rename(columns={"EPA": "epa"})
    return expected.merge(
        actual, on=KEYS, suffixes=("_r", ""), how="outer", validate="one_to_one"
    )


def test_fixture_keys_round_trip_one_to_one(parity: pd.DataFrame) -> None:
    assert len(parity) == 485
    assert parity[[f"{c}_r" for c in COMPARED]].notna().any().all()


@pytest.mark.parametrize("column", COMPARED)
def test_matches_cfbfastr_outside_clock_divergence(
    parity: pd.DataFrame, column: str
) -> None:
    rows = parity[~_clock_divergence(parity)]
    r, py = rows[f"{column}_r"], rows[column]
    assert (r.isna() == py.isna()).all(), rows.loc[r.isna() != py.isna(), KEYS]
    both = r.notna()
    np.testing.assert_allclose(py[both], r[both], atol=1e-5, rtol=0)


def test_clock_divergence_rows_are_null_with_clock_reason(parity: pd.DataFrame) -> None:
    rows = parity[_clock_divergence(parity) & parity["epa_r"].notna()]
    assert len(rows) == EXPECTED_CLOCK_DIVERGENCE_ROWS
    assert rows["epa"].isna().all()
    assert (rows["epa_missing_reason"] == "missing_input:clock").all()
    assert rows[[*PROB_COLUMNS, "ep_before"]].isna().all().all()
    # Values that need no clock still match R where Python produces them.
    for column in ("fg_make_prob", "ep_after"):
        present = rows[column].notna()
        np.testing.assert_allclose(
            rows.loc[present, column], rows.loc[present, f"{column}_r"], atol=1e-5
        )


def test_r_missing_epa_rows_carry_reasons(parity: pd.DataFrame) -> None:
    reasons = parity.loc[parity["epa_r"].isna(), ["period", "epa_missing_reason"]]
    assert len(reasons) == 10
    assert (
        reasons.loc[reasons["period"] > 4, "epa_missing_reason"] == "overtime"
    ).all()
    assert (
        reasons["epa_missing_reason"]
        .isin({"overtime", "not_a_play", "missing_input:down"})
        .all()
    )


def test_epa_null_exactly_when_reason_set(parity: pd.DataFrame) -> None:
    assert (parity["epa"].isna() == parity["epa_missing_reason"].notna()).all()


def test_fg_mixture_combines_make_and_missed_state(ep: EPModel, fg: FGModel) -> None:
    kick = _play(
        play_type="Field Goal Good",
        TimeSecsRem=600.0,
        down=4,
        distance=5,
        yards_to_goal=20,
        pos_score_diff_start=3,
        new_down=1,
        new_distance=10,
        new_yardline=75,
        new_pos_score_diff_start=-6,
        scoring_play=1,
    )
    out = sequence_epa(_frame(kick), ep, fg, SEASON).iloc[0]

    make = fg.make_prob([20], SEASON)[0]
    missed = ep.predict(
        pd.DataFrame(
            [
                {
                    "seconds_left_in_half": 600.0 - FG_ATTEMPT_SECONDS,
                    "down": 1,
                    "distance": 10,
                    "yards_to_goal": 72,
                    "pos_score_diff": -3,
                }
            ]
        )
    ).iloc[0]
    assert out["fg_make_prob"] == pytest.approx(make)
    assert out["FG_before"] == pytest.approx(make + (1 - make) * missed["p_opp_fg"])
    assert out["TD_before"] == pytest.approx((1 - make) * missed["p_opp_td"])
    assert out["Opp_TD_before"] == pytest.approx((1 - make) * missed["p_td"])
    assert out["ep_after"] == 3.0
    assert out["epa"] == pytest.approx(3.0 - out["ep_before"])


def test_fg_with_no_time_left_after_kick_is_worth_only_make_prob(
    ep: EPModel, fg: FGModel
) -> None:
    kick = _play(
        play_type="Field Goal Missed", TimeSecsRem=3.0, down=4, yards_to_goal=30
    )
    out = sequence_epa(_frame(kick), ep, fg, SEASON).iloc[0]

    assert out["FG_before"] == pytest.approx(out["fg_make_prob"])
    others = [c for c in PROB_COLUMNS if c != "FG_before"]
    assert (out[others] == 0).all()
    assert out["ep_before"] == pytest.approx(3 * out["fg_make_prob"])


def test_kickoff_ep_before_is_touchback_state(ep: EPModel, fg: FGModel) -> None:
    kick = _play(
        play_type="Kickoff",
        TimeSecsRem=1800.0,
        yards_to_goal=35,
        pos_score_diff_start=-7,
        new_TimeSecsRem=1795.0,
        new_yardline=70,
    )
    out = sequence_epa(_frame(kick), ep, fg, SEASON).iloc[0]
    expected = _ep_of(
        ep,
        seconds_left_in_half=1800.0,
        down=1,
        distance=10,
        yards_to_goal=75,
        pos_score_diff=-7,
    )
    assert out["ep_before"] == pytest.approx(expected)


def test_turnover_ep_after_is_negated_next_state(ep: EPModel, fg: FGModel) -> None:
    pick = _play(
        play_type="Interception Return",
        turnover=1,
        turnover_vec=1,
        change_of_pos_team=1,
        new_down=1,
        new_distance=10,
        new_yardline=40,
        new_pos_score_diff_start=0,
    )
    out = sequence_epa(_frame(pick), ep, fg, SEASON).iloc[0]
    next_state = _ep_of(
        ep,
        seconds_left_in_half=1470.0,
        down=1,
        distance=10,
        yards_to_goal=40,
        pos_score_diff=0,
    )
    assert out["ep_after"] == pytest.approx(-next_state)


def test_turnover_on_downs_reads_next_play_ep_before(ep: EPModel, fg: FGModel) -> None:
    fourth = _play(down=4, distance=2, downs_turnover=1, turnover_vec=1, new_down=1)
    next_play = _play(TimeSecsRem=1470.0, down=1, yards_to_goal=42)
    out = sequence_epa(_frame(fourth, next_play), ep, fg, SEASON)
    assert out["ep_after"].iloc[0] == pytest.approx(-out["ep_before"].iloc[1])


@pytest.mark.parametrize(
    ("play_type", "ep_after"),
    [
        ("Rushing Touchdown", 7.0),
        ("Interception Return Touchdown", -7.0),
        ("Safety", -2.0),
    ],
)
def test_scoring_play_has_fixed_ep_after(
    ep: EPModel, fg: FGModel, play_type: str, ep_after: float
) -> None:
    score = _play(
        play_type=play_type, scoring_play=1, new_down=1, new_TimeSecsRem=np.nan
    )
    out = sequence_epa(_frame(score), ep, fg, SEASON).iloc[0]
    assert out["ep_after"] == ep_after
    assert out["epa"] == pytest.approx(ep_after - out["ep_before"])


def test_half_ending_play_is_worth_minus_ep_before(ep: EPModel, fg: FGModel) -> None:
    last = _play(end_of_half=1, new_down=np.nan)
    out = sequence_epa(_frame(last), ep, fg, SEASON).iloc[0]
    assert out["ep_after"] == 0.0
    assert out["epa"] == pytest.approx(-out["ep_before"])


@pytest.mark.parametrize("column", ["TimeSecsRem", "new_TimeSecsRem"])
def test_missing_clock_nulls_epa_with_clock_reason(
    ep: EPModel, fg: FGModel, column: str
) -> None:
    out = sequence_epa(_frame(_play(**{column: np.nan})), ep, fg, SEASON).iloc[0]
    assert np.isnan(out["epa"])
    assert out["epa_missing_reason"] == "missing_input:clock"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"period": 5}, "overtime"),
        ({"down": 0}, "not_a_play"),
        ({"down": np.nan}, "missing_input:down"),
        ({"play_type": "Timeout"}, "not_a_play"),
    ],
)
def test_ineligible_rows_have_null_epa_and_reason(
    ep: EPModel, fg: FGModel, overrides: dict, reason: str
) -> None:
    out = sequence_epa(_frame(_play(**overrides)), ep, fg, SEASON).iloc[0]
    assert np.isnan(out["epa"])
    assert out["epa_missing_reason"] == reason


def test_state_level_reason_is_kept(ep: EPModel, fg: FGModel) -> None:
    states = _frame(_play()).assign(epa_missing_reason="unresolved_order")
    out = sequence_epa(states, ep, fg, SEASON).iloc[0]
    assert np.isnan(out["epa"])
    assert out["epa_missing_reason"] == "unresolved_order"


def test_missing_required_column_raises(ep: EPModel, fg: FGModel) -> None:
    with pytest.raises(ValueError, match="kickoff_safety"):
        sequence_epa(_frame(_play()).drop(columns="kickoff_safety"), ep, fg, SEASON)


# End to end: build_states -> sequence_epa against cfbfastR's own engine.

WEEK5_REFERENCE = "output/epa-r-reference/2021-week5"
POSTSEASON_REFERENCE = "output/epa-r-reference/2021-postseason"
WEEK5_2026_REFERENCE = "output/epa-r-reference/2026-week5"
# Contract rules cfbfastR does not follow: R scores these rows, Python nulls them.
DOCUMENTED_DIVERGENCES = {"missing_input:clock", "unresolved_order"}
_RAW_DTYPES = {
    c: str
    for c in (
        "game_id",
        "source_play_id",
        "play_id",
        "drive_id",
        "play_type",
        "play_text",
        "wallclock",
    )
}


def _end_to_end(
    directory: Path,
    ep: EPModel,
    fg: FGModel,
    stem: str = "epa_sequences",
    season: int = SEASON,
) -> pd.DataFrame:
    """Compose the pipeline on an R reference pair and flag each row's mismatch."""
    raw = pd.read_csv(
        directory / f"{stem}_input.csv",
        dtype=_RAW_DTYPES,
        keep_default_na=False,
        na_values=[""],
    )
    expected = pd.read_csv(
        directory / f"{stem}_expected.csv",
        dtype={"game_id": str, "source_play_id": str},
    ).rename(columns={"EPA": "epa"})
    result = sequence_epa(build_states(raw, season), ep, fg, season)
    joined = expected.merge(
        result, on=KEYS, how="outer", suffixes=("_r", ""), validate="one_to_one"
    )
    mismatch = pd.Series(False, index=joined.index)
    for column in COMPARED:
        r, py = joined[f"{column}_r"], joined[column]
        mismatch |= (r.isna() != py.isna()) | ((r - py).abs() > 1e-5)
    divergence = _clock_divergence(joined) & (
        joined["epa_missing_reason"] == "missing_input:clock"
    )
    divergence |= joined["epa_missing_reason"] == "unresolved_order"
    return joined.assign(mismatch=mismatch, divergence=divergence & mismatch)


def _unexplained(joined: pd.DataFrame) -> pd.DataFrame:
    return joined[joined["mismatch"] & ~joined["divergence"]]


def test_end_to_end_matches_cfbfastr_on_fixture_games(ep: EPModel, fg: FGModel) -> None:
    joined = _end_to_end(FIXTURES, ep, fg)

    assert len(joined) == len(_load_expected())
    assert _unexplained(joined).empty
    divergent = joined.loc[joined["divergence"], "epa_missing_reason"]
    # Tied plays -217 and -218 of game 401310699 now resolve by state chain.
    assert divergent.value_counts().to_dict() == {
        "missing_input:clock": EXPECTED_CLOCK_DIVERGENCE_ROWS
    }
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


def test_end_to_end_matches_cfbfastr_with_recovered_clock(
    ep: EPModel, fg: FGModel
) -> None:
    """Game 401331241 with its postseason clocks recovered from the raw capture."""
    joined = _end_to_end(FIXTURES, ep, fg, stem="epa_clock_recovered")

    assert not joined.empty
    assert not joined["mismatch"].any()
    assert (joined["epa_missing_reason"] != "missing_input:clock").all()
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


def _lab_reference(relative: str) -> Path:
    directory = real_lab.ROOT / relative if real_lab.ROOT else None
    if directory is None or not (directory / "epa_sequences_expected.csv").is_file():
        pytest.skip(
            f"no cfbfastR reference {relative}: "
            "set CKS_REAL_LAB_TESTS=1 and CFB_LAB_LOCAL_ROOT"
        )
    return directory


def test_end_to_end_matches_cfbfastr_on_2021_week5(ep: EPModel, fg: FGModel) -> None:
    """Local only: every 2021 week-5 v2 game, from the create-once lab reference."""
    joined = _end_to_end(_lab_reference(WEEK5_REFERENCE), ep, fg)

    unexplained = _unexplained(joined)
    by_play_type = unexplained.groupby("play_type", dropna=False).size()
    assert unexplained.empty, f"unexplained mismatches by play type:\n{by_play_type}"
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


def test_end_to_end_matches_cfbfastr_on_2021_postseason(
    ep: EPModel, fg: FGModel
) -> None:
    """Local only: every 2021 postseason v2 game, with recovered clocks."""
    joined = _end_to_end(_lab_reference(POSTSEASON_REFERENCE), ep, fg)

    assert joined["game_id"].nunique() == 38
    unexplained = _unexplained(joined)
    by_play_type = unexplained.groupby("play_type", dropna=False).size()
    assert unexplained.empty, f"unexplained mismatches by play type:\n{by_play_type}"
    assert (joined["epa_missing_reason"] != "missing_input:clock").all()
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


def test_end_to_end_matches_cfbfastr_on_2026_week5(ep: EPModel, fg: FGModel) -> None:
    """Local only: every 2026 week-5 v2 game of the certified final close."""
    joined = _end_to_end(_lab_reference(WEEK5_2026_REFERENCE), ep, fg, season=2026)

    assert joined["game_id"].nunique() == 56
    assert len(joined) == 9228
    unexplained = _unexplained(joined)
    by_play_type = unexplained.groupby("play_type", dropna=False).size()
    assert unexplained.empty, f"unexplained mismatches by play type:\n{by_play_type}"
    assert (joined["epa_missing_reason"] != "missing_input:clock").all()
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


def test_end_to_end_matches_cfbfastr_on_2026_week5_fumble_rule(
    ep: EPModel, fg: FGModel
) -> None:
    """Local only: the same week with the fumble coverage rule applied to the input."""
    directory = _lab_reference(f"{WEEK5_2026_REFERENCE}-fumble-rule")
    joined = _end_to_end(directory, ep, fg, season=2026)

    rule = json.loads((directory / "receipt.json").read_text())["fumble_rule"]
    assert joined["game_id"].nunique() == 56
    assert len(joined) == 9228 - rule["no_play"]
    assert not joined["input_play_type"].eq("Fumble").any()
    unexplained = _unexplained(joined)
    by_play_type = unexplained.groupby("play_type", dropna=False).size()
    assert unexplained.empty, f"unexplained mismatches by play type:\n{by_play_type}"
    assert (joined["epa_missing_reason"] != "missing_input:clock").all()
    assert joined["epa"].isna().eq(joined["epa_missing_reason"].notna()).all()


# sequence_epa_trace: the rule behind each ep_after.

FIXED_RULE_VALUE = {
    "fixed_offense_score": 7.0,
    "fixed_defense_score": -7.0,
    "fixed_safety": -2.0,
    "fixed_field_goal_good": 3.0,
    "text_safety": -2.0,
    "kickoff_safety": -2.0,
    "half_end": 0.0,
}
NEXT_PLAY_RULES = {"downs_turnover_next_play", "turnover_next_play"}


def _trace_states(stem: str) -> pd.DataFrame:
    raw = pd.read_csv(
        FIXTURES / f"{stem}_input.csv",
        dtype=_RAW_DTYPES,
        keep_default_na=False,
        na_values=[""],
    )
    return build_states(raw, SEASON)


@pytest.fixture(scope="module", params=["epa_sequences", "epa_clock_recovered"])
def traced(request, ep: EPModel, fg: FGModel) -> tuple[pd.DataFrame, pd.DataFrame]:
    states = _trace_states(request.param)
    return sequence_epa(states, ep, fg, SEASON), sequence_epa_trace(
        states, ep, fg, SEASON
    )


def test_trace_equals_sequence_epa_on_shared_columns(traced) -> None:
    plain, trace = traced
    pd.testing.assert_frame_equal(trace[list(plain.columns)], plain)
    assert list(trace.columns[-2:]) == ["ep_after_rule", "ep_after_next_key"]


def test_trace_rule_is_null_exactly_when_ep_after_is_null(traced) -> None:
    _, trace = traced
    assert trace["ep_after_rule"].isna().eq(trace["ep_after"].isna()).all()
    assert trace["ep_after_rule"].notna().any()


def test_trace_rule_values_match_what_the_rule_implies(traced) -> None:
    _, trace = traced
    for rule, value in FIXED_RULE_VALUE.items():
        rows = trace[trace["ep_after_rule"] == rule]
        assert (rows["ep_after"] == value).all(), rule
    by_key = trace.set_index(KEYS)["ep_before"]
    nxt = trace[trace["ep_after_rule"].isin(NEXT_PLAY_RULES)]
    assert not nxt.empty
    for row in nxt.itertuples():
        expected = -by_key[(row.game_id, row.ep_after_next_key)]
        assert row.ep_after == pytest.approx(expected)


def test_trace_next_key_is_set_exactly_for_next_play_rules(traced) -> None:
    _, trace = traced
    assert (
        trace["ep_after_next_key"]
        .notna()
        .eq(trace["ep_after_rule"].isin(NEXT_PLAY_RULES))
        .all()
    )
