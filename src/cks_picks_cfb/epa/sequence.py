"""Sequence EPA: cfbfastR ``.pbp_create_epa()`` over normalized play states.

Ports cfbfastR commit ``cd679d31`` ``R/pbp_create_epa.R``: ``.pbp_create_epa()``
(EP before and after each play, its kickoff, sign-flip, scoring and neighbour
rules, and EPA) and ``.pbp_epa_fg_probs()`` (the field-goal and extra-point
make/miss mixture), with play-type lists from ``.pbp_play_types()`` in
``R/pbp_taxonomy.R``. Only what affects ``*_before`` probabilities,
``fg_make_prob``, ``ep_before``, ``ep_after`` and ``epa`` is ported.

Required input columns (cfbfastR names), one row per play:

- keys and order: ``game_id``, ``source_play_id``, ``play_order``
- ``period``, ``play_type`` (cfbfastR-normalized), ``play_text``
- before state: ``TimeSecsRem``, ``down``, ``distance``, ``yards_to_goal``,
  ``pos_score_diff_start``
- after state: ``new_TimeSecsRem``, ``new_down``, ``new_distance``,
  ``new_yardline``, ``new_pos_score_diff_start``
- flags (0/1, never null): ``turnover``, ``turnover_vec``, ``downs_turnover``,
  ``change_of_pos_team``, ``end_of_half``, ``scoring_play``, ``kickoff_safety``

Optional: ``epa_missing_reason`` (a state-level reason; kept, and EPA null).

Missing data. cfbfastR scores a null clock through xgboost's missing-value
branch; here no null or non-finite value ever reaches a booster. A row gets
null EPA and the first applicable reason: its own ``epa_missing_reason``;
``overtime`` (period > 4, which cfbfastR drops); ``missing_input:down`` or
``not_a_play`` (down null or outside 1-4, which cfbfastR drops);
``missing_input:clock`` or ``missing_input:<column>`` for a null before-state
input; then, when EPA is still null, the same checks on the after state, and
``unresolved_transition`` when the neighbouring play it needed had no EP.
Timeouts get ``not_a_play`` where cfbfastR books EPA 0.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cks_picks_cfb.epa.model import CLASS_COLUMNS, EPModel, FGModel

KEY_COLUMNS = ("game_id", "source_play_id")
BEFORE_STATE = (
    "TimeSecsRem",
    "down",
    "distance",
    "yards_to_goal",
    "pos_score_diff_start",
)
AFTER_STATE = (
    "new_TimeSecsRem",
    "new_down",
    "new_distance",
    "new_yardline",
    "new_pos_score_diff_start",
)
FLAG_COLUMNS = (
    "turnover",
    "turnover_vec",
    "downs_turnover",
    "change_of_pos_team",
    "end_of_half",
    "scoring_play",
    "kickoff_safety",
)
REQUIRED_COLUMNS = (
    *KEY_COLUMNS,
    "play_order",
    "period",
    "play_type",
    "play_text",
    *BEFORE_STATE,
    *AFTER_STATE,
    *FLAG_COLUMNS,
)
PROB_COLUMNS = (
    "TD_before",
    "Opp_TD_before",
    "FG_before",
    "Opp_FG_before",
    "Safety_before",
    "Opp_Safety_before",
    "No_Score_before",
)
OUTPUT_COLUMNS = (
    *KEY_COLUMNS,
    *PROB_COLUMNS,
    "fg_make_prob",
    "ep_before",
    "ep_after",
    "epa",
    "epa_missing_reason",
)

# R/pbp_taxonomy.R .pbp_play_types()
KICKOFF = frozenset(
    {
        "Kickoff",
        "Kickoff Return (Offense)",
        "Kickoff Return Touchdown",
        "Kickoff Touchdown",
        "Kickoff Team Fumble Recovery",
        "Kickoff Team Fumble Recovery Touchdown",
        "Kickoff (Safety)",
        "Penalty (Kickoff)",
    }
)
KICKOFF_TEAM_RECOVERY = frozenset(
    {"Kickoff Team Fumble Recovery", "Kickoff Team Fumble Recovery Touchdown"}
)
PUNT = frozenset(
    {
        "Blocked Punt",
        "Blocked Punt Touchdown",
        "Blocked Punt (Safety)",
        "Punt (Safety)",
        "Punt",
        "Punt Touchdown",
        "Punt Team Fumble Recovery",
        "Punt Team Fumble Recovery Touchdown",
        "Punt Return Touchdown",
    }
)
TURNOVER_PLAY_TYPE = frozenset(
    {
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
    }
)
OFFENSE_SCORE = frozenset(
    {
        "Passing Touchdown",
        "Rushing Touchdown",
        "Field Goal Good",
        "Pass Reception Touchdown",
        "Fumble Recovery (Own) Touchdown",
        "Punt Touchdown",
        "Punt Team Fumble Recovery Touchdown",
        "Kickoff Return Touchdown",
    }
)
DEFENSE_SCORE = frozenset(
    {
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
    }
)
TEXT_SAFETY = frozenset({"Blocked Punt (Safety)", "Punt (Safety)", "Penalty (Safety)"})
SAFETY_EP_AFTER = TEXT_SAFETY | {
    "Defensive 2pt Conversion",
    "Safety",
    "Kickoff (Safety)",
}

# R/pbp_create_epa.R .pbp_epa_fg_probs(): average seconds a field-goal try takes.
FG_ATTEMPT_SECONDS = 5.065401
_PROB_FROM_CLASS = dict(zip(CLASS_COLUMNS, PROB_COLUMNS))
_INPUT_NAME = {"TimeSecsRem": "clock", "new_TimeSecsRem": "clock", "new_down": "down"}
_VALID_DOWNS = (1, 2, 3, 4)


def kickoff_touchback_yards_to_goal(season: int) -> int:
    """Touchback spot after a kickoff: the 25 from 2012, the 20 before (R/utils.R)."""
    return 75 if season >= 2012 else 80


TRACE_COLUMNS = ("ep_after_rule", "ep_after_next_key")
NEXT_PLAY_RULES = ("downs_turnover_next_play", "turnover_next_play")


def sequence_epa(
    states: pd.DataFrame, ep: EPModel, fg: FGModel, season: int
) -> pd.DataFrame:
    """Return EP before/after and EPA for each play state, in input row order.

    See the module docstring for the required columns and missing-data rules.
    """
    return _sequence_epa(states, ep, fg, season).loc[:, list(OUTPUT_COLUMNS)]


def sequence_epa_trace(
    states: pd.DataFrame, ep: EPModel, fg: FGModel, season: int
) -> pd.DataFrame:
    """``sequence_epa`` plus the rule behind each ``ep_after``.

    ``ep_after_rule`` is the last rule applied to the row's ``ep_after`` (null when
    ``ep_after`` is null): ``model_after_state``, ``model_after_state_sign_flipped``,
    ``fixed_offense_score`` (7), ``fixed_defense_score`` (-7), ``fixed_safety`` (-2),
    ``fixed_field_goal_good`` (3), ``downs_turnover_next_play`` and
    ``turnover_next_play`` (minus the next play's ``ep_before``), ``text_safety`` and
    ``kickoff_safety`` (-2), ``half_end`` (0). ``ep_after_next_key`` is the next play's
    ``source_play_id``, set only for the two ``*_next_play`` rules.
    """
    return _sequence_epa(states, ep, fg, season)


def _sequence_epa(
    states: pd.DataFrame, ep: EPModel, fg: FGModel, season: int
) -> pd.DataFrame:
    frame = _validated(states)
    period = frame["period"]
    down = frame["down"]
    play_type = frame["play_type"]

    # .pbp_create_epa(): only regulation rows with down > 0 enter the engine.
    in_engine = (period <= 4) & (down > 0)
    before_reason = _state_reason(frame, BEFORE_STATE, "down")
    before_reason = before_reason.mask(period > 4, "overtime")
    scored_before = in_engine & before_reason.isna()

    before = frame.loc[scored_before, list(BEFORE_STATE)]
    probs = _predict(ep, before, "TimeSecsRem", "pos_score_diff_start").rename(
        columns=_PROB_FROM_CLASS
    )
    probs = probs.reindex(frame.index)

    is_kick_try = play_type.str.contains("Field Goal|Extra Point", regex=True)
    fg_rows = in_engine & is_kick_try & frame["yards_to_goal"].notna()
    fg_make_prob = pd.Series(np.nan, index=frame.index)
    fg_make_prob[fg_rows] = fg.make_prob(frame.loc[fg_rows, "yards_to_goal"], season)
    mixed = fg_rows & scored_before
    probs.loc[mixed, list(PROB_COLUMNS)] = _fg_mixture(
        ep, frame.loc[mixed], fg_make_prob[mixed]
    )
    ep_before = (
        probs[list(PROB_COLUMNS)].mul(ep.class_points, axis=1).sum(axis=1, skipna=False)
    )

    kickoff = play_type.isin(KICKOFF)
    touchback = frame.loc[kickoff & scored_before, list(BEFORE_STATE)].assign(
        down=1, distance=10, yards_to_goal=kickoff_touchback_yards_to_goal(season)
    )
    ep_before[touchback.index] = _predict(
        ep, touchback, "TimeSecsRem", "pos_score_diff_start"
    )["ep"]
    ep_before[in_engine & (play_type == "Defensive 2pt Conversion")] = 0.0

    ep_after, rule = _ep_after(frame, ep, in_engine, kickoff)
    lead_ep_before = _lead_within_game(frame, ep_before, in_engine)
    next_key = _lead_within_game(frame, frame["source_play_id"], in_engine)
    play_text = frame["play_text"].fillna("")
    ep_after, rule = _set(
        ep_after, rule, frame["downs_turnover"] == 1, -lead_ep_before,
        "downs_turnover_next_play",
    )  # fmt: skip
    ep_after, rule = _set(
        ep_after, rule,
        play_type.isin(TEXT_SAFETY)
        & play_text.str.contains("safety", case=False, regex=False),
        -2.0, "text_safety",
    )  # fmt: skip
    ep_after, rule = _set(
        ep_after, rule, frame["kickoff_safety"] == 1, -2.0, "kickoff_safety"
    )
    ep_after, rule = _set(
        ep_after, rule, (frame["turnover_vec"] == 1) & ep_after.isna(),
        -lead_ep_before, "turnover_next_play",
    )  # fmt: skip

    # The half ends after a non-scoring play: the possession is worth nothing.
    half_over = (
        (frame["scoring_play"] == 0)
        & (frame["end_of_half"] == 1)
        & ~play_type.isin(OFFENSE_SCORE | DEFENSE_SCORE)
    )
    ep_after, rule = _set(ep_after, rule, half_over, 0.0, "half_end")
    rule = rule.where(ep_after.notna(), None)
    next_key = next_key.astype(object).where(rule.isin(NEXT_PLAY_RULES), None)
    epa = (ep_after - ep_before).mask(half_over, -ep_before)

    after_reason = _state_reason(frame, AFTER_STATE, "new_down").fillna(
        "unresolved_transition"
    )
    reason = frame["epa_missing_reason"].combine_first(before_reason)
    reason = reason.mask(reason.isna() & (play_type == "Timeout"), "not_a_play")
    reason = reason.mask(reason.isna() & epa.isna(), after_reason)
    epa = epa.mask(reason.notna())

    out = frame.loc[:, list(KEY_COLUMNS)].assign(
        **{c: probs[c] for c in PROB_COLUMNS},
        fg_make_prob=fg_make_prob,
        ep_before=ep_before,
        ep_after=ep_after,
        epa=epa,
        epa_missing_reason=reason,
        ep_after_rule=rule,
        ep_after_next_key=next_key,
    )
    return out.set_index(states.index)[[*OUTPUT_COLUMNS, *TRACE_COLUMNS]]


def _validated(states: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in REQUIRED_COLUMNS if c not in states.columns]
    if missing:
        raise ValueError(f"sequence_epa input lacks columns: {missing}")
    numeric = ["play_order", "period", *BEFORE_STATE, *AFTER_STATE, *FLAG_COLUMNS]
    frame = states.reset_index(drop=True)
    frame[numeric] = frame[numeric].apply(pd.to_numeric, errors="coerce")
    null_flags = [c for c in FLAG_COLUMNS if frame[c].isna().any()]
    if null_flags:
        raise ValueError(f"Flag columns must not be null: {null_flags}")
    if frame["period"].isna().any() or frame["play_order"].isna().any():
        raise ValueError("period and play_order must not be null")
    if "epa_missing_reason" not in frame.columns:
        frame["epa_missing_reason"] = None
    frame["epa_missing_reason"] = frame["epa_missing_reason"].astype(object)
    frame["play_type"] = frame["play_type"].astype(str)
    return frame


def _state_reason(frame: pd.DataFrame, columns: tuple[str, ...], down_column: str):
    """First reason a state cannot be scored: bad down, then the first null input."""
    reason = pd.Series(None, index=frame.index, dtype=object)
    for column in reversed(columns):
        name = _INPUT_NAME.get(column, column)
        reason = reason.mask(~np.isfinite(frame[column]), f"missing_input:{name}")
    down = frame[down_column]
    reason = reason.mask(down.notna() & ~down.isin(_VALID_DOWNS), "not_a_play")
    return reason.mask(down.isna(), "missing_input:down")


def _predict(
    ep: EPModel, states: pd.DataFrame, clock: str, score_diff: str
) -> pd.DataFrame:
    """Score cfbfastR-named states (``yards_to_goal`` and ``distance`` included)."""
    return ep.predict(
        states.rename(
            columns={clock: "seconds_left_in_half", score_diff: "pos_score_diff"}
        )
    )


def _fg_mixture(ep: EPModel, kicks: pd.DataFrame, make_prob: pd.Series) -> np.ndarray:
    """Port of ``.pbp_epa_fg_probs()``: make probability plus the missed-kick state.

    The missed kick gives the opponent the ball at ``100 - (yards_to_goal + 8)``,
    first and 10, ``FG_ATTEMPT_SECONDS`` later, score difference negated. Its
    probabilities are zero when that clock is at or below 0, so the kick is
    then worth only its make probability.
    """
    missed_clock = kicks["TimeSecsRem"] - FG_ATTEMPT_SECONDS
    missed = pd.DataFrame(
        {
            "seconds_left_in_half": missed_clock,
            "down": 1,
            "distance": 10,
            "yards_to_goal": 100 - (kicks["yards_to_goal"] + 8),
            "pos_score_diff": -kicks["pos_score_diff_start"],
        },
        index=kicks.index,
    )
    miss = ep.predict(missed)[list(CLASS_COLUMNS)]
    miss[missed_clock <= 0] = 0.0
    miss = miss.mul(1 - make_prob, axis=0)
    # The missed state is the opponent's ball, so each class swaps sides.
    return np.column_stack(
        [
            miss["p_opp_td"],
            miss["p_td"],
            make_prob + miss["p_opp_fg"],
            miss["p_fg"],
            miss["p_opp_safety"],
            miss["p_safety"],
            miss["p_no_score"],
        ]
    )


def _set(
    ep_after: pd.Series, rule: pd.Series, rows: pd.Series, value, name: str
) -> tuple[pd.Series, pd.Series]:
    """Apply one mask to ``ep_after`` and record its rule where it applied."""
    return ep_after.mask(rows, value), rule.mask(rows, name)


def _ep_after(
    frame: pd.DataFrame, ep: EPModel, in_engine: pd.Series, kickoff: pd.Series
) -> tuple[pd.Series, pd.Series]:
    """EP after the play from the next state, with cfbfastR's sign and scoring rules.

    Only rows with ``new_down > 0`` get a value, as in ``.pbp_create_epa()``;
    a fixed scoring value needs no model score, so it is set even when the
    after state has a null input.
    """
    play_type = frame["play_type"]
    after_rows = in_engine & (frame["new_down"] > 0)
    scored = after_rows & _state_reason(frame, AFTER_STATE, "new_down").isna()
    after = frame.loc[scored, list(AFTER_STATE)].rename(
        columns={
            "new_down": "down",
            "new_distance": "distance",
            "new_yardline": "yards_to_goal",
        }
    )
    ep_after = pd.Series(np.nan, index=frame.index)
    ep_after[scored] = _predict(
        ep, after, "new_TimeSecsRem", "new_pos_score_diff_start"
    )["ep"]
    rule = pd.Series(None, index=frame.index, dtype=object)
    rule[scored] = "model_after_state"

    # The next state belongs to the other team. Applied in R's order: a punt
    # flagged as a turnover is flipped twice.
    flips = [
        (frame["turnover"] == 1) & ~kickoff & play_type.isin(TURNOVER_PLAY_TYPE),
        play_type.isin(KICKOFF_TEAM_RECOVERY),
        play_type.isin(PUNT),
        kickoff
        & (frame["change_of_pos_team"] == 1)
        & ~play_type.isin(KICKOFF_TEAM_RECOVERY),
    ]
    for flip in flips:
        ep_after, rule = _set(
            ep_after, rule, after_rows & flip, -ep_after,
            "model_after_state_sign_flipped",
        )  # fmt: skip

    fixed = [
        (play_type.isin(OFFENSE_SCORE), 7.0, "fixed_offense_score"),
        (play_type.isin(DEFENSE_SCORE), -7.0, "fixed_defense_score"),
        (play_type.isin(SAFETY_EP_AFTER), -2.0, "fixed_safety"),
        (play_type == "Field Goal Good", 3.0, "fixed_field_goal_good"),
    ]
    for rows, value, name in fixed:
        ep_after, rule = _set(ep_after, rule, after_rows & rows, value, name)
    return ep_after, rule


def _lead_within_game(
    frame: pd.DataFrame, values: pd.Series, rows: pd.Series
) -> pd.Series:
    """Next engine row's value within the game, in ``play_order`` (dplyr::lead)."""
    engine = frame.loc[rows, ["game_id", "play_order"]].assign(value=values[rows])
    engine = engine.sort_values(["game_id", "play_order"], kind="stable")
    lead = engine.groupby("game_id", sort=False)["value"].shift(-1)
    return lead.reindex(frame.index)
