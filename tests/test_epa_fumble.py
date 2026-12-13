"""Behavior tests for the fumble coverage policy (``cks_picks_cfb.epa.fumble``).

Each case is one ``Fumble`` row inside a short constructed 2026 game. Its expected values are
those of the same game with the provider type the text describes written on the row.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa import EPModel, FGModel, build_byplay_epa
from cks_picks_cfb.epa.fields import companion_from_scored, score_v2_plays
from cks_picks_cfb.epa.fumble import fumble_engine_types, fumble_rule_counts
from cks_picks_cfb.epa.model import REPO_ROOT
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay

SEASON = 2026
TARGET = 2  # position of the row under test
OWN, OPP = "Alpha", "Beta"

# Provider text of 2026 rows (cut where a penalty or review note follows) unless noted.
RUN_OOB = (
    "(11:03) No Huddle-Shotgun #5 R.Tisdale Jr. rush for 7 yards loss to the WKU12 "
    "fumbled by #5 R.Tisdale Jr. at, out of bounds at WKU12"
)
PASS_OOB = (
    "(01:05) No Huddle-Shotgun #10 C.Veltkamp pass complete short left to #8 E.Messer "
    "caught at FAU02, for 7 yards to the FAU12 fumbled by #8 E.Messer at FAU05 forced by "
    "#58 C.Cauley, out of bounds at FAU12"
)
RUN_NO_FUMBLE = (
    "(02:32) No Huddle-Shotgun #13 Z.Johnson rush middle for 1 yard gain to the KSU16 "
    "(#4 M.Mason)"
)
INTERCEPTION_RETURN = (
    "(01:19) No Huddle-Shotgun #7 J.Hollins pass intercepted by #4 A.Smith at UK00 "
    "#4 A.Smith return 31 yards to the UK31 fumbled by #4 A.Smith at UK31 forced by "
    "#2 J.Jones-Thomas, out of bounds at UK31"
)
STUB = "W. Rodriguez fumbled, forced by K. Sabb"
# Provider text of a 2021 row.
KICKOFF_RETURN = (
    "Will Reichard kickoff for 65 yds , Ja'Markis Weston return for 1 yd to the Fla 1 "
    "Ja'Markis Weston fumbled, recovered by Fla"
)
# Constructed in the provider's style.
SHORT_PASS = "A. Odom pass to T. Russell for 4 yds"
SACK = "J. Daniels sacked by K. Sabb for a loss of 6 yards J. Daniels fumbled"
INCOMPLETE = "J. Daniels pass incomplete to M. Lee, fumbled"
KICK_ATTEMPT = "#39 J.Delange kick attempt failed (H: #30 C.Tinsley, LS: #50 E.Bishop)"
LOST_RUN = (
    "#0 D.Smith rush right for 3 yards to the ALP32 fumbled by #0 D.Smith at ALP32 "
    "forced by #52 S.Sanders recovered by BET #59 C.Burge at ALP32"
)


@pytest.fixture(scope="module")
def ep() -> EPModel:
    return EPModel.load()


@pytest.fixture(scope="module")
def fg() -> FGModel:
    return FGModel.load()


def _game(
    text: str,
    play_type: str = "Fumble",
    *,
    next_offense: str = OWN,
    down: int = 2,
    distance: int = 6,
    gained: int = 3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``byplay_v2`` and Silver ``plays`` for one game with the row under test third."""
    after = (
        (OWN, 3, 3, 68) if next_offense == OWN else (OPP, 1, 10, 100 - (71 - gained))
    )
    specs = [
        # offense, down, distance, yards_to_goal, yards_gained, play_type, play_text
        (OWN, 1, 10, 75, 0, "Rush", "A. Back run for no gain"),
        (OWN, 2, 10, 75, 4, "Rush", "A. Back run for 4 yds"),
        (OWN, down, distance, 71, gained, play_type, text),
        (*after, 2, "Rush", "C. Back run for 2 yds"),
        (after[0], 2, 8, after[3] - 2, 3, "Rush", "C. Back run for 3 yds"),
        (after[0], 3, 5, after[3] - 5, 1, "Rush", "C. Back run for 1 yd"),
    ]
    rows = []
    for n, (offense, dn, dist, to_goal, yards, kind, words) in enumerate(specs, 1):
        play_id = str(100 + n)
        rows.append(
            {
                "source_play_id": play_id,
                "play_id": play_id,
                "game_id": 1,
                "season": SEASON,
                "week": 1,
                "drive_id": "11" if offense == OWN else "12",
                "drive_number": 1 if offense == OWN else 2,
                "play_number": n,
                "offense": offense,
                "offense_conference": "X",
                "defense": OPP if offense == OWN else OWN,
                "defense_conference": "X",
                "home": OWN,
                "away": OPP,
                "offense_score": 0,
                "defense_score": 0,
                "period": 1,
                "clock_minutes": 14 - n,
                "clock_seconds": 0,
                "offense_timeouts": 3,
                "defense_timeouts": 3,
                "yardline": 100 - to_goal if offense == OWN else to_goal,
                "yards_to_goal": to_goal,
                "down": dn,
                "distance": dist,
                "scoring": False,
                "yards_gained": yards,
                "play_type": kind,
                "play_text": words,
                "ppa": 0.1 * n,
                "wallclock": None,
            }
        )
    raw = pd.DataFrame(rows)
    v2 = allplays_to_byplay(raw, nullable_ppa=True, play_identity="byplay_v2")
    return v2.reset_index(drop=True), raw.drop(columns="source_play_id")


def _build(ep, fg, v2, plays, season=SEASON, recovered=None) -> pd.DataFrame:
    return build_byplay_epa(
        v2, plays, season=season, ep=ep, fg=fg, recovered_clock=recovered
    )


@pytest.mark.parametrize(
    ("text", "play_type", "eligible", "situation"),
    [
        (RUN_OOB, "Rush", True, {"gained": -7}),
        (PASS_OOB, "Pass Reception", True, {"gained": 7}),
        (RUN_NO_FUMBLE, "Rush", True, {"gained": 1}),
        (SHORT_PASS, "Pass Reception", True, {"gained": 4}),
        (SACK, "Sack", True, {"gained": -6}),
        (INCOMPLETE, "Pass Incompletion", True, {"gained": 0}),
        (INTERCEPTION_RETURN, "Pass Interception Return", True, {"next_offense": OPP}),
        (KICKOFF_RETURN, "Kickoff", False, {}),
    ],
    ids=[
        "run_out_of_bounds",
        "pass_out_of_bounds",
        "run_without_fumble_text",
        "short_pass_to_for",
        "sack",
        "incomplete_pass",
        "interception_return",
        "kickoff_return",
    ],
)
def test_fumble_row_is_scored_as_the_play_its_text_describes(
    ep, fg, text, play_type, eligible, situation
) -> None:
    out = _build(ep, fg, *_game(text, **situation))
    expected = _build(ep, fg, *_game(text, play_type, **situation))

    pd.testing.assert_frame_equal(out, expected)
    row = out.iloc[TARGET]
    assert np.isfinite(row["epa"])
    assert bool(row["epa_eligible"]) is eligible


def test_fourth_down_fumble_short_of_the_line_is_a_turnover_on_downs(ep, fg) -> None:
    situation = {"down": 4, "distance": 10, "gained": -7, "next_offense": OPP}

    out = _build(ep, fg, *_game(RUN_OOB, **situation))

    pd.testing.assert_frame_equal(
        out, _build(ep, fg, *_game(RUN_OOB, "Rush", **situation))
    )
    assert out.iloc[TARGET]["ep_after"] == -out.iloc[TARGET + 1]["ep_before"]
    assert out.iloc[TARGET]["epa"] < 0


def test_lost_fumble_is_relabelled_by_the_engine_and_has_negative_epa(ep, fg) -> None:
    out = _build(ep, fg, *_game(LOST_RUN, next_offense=OPP))
    # What the engine makes of the retyped row ("Rush").
    engine = score_v2_plays(
        *_game(LOST_RUN, "Rush", next_offense=OPP),
        season=SEASON,
        ep=ep,
        fg=fg,
        recovered_clock=None,
    )
    assert engine["play_type"].iloc[TARGET] == "Fumble Recovery (Opponent)"
    recovery = _build(
        ep, fg, *_game(LOST_RUN, "Fumble Recovery (Opponent)", next_offense=OPP)
    )

    np.testing.assert_array_equal(out["epa"], recovery["epa"])
    row = out.iloc[TARGET]
    assert bool(row["epa_eligible"])
    assert row["ep_after"] < 0 and row["epa"] < 0


@pytest.mark.parametrize("text", [KICK_ATTEMPT, STUB], ids=["kick_attempt", "stub"])
def test_row_that_is_no_play_keeps_its_companion_row_outside_the_sequence(
    ep, fg, text
) -> None:
    v2, plays = _game(text)

    out = _build(ep, fg, v2, plays)

    assert out["source_play_id"].tolist() == v2["source_play_id"].tolist()
    row = out.iloc[TARGET]
    assert row["epa_missing_reason"] == "not_a_play"
    assert not row["epa_eligible"]
    assert row[["ep_before", "ep_after", "epa"]].isna().all()
    assert row["ppa"] == v2["ppa"].iloc[TARGET]
    assert row["epa_model_version"] == ep.version
    # Every other play is valued as if the row had never been in the game.
    without = _build(ep, fg, v2.drop(index=TARGET), plays)
    pd.testing.assert_frame_equal(
        out.drop(index=TARGET).reset_index(drop=True), without
    )


@pytest.mark.parametrize("text", [RUN_OOB, STUB], ids=["retyped", "no_play"])
def test_caller_frames_are_not_modified(ep, fg, text) -> None:
    v2, plays = _game(text)
    v2_before, plays_before = v2.copy(), plays.copy()

    _build(ep, fg, v2, plays)

    pd.testing.assert_frame_equal(v2, v2_before)
    pd.testing.assert_frame_equal(plays, plays_before)


def test_season_without_the_label_is_identical_to_the_unruled_path(ep, fg) -> None:
    text_columns = ("source_play_id", "play_id", "drive_id", "play_type", "play_text")
    raw = pd.read_csv(
        REPO_ROOT / "tests/fixtures/epa/epa_sequences_input.csv",
        dtype={c: str for c in (*text_columns, "wallclock")},
        keep_default_na=False,
        na_values=[""],
    ).astype({"game_id": "int64"})
    raw = raw[raw["game_id"] == 401309648]  # regular season: no recovered clocks
    v2 = allplays_to_byplay(raw, nullable_ppa=True, play_identity="byplay_v2")
    plays = raw.drop(columns="source_play_id").assign(__capture_id="0" * 32)
    assert fumble_engine_types(plays).empty

    out = _build(ep, fg, v2, plays, season=2021)

    scored = score_v2_plays(v2, plays, season=2021, ep=ep, fg=fg, recovered_clock=None)
    pd.testing.assert_frame_equal(
        out, companion_from_scored(v2, scored, ep), check_exact=True
    )


def test_types_are_keyed_by_play_and_counted() -> None:
    plays = pd.DataFrame(
        {
            "season": SEASON,
            "game_id": 1,
            "play_id": [1, 2, 3, 4, 5],
            "play_type": ["Fumble", "Rush", "Fumble", "Fumble", "Fumble"],
            "play_text": [RUN_OOB.upper(), RUN_OOB, STUB, None, RUN_NO_FUMBLE],
        }
    )

    types = fumble_engine_types(plays)

    assert types.index.names == ["season", "game_id", "source_play_id"]
    assert types.to_dict() == {
        (SEASON, 1, "1"): "Rush",
        (SEASON, 1, "3"): None,
        (SEASON, 1, "4"): None,
        (SEASON, 1, "5"): "Rush",
    }
    assert fumble_rule_counts(types) == {"retyped": {"Rush": 2}, "no_play": 2}
