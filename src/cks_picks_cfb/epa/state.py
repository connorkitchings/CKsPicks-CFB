"""Pre-play and post-play game states for EPA, ported from cfbfastR's engine.

Port of the stages of ``.run_epa_wpa()`` (``R/pbp_epa_wpa_engine.R``) at cfbfastR commit
``cd679d31`` that feed ``.pbp_create_epa()``, restricted to the columns its EP and EPA read:

1. ``.goal_to_go_distance()`` (``R/pbp_adapters.R``), applied before the engine as
   ``cfbd_pbp_data_v2()`` does;
2. ``.pbp_ensure_play_order()`` (``R/pbp_play_order.R``);
3. ``penalty_detection()`` (``R/helper_pbp_penalty_detection.R``);
4. ``.pbp_add_play_counts()`` (``R/pbp_add_play_counts.R``);
5. ``.pbp_clean_pbp_dat()`` (``R/pbp_clean_pbp_dat.R``);
6. ``.pbp_clean_drive_dat()`` (``R/pbp_clean_drive_dat.R``);
7. ``.pbp_prep_epa_df_after()`` (``R/pbp_prep_epa_df_after.R``);
8. the ``*_end`` columns of ``.pbp_create_epa()`` (``R/pbp_create_epa.R``).

``clean_play_text()``, ``.penalty_enforcement()`` and ``add_yardage()`` write only columns
that no later stage up to ``.pbp_create_epa()`` reads (``cleaned_text``, ``penalty_*`` counts
and enforcement, ``yds_*``), so they are not ported; nor are the air-yards, player,
pass-direction, participant, attribution and player-id stages.

Every input row yields one output row. Missing inputs are never filled. Two cfbfastR fills
are not copied: ``new_TimeSecsRem`` is null (not 0) when the next play's clock is missing,
and ``pos_score_diff_start`` is null (not the post-play margin) when the previous play's
score or possession is missing. ``epa_missing_reason`` is set by the first matching rule:

1. ``overtime``: period above 4;
2. ``not_a_play``: a period marker, or down 0 (rows cfbfastR does not score);
3. ``unresolved_order``: flagged by ``cks_picks_cfb.data.play_order.flag_unresolved_plays``
   and not resolved by ``_resolve_ties`` (a missing period is never resolved);
4. ``missing_input:clock``: ``TimeSecsRem`` or ``new_TimeSecsRem`` is null;
5. ``missing_input:<field>``: a null ``play_text``, ``play_type``, ``down``, ``distance``,
   ``yards_to_goal``, ``yards_gained`` or ``offense``; ``missing_input:score`` for a null
   score or pre/post-play margin.

An incomplete post-play state is not a state-level reason: a scoring play's EP after is
fixed and needs none of it, so ``sequence_epa`` assigns ``unresolved_transition`` (or a
``missing_input`` reason) only when EPA is actually null.
"""

from __future__ import annotations

import re
from itertools import pairwise, permutations

import numpy as np
import pandas as pd

from cks_picks_cfb.data.play_order import (
    FLAG_COLUMN,
    flag_unresolved_plays,
    tie_groups,
)

# Play-type vectors, R/pbp_taxonomy.R (.pbp_play_types()).
KICKOFF = (
    "Kickoff",
    "Kickoff Return (Offense)",
    "Kickoff Return Touchdown",
    "Kickoff Touchdown",
    "Kickoff Team Fumble Recovery",
    "Kickoff Team Fumble Recovery Touchdown",
    "Kickoff (Safety)",
    "Penalty (Kickoff)",
)
TURNOVER = (
    "Blocked Field Goal",
    "Blocked Field Goal Touchdown",
    "Blocked Punt",
    "Blocked Punt Touchdown",
    "Field Goal Missed",
    "Missed Field Goal Return",
    "Missed Field Goal Return Touchdown",
    "Fumble Recovery (Opponent)",
    "Fumble Recovery (Opponent) Touchdown",
    "Fumble Return Touchdown",
    "Defensive 2pt Conversion",
    "Interception",
    "Interception Return",
    "Interception Return Touchdown",
    "Pass Interception",
    "Pass Interception Return",
    "Pass Interception Return Touchdown",
    "Kickoff Team Fumble Recovery",
    "Kickoff Team Fumble Recovery Touchdown",
    "Punt Touchdown",
    "Punt Return Touchdown",
    "Sack Touchdown",
    "Uncategorized Touchdown",
)
SCORES = (
    "Blocked Punt Touchdown",
    "Blocked Punt (Safety)",
    "Punt (Safety)",
    "Blocked Field Goal Touchdown",
    "Missed Field Goal Return Touchdown",
    "Fumble Recovery (Opponent) Touchdown",
    "Fumble Return Touchdown",
    "Interception Return Touchdown",
    "Pass Interception Return Touchdown",
    "Punt Touchdown",
    "Punt Return Touchdown",
    "Penalty (Safety)",
    "Punt Team Fumble Recovery Touchdown",
    "Sack Touchdown",
    "Uncategorized Touchdown",
    "Defensive 2pt Conversion",
    "Safety",
    "Kickoff Team Fumble Recovery Touchdown",
    "Kickoff (Safety)",
    "Passing Touchdown",
    "Rushing Touchdown",
    "Field Goal Good",
    "Pass Reception Touchdown",
    "Fumble Recovery (Own) Touchdown",
)
OFFENSE_SCORE = (
    "Passing Touchdown",
    "Rushing Touchdown",
    "Field Goal Good",
    "Pass Reception Touchdown",
    "Fumble Recovery (Own) Touchdown",
    "Punt Touchdown",
    "Punt Team Fumble Recovery Touchdown",
    "Kickoff Return Touchdown",
)
DEFENSE_SCORE = (
    "Blocked Punt Touchdown",
    "Blocked Field Goal Touchdown",
    "Missed Field Goal Return Touchdown",
    "Punt Return Touchdown",
    "Fumble Recovery (Opponent) Touchdown",
    "Fumble Return Touchdown",
    "Defensive 2pt Conversion",
    "Safety",
    "Kickoff (Safety)",
    "Blocked Punt (Safety)",
    "Punt (Safety)",
    "Penalty (Safety)",
    "Sack Touchdown",
    "Interception Return Touchdown",
    "Pass Interception Return Touchdown",
    "Uncategorized Touchdown",
    "Kickoff Touchdown",
    "Kickoff Team Fumble Recovery Touchdown",
)
NORMAL_PLAY = (
    "Rush",
    "Pass",
    "Pass Reception",
    "Pass Incompletion",
    "Pass Completion",
    "Sack",
    "Fumble Recovery (Own)",
)
PENALTY = ("Penalty", "Penalty (Kickoff)", "Penalty (Safety)")
INTERCEPTION = (
    "Interception",
    "Interception Return",
    "Interception Return Touchdown",
    "Pass Interception",
    "Pass Interception Return",
    "Pass Interception Return Touchdown",
)
PUNT = (
    "Blocked Punt",
    "Blocked Punt Touchdown",
    "Blocked Punt (Safety)",
    "Punt (Safety)",
    "Punt",
    "Punt Touchdown",
    "Punt Team Fumble Recovery",
    "Punt Team Fumble Recovery Touchdown",
    "Punt Return Touchdown",
)
TURNOVER_PLAY_TYPE = (
    "Blocked Field Goal",
    "Blocked Field Goal Touchdown",
    "Blocked Punt",
    "Blocked Punt Touchdown",
    "Punt",
    "Punt Touchdown",
    "Punt Return Touchdown",
    "Sack Touchdown",
    "Field Goal Missed",
    "Missed Field Goal Return",
    "Missed Field Goal Return Touchdown",
    "Fumble Recovery (Opponent)",
    "Fumble Recovery (Opponent) Touchdown",
    "Interception",
    "Interception Return",
    "Interception Return Touchdown",
    "Pass Interception Return",
    "Pass Interception Return Touchdown",
    "Uncategorized Touchdown",
)
MARKERS = ("End Period", "End of Half", "End of Game")
PERIOD_MARKERS = (*MARKERS, "End of Regulation")
_NON_PLAYS = (*MARKERS, "Penalty", "Penalty (Kickoff)", "Timeout")
_END_PERIOD_OR_HALF = ("End Period", "End of Half")
_FUMBLE_RECOVERIES = (
    "Fumble Recovery (Opponent)",
    "Fumble Recovery (Opponent) Touchdown",
    "Fumble Recovery (Own)",
    "Fumble Recovery (Own) Touchdown",
    "Fumble Return Touchdown",
)
# Upstream data patches keyed by provider ids (R/pbp_clean_pbp_dat.R:350-351, :312).
_YARDS_TO_GOAL_PATCHES = {"401112476101977728": 16.0, "401112476104999424": 36.0}
_PUNT_TD_FUMBLE_RETURN_GAME = "401112100"

_STRING_INPUTS = (
    "game_id",
    "source_play_id",
    "play_id",
    "drive_id",
    "offense",
    "home",
    "away",
    "play_type",
    "play_text",
)
_NUMERIC_INPUTS = (
    "period",
    "clock_minutes",
    "clock_seconds",
    "offense_score",
    "defense_score",
    "yardline",
    "yards_to_goal",
    "down",
    "distance",
    "yards_gained",
    "drive_number",
    "play_number",
)
# play_text first: cfbfastR nulls play_type and down when the text is missing.
_REQUIRED_INPUTS = (
    "play_text",
    "play_type",
    "down",
    "distance",
    "yards_to_goal",
    "yards_gained",
    "offense",
)
_KEYS = ("game_id", "source_play_id", "play_id")
_MAX_TIE_GROUP = 4
FLAG_COLUMNS = (
    "turnover",
    "turnover_vec",
    "downs_turnover",
    "change_of_pos_team",
    "end_of_half",
    "scoring_play",
    "kickoff_play",
    "kickoff_tb",
    "punt",
    "kickoff_safety",
)
OUTPUT_COLUMNS = (
    "game_id",
    "source_play_id",
    "play_order",
    "drive_id",
    "period",
    "play_type",
    "play_text",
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
    *FLAG_COLUMNS,
    "epa_missing_reason",
)


def build_states(plays: pd.DataFrame, season: int) -> pd.DataFrame:
    """One state row per input play, keyed by ``(game_id, source_play_id)``, in play order.

    ``plays`` holds ``byplay_v2`` rows joined one-to-one to Silver ``plays`` (the columns of
    ``tests/fixtures/epa/epa_sequences_input.csv``). Games are processed independently, as
    ``.run_epa_wpa_by_game()`` does.
    """
    missing = [c for c in (*_STRING_INPUTS, *_NUMERIC_INPUTS) if c not in plays.columns]
    if missing:
        raise ValueError(f"plays lack columns: {missing}")
    frame = _typed_inputs(plays)
    if frame[list(_KEYS)].isna().any().any():
        raise ValueError("game_id, source_play_id and play_id must be non-null")
    unresolved = flag_unresolved_plays(
        frame.rename(columns={"period": "quarter"})[
            ["game_id", "quarter", "drive_number", "play_number", "source_play_id"]
        ]
    )[FLAG_COLUMN]
    frame["unresolved_order"] = unresolved.astype(bool)
    games = [
        _game_states(game, season) for _, game in frame.groupby("game_id", sort=True)
    ]
    if not games:
        return pd.DataFrame(columns=list(OUTPUT_COLUMNS))
    return pd.concat(games, ignore_index=True)[list(OUTPUT_COLUMNS)]


def _game_states(game: pd.DataFrame, season: int) -> pd.DataFrame:
    d = game.copy()
    d["distance"] = _goal_to_go_distance(d)
    d["play_order"] = _play_order(d["play_id"])
    _resolve_ties(d)
    d = _penalty_detection(d)
    d = _add_play_counts(d.sort_values("play_order"))
    d = _clean_pbp_dat(d, season)
    d = _clean_drive_dat(d)
    d = _prep_epa_df_after(d.sort_values(["half", "play_order"]), season)
    d = _end_states(d.sort_values("play_order"))
    for name in FLAG_COLUMNS:
        # NA only where a required input is null, which the reason already records.
        d[name] = d[name].astype("Int64").fillna(0)
    d["epa_missing_reason"] = _missing_reason(d)
    return d


# --- R semantics helpers --------------------------------------------------------------


def _typed_inputs(plays: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=plays.index)
    for name in _STRING_INPUTS:
        out[name] = plays[name].astype("string")
    for name in _NUMERIC_INPUTS:
        out[name] = pd.to_numeric(plays[name], errors="coerce").astype("Float64")
    return out


def _series(value, like: pd.Series) -> pd.Series:
    if isinstance(value, pd.Series):
        return value
    return pd.Series(value, index=like.index, dtype=like.dtype)


def _ifelse(cond: pd.Series, yes, no) -> pd.Series:
    """R ``ifelse``: a missing condition yields a missing value."""
    cond = cond.astype("boolean")
    template = next((v for v in (no, yes) if isinstance(v, pd.Series)), None)
    if template is None:
        dtype = "string" if isinstance(yes, str) else "Float64"
        template = pd.Series(pd.NA, index=cond.index, dtype=dtype)
    no_s, yes_s = _series(no, template), _series(yes, template)
    return no_s.mask(cond.fillna(False), yes_s).mask(cond.isna())


def _case_when(index: pd.Index, *pairs) -> pd.Series:
    """dplyr ``case_when`` on numbers: first true condition wins, a missing one never does."""
    out = pd.Series(pd.NA, index=index, dtype="Float64")
    for cond, value in reversed(pairs):
        out = out.mask(cond.astype("boolean").fillna(False), value)
    return out


def _detect(text: pd.Series, pattern: str, ignore_case: bool = True) -> pd.Series:
    """stringr ``str_detect``: missing text gives a missing match."""
    flags = re.IGNORECASE if ignore_case else 0
    return text.str.contains(pattern, flags=flags, regex=True).astype("boolean")


def _has(text: pd.Series, pattern: str) -> pd.Series:
    """``str_detect(text, regex(pattern, ignore_case = TRUE)) & !is.na(text)``."""
    return _detect(text, pattern).fillna(False).astype(bool)


def _flag(cond: pd.Series) -> pd.Series:
    """``ifelse(cond, 1, 0)``."""
    return cond.astype("boolean").astype("Int64")


def _lead(values: pd.Series, by: pd.Series, n: int = 1) -> pd.Series:
    return values.groupby(by, dropna=False, sort=False).shift(-n)


# --- Stages -------------------------------------------------------------------------


def _goal_to_go_distance(d: pd.DataFrame) -> pd.Series:
    """``.goal_to_go_distance()`` (R/pbp_adapters.R:154): goal-to-go distance 0 -> yards to goal."""
    ytg = d["yards_to_goal"]
    g2g = (
        d["distance"].isin([0])
        & d["down"].isin([1, 2, 3, 4])
        & ytg.isin(range(1, 100))
        & (ytg <= 10).fillna(False)
    )
    return d["distance"].mask(g2g, ytg)


def _play_order(play_id: pd.Series) -> pd.Series:
    """``.pbp_ensure_play_order()`` (R/pbp_play_order.R): id order, compared as digit strings."""
    ranked = sorted(
        range(len(play_id)), key=lambda i: (len(play_id.iat[i]), play_id.iat[i])
    )
    order = pd.Series(0, index=play_id.index, dtype="int64")
    order.iloc[ranked] = range(1, len(play_id) + 1)
    return order


def _resolve_ties(d: pd.DataFrame) -> None:
    """Order tied plays by state chaining, in place; EPA contract Amendment 4.

    See ``docs/plans/2026-12-08/cfbfastr-epa-pilot.md``. A tie group (plays sharing period,
    drive and play number; ``play_order.tie_groups``) of at most ``_MAX_TIE_GROUP`` plays is
    resolved when exactly one permutation passes ``_links`` on every consecutive pair of
    [play before] + permutation + [play after]. The neighbors are the rows on either side of
    the group in ``play_order`` (every row of the game, scrimmage or not), and a neighbor
    absent at the game's edge is left out of the chain. The group must hold consecutive
    ``play_order`` slots, or it has no single before/after play and stays unresolved. A
    resolved group's plays take those slots in the chained order, which may differ from
    cfbfastR's play-id order, and lose ``unresolved_order``. ``play_order.py`` is unchanged.
    """
    keyed = d.rename(columns={"period": "quarter"})[
        ["game_id", "quarter", "drive_number", "play_number", "source_play_id"]
    ]
    labels = list(d["play_order"].sort_values().index)
    slot = {label: i for i, label in enumerate(labels)}
    for group in tie_groups(keyed):
        if len(group) > _MAX_TIE_GROUP:
            continue
        slots = sorted(slot[label] for label in group)
        if slots[-1] - slots[0] != len(slots) - 1:
            continue
        before = labels[max(slots[0] - 1, 0) : slots[0]]
        after = labels[slots[-1] + 1 : slots[-1] + 2]
        chained = [
            order
            for order in permutations(group)
            if all(
                _links(d.loc[prev], d.loc[nxt])
                for prev, nxt in pairwise([*before, *order, *after])
            )
        ]
        if len(chained) != 1:
            continue
        play_orders = sorted(d.loc[group, "play_order"])
        d.loc[list(chained[0]), "play_order"] = play_orders
        d.loc[group, "unresolved_order"] = False
        labels[slots[0] : slots[-1] + 1] = chained[0]


def _links(prev: pd.Series, nxt: pd.Series) -> bool:
    """Whether ``nxt`` can directly follow ``prev``: same offense, ``nxt`` starts where
    ``prev`` ended, and the clock does not run up.

    A null offense, yards to goal or yards gained fails the link. The clock is compared only
    when both plays have a clock and the same non-null period, since it resets each period.
    """
    needed = (
        prev["offense"],
        nxt["offense"],
        prev["yards_to_goal"],
        prev["yards_gained"],
        nxt["yards_to_goal"],
    )
    if any(pd.isna(v) for v in needed):
        return False
    if prev["offense"] != nxt["offense"]:
        return False
    if nxt["yards_to_goal"] != prev["yards_to_goal"] - prev["yards_gained"]:
        return False
    clocks = [p["clock_minutes"] * 60 + p["clock_seconds"] for p in (prev, nxt)]
    periods = (prev["period"], nxt["period"])
    if any(pd.isna(v) for v in (*clocks, *periods)) or periods[0] != periods[1]:
        return True
    return bool(clocks[1] <= clocks[0])


def _penalty_detection(d: pd.DataFrame) -> pd.DataFrame:
    """``penalty_detection()`` (R/helper_pbp_penalty_detection.R): flags read by the new state."""
    text, play_type = d["play_text"], d["play_type"]
    penalty = play_type.isin(["Penalty", "penalty"]) | _has(text, "penalty")
    d["penalty_declined"] = penalty & _has(text, "declined")
    d["penalty_offset"] = penalty & _has(text, "off-?setting")
    d["penalty_1st_conv"] = penalty & _has(text, "1st down")
    # Kickoff down adjustment: the API's down 5 on kickoffs.
    d["down"] = _ifelse(
        (d["down"] == 5) & _detect(play_type, "Kickoff", False), 1.0, d["down"]
    )
    d["play_type"] = _ifelse(
        (d["down"] == 5) & _detect(play_type, "Penalty", False),
        "Penalty (Kickoff)",
        play_type,
    )
    d["down"] = _ifelse(
        (d["down"] == 5) & _detect(d["play_type"], "Penalty", False), 1.0, d["down"]
    )
    d["down"] = _ifelse(
        (d["down"] == 5) & _detect(d["play_type"], "Timeout", False), 0.0, d["down"]
    )
    return d


def _add_play_counts(d: pd.DataFrame) -> pd.DataFrame:
    """``.pbp_add_play_counts()`` (R/pbp_add_play_counts.R); ``d`` is in play order."""
    text = d["play_text"]
    play_type = _ifelse(
        (d["play_type"] != "End of Half") & text.isin(["End of 2nd Quarter"]),
        "End of Half",
        d["play_type"],
    )
    play_type = _ifelse(
        (play_type != "End Period")
        & text.isin(["End of 3rd Quarter", "End of 1st Quarter"]),
        "End Period",
        play_type,
    )
    d["play_type"] = play_type
    first_play = (~play_type.isin(_NON_PLAYS)).astype(int).cumsum() == 1
    period = d["period"]
    half_minutes = _ifelse(
        period.isin([1, 3]), 15 + d["clock_minutes"], d["clock_minutes"]
    )
    d["TimeSecsRem"] = half_minutes * 60 + d["clock_seconds"]
    d["half"] = _ifelse(period <= 2, 1.0, 2.0)
    kickoff = play_type.isin(KICKOFF)
    offense, home, away = d["offense"], d["home"], d["away"]
    pos_team = _ifelse(
        (offense == home) & kickoff,
        away,
        _ifelse((offense == away) & kickoff, home, offense),
    )
    d["pos_team"] = pos_team
    d["pos_score_diff"] = d["offense_score"].where(~kickoff, d["defense_score"]) - d[
        "defense_score"
    ].where(~kickoff, d["offense_score"])
    lag_pos_team = _ifelse(first_play, pos_team, pos_team.shift(1))
    lag_margin = _ifelse(first_play, 0.0, d["pos_score_diff"].shift(1))
    margin_start = _ifelse(lag_pos_team == pos_team, lag_margin, -lag_margin)
    # cfbfastR falls back to the post-play margin wherever this is missing; only the
    # game's first row, which has no previous play, keeps that fallback here.
    opening = pd.Series(False, index=d.index)
    opening.iloc[0] = True
    d["pos_score_diff_start"] = margin_start.mask(
        margin_start.isna() & opening, d["pos_score_diff"]
    )
    d["lead_pos_team"], d["lead_pos_team2"] = pos_team.shift(-1), pos_team.shift(-2)
    d["lead_offense"], d["lead_offense2"] = offense.shift(-1), offense.shift(-2)

    # Half-grouped look-ahead, in (half, play_order) order.
    d = d.sort_values(["half", "play_order"], na_position="last")
    half, play_type = d["half"], d["play_type"]
    lead_secs, lead_secs2 = (
        _lead(d["TimeSecsRem"], half),
        _lead(d["TimeSecsRem"], half, 2),
    )
    exists = pd.Series(True, index=d.index, dtype="boolean")
    next_exists, next_exists2 = (
        _lead(exists, half).notna(),
        _lead(exists, half, 2).notna(),
    )
    d["end_of_half_counts"] = lead_secs.isna()
    half_end = play_type.isin(["End of Half", "End of Game"]) | d["end_of_half_counts"]
    end_period = play_type == "End Period"
    lead_ytg = _ifelse(half_end, 100.0, _lead(d["yards_to_goal"], half))
    lead_ytg = _ifelse(end_period, _lead(d["yards_to_goal"], half, 2), lead_ytg)
    lead_down2 = _lead(d["down"], half, 2)
    lead_down = _ifelse(half_end, 0.0, _lead(d["down"], half))
    lead_down = _ifelse(end_period, 0.0, lead_down)
    lead_distance, lead_distance2 = (
        _lead(d["distance"], half),
        _lead(d["distance"], half, 2),
    )
    lead_play_type = _lead(play_type, half)

    at_marker = play_type.isin(_END_PERIOD_OR_HALF)
    lead_missing = lead_play_type.isna()
    change_of_poss = _ifelse(
        (d["offense"] == d["lead_offense"]) & (~at_marker | lead_missing),
        0.0,
        _ifelse(
            (d["offense"] == d["lead_offense2"]) & (at_marker | lead_missing), 0.0, 1.0
        ),
    )
    d["change_of_poss"] = change_of_poss.fillna(0)
    lead_marker = lead_play_type.isin(_END_PERIOD_OR_HALF)
    change_of_pos_team = _ifelse(
        (d["pos_team"] == d["lead_pos_team"]) & (~lead_marker | lead_missing),
        0.0,
        _ifelse(
            (d["pos_team"] == d["lead_pos_team2"]) & (lead_marker | lead_missing),
            0.0,
            1.0,
        ),
    )
    d["change_of_pos_team"] = change_of_pos_team.fillna(0)

    # The play before an "End Period" marker reads its next state past the marker.
    over_marker = lead_play_type.isin(["End Period"]).astype(bool) & ~play_type.isin(
        MARKERS
    )
    d["lead_TimeSecsRem"] = lead_secs.mask(over_marker, lead_secs2)
    d["lead_clock_row_exists"] = next_exists.mask(over_marker, next_exists2)
    d["lead_yards_to_goal"] = lead_ytg.mask(
        over_marker, _lead(d["yards_to_goal"], half, 2)
    )
    d["lead_down"] = lead_down.mask(over_marker, lead_down2)
    d["lead_down2"] = lead_down2
    d["lead_distance"] = lead_distance.mask(over_marker, lead_distance2)
    d["lead_distance2"] = lead_distance2
    return d


def _clean_pbp_dat(d: pd.DataFrame, season: int) -> pd.DataFrame:
    """``.pbp_clean_pbp_dat()`` (R/pbp_clean_pbp_dat.R): play-type fixes and play flags."""
    text, pt = d["play_text"], d["play_type"]
    td_play = _has(text, "touchdown|for a TD")
    safety = _detect(text, "safety")
    fumble = _has(text, "fumble")
    kickoff = pt.isin(KICKOFF)
    d["kickoff_play"] = kickoff.astype(int)
    fair_catch_touchback = season >= 2018
    d["kickoff_tb"] = (
        (
            _has(text, "touchback")
            | (fair_catch_touchback & _has(text, "fair catch|fair caught"))
            | _has(text, "kickoff$")
        )
        & kickoff
    ).astype(int)
    kickoff_safety = (
        ~pt.isin(["Blocked Punt", "Penalty"]) & safety & _detect(text, "kickoff")
    ).astype("boolean")
    d["kickoff_safety"] = _flag(kickoff_safety)
    punt = pt.isin(PUNT)
    d["punt"] = punt.astype(int)
    punt_play = _has(text, "punt")
    punt_safety = (
        pt.isin(["Blocked Punt", "Punt"]) & safety & _detect(text, "punt")
    ).astype("boolean")
    penalty_safety = (pt.isin(["Penalty"]) & safety).astype("boolean")
    text_ok = text.notna()
    run_for = _has(text, "run for")
    sacked = _has(text, "sacked")
    cmp_inc_int = _has(text, "pass complete|pass incomplete|pass intercepted")
    cmp_inc = _has(text, "pass complete|pass incomplete")
    rush = (
        ((pt == "Rush") & text_ok)
        | (pt == "Rushing Touchdown")
        | ((pt == "Safety") & run_for)
        | (pt.isin(_FUMBLE_RECOVERIES) & run_for)
    )
    pass_ = (
        pt.isin(
            [
                "Pass Reception",
                "Pass Completion",
                "Passing Touchdown",
                "Sack",
                "Pass",
                "Interception",
                "Pass Interception Return",
                "Interception Return Touchdown",
                "Sack Touchdown",
            ]
        )
        | ((pt == "Pass Incompletion") & text_ok)
        | ((pt == "Safety") & (sacked | _has(text, "pass complete")))
        | ((pt == "Fumble Recovery (Own)") & (cmp_inc_int | sacked))
        | ((pt == "Fumble Recovery (Own) Touchdown") & cmp_inc_int)
        | ((pt == "Fumble Recovery (Opponent)") & (cmp_inc_int | sacked))
        | ((pt == "Fumble Recovery (Opponent) Touchdown") & cmp_inc)
        | ((pt == "Fumble Return Touchdown") & (cmp_inc | sacked))
    )
    rush, pass_ = rush.astype("boolean"), pass_.astype("boolean")
    poss_changed = d["change_of_poss"] == 1
    no_td = ~td_play

    pt = _ifelse(_detect(text, " coin toss "), "Coin Toss", pt)
    # Strip-sacks and fumbled rushes that change possession.
    pt = _ifelse(
        fumble
        & pass_
        & poss_changed
        & no_td
        & (d["down"] != 4)
        & ~pt.isin(DEFENSE_SCORE),
        "Fumble Recovery (Opponent)",
        pt,
    )
    pt = _ifelse(
        fumble & pass_ & poss_changed & td_play,
        "Fumble Recovery (Opponent) Touchdown",
        pt,
    )
    pt = _ifelse(
        fumble & rush & poss_changed & no_td & ~pt.isin(DEFENSE_SCORE),
        "Fumble Recovery (Opponent)",
        pt,
    )
    pt = _ifelse(
        fumble & rush & poss_changed & td_play,
        "Fumble Recovery (Opponent) Touchdown",
        pt,
    )
    # Touchdowns the play type does not name.
    td_check = ~_detect(pt, "Touchdown", False)
    pt = _ifelse(kickoff & fumble & td_play & td_check, pt + " Touchdown", pt)
    pt = _ifelse(punt_play & td_play & td_check, pt + " Touchdown", pt)
    pt = _ifelse(kickoff & ~fumble & td_play & td_check, "Kickoff Return Touchdown", pt)
    pt = _ifelse(td_play & rush & ~fumble & td_check, "Rushing Touchdown", pt)
    pt = _ifelse(
        td_play & pass_ & td_check & ~fumble & ~pt.isin(INTERCEPTION),
        "Passing Touchdown",
        pt,
    )
    pt = _ifelse(
        pass_
        & (pt == "Pass Reception")
        & (d["yards_gained"] == d["yards_to_goal"])
        & ~fumble
        & ~pt.isin(INTERCEPTION),
        "Passing Touchdown",
        pt,
    )
    pt = _ifelse(
        (pt == "Blocked Field Goal") & _detect(text, "for a TD"),
        "Blocked Field Goal Touchdown",
        pt,
    )
    for doubled in ("Punt", "Fumble Return", "Rushing", "Uncategorized"):
        pt = _ifelse(pt == f"{doubled} Touchdown Touchdown", f"{doubled} Touchdown", pt)
    pt = _ifelse(
        _has(text, "pass intercepted for a TD"), "Interception Return Touchdown", pt
    )
    pt = _ifelse(
        sacked & _has(text, "fumbled") & _has(text, "TD"),
        "Fumble Recovery (Opponent) Touchdown",
        pt,
    )
    # Generic pass plays.
    for pattern, label in (
        ("pass complete", "Pass Completion"),
        ("pass incomplete", "Pass Incompletion"),
        ("pass intercepted", "Pass Interception"),
        ("sacked", "Sack"),
    ):
        pt = _ifelse((pt == "Pass") & _detect(text, pattern), label, pt)
    pt = _ifelse(
        (pt == "Passing Touchdown") & _detect(text, "pass intercepted for a TD"),
        "Interception Return Touchdown",
        pt,
    )
    for label in ("Interception", "Pass Interception", "Pass Interception Return"):
        pt = _ifelse(pt == label, "Interception Return", pt)
    pt = _ifelse((pt == "Kickoff Touchdown") & ~fumble, "Kickoff Return Touchdown", pt)
    pt = _ifelse(
        pt.isin(["Kickoff", "Kickoff Return (Offense)"])
        & fumble
        & (d["change_of_pos_team"] == 1),
        "Kickoff Team Fumble Recovery",
        pt,
    )
    pt = _ifelse(
        (pt == "Punt Touchdown")
        & (~fumble | (d["game_id"] == _PUNT_TD_FUMBLE_RETURN_GAME)),
        "Punt Return Touchdown",
        pt,
    )
    pt = _ifelse(
        (pt == "Punt") & fumble & (d["change_of_poss"] == 0),
        "Punt Team Fumble Recovery",
        pt,
    )
    pt = _ifelse(pt == "Punt Touchdown", "Punt Team Fumble Recovery Touchdown", pt)
    pt = _ifelse(
        pt == "Kickoff Touchdown", "Kickoff Team Fumble Recovery Touchdown", pt
    )
    pt = _ifelse(
        (pt == "Fumble Return Touchdown") & (pass_ | rush),
        "Fumble Recovery (Opponent) Touchdown",
        pt,
    )
    # Safeties.
    pt = _ifelse(
        pt.isin(["Pass Reception", "Rush", "Rushing Touchdown"])
        & (pass_ | rush)
        & safety,
        "Safety",
        pt,
    )
    pt = _ifelse(kickoff_safety, "Kickoff (Safety)", pt)
    pt = _ifelse(punt_safety, pt + " (Safety)", pt)
    pt = _ifelse(penalty_safety, pt + " (Safety)", pt)
    d["play_type"] = pt

    d["turnover_vec"] = pt.isin(TURNOVER).astype(int)
    d["downs_turnover"] = _flag(
        pt.isin(NORMAL_PLAY)
        & (d["yards_gained"] < d["distance"])
        & (d["down"] == 4)
        & ~d["penalty_1st_conv"]
    )
    d["scoring_play"] = pt.isin(SCORES).astype(int)
    field_goal = _detect(pt, "Field Goal", False)
    fg_text = text.str.extract(
        r"(\d{0,2} Yd FG|\d{0,2} Yd Field|\d{0,2} Yard Field)", flags=re.IGNORECASE
    )[0]
    fg_yards = pd.to_numeric(
        fg_text.str.replace(
            r"yd FG|yd field|yard field", "", n=1, flags=re.IGNORECASE, regex=True
        )
        .str.strip()
        .replace("", pd.NA),
        errors="coerce",
    ).astype("Float64")
    ytg = _ifelse(
        field_goal.fillna(False) & fg_yards.notna(), fg_yards - 17, d["yards_to_goal"]
    )
    patches = d["play_id"].map(_YARDS_TO_GOAL_PATCHES).astype("Float64")
    d["yards_to_goal"] = ytg.mask(patches.notna(), patches)
    # Ungrouped look-ahead in (half, play_order) order.
    d["lead_play_type"], d["lead_play_type2"] = pt.shift(-1), pt.shift(-2)
    return d


def _clean_drive_dat(d: pd.DataFrame) -> pd.DataFrame:
    """``.pbp_clean_drive_dat()`` (R/pbp_clean_drive_dat.R:313-318): kickoffs are 1st and 10."""
    kickoff = _detect(d["play_type"], "Kickoff", False)
    d["down"] = _ifelse(kickoff, 1.0, d["down"])
    d["distance"] = _ifelse(kickoff, 10.0, d["distance"])
    return d


def _prep_epa_df_after(d: pd.DataFrame, season: int) -> pd.DataFrame:
    """``.pbp_prep_epa_df_after()`` (R/pbp_prep_epa_df_after.R): the post-play state."""
    pt = d["play_type"]
    scoring = pt.isin(OFFENSE_SCORE)
    d["turnover"] = (
        (
            (pt.isin(TURNOVER_PLAY_TYPE) | (d["change_of_pos_team"] == 1))
            & ~scoring
            & ~d["end_of_half_counts"]
            & (pt.isin(TURNOVER) | (d["downs_turnover"] == 1))
        )
        .fillna(False)
        .astype(int)
    )

    down, distance, ytg, gained = (
        d["down"],
        d["distance"],
        d["yards_to_goal"],
        d["yards_gained"],
    )
    lead_down, lead_down2 = d["lead_down"], d["lead_down2"]
    turnover = d["turnover"] == 1
    penalty = pt.isin(PENALTY)
    first, declined, offset = (
        d["penalty_1st_conv"],
        d["penalty_declined"],
        d["penalty_offset"],
    )
    plain_penalty = penalty & ~declined & ~offset & ~first
    declined_penalty = penalty & declined & ~first
    normal = pt.isin(NORMAL_PLAY)
    short, made = gained < distance, gained >= distance
    marker = pt.isin(MARKERS)
    uncategorized = pt.isin(["Uncategorized", "placeholder"])
    d["new_down"] = _case_when(
        d.index,
        (turnover, 1.0),
        (pt == "Timeout", down),
        (penalty & first, 1.0),
        (penalty & ~declined & offset & ~first, down),
        (declined_penalty & offset & short & (down <= 3), down + 1),
        (declined_penalty & offset & short & (down == 4), 1.0),
        (declined_penalty & offset & made, 1.0),
        (declined_penalty & ~offset & short & (down <= 3), down + 1),
        (declined_penalty & ~offset & short & (down == 4), 1.0),
        (declined_penalty & ~offset & made, 1.0),
        (plain_penalty & (lead_down != 0), lead_down),
        (plain_penalty & (lead_down == 0), lead_down2),
        (pt.isin(OFFENSE_SCORE), 1.0),
        (pt.isin(KICKOFF), 1.0),
        (pt.isin(DEFENSE_SCORE), 1.0),
        (normal & made, 1.0),
        (normal & short & (down <= 3), down + 1),
        (normal & short & (down == 4), 1.0),
        (uncategorized & (lead_down != 0), lead_down),
        (uncategorized & (lead_down == 0), lead_down2),
        (marker & lead_down.notna(), 0.0),
    )
    to_goal = ytg - gained
    lead_distance, lead_play_type = d["lead_distance"], d["lead_play_type"]
    has_lead_distance = lead_distance.notna()
    d["new_distance"] = _case_when(
        d.index,
        (turnover, 10.0),
        (penalty & offset, distance),
        (penalty & first, _ifelse((to_goal <= 10) & (to_goal >= 0), ytg, 10.0)),
        (
            penalty & ~declined & ~first & ~offset,
            _ifelse(made & (to_goal <= 10) & (to_goal >= 0), ytg, 10.0),
        ),
        (normal & made & (to_goal >= 10), 10.0),
        (normal & made & (to_goal <= 10), to_goal),
        (normal & short & (down <= 3), distance - gained),
        (normal & short & (down == 4) & (100 - to_goal >= 10), 10.0),
        (normal & short & (down == 4) & (100 - to_goal <= 10), 100 - ytg),
        (pt.isin(DEFENSE_SCORE), 10.0),
        (pt.isin(OFFENSE_SCORE), 10.0),
        (pt.isin(KICKOFF), 10.0),
        (has_lead_distance & lead_play_type.isin(["Kickoff"]), 10.0),
        (
            has_lead_distance
            & lead_play_type.isin(["Timeout"])
            & ~d["lead_play_type2"].isin(["Timeout"]),
            d["lead_distance2"],
        ),
        (
            has_lead_distance & ~lead_play_type.isin(["Kickoff", "Timeout", *MARKERS]),
            lead_distance,
        ),
    )
    lead_ytg = d["lead_yards_to_goal"]
    not_kickoff = d["kickoff_play"] == 0
    d["new_yardline"] = _case_when(
        d.index,
        ((d["downs_turnover"] == 1) & (d["punt"] == 0), 100 - ytg + gained),
        (penalty & offset & not_kickoff, ytg),
        (penalty & ~offset & not_kickoff, to_goal),
        (normal, to_goal),
        (pt.isin(OFFENSE_SCORE), 0.0),
        (pt.isin(DEFENSE_SCORE), 0.0),
        (pt.isin(KICKOFF), lead_ytg),
        (
            pt.isin(
                [
                    "Blocked Punt",
                    "Punt",
                    "Blocked Field Goal",
                    "Fumble Recovery (Opponent)",
                    "Field Goal Missed",
                    "Missed Field Goal Return",
                    "Fumble Recovery (Own)",
                    "Interception Return",
                    "Kickoff",
                    "Punt Team Fumble Recovery",
                ]
            ),
            lead_ytg,
        ),
        (pt.isin(TURNOVER), 100 - ytg + gained),
        (lead_ytg.notna(), lead_ytg),
    )
    # cfbfastR writes 0 whenever the next clock is absent; 0 is kept only when no play
    # follows in the half, and a next play with a missing clock leaves this null.
    no_next_play = ~d["lead_clock_row_exists"].astype(bool)
    d["new_TimeSecsRem"] = d["lead_TimeSecsRem"].mask(
        d["lead_TimeSecsRem"].isna() & no_next_play, 0.0
    )

    d = d.sort_values("play_order")
    kickoff, punt = d["kickoff_play"] == 1, d["punt"] == 1
    touchback_ytg = 75.0 if season >= 2012 else 80.0
    yardline = d["new_yardline"].mask(kickoff & (d["kickoff_tb"] == 1), touchback_ytg)
    yardline = yardline.mask(d["end_of_half_counts"], 100.0)
    behind_goal = yardline <= 0
    d["new_distance"] = _ifelse(behind_goal, d["lead_distance2"], d["new_distance"])
    d["new_yardline"] = _ifelse(behind_goal, d["lead_yards_to_goal"], yardline)
    d["new_down"] = d["new_down"].mask(punt | kickoff, 1.0)
    d["new_distance"] = d["new_distance"].mask(punt, 10.0)
    margin = d["pos_score_diff"]
    d["new_pos_score_diff_start"] = margin.where(d["change_of_pos_team"] == 0, -margin)
    return _end_of_half(d)


def _end_of_half(d: pd.DataFrame) -> pd.DataFrame:
    """End-of-half and spot repairs of ``.pbp_prep_epa_df_after()`` (lines 302-372), in play order."""
    pt = d["play_type"]
    real = d.loc[~pt.isin(PERIOD_MARKERS), ["half", "period"]]
    next_half, next_period = real["half"].shift(-1), real["period"].shift(-1)
    last_real = pd.Series(False, index=real.index)
    if len(real):
        last_real.iloc[-1] = True
    ends = (
        last_real
        | ((real["half"] == 1) & (next_half == 2)).fillna(False)
        | ((real["period"] == 4) & (next_period > 4)).fillna(False)
    )
    end_of_half = pd.Series(False, index=d.index)
    end_of_half.loc[real.index] = ends.astype(bool)
    d["end_of_half"] = end_of_half.astype(int)
    d.loc[end_of_half, ["new_yardline", "new_down", "new_distance"]] = [
        100.0,
        4.0,
        100.0,
    ]

    missed_kick = d["new_yardline"].isna() & pt.isin(
        ["Field Goal Missed", "Blocked Field Goal"]
    )
    d["new_yardline"] = d["new_yardline"].mask(
        missed_kick, 100 - (d["yards_to_goal"] - 9)
    )
    # Unusable spots take the next row's raw yard line or distance.
    following = np.minimum(np.arange(len(d)) + 1, len(d) - 1)
    unusable = (
        (d["new_yardline"].isna() | (d["new_yardline"] >= 100)).fillna(True).to_numpy()
    )
    d.loc[unusable, "new_yardline"] = d["yardline"].to_numpy()[following[unusable]]
    negative = (d["new_distance"] < 0).fillna(False).to_numpy()
    d.loc[negative, "new_distance"] = d["distance"].to_numpy()[following[negative]]
    at_zero = (d["new_yardline"] == 0).fillna(False)
    d.loc[at_zero, "new_yardline"] = 100.0
    d.loc[at_zero, "new_down"] = 1.0
    d["new_yardline"] = d["new_yardline"].mask(
        end_of_half & d["new_yardline"].isna(), 100.0
    )
    return d


def _end_states(d: pd.DataFrame) -> pd.DataFrame:
    """The ``*_end`` columns of ``.pbp_create_epa()`` (R/pbp_create_epa.R:31-80, 140-145).

    Set only on rows that reach both model frames: down above 0 in regulation and a
    post-play down above 0.
    """
    scored = ((d["down"] > 0) & (d["period"] <= 4) & (d["new_down"] > 0)).fillna(False)
    pairs = {
        "TimeSecsRem_end": "new_TimeSecsRem",
        "down_end": "new_down",
        "distance_end": "new_distance",
        "yards_to_goal_end": "new_yardline",
        "pos_score_diff_start_end": "new_pos_score_diff_start",
    }
    for end, new in pairs.items():
        d[end] = d[new].where(scored)
    return d


def _missing_reason(d: pd.DataFrame) -> pd.Series:
    """The first matching reason of the module docstring's precedence list, else null."""
    rules: list[tuple[pd.Series, str]] = [
        ((d["period"] > 4).fillna(False), "overtime"),
        (
            d["play_type"].isin(PERIOD_MARKERS) | (d["down"] == 0).fillna(False),
            "not_a_play",
        ),
        (d["unresolved_order"], "unresolved_order"),
        (d["TimeSecsRem"].isna() | d["new_TimeSecsRem"].isna(), "missing_input:clock"),
    ]
    rules += [(d[name].isna(), f"missing_input:{name}") for name in _REQUIRED_INPUTS]
    score_inputs = (
        "offense_score",
        "defense_score",
        "pos_score_diff_start",
        "new_pos_score_diff_start",
    )
    rules.append((d[list(score_inputs)].isna().any(axis=1), "missing_input:score"))
    reason = pd.Series(pd.NA, index=d.index, dtype="string")
    for cond, label in reversed(rules):
        reason = reason.mask(cond.astype(bool), label)
    return reason
