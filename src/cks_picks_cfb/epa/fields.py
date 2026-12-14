"""``byplay_epa_v1``: cfbfastR EPA carried next to PPA, keyed like ``byplay_v2``.

``build_byplay_epa`` produces the companion dataset, ``validate_byplay_epa`` checks it, and
``attach_epa_fields`` adds its six EPA columns to a ``byplay_v2`` frame without touching
anything else. EPA comes only from ``sequence_epa``; a play without EPA keeps a null and a
reason, never zero and never ``ppa``. ``build_byplay_epa`` alone applies the fumble coverage
policy (``fumble.py``).
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.data.play_identity import require_v2_byplay
from cks_picks_cfb.data.schema_contracts import (
    EPA_MISSING_REASONS,
    DatasetSchemaError,
    schema_for,
    validate_frame,
)
from cks_picks_cfb.epa.clock import CLOCK, CLOCK_PIN_PATH, apply_recovered_clock
from cks_picks_cfb.epa.fumble import fumble_engine_types
from cks_picks_cfb.epa.model import EPModel, FGModel
from cks_picks_cfb.epa.sequence import (
    AFTER_STATE,
    BEFORE_STATE,
    FLAG_COLUMNS,
    sequence_epa_trace,
)
from cks_picks_cfb.epa.state import build_states

__all__ = [
    "EPA_FIELDS",
    "EPA_MISSING_REASONS",
    "attach_epa_fields",
    "build_byplay_epa",
    "companion_from_scored",
    "score_v2_plays",
    "validate_byplay_epa",
]

KEYS = ["season", "game_id", "source_play_id"]
EPA_FIELDS = [
    "ep_before",
    "ep_after",
    "epa",
    "epa_eligible",
    "epa_missing_reason",
    "epa_model_version",
]
_FLOATS = ("ppa", "ep_before", "ep_after", "epa")
_ENGINE_STATE = ("period", "play_type", "play_text", *BEFORE_STATE, *AFTER_STATE)
_VERSION = r"cfbfastr-ep-\d+\.\d+\.\d+-[0-9a-f]{12}"


def validate_byplay_epa(frame: pd.DataFrame) -> None:
    """Raise ``DatasetSchemaError`` unless ``frame`` satisfies ``byplay_epa_v1``."""
    validate_frame(frame, schema_for("byplay_epa", "byplay_epa_v1"))
    if not pd.api.types.is_bool_dtype(frame["epa_eligible"]):
        raise DatasetSchemaError("byplay_epa.epa_eligible must have bool dtype")
    for column in _FLOATS:
        if not pd.api.types.is_float_dtype(frame[column]):
            raise DatasetSchemaError(f"byplay_epa.{column} must have float dtype")
    if not frame["epa_model_version"].astype(str).str.fullmatch(_VERSION).all():
        raise DatasetSchemaError(f"byplay_epa.epa_model_version must match {_VERSION}")
    if (frame["epa"].isna() != frame["epa_missing_reason"].notna()).any():
        raise DatasetSchemaError(
            "byplay_epa.epa must be null exactly when epa_missing_reason is set"
        )


def build_byplay_epa(
    v2: pd.DataFrame,
    plays: pd.DataFrame,
    *,
    season: int,
    ep: EPModel,
    fg: FGModel,
    recovered_clock: pd.DataFrame | None,
) -> pd.DataFrame:
    """Companion ``byplay_epa_v1`` rows for one season of ``byplay_v2``.

    ``v2`` must hold complete game sequences: the engine reads neighbouring plays
    (``sequence.py``), so pre-filtering to eligible plays would change EPA. ``plays`` is the
    season's Silver ``plays``. When ``season`` has a postseason capture in the clock-recovery
    pin, ``plays`` must carry ``__capture_id`` and ``recovered_clock`` (from
    ``load_recovered_clock``) must restore every clock of that capture; otherwise this raises.

    Silver ``Fumble`` rows are scored under the type their text describes. One that is no play
    stays out of the engine sequence and is returned unscored, ineligible, ``not_a_play``.
    """
    v2_in, plays_in, no_play = _apply_fumble_rule(v2, plays)
    scored = score_v2_plays(
        v2_in[~no_play],
        plays_in,
        season=season,
        ep=ep,
        fg=fg,
        recovered_clock=recovered_clock,
    )
    if no_play.any():
        skipped = v2_in.loc[no_play, KEYS].assign(epa_missing_reason="not_a_play")
        scored = pd.concat([scored, skipped], ignore_index=True)
    result = companion_from_scored(v2_in, scored, ep)
    result.loc[no_play.to_numpy(), "epa_eligible"] = False
    return result


def companion_from_scored(
    v2: pd.DataFrame, scored: pd.DataFrame, ep: EPModel
) -> pd.DataFrame:
    """``byplay_epa_v1`` rows from ``score_v2_plays`` output for the same ``v2`` rows."""
    out = v2[KEYS].merge(scored, on=KEYS, how="left", validate="one_to_one")
    result = pd.DataFrame(
        {
            **{c: v2[c].to_numpy() for c in KEYS},
            "ppa": v2["ppa"].astype("float64").to_numpy(),
            "ep_before": out["ep_before"].astype("float64").to_numpy(),
            "ep_after": out["ep_after"].astype("float64").to_numpy(),
            "epa": out["epa"].astype("float64").to_numpy(),
            "epa_eligible": scrimmage_play_mask(v2, keep_overtime=False).to_numpy(
                dtype=bool
            ),
            "epa_missing_reason": out["epa_missing_reason"]
            .astype(object)
            .where(out["epa_missing_reason"].notna(), None)
            .to_numpy(),
            "epa_model_version": ep.version,
        }
    )
    validate_byplay_epa(result)
    return result


def score_v2_plays(
    v2: pd.DataFrame,
    plays: pd.DataFrame,
    *,
    season: int,
    ep: EPModel,
    fg: FGModel,
    recovered_clock: pd.DataFrame | None,
) -> pd.DataFrame:
    """Engine output for one season of ``byplay_v2``, keyed by ``KEYS``.

    Runs the ``plays`` join, clock recovery and coverage guards, then ``build_states`` and
    ``sequence_epa_trace``. Besides the sequence columns it returns the engine flags
    (``scoring_play``, ``turnover``, ``turnover_vec``, ``downs_turnover``,
    ``change_of_pos_team``, ``end_of_half``, ``kickoff_safety``), the normalized before and
    after state (``TimeSecsRem``, ``down``, ``distance``, ``yards_to_goal``,
    ``pos_score_diff_start`` and their ``new_*`` counterparts), ``period``, ``play_type``,
    ``play_text`` and the trace columns ``ep_after_rule`` and ``ep_after_next_key``.
    Inputs are as for ``build_byplay_epa``.
    """
    require_v2_byplay(v2, consumer="score_v2_plays")
    if (v2["season"] != season).any():
        raise ValueError(f"v2 holds rows outside season {season}")
    joined = _join_plays(v2, plays)
    joined = _with_recovered_clock(joined, season, recovered_clock)

    states = build_states(joined, season)
    scored = sequence_epa_trace(states, ep, fg, season)
    if len(scored) != len(v2):
        raise ValueError(f"{len(scored)} play states for {len(v2)} v2 plays")
    extra = states[[*FLAG_COLUMNS, *_ENGINE_STATE]]
    return scored.join(extra).assign(
        game_id=scored["game_id"].astype("int64"), season=season
    )


def attach_epa_fields(
    byplay_v2: pd.DataFrame, epa_fields: pd.DataFrame
) -> pd.DataFrame:
    """``byplay_v2`` plus the six EPA columns, matched by key.

    Keeps every v2 column, value, dtype, index and row order. Both frames are validated, must
    hold the same keys and agree exactly on ``ppa``; a v2 frame that already has an EPA column
    is refused.
    """
    validate_frame(byplay_v2, schema_for("byplay", "byplay_v2"))
    validate_byplay_epa(epa_fields)
    if present := [c for c in EPA_FIELDS if c in byplay_v2]:
        raise ValueError(f"byplay_v2 already has EPA columns {present}")
    keys = pd.MultiIndex.from_frame(byplay_v2[KEYS])
    companion = epa_fields.set_index(KEYS)
    if len(companion) != len(keys) or not keys.isin(companion.index).all():
        raise ValueError("byplay_v2 and epa_fields hold different play keys")
    aligned = companion.reindex(keys)

    left = byplay_v2["ppa"].astype("float64").to_numpy()
    right = aligned["ppa"].to_numpy()
    if not ((left == right) | (np.isnan(left) & np.isnan(right))).all():
        raise ValueError("ppa differs between byplay_v2 and epa_fields")
    out = byplay_v2.copy()
    for column in EPA_FIELDS:
        out[column] = aligned[column].to_numpy()
    return out


def _apply_fumble_rule(
    v2: pd.DataFrame, plays: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Copies of ``v2`` and ``plays`` with ``Fumble`` rows retyped, and ``v2``'s no-play mask."""
    types = fumble_engine_types(plays)
    keys = pd.MultiIndex.from_frame(v2[KEYS])
    new = pd.Series(types.reindex(keys).to_numpy(), index=v2.index)
    no_play = new.isna() & keys.isin(types.index)
    v2_in = v2.assign(play_type=v2["play_type"].mask(new.notna(), new))
    plays_in = plays.copy()
    plays_in.loc[plays["play_type"] == "Fumble", "play_type"] = types.fillna(
        "Fumble"
    ).to_numpy()
    return v2_in, plays_in, no_play


def _join_plays(v2: pd.DataFrame, plays: pd.DataFrame) -> pd.DataFrame:
    """v2 keys joined one-to-one to Silver ``plays`` (``play_id`` is ``source_play_id``)."""
    if plays.duplicated(["season", "game_id", "play_id"]).any():
        raise ValueError("plays has duplicate (season, game_id, play_id) keys")
    joined = v2[KEYS].merge(
        plays.rename(columns={"play_id": "source_play_id"}).assign(
            play_id=plays["play_id"]
        ),
        on=KEYS,
        how="inner",
        validate="one_to_one",
    )
    if len(joined) != len(v2):
        raise ValueError(f"v2 to plays join matched {len(joined)} of {len(v2)} rows")
    return joined


def _with_recovered_clock(
    joined: pd.DataFrame, season: int, recovered: pd.DataFrame | None
) -> pd.DataFrame:
    """Apply recovered clocks, then require every pinned postseason-capture play to have one."""
    if recovered is not None and (recovered["season"] != season).any():
        raise ValueError(f"recovered_clock holds rows outside season {season}")
    if recovered is not None:
        joined = apply_recovered_clock(joined, recovered).drop(columns="clock_source")
    pin = json.loads(CLOCK_PIN_PATH.read_text())["seasons"].get(str(season))
    if pin is None:
        return joined
    if "__capture_id" not in joined:
        raise ValueError(f"plays needs __capture_id to find season {season} recoveries")
    affected = joined["__capture_id"] == pin["capture"]["capture_id"]
    if joined.loc[affected, CLOCK].isna().to_numpy().any():
        raise ValueError(
            f"postseason-capture plays in season {season} still lack a clock; "
            "pass the table from load_recovered_clock"
        )
    return joined
