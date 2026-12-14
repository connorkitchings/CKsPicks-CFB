"""cfbfastR EPA pilot, Increment 5: staged coverage, identity and policy report (2021 only).

Contract: docs/plans/2026-12-08/cfbfastr-epa-pilot.md (Increment 5, Amendments 1-5).

    uv run python -m scripts.research.cfbfastr_epa_pilot --stage {fixtures,week5,regular-season}

Runs the engine (``score_v2_plays``) over complete v2 game sequences of one stage, writes the
``byplay_epa_v1`` companion, a deterministic report and a receipt stage under
``$CFB_LAB_LOCAL_ROOT/output/ratings-lab/v1/runs/epa-pilot-2021-<stage>-<sha12>/``. Stages run in
order fixtures, week5, regular-season; each opens its predecessor's receipt (derived from the
same input pins and code SHA) and refuses unless that receipt passed. Local lab storage only,
clean tree only, 2021 only. Run outputs are create-once.

The module is pure functions over DataFrames (checks, report) plus a thin IO layer
(``load_inputs``, ``execute_stage``, ``main``).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.epa.clock import CLOCK_PIN_PATH, load_recovered_clock
from cks_picks_cfb.epa.fields import companion_from_scored, score_v2_plays
from cks_picks_cfb.epa.model import PIN_PATH as MODEL_PIN_PATH
from cks_picks_cfb.epa.model import EPModel, FGModel
from cks_picks_cfb.epa.sequence import AFTER_STATE, BEFORE_STATE, NEXT_PLAY_RULES
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
)
from scripts.research import repeatable_signals as screen
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.epa import prepare_cfbfastr_fixture_inputs as prepare
from scripts.research.epa import preview_completion as preview
from scripts.research.epa.input_audit import EVIDENCE

SEASON = 2021
STAGES = ("fixtures", "week5", "regular-season")
PREDECESSOR = {"fixtures": None, "week5": "fixtures", "regular-season": "week5"}
STAGE_NAME = "epa-pilot"
STAGE_FILE = f"{STAGE_NAME}.json"
COMPANION_FILE, REPORT_JSON, REPORT_MD = (
    "byplay_epa.parquet",
    "report.json",
    "report.md",
)
RUNS = benchmarks.RUNS
FIXTURE_GAMES = prepare.SEQUENCE_GAMES
COLLISION_GAME = preview.COLLISION_GAME
KEPT_BY_V1 = "-217"
V2_ONLY_KEY = (COLLISION_GAME, "-218")
KEYS = ["season", "game_id", "source_play_id"]
SEQUENCE = preview.SEQUENCE
TOLERANCE = 1e-5
SMALL_SAMPLE = "small sample: descriptive only"
REPO_ROOT = benchmarks.ledger.REPO_ROOT
PREVIEW_COMPLETION = EVIDENCE / "preview-completion.json"
INVARIANCE_PROOF = (
    REPO_ROOT / "docs/plans/2026-10-08/repair-track-evidence/invariance-proof-v2.json"
)
FIXTURE_REFERENCES = (
    "tests/fixtures/epa/epa_clock_recovered_expected.csv",
    "tests/fixtures/epa/epa_sequences_expected.csv",
)
WEEK5_REFERENCE = "output/epa-r-reference/2021-week5"
MODULES = (
    "scripts/research/cfbfastr_epa_pilot.py",
    "src/cks_picks_cfb/epa/fields.py",
    "src/cks_picks_cfb/epa/sequence.py",
    "src/cks_picks_cfb/epa/state.py",
    "src/cks_picks_cfb/epa/clock.py",
    "src/cks_picks_cfb/epa/model.py",
)
POSSESSION = ["season", "game_id", "drive_id", "offense"]
TEAM_GAME = ["season", "game_id", "offense"]
FOUR_WAY = ("both", "ppa_only", "epa_only", "neither")
DISTANCE_ORDER = ["1-3", "4-6", "7-10", "11+", "unknown"]
CLOCK_ORDER = [
    f"Q{q} {b}" for q in (1, 2, 3, 4) for b in (">=10", "5-10", "2-5", "<2")
] + ["unknown"]
TURNOVER_ORDER = ["interception", "fumble", "turnover_on_downs", "none"]
POLICIES = {
    "exclude_incomplete_possessions": "(a) exclude incomplete possessions",
    "exclude_incomplete_team_games": "(b) exclude incomplete team-games",
    "all_available": "(c) all available eligible plays (reference)",
}
V2_COLUMNS = [
    "week",
    "drive_id",
    "drive_number",
    "play_number",
    "offense",
    "defense",
    "quarter",
    "down",
    "field_position_bin",
    "close_game",
    "garbage",
    "scoring",
    "turnover",
    "interception_turnover",
    "fumble_turnover",
    "play_type",
    "play_text",
    "ppa",
    "ppa_missing_reason",
]
COMPANION_COLUMNS = [
    "ep_before",
    "ep_after",
    "epa",
    "epa_eligible",
    "epa_missing_reason",
]
_ENGINE_FLAGS = {
    "scoring_play": "e_scoring_play",
    "turnover": "e_turnover",
    "turnover_vec": "e_turnover_vec",
    "downs_turnover": "e_downs_turnover",
    "change_of_pos_team": "e_change_of_pos_team",
    "end_of_half": "e_end_of_half",
}
_ENGINE_STATE = {
    "period": "n_period",
    **{c: f"n_{c}" for c in (*BEFORE_STATE, *AFTER_STATE)},
}
ENGINE_COLUMNS = {
    **_ENGINE_FLAGS,
    **_ENGINE_STATE,
    "ep_after_rule": "ep_after_rule",
    "ep_after_next_key": "ep_after_next_key",
}


class PilotError(RuntimeError):
    """A refusal: the run must not write (or must not proceed past the gate)."""


@dataclass
class Inputs:
    """Everything a stage reads, already verified; tests build this from fixtures."""

    v2: pd.DataFrame
    plays: pd.DataFrame
    v1: pd.DataFrame
    clock: pd.DataFrame
    ep: EPModel
    fg: FGModel
    collision: dict
    proof: dict
    postseason_capture_id: str
    pins: dict
    r_pins: dict[str, dict]
    r_reference: pd.DataFrame | None = None
    conferences: pd.DataFrame | None = field(default=None, repr=False)


# ------------------------------------------------------------------ identity and gate
def stage_pins(stage: str, inputs: Inputs) -> dict:
    """The input pins that define ``stage``'s identity: common pins plus its R reference."""
    if stage not in inputs.r_pins:
        raise PilotError(f"No R reference pin loaded for stage {stage}")
    return {**inputs.pins, "r_reference": inputs.r_pins[stage]}


def stage_identity(
    stage: str, pins: dict, code_sha: str, predecessor_sha256: str | None
) -> str:
    body = {
        "stage": stage,
        "season": SEASON,
        "pins": pins,
        "code_sha": code_sha,
        "predecessor_stage_sha256": predecessor_sha256,
    }
    digest = hashlib.sha256(canonical_json(screen._json(body))).hexdigest()[:12]
    return f"epa-pilot-{SEASON}-{stage}-{digest}"


def stage_key(identity: str) -> str:
    return f"{RUNS}/{identity}/{STAGE_FILE}"


def require_predecessor(
    storage: ResearchStorage, stage: str, inputs: Inputs, code_sha: str
) -> str | None:
    """Stage JSON SHA-256 of the passed predecessor chain, or raise.

    The predecessor's identity is derived from this run's input pins and code SHA, so a passed
    receipt from other code or other inputs cannot satisfy the gate. ``stage_at`` verifies the
    receipt's child checksums (a checksum failure propagates).
    """
    predecessor = PREDECESSOR[stage]
    if predecessor is None:
        return None
    earlier = require_predecessor(storage, predecessor, inputs, code_sha)
    identity = stage_identity(
        predecessor, stage_pins(predecessor, inputs), code_sha, earlier
    )
    try:
        ref, payload = storage.stage_at(stage_key(identity))
    except FileNotFoundError:
        raise PilotError(
            f"Predecessor stage {predecessor} ({identity}) not found for this code and "
            f"input pins; run --stage {predecessor} first"
        ) from None
    meta = payload.get("metadata", {})
    if payload.get("identity") != identity or meta.get("stage") != predecessor:
        raise PilotError(f"Predecessor receipt {identity} does not describe itself")
    if meta.get("passed") is not True:
        raise PilotError(f"Predecessor stage {predecessor} ({identity}) did not pass")
    return ref.sha256


# ------------------------------------------------------------------ game selection
def postseason_games(plays: pd.DataFrame, capture_id: str, clock: pd.DataFrame) -> set:
    """Games of the postseason capture; must equal the recovered-clock table's games."""
    captured = set(
        plays.loc[plays["__capture_id"] == capture_id, "game_id"].astype("int64")
    )
    if captured != set(clock["game_id"].astype("int64")):
        raise PilotError("Postseason capture games differ from the recovered clocks")
    return captured


def stage_games(stage: str, v2: pd.DataFrame, postseason: set) -> list[int]:
    """Games of a stage. Postseason is the capture relationship, never ``week`` alone."""
    games = v2[["game_id", "week"]].astype({"game_id": "int64"})
    if stage == "fixtures":
        missing = set(FIXTURE_GAMES) - set(games["game_id"])
        if missing:
            raise PilotError(f"Fixture games missing from v2: {sorted(missing)}")
        return sorted(FIXTURE_GAMES)
    regular = games[~games["game_id"].isin(postseason)]
    if stage == "week5":
        regular = regular[regular["week"] == 5]
    elif stage != "regular-season":
        raise PilotError(f"Unknown stage {stage}")
    return sorted(int(g) for g in regular["game_id"].unique())


# ------------------------------------------------------------------ hard checks
def _same(left: pd.Series, right: pd.Series) -> np.ndarray:
    a, b = left.to_numpy(dtype="float64"), right.to_numpy(dtype="float64")
    return (a == b) | (np.isnan(a) & np.isnan(b))


def _normalized(frame: pd.DataFrame) -> pd.DataFrame:
    """Copy with int ``season``/``game_id`` and text ``source_play_id``."""
    out = frame.copy()
    out["season"] = out["season"].astype("int64")
    out["game_id"] = out["game_id"].astype("int64")
    out["source_play_id"] = out["source_play_id"].astype(str)
    return out


def _frame_keys(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "season": frame["season"].astype("int64").to_numpy(),
            "game_id": frame["game_id"].astype("int64").to_numpy(),
            "source_play_id": frame["source_play_id"].astype(str).to_numpy(),
        }
    )


def companion_keys_check(companion: pd.DataFrame, v2: pd.DataFrame) -> dict:
    """Companion key set and row count equal the stage's v2 subset exactly."""
    left, right = _frame_keys(companion), _frame_keys(v2)
    merged = left.merge(right, on=KEYS, how="outer", indicator=True)
    side = merged["_merge"]
    out = {
        "companion_rows": len(left),
        "v2_rows": len(right),
        "companion_only_keys": int((side == "left_only").sum()),
        "v2_only_keys": int((side == "right_only").sum()),
        "duplicate_keys": int(left.duplicated().sum() + right.duplicated().sum()),
    }
    out["passed"] = (
        out["companion_rows"] == out["v2_rows"]
        and not out["companion_only_keys"]
        and not out["v2_only_keys"]
        and not out["duplicate_keys"]
    )
    return out


def _stage_rows(frame: pd.DataFrame, games: list[int]) -> pd.DataFrame:
    return frame[frame["game_id"].astype("int64").isin(games)]


def _on_sequence(frame: pd.DataFrame, game: int, drive: int, play: int) -> pd.Series:
    return (
        frame["game_id"].astype("int64").eq(game)
        & frame["drive_number"].astype("int64").eq(drive)
        & frame["play_number"].astype("int64").eq(play)
    )


def identity_check(
    v1: pd.DataFrame,
    v2: pd.DataFrame,
    games: list[int],
    collision: dict,
    proof: dict | None = None,
) -> dict:
    """v1 against v2 on the stage's games, by (season, game, drive, play) sequence.

    Outside the one collided sequence every row and cell must match, with no v2-only row. The
    collision game's collided sequence is compared separately: v2 holds both provider IDs, v1
    keeps ``-217``, and the single v2-only row is ``(401310699, -218)``. ``proof`` (the October
    invariance figures for 2021 byplay) is cross-checked when given.
    """
    v1s, v2s = _stage_rows(v1, games), _stage_rows(v2, games)
    in_collision = int(collision["game_id"]) in games
    mask1 = pd.Series(False, index=v1s.index)
    mask2 = pd.Series(False, index=v2s.index)
    if in_collision:
        args = (
            int(collision["game_id"]),
            int(collision["drive_number"]),
            int(collision["play_number"]),
        )
        mask1, mask2 = _on_sequence(v1s, *args), _on_sequence(v2s, *args)
    shared = [c for c in v1s.columns if c in v2s.columns]
    outside = preview.frame_differences(
        v1s.loc[~mask1, shared], v2s.loc[~mask2, shared], SEQUENCE
    )
    out: dict = {
        "games": len(games),
        "rows": [len(v1s), len(v2s)],
        "outside_collision": {
            "equal": bool(outside["equal"]),
            "v1_only_rows": outside["only_left_rows"]["count"],
            "v2_only_rows": outside["only_right_rows"]["count"],
            "differing_cells": outside["differing_cells"],
            "duplicate_keys": outside["duplicate_keys"],
            "dtype_differences": outside["dtype_differences"],
            "v1_only_sample": outside["only_left_rows"]["sample"],
            "v2_only_sample": outside["only_right_rows"]["sample"],
        },
    }
    collided_ok = True
    v2_only = outside["only_right_rows"]["count"]
    if in_collision:
        resolution = preview.resolve_collision(v1s, v2s, collision)
        ids = {str(i) for i in collision["provider_play_ids"]}
        v2_ids = set(v2s.loc[mask2, "source_play_id"].astype(str))
        collided_ok = (
            v2_ids == ids
            and int(mask1.sum()) == 1
            and resolution["retained_by_v1"] == KEPT_BY_V1
            and resolution["dropped_by_v1"] == [V2_ONLY_KEY[1]]
        )
        v2_only += len(v2_ids - {str(resolution["retained_by_v1"])})
        out["collision"] = {
            "passed": bool(collided_ok),
            "sequence": [args[1], args[2]],
            "v1_rows": int(mask1.sum()),
            "v2_provider_ids": sorted(v2_ids),
            "resolution": resolution,
        }
    expected_v2_only = 1 if in_collision else 0
    out["v2_only_rows"] = int(v2_only)
    out["expected_v2_only_rows"] = expected_v2_only
    out["row_difference_ok"] = len(v2s) - len(v1s) == expected_v2_only
    passed = (
        bool(outside["equal"])
        and collided_ok
        and v2_only == expected_v2_only
        and out["row_difference_ok"]
    )
    if proof is not None:
        outside_proof = proof["outside_collision"]
        out["invariance_proof"] = {
            "rows_only_v2": [int(v2_only), int(proof["rows_only_v2"])],
            "outside_collision_rows_only_v2": [
                out["outside_collision"]["v2_only_rows"],
                int(outside_proof["rows_only_v2"]),
            ],
            "outside_collision_rows_only_v1": [
                out["outside_collision"]["v1_only_rows"],
                int(outside_proof["rows_only_v1"]),
            ],
        }
        passed = passed and all(a == b for a, b in out["invariance_proof"].values())
    out["passed"] = bool(passed)
    return out


def _dropped_ids(v1s: pd.DataFrame, v2s: pd.DataFrame, collision: dict) -> set:
    game = int(collision["game_id"])
    if game not in set(v2s["game_id"].astype("int64")):
        return set()
    resolution = preview.resolve_collision(v1s, v2s, collision)
    return {(game, i) for i in resolution["dropped_by_v1"] or []}


def ppa_check(
    companion: pd.DataFrame,
    v2: pd.DataFrame,
    v1: pd.DataFrame,
    games: list[int],
    collision: dict,
) -> dict:
    """Companion ``ppa`` equals v2 by key and v1 on every mapped sequence row, nulls included."""
    v1s, v2s = _stage_rows(v1, games), _stage_rows(v2, games)
    comp = _frame_keys(companion).assign(
        ppa=companion["ppa"].astype("float64").to_numpy()
    )
    ref = _frame_keys(v2s).assign(ppa=v2s["ppa"].astype("float64").to_numpy())
    merged = comp.merge(
        ref, on=KEYS, how="outer", suffixes=("_companion", "_v2"), indicator=True
    )
    paired = merged[merged["_merge"] == "both"]
    vs_v2 = int((~_same(paired["ppa_companion"], paired["ppa_v2"])).sum())
    unmatched = int((merged["_merge"] != "both").sum())

    dropped = _dropped_ids(v1s, v2s, collision)
    keep = np.array(
        [
            (int(g), str(s)) not in dropped
            for g, s in zip(v2s["game_id"], v2s["source_play_id"])
        ],
        dtype=bool,
    )
    rows = v2s[keep]
    mapped = _frame_keys(rows).assign(
        drive_number=rows["drive_number"].astype("int64").to_numpy(),
        play_number=rows["play_number"].astype("int64").to_numpy(),
    )
    mapped = mapped.merge(
        comp.rename(columns={"ppa": "ppa_companion"}),
        on=KEYS,
        how="left",
        validate="one_to_one",
    )
    mapped_v1 = pd.DataFrame(
        {
            **{c: v1s[c].astype("int64").to_numpy() for c in SEQUENCE},
            "ppa_v1": v1s["ppa"].astype("float64").to_numpy(),
        }
    )
    out = {
        "rows_compared_with_v2": len(paired),
        "mismatches_vs_v2": vs_v2,
        "keys_unmatched_to_v2": unmatched,
        "collision_rows_not_mapped": sorted(f"{g}:{s}" for g, s in dropped),
    }
    try:
        joined = mapped.merge(
            mapped_v1, on=SEQUENCE, how="outer", indicator=True, validate="one_to_one"
        )
    except pd.errors.MergeError:
        out["sequence_not_unique"] = True
        out["passed"] = False
        return out
    both = joined[joined["_merge"] == "both"]
    out["rows_compared_with_v1"] = len(both)
    out["mismatches_vs_v1"] = int((~_same(both["ppa_companion"], both["ppa_v1"])).sum())
    out["v1_rows_without_mapped_v2_row"] = int((joined["_merge"] == "right_only").sum())
    out["passed"] = not (
        vs_v2
        or unmatched
        or out["mismatches_vs_v1"]
        or out["v1_rows_without_mapped_v2_row"]
    )
    return out


def _reference_keys(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "game_id": frame["game_id"].astype("int64").to_numpy(),
            "source_play_id": frame["source_play_id"].astype(str).to_numpy(),
        }
    )


def r_parity_check(reference: pd.DataFrame, companion: pd.DataFrame) -> dict:
    """cfbfastR reference against the companion: exact key set, null masks and 1e-5 values.

    No allow-list: a key missing from either side, a differing null mask or a value off by
    more than 1e-5 fails.
    """
    reference = reference.rename(columns={"EPA": "epa"})
    columns = ["ep_before", "ep_after", "epa"]
    left = _reference_keys(reference).assign(
        **{c: reference[c].astype("float64").to_numpy() for c in columns}
    )
    keys = _reference_keys(companion)
    right = keys.assign(
        **{c: companion[c].astype("float64").to_numpy() for c in columns}
    )
    out: dict = {
        "reference_rows": len(left),
        "companion_rows": len(right),
        "duplicate_keys": int(
            left.duplicated(["game_id", "source_play_id"]).sum()
            + right.duplicated(["game_id", "source_play_id"]).sum()
        ),
    }
    merged = left.merge(
        right,
        on=["game_id", "source_play_id"],
        how="outer",
        suffixes=("_r", "_py"),
        indicator=True,
    )
    side = merged["_merge"]
    out["reference_only_keys"] = _sample(merged.loc[side == "left_only"])
    out["companion_only_keys"] = _sample(merged.loc[side == "right_only"])
    both = merged.loc[side == "both"]
    per_column = {}
    for column in columns:
        r, py = both[f"{column}_r"], both[f"{column}_py"]
        mask_diff = r.isna().to_numpy() != py.isna().to_numpy()
        present = r.notna().to_numpy() & py.notna().to_numpy()
        gap = np.abs(r.to_numpy() - py.to_numpy())
        value_diff = present & (gap > TOLERANCE)
        per_column[column] = {
            "null_mask_differences": int(mask_diff.sum()),
            "value_differences_over_tolerance": int(value_diff.sum()),
            "max_abs_difference": float(np.nanmax(gap[present]))
            if present.any()
            else 0.0,
            "sample": both.loc[mask_diff | value_diff, ["game_id", "source_play_id"]]
            .head(10)
            .values.tolist(),
        }
    out["columns"] = per_column
    out["tolerance"] = TOLERANCE
    out["passed"] = bool(
        not out["duplicate_keys"]
        and out["reference_only_keys"]["count"] == 0
        and out["companion_only_keys"]["count"] == 0
        and all(
            c["null_mask_differences"] == 0
            and c["value_differences_over_tolerance"] == 0
            for c in per_column.values()
        )
    )
    return out


def _sample(rows: pd.DataFrame) -> dict:
    return {
        "count": len(rows),
        "sample": rows[["game_id", "source_play_id"]].head(10).values.tolist(),
    }


# ------------------------------------------------------------------ analysis frame
def analysis_frame(
    v2: pd.DataFrame,
    companion: pd.DataFrame,
    scored: pd.DataFrame,
    conferences: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One row per stage play: v2 context, companion EPA fields, engine state and flags."""
    base = _normalized(v2[[*KEYS, *V2_COLUMNS]])
    comp = _normalized(companion[[*KEYS, *COMPANION_COLUMNS]])
    engine = _normalized(scored[[*KEYS, *ENGINE_COLUMNS]]).rename(
        columns=ENGINE_COLUMNS
    )
    out = base.merge(comp, on=KEYS, validate="one_to_one").merge(
        engine, on=KEYS, validate="one_to_one"
    )
    if conferences is not None:
        conf = _normalized(conferences[[*KEYS, "offense_conference"]])
        out = out.merge(conf, on=KEYS, how="left", validate="one_to_one")
    else:
        out["offense_conference"] = None
    out["offense_conference"] = (
        out["offense_conference"]
        .astype(object)
        .where(out["offense_conference"].notna(), "unknown")
    )
    out["epa_eligible"] = out["epa_eligible"].astype(bool)
    return out


def _flag(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0).eq(1)


def _text(series: pd.Series, missing: str = "unknown") -> pd.Series:
    return series.astype(object).where(series.notna(), missing).astype(str)


def _reason(series: pd.Series) -> pd.Series:
    """Missing-reason text where null and the empty string both mean ``none``."""
    text = series.astype(object)
    return text.where(text.notna() & (text != ""), "none").astype(str)


def labels(frame: pd.DataFrame) -> pd.DataFrame:
    """Situation labels used by the disagreement and coverage tables."""
    down = pd.to_numeric(frame["down"], errors="coerce").astype("float64")
    distance = pd.to_numeric(frame["n_distance"], errors="coerce").astype("float64")
    period = pd.to_numeric(frame["n_period"], errors="coerce").astype("float64")
    seconds = pd.to_numeric(frame["n_TimeSecsRem"], errors="coerce").astype("float64")
    in_quarter = seconds - np.where(period.isin([1, 3]), 900.0, 0.0)
    minutes = np.select(
        [in_quarter >= 600, in_quarter >= 300, in_quarter >= 120],
        [">=10", "5-10", "2-5"],
        "<2",
    )
    clock = pd.Series(
        [f"Q{int(q)} {m}" for q, m in zip(period.fillna(0), minutes)],
        index=frame.index,
    ).where(in_quarter.notna() & period.between(1, 4), "unknown")
    return pd.DataFrame(
        {
            "down": down.where(down.isin([1, 2, 3, 4])).map(
                lambda v: str(int(v)) if pd.notna(v) else "other"
            ),
            "distance": pd.Series(
                np.select(
                    [distance <= 3, distance <= 6, distance <= 10, distance > 10],
                    ["1-3", "4-6", "7-10", "11+"],
                    "unknown",
                ),
                index=frame.index,
            ),
            "field_position": _text(frame["field_position_bin"]),
            "clock": clock,
            "quarter": _text(frame["quarter"]).str.replace(r"\.0$", "", regex=True),
            "turnover": pd.Series(
                np.select(
                    [
                        _flag(frame["interception_turnover"]),
                        _flag(frame["fumble_turnover"]),
                        _flag(frame["e_downs_turnover"]),
                    ],
                    TURNOVER_ORDER[:3],
                    "none",
                ),
                index=frame.index,
            ),
        },
        index=frame.index,
    )


# ------------------------------------------------------------------ report sections
def _stats(values: pd.Series) -> dict:
    values = values.dropna()
    if values.empty:
        return dict.fromkeys(("n", "mean", "median", "p5", "p95", "mean_abs"))
    return {
        "n": len(values),
        "mean": float(values.mean()),
        "median": float(values.median()),
        "p5": float(values.quantile(0.05)),
        "p95": float(values.quantile(0.95)),
        "mean_abs": float(values.abs().mean()),
    }


def coverage_counts(frame: pd.DataFrame) -> dict:
    """Both / PPA only / EPA only / neither, with reasons, for all and eligible plays."""
    out = {}
    for scope, part in (("all", frame), ("eligible", frame[frame["epa_eligible"]])):
        has_epa, has_ppa = part["epa"].notna(), part["ppa"].notna()
        category = pd.Series(
            np.select(
                [has_epa & has_ppa, has_ppa & ~has_epa, has_epa & ~has_ppa],
                ["both", "ppa_only", "epa_only"],
                "neither",
            ),
            index=part.index,
        )
        epa_reason = _reason(part["epa_missing_reason"])
        ppa_reason = _reason(part["ppa_missing_reason"])
        out[scope] = {
            "n": len(part),
            "counts": {k: int((category == k).sum()) for k in FOUR_WAY},
            "by_epa_missing_reason": _crosstab(category, epa_reason),
            "by_ppa_missing_reason": _crosstab(category, ppa_reason),
        }
    return out


def _crosstab(category: pd.Series, reason: pd.Series) -> dict:
    return {
        str(r): {k: int((category[idx] == k).sum()) for k in FOUR_WAY}
        for r, idx in reason.groupby(reason).groups.items()
    }


def disagreement(frame: pd.DataFrame) -> dict:
    """EPA minus PPA on eligible plays that have both, overall and by situation."""
    both = frame["epa_eligible"] & frame["epa"].notna() & frame["ppa"].notna()
    part = frame[both]
    diff = part["epa"] - part["ppa"]
    tags = labels(part)
    out: dict = {"overall": _stats(diff)}
    for name, column in (
        ("by_down", "down"),
        ("by_distance_bucket", "distance"),
        ("by_field_position", "field_position"),
        ("by_clock_bucket", "clock"),
        ("by_turnover_type", "turnover"),
    ):
        out[name] = {
            str(k): _stats(diff[idx]) for k, idx in tags.groupby(column).groups.items()
        }
    return out


def top_disagreements(frame: pd.DataFrame, ppa_source: dict, n: int = 25) -> list[dict]:
    """The ``n`` largest |EPA - PPA| among eligible plays with both, traced to game state."""
    part = frame[frame["epa_eligible"] & frame["epa"].notna() & frame["ppa"].notna()]
    part = part.assign(_gap=(part["epa"] - part["ppa"]).abs())
    part = part.sort_values(
        ["_gap", "game_id", "source_play_id"], ascending=[False, True, True]
    ).head(n)
    rows = []
    for rank, row in enumerate(part.itertuples(index=False), start=1):
        record = row._asdict()
        entry = {
            "rank": rank,
            "game_id": int(record["game_id"]),
            "source_play_id": record["source_play_id"],
            "epa_minus_ppa": float(record["epa"] - record["ppa"]),
            "state_before": {c: record[f"n_{c}"] for c in BEFORE_STATE},
            "state_after": {c: record[f"n_{c}"] for c in AFTER_STATE},
            "ep_before": record["ep_before"],
            "ep_after": record["ep_after"],
            "epa": record["epa"],
            "ep_after_rule": record["ep_after_rule"],
            "play_type": record["play_type"],
            "play_text": record["play_text"],
            "ppa": record["ppa"],
            "ppa_source": ppa_source,
            "provider_play_id": record["source_play_id"],
        }
        if record["ep_after_rule"] in NEXT_PLAY_RULES:
            entry["ep_after_next_key"] = record["ep_after_next_key"]
        rows.append(entry)
    return rows


def coverage_rates(frame: pd.DataFrame) -> dict:
    """EPA and PPA presence rates among eligible plays, by situation, team and game."""
    part = frame[frame["epa_eligible"]]
    tags = labels(part).assign(
        team=part["offense"].astype(str), game=part["game_id"].astype(str)
    )
    out = {"all_eligible": _rates(part)}
    for name, column in (
        ("by_down", "down"),
        ("by_field_position", "field_position"),
        ("by_quarter", "quarter"),
        ("by_team", "team"),
        ("by_game", "game"),
    ):
        out[name] = {
            str(k): _rates(part.loc[idx])
            for k, idx in tags.groupby(column).groups.items()
        }
    return out


def _rates(part: pd.DataFrame) -> dict:
    n = len(part)
    epa, ppa = int(part["epa"].notna().sum()), int(part["ppa"].notna().sum())
    return {
        "plays": n,
        "epa": epa,
        "ppa": ppa,
        "epa_rate": epa / n if n else None,
        "ppa_rate": ppa / n if n else None,
    }


def missing_concentration(frame: pd.DataFrame) -> dict:
    """Where eligible plays lack EPA: counts, share of all missing and in-group rate."""
    part = frame[frame["epa_eligible"]]
    missing = part["epa"].isna()
    total = int(missing.sum())
    tags = labels(part).assign(
        team=part["offense"].astype(str),
        conference=part["offense_conference"].astype(str),
        close_game=_text(part["close_game"]),
        garbage=_text(part["garbage"]),
    )
    out: dict = {"eligible": len(part), "missing_eligible_epa": total}
    for name, column in (
        ("by_team", "team"),
        ("by_conference", "conference"),
        ("by_field_position", "field_position"),
        ("by_down", "down"),
        ("by_close_game", "close_game"),
        ("by_garbage", "garbage"),
    ):
        groups = {}
        for key, idx in tags.groupby(column).groups.items():
            n_missing = int(missing[idx].sum())
            groups[str(key)] = {
                "eligible": len(idx),
                "missing": n_missing,
                "missing_rate": n_missing / len(idx),
                "share_of_missing": n_missing / total if total else None,
            }
        out[name] = groups
    return out


def completeness(frame: pd.DataFrame) -> dict:
    """Complete = every eligible play has EPA. Percentages count groups with an eligible play."""
    part = frame[frame["epa_eligible"]]
    valued = part["epa"].notna().rename("_valued")
    out = {}
    for name, key in (("possessions", POSSESSION), ("team_games", TEAM_GAME)):
        complete = valued.groupby([part[c] for c in key], dropna=False).all()
        groups = len(complete)
        done = int(complete.sum())
        out[name] = {
            "groups_with_eligible_play": groups,
            "complete": done,
            "incomplete": groups - done,
            "pct_complete": 100.0 * done / groups if groups else None,
            "groups_without_eligible_play": int(
                len(frame.drop_duplicates(key)) - groups
            ),
        }
    out["definition"] = {
        "possession": "(season, game_id, drive_id, offense)",
        "team_game": "(season, game_id, offense)",
    }
    return out


def _team_table(plays: pd.DataFrame) -> pd.DataFrame:
    valued = plays[plays["epa"].notna()]
    table = pd.DataFrame(
        {
            "retained": plays.groupby("offense").size(),
            "valued": valued.groupby("offense").size(),
            "epa_sum": valued.groupby("offense")["epa"].sum(),
        }
    ).fillna(0)
    table["epa_per_play"] = (table["epa_sum"] / table["valued"]).where(
        table["valued"] > 0
    )
    table["rank"] = table["epa_per_play"].rank(method="min", ascending=False)
    return table


def exclusion_policies(frame: pd.DataFrame) -> dict:
    """Three missing-data policies: sample sizes, team rankings and rank agreement."""
    part = frame[frame["epa_eligible"]].copy()
    part["_valued"] = part["epa"].notna()
    keep = {
        "exclude_incomplete_possessions": part.groupby(
            [part[c] for c in POSSESSION], dropna=False
        )["_valued"].transform("all"),
        "exclude_incomplete_team_games": part.groupby(
            [part[c] for c in TEAM_GAME], dropna=False
        )["_valued"].transform("all"),
        "all_available": pd.Series(True, index=part.index),
    }
    eligible_by_team = part.groupby("offense").size()
    tables, summary = {}, {}
    for name, mask in keep.items():
        retained = part[mask.astype(bool)]
        table = _team_table(retained).reindex(eligible_by_team.index)
        table[["retained", "valued", "epa_sum"]] = table[
            ["retained", "valued", "epa_sum"]
        ].fillna(0)
        tables[name] = table
        loss = 1.0 - table["retained"] / eligible_by_team
        summary[name] = {
            "label": POLICIES[name],
            "eligible_plays_retained": len(retained),
            "epa_valued_plays_used": int(retained["_valued"].sum()),
            "possessions_retained": len(retained.drop_duplicates(POSSESSION)),
            "team_games_retained": len(retained.drop_duplicates(TEAM_GAME)),
            "teams_lost_entirely": sorted(
                str(t) for t in table.index[table["retained"] == 0]
            ),
            "teams_losing_over_10pct": [
                {
                    "team": str(t),
                    "eligible_plays": int(eligible_by_team[t]),
                    "retained": int(table.loc[t, "retained"]),
                    "loss_fraction": float(loss[t]),
                }
                for t in sorted(loss.index[loss > 0.10])
            ],
            "teams_ranked": int(table["epa_per_play"].notna().sum()),
        }
    reference = tables["all_available"]
    comparisons = {}
    for name in ("exclude_incomplete_possessions", "exclude_incomplete_team_games"):
        both = tables[name]["epa_per_play"].notna() & reference["epa_per_play"].notna()
        moves = pd.DataFrame(
            {
                "rank_all_available": reference.loc[both, "rank"],
                "rank_policy": tables[name].loc[both, "rank"],
                "epa_per_play_all_available": reference.loc[both, "epa_per_play"],
                "epa_per_play_policy": tables[name].loc[both, "epa_per_play"],
            }
        )
        moves["rank_move"] = moves["rank_policy"] - moves["rank_all_available"]
        moves = moves.assign(_abs=moves["rank_move"].abs()).reset_index(names="team")
        moves = moves.sort_values(["_abs", "team"], ascending=[False, True])
        rho = (
            tables[name]
            .loc[both, "epa_per_play"]
            .corr(reference.loc[both, "epa_per_play"], method="spearman")
            if both.sum() >= 2
            else np.nan
        )
        comparisons[name] = {
            "spearman_rho_vs_all_available": rho,
            "teams_compared": int(both.sum()),
            "teams_lost_entirely": len(summary[name]["teams_lost_entirely"]),
            "largest_rank_moves": moves.drop(columns="_abs")
            .head(10)
            .to_dict("records"),
        }
    team_counts = {
        str(team): {
            "eligible_plays": int(eligible_by_team[team]),
            **{
                f"{name}_retained": int(tables[name].loc[team, "retained"])
                for name in keep
            },
            "all_available_valued": int(tables["all_available"].loc[team, "valued"]),
        }
        for team in sorted(eligible_by_team.index)
    }
    rankings = {
        name: {
            str(t): {
                "epa_per_play": row["epa_per_play"],
                "rank": row["rank"],
                "valued_plays": int(row["valued"]),
            }
            for t, row in table.iterrows()
        }
        for name, table in tables.items()
    }
    return {
        "policies": summary,
        "comparisons": comparisons,
        "team_rankings": rankings,
        "per_team_play_counts": team_counts,
        "rank_note": "rank 1 = highest EPA per play; descriptive, ties share the lowest rank",
    }


def _mismatch_records(frame: pd.DataFrame, category: pd.Series, **extra) -> list[dict]:
    part = frame.loc[category.notna()]
    records = []
    for idx, row in part.iterrows():
        record = {
            "game_id": int(row["game_id"]),
            "source_play_id": row["source_play_id"],
            "play_type": row["play_type"],
            "play_text": row["play_text"],
            "category": category[idx],
        }
        records.append({**record, **{k: v[idx] for k, v in extra.items()}})
    return sorted(records, key=lambda r: (r["game_id"], r["source_play_id"]))


def reconciliation(frame: pd.DataFrame) -> dict:
    """Findings (not hard failures): v2 scoring, turnover and possession-change flags vs engine."""
    plays = frame.sort_values(
        ["game_id", "drive_number", "play_number", "source_play_id"], kind="stable"
    )
    v2_scoring, engine_scoring = _flag(plays["scoring"]), _flag(plays["e_scoring_play"])
    scoring = pd.Series(
        np.select(
            [v2_scoring & ~engine_scoring, ~v2_scoring & engine_scoring],
            ["v2_scoring_not_engine", "engine_scoring_not_v2"],
            None,
        ),
        index=plays.index,
        dtype=object,
    )
    v2_flags = {
        "turnover": _flag(plays["turnover"]),
        "interception_turnover": _flag(plays["interception_turnover"]),
        "fumble_turnover": _flag(plays["fumble_turnover"]),
    }
    engine_flags = {
        "turnover": _flag(plays["e_turnover"]),
        "turnover_vec": _flag(plays["e_turnover_vec"]),
    }
    v2_any = pd.concat(list(v2_flags.values()), axis=1).any(axis=1)
    engine_any = pd.concat(list(engine_flags.values()), axis=1).any(axis=1)
    turnover = pd.Series(
        np.select(
            [v2_any & ~engine_any, ~v2_any & engine_any],
            ["v2_turnover_not_engine", "engine_turnover_not_v2"],
            None,
        ),
        index=plays.index,
        dtype=object,
    )
    flags_set = pd.Series(
        {
            i: "v2:"
            + ",".join(n for n, f in v2_flags.items() if f[i])
            + " engine:"
            + ",".join(n for n, f in engine_flags.items() if f[i])
            for i in plays.index[turnover.notna()]
        },
        dtype=object,
    )
    next_offense = plays.groupby("game_id")["offense"].shift(-1)
    v2_change = next_offense.notna() & plays["offense"].ne(next_offense)
    engine_change = _flag(plays["e_change_of_pos_team"])
    change = pd.Series(
        np.select(
            [v2_change & ~engine_change, ~v2_change & engine_change],
            ["v2_offense_change_not_engine", "engine_change_not_v2_offense"],
            None,
        ),
        index=plays.index,
        dtype=object,
    )
    out = {}
    for name, category, extra in (
        ("scoring", scoring, {}),
        ("turnover", turnover, {"flags": flags_set}),
        ("possession_change", change, {"next_offense": next_offense}),
    ):
        records = _mismatch_records(plays, category, **extra)
        counts = pd.Series([r["category"] for r in records], dtype=object)
        out[name] = {
            "plays_compared": len(plays),
            "mismatches": len(records),
            "by_category": counts.value_counts().sort_index().to_dict(),
            "list": records,
        }
    out["compared"] = {
        "scoring": "v2 scoring vs engine scoring_play",
        "turnover": "v2 turnover/interception_turnover/fumble_turnover vs engine "
        "turnover/turnover_vec",
        "possession_change": "v2 offense differs from next play's within the game (ordered by "
        "drive_number, play_number, source_play_id) vs engine change_of_pos_team",
    }
    return out


def decision_summary(report: dict) -> dict:
    """The policy comparison a reader decides on, first in the regular-season report."""
    policies = report["exclusion_policies"]
    done = report["completeness"]
    return {
        "label": report["small_sample_label"],
        "passed_hard_checks": report["passed"],
        "pct_complete_possessions": done["possessions"]["pct_complete"],
        "pct_complete_team_games": done["team_games"]["pct_complete"],
        "policies": {
            name: {k: v for k, v in entry.items() if k != "teams_losing_over_10pct"}
            | {"teams_losing_over_10pct": len(entry["teams_losing_over_10pct"])}
            for name, entry in policies["policies"].items()
        },
        "spearman_vs_all_available": {
            name: {
                "rho": c["spearman_rho_vs_all_available"],
                "teams_compared": c["teams_compared"],
                "teams_lost_entirely": c["teams_lost_entirely"],
            }
            for name, c in policies["comparisons"].items()
        },
    }


def build_report(
    stage: str,
    frame: pd.DataFrame,
    *,
    hard_checks: dict,
    games: list[int],
    ppa_source: dict,
    pins: dict,
) -> dict:
    """The stage report as a JSON-safe dict (no timestamps; deterministic)."""
    report = {
        "schema_version": "epa_pilot_report_v1",
        "stage": stage,
        "season": SEASON,
        "games": games,
        "plays": len(frame),
        "small_sample_label": None if stage == "regular-season" else SMALL_SAMPLE,
        "hard_checks": hard_checks,
        "passed": all(check["passed"] for check in hard_checks.values()),
        "coverage_counts": coverage_counts(frame),
        "disagreement": disagreement(frame),
        "top_disagreements": top_disagreements(frame, ppa_source),
        "coverage_rates": coverage_rates(frame),
        "missing_concentration": missing_concentration(frame),
        "completeness": completeness(frame),
        "exclusion_policies": exclusion_policies(frame),
        "reconciliation": reconciliation(frame),
        "inputs": pins,
    }
    if stage == "regular-season":
        report["expected_regular_season"] = {
            "games": [len(games), 849],
            "plays": [len(frame), 144_296],
            "match": len(games) == 849 and len(frame) == 144_296,
        }
    report["decision_summary"] = decision_summary(report)
    return screen._json(report)


# ------------------------------------------------------------------ markdown
def _table(headers: list[str], rows: list[list]) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return [*lines, ""]


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.4f}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _ordered(groups: dict, order: list[str] | None = None) -> list[str]:
    if order is None:
        return sorted(groups)
    return [k for k in order if k in groups] + sorted(set(groups) - set(order))


def _summary_lines(report: dict) -> list[str]:
    summary = report["decision_summary"]
    lines = [
        "## Decision summary" + (f" ({summary['label']})" if summary["label"] else ""),
        "",
        f"Hard checks passed: **{summary['passed_hard_checks']}**. Complete possessions: "
        f"{_cell(summary['pct_complete_possessions'])}%. Complete team-games: "
        f"{_cell(summary['pct_complete_team_games'])}%.",
        "",
    ]
    rows = []
    for name, entry in summary["policies"].items():
        lost = entry["teams_lost_entirely"]
        rows.append(
            [
                entry["label"],
                entry["eligible_plays_retained"],
                entry["epa_valued_plays_used"],
                entry["possessions_retained"],
                entry["team_games_retained"],
                f"{len(lost)}: {', '.join(lost)}" if lost else 0,
                entry["teams_losing_over_10pct"],
            ]
        )
    lines += _table(
        [
            "Policy",
            "Eligible plays retained",
            "EPA-valued plays",
            "Possessions",
            "Team-games",
            "Teams lost",
            "Teams losing >10%",
        ],
        rows,
    )
    rows = [
        [name, c["rho"], c["teams_compared"], c["teams_lost_entirely"]]
        for name, c in summary["spearman_vs_all_available"].items()
    ]
    return lines + _table(
        ["Policy", "Spearman rho vs (c)", "Teams compared", "Teams lost"], rows
    )


def render_markdown(report: dict) -> str:
    """Deterministic markdown for the report; the JSON carries every row."""
    label = report["small_sample_label"]
    lines = [f"# EPA pilot, 2021 {report['stage']}", ""]
    if label:
        lines += [f"_{label}_", ""]
    if report["stage"] == "regular-season":
        lines += _summary_lines(report)
    lines += [
        f"Games: {len(report['games'])}. Plays: {report['plays']:,}. "
        f"Hard checks passed: **{report['passed']}**.",
        "",
        "## Hard checks",
        "",
    ]
    lines += _table(
        ["Check", "Passed"],
        [[n, c["passed"]] for n, c in report["hard_checks"].items()],
    )
    identity = report["hard_checks"]["identity"]
    if "v2_only_rows" in identity:
        lines += [
            f"Identity: v2-only rows {identity['v2_only_rows']} (expected "
            f"{identity['expected_v2_only_rows']}); differing cells outside the collided "
            f"sequence: {identity['outside_collision']['differing_cells']}.",
            "",
        ]
    lines += ["## Coverage counts", ""]
    for scope in ("all", "eligible"):
        block = report["coverage_counts"][scope]
        lines += [f"{scope} plays ({block['n']:,})", ""]
        lines += _table(
            ["Category", "Plays"], [[k, v] for k, v in block["counts"].items()]
        )
        for key, title in (
            ("by_epa_missing_reason", "EPA missing reason"),
            ("by_ppa_missing_reason", "PPA missing reason"),
        ):
            lines += _table(
                [title, *FOUR_WAY],
                [[r, *(v[k] for k in FOUR_WAY)] for r, v in sorted(block[key].items())],
            )
    lines += ["## Disagreement (EPA minus PPA, eligible plays with both)", ""]
    dis = report["disagreement"]
    cols = ["n", "mean", "median", "p5", "p95", "mean_abs"]
    rows = [["overall", *(dis["overall"][c] for c in cols)]]
    for section, order in (
        ("by_down", None),
        ("by_distance_bucket", DISTANCE_ORDER),
        ("by_field_position", None),
        ("by_clock_bucket", CLOCK_ORDER),
        ("by_turnover_type", TURNOVER_ORDER),
    ):
        for key in _ordered(dis[section], order):
            rows.append(
                [f"{section[3:]}: {key}", *(dis[section][key][c] for c in cols)]
            )
    lines += _table(["Group", *cols], rows)
    lines += ["## Largest disagreements (top 25 by |EPA - PPA|)", ""]
    lines += _table(
        [
            "#",
            "Game",
            "Play ID",
            "EPA-PPA",
            "Before",
            "After",
            "EP before",
            "EP after",
            "EPA",
            "After rule",
            "Next play",
            "Type",
            "PPA",
            "Text",
        ],
        [
            [
                r["rank"],
                r["game_id"],
                r["provider_play_id"],
                r["epa_minus_ppa"],
                ", ".join(f"{k}={v}" for k, v in r["state_before"].items()),
                ", ".join(f"{k}={v}" for k, v in r["state_after"].items()),
                r["ep_before"],
                r["ep_after"],
                r["epa"],
                r["ep_after_rule"],
                r.get("ep_after_next_key"),
                r["play_type"],
                r["ppa"],
                r["play_text"],
            ]
            for r in report["top_disagreements"]
        ],
    )
    if report["top_disagreements"]:
        source = report["top_disagreements"][0]["ppa_source"]
        lines += [f"PPA source: `{source['path']}` (SHA-256 `{source['sha256']}`).", ""]
    rates = report["coverage_rates"]
    lines += [
        "## Coverage by situation (eligible plays; full team and game tables in JSON)",
        "",
    ]
    for section in ("by_down", "by_field_position", "by_quarter"):
        lines += _table(
            [section[3:], "Plays", "EPA rate", "PPA rate"],
            [
                [k, v["plays"], v["epa_rate"], v["ppa_rate"]]
                for k, v in sorted(rates[section].items())
            ],
        )
    for section in ("by_team", "by_game"):
        worst = sorted(
            rates[section].items(), key=lambda kv: (kv[1]["epa_rate"], kv[0])
        )
        lines += [f"Lowest EPA coverage, {section[3:]} (15 of {len(worst)})", ""]
        lines += _table(
            [section[3:], "Plays", "EPA rate", "PPA rate"],
            [[k, v["plays"], v["epa_rate"], v["ppa_rate"]] for k, v in worst[:15]],
        )
    miss = report["missing_concentration"]
    lines += [
        "## Missing eligible EPA",
        "",
        f"{miss['missing_eligible_epa']:,} of {miss['eligible']:,} eligible plays.",
        "",
    ]
    for section in (
        "by_conference",
        "by_field_position",
        "by_down",
        "by_close_game",
        "by_garbage",
    ):
        lines += _table(
            [section[3:], "Eligible", "Missing", "Rate", "Share of missing"],
            [
                [
                    k,
                    v["eligible"],
                    v["missing"],
                    v["missing_rate"],
                    v["share_of_missing"],
                ]
                for k, v in sorted(miss[section].items())
            ],
        )
    top = sorted(miss["by_team"].items(), key=lambda kv: (-kv[1]["missing"], kv[0]))[
        :15
    ]
    lines += ["Teams with the most missing eligible EPA (15; all in JSON)", ""]
    lines += _table(
        ["team", "Eligible", "Missing", "Rate", "Share of missing"],
        [
            [k, v["eligible"], v["missing"], v["missing_rate"], v["share_of_missing"]]
            for k, v in top
        ],
    )
    done = report["completeness"]
    lines += ["## Completeness", ""]
    lines += _table(
        [
            "Unit",
            "With eligible play",
            "Complete",
            "Incomplete",
            "% complete",
            "No eligible play",
        ],
        [
            [
                n,
                done[n]["groups_with_eligible_play"],
                done[n]["complete"],
                done[n]["incomplete"],
                done[n]["pct_complete"],
                done[n]["groups_without_eligible_play"],
            ]
            for n in ("possessions", "team_games")
        ],
    )
    if report["stage"] != "regular-season":
        lines += _summary_lines(report)
    lines += ["## Exclusion policies and team rankings", ""]
    if label:
        lines += [f"_{label}_", ""]
    pol = report["exclusion_policies"]
    for name, comp in pol["comparisons"].items():
        lines += [f"{POLICIES[name]} vs (c): largest rank moves (10)", ""]
        lines += _table(
            [
                "Team",
                "Rank (c)",
                "Rank policy",
                "Move",
                "EPA/play (c)",
                "EPA/play policy",
            ],
            [
                [
                    m["team"],
                    m["rank_all_available"],
                    m["rank_policy"],
                    m["rank_move"],
                    m["epa_per_play_all_available"],
                    m["epa_per_play_policy"],
                ]
                for m in comp["largest_rank_moves"]
            ],
        )
    if label:
        counts = pol["per_team_play_counts"]
        lines += ["Per-team play counts", ""]
        names = list(next(iter(counts.values())))
        lines += _table(["Team", *names], [[t, *c.values()] for t, c in counts.items()])
    rec = report["reconciliation"]
    lines += ["## Reconciliation (findings, not failures)", ""]
    for name in ("scoring", "turnover", "possession_change"):
        block = rec[name]
        lines += [
            f"{name}: {block['mismatches']:,} of {block['plays_compared']:,} plays "
            f"({rec['compared'][name]}). Categories: {block['by_category']}.",
            "",
        ]
        lines += _table(
            ["Game", "Play ID", "Category", "Type", "Text"],
            [
                [
                    r["game_id"],
                    r["source_play_id"],
                    r["category"],
                    r["play_type"],
                    r["play_text"],
                ]
                for r in block["list"][:50]
            ],
        )
        if block["mismatches"] > 50:
            lines += [
                f"First 50 of {block['mismatches']:,} shown; the JSON lists every one.",
                "",
            ]
    return "\n".join(lines)


# ------------------------------------------------------------------ IO layer
def _sha256_file(path: Path) -> str:
    return benchmarks._file_sha256(path)


def _file_pin(path: str, root: Path | None, rows: int | None = None) -> dict:
    full = (root or REPO_ROOT) / path
    pin = {"path": path, "sha256": _sha256_file(full)}
    return pin if rows is None else {**pin, "rows": rows}


def repository_state() -> dict:
    status = benchmarks._git("status", "--porcelain", "--untracked-files=all")
    return {
        "code_sha": benchmarks._git("rev-parse", "HEAD").decode().strip(),
        "tree_clean": not status.strip(),
        "modules": {
            path: benchmarks._file_sha256(REPO_ROOT / path) for path in MODULES
        },
    }


def _frame_bytes(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"game_id": str, "source_play_id": str})


def fixture_reference() -> tuple[pd.DataFrame, dict]:
    """R reference of the fixtures stage: the recovered-clock game plus the other two games."""
    clock_path, sequence_path = (REPO_ROOT / p for p in FIXTURE_REFERENCES)
    clock, sequences = _read_csv(clock_path), _read_csv(sequence_path)
    keep = (
        sequences["game_id"]
        .astype("int64")
        .isin([g for g in FIXTURE_GAMES if g != prepare.CLOCK_RECOVERED_GAME])
    )
    frame = pd.concat([clock, sequences[keep]], ignore_index=True)
    return frame, {"files": [_file_pin(p, None) for p in FIXTURE_REFERENCES]}


def week5_reference(root: Path) -> tuple[pd.DataFrame, dict]:
    """The week-5 R reference, pinned by its receipt; the expected CSV must match the receipt."""
    directory = root / WEEK5_REFERENCE
    receipt_path = directory / "receipt.json"
    expected_path = directory / "epa_sequences_expected.csv"
    if not receipt_path.is_file() or not expected_path.is_file():
        raise PilotError(f"Week-5 R reference not found under {directory}")
    recorded = json.loads(receipt_path.read_text())["epa_sequences_expected.csv"]
    frame = _read_csv(expected_path)
    digest = _sha256_file(expected_path)
    if digest != recorded["sha256"] or len(frame) != recorded["rows"]:
        raise PilotError("Week-5 R reference differs from its receipt")
    return frame, {
        "receipt": {
            "path": f"{WEEK5_REFERENCE}/receipt.json",
            "sha256": _sha256_file(receipt_path),
        },
        "expected": {
            "path": f"{WEEK5_REFERENCE}/epa_sequences_expected.csv",
            "sha256": digest,
            "rows": len(frame),
        },
    }


def load_inputs(stage: str) -> Inputs:
    """Read and verify every pinned input from the local lab root (read-only)."""
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    v2 = prepare.read_pinned(root, prepare.V2)
    plays = prepare.read_pinned(root, prepare.PLAYS)
    completion = json.loads(PREVIEW_COMPLETION.read_text())["rebuild_2021"]
    pinned_v2 = completion["v2"]
    if (f"output/{pinned_v2['data_key']}", pinned_v2["data_sha256"]) != tuple(
        prepare.V2
    ):
        raise PilotError("byplay_v2 pin differs from preview-completion.json")
    if len(v2) != pinned_v2["rows"]:
        raise PilotError("byplay_v2 row count differs from preview-completion.json")
    ref = screen.silver_refs(root)[SEASON]["byplay"]
    v1 = screen.read_mirrored(root, ref, SEASON)
    v1_pin = {**screen._mirror_pin(ref), "rows": len(v1)}
    clock_pin = json.loads(CLOCK_PIN_PATH.read_text())["seasons"][str(SEASON)]
    clock = load_recovered_clock(SEASON, root)
    models = json.loads(MODEL_PIN_PATH.read_text())
    pins = {
        "byplay_v2": {"path": prepare.V2[0], "sha256": prepare.V2[1], "rows": len(v2)},
        "silver_plays": {
            "path": prepare.PLAYS[0],
            "sha256": prepare.PLAYS[1],
            "rows": len(plays),
        },
        "byplay_v1": v1_pin,
        "recovered_clock": {
            "path": clock_pin["output"]["path"],
            "sha256": clock_pin["output"]["sha256"],
            "rows": len(clock),
        },
        "postseason_capture_id": clock_pin["capture"]["capture_id"],
        "ep_model": {
            "sha256": models["ep_model"]["sha256"],
            "version": models["model_version"],
        },
        "fg_model": {"sha256": models["fg_model"]["sha256"]},
        "preview_completion": _file_pin(
            str(PREVIEW_COMPLETION.relative_to(REPO_ROOT)), None
        ),
        "invariance_proof": _file_pin(
            str(INVARIANCE_PROOF.relative_to(REPO_ROOT)), None
        ),
    }
    r_pins: dict[str, dict] = {}
    reference = None
    for name in STAGES[: STAGES.index(stage) + 1]:
        if name == "fixtures":
            frame, r_pins[name] = fixture_reference()
        elif name == "week5":
            frame, r_pins[name] = week5_reference(root)
        else:
            frame, r_pins[name] = None, {"status": "not_applicable"}
        reference = frame
    conferences = plays.rename(columns={"play_id": "source_play_id"})[
        [*KEYS, "offense_conference"]
    ]
    return Inputs(
        v2=v2,
        plays=plays,
        v1=v1,
        clock=clock,
        ep=EPModel.load(),
        fg=FGModel.load(),
        collision=completion["collision"],
        proof=json.loads(INVARIANCE_PROOF.read_text())["per_season"][str(SEASON)][
            "byplay"
        ],
        postseason_capture_id=clock_pin["capture"]["capture_id"],
        pins=pins,
        r_pins=r_pins,
        r_reference=reference,
        conferences=conferences,
    )


def execute_stage(
    storage: ResearchStorage, stage: str, inputs: Inputs, code: dict
) -> dict:
    """Gate on the predecessor, run the stage, and publish its create-once receipt."""
    predecessor_sha = require_predecessor(storage, stage, inputs, code["code_sha"])
    pins = stage_pins(stage, inputs)
    identity = stage_identity(stage, pins, code["code_sha"], predecessor_sha)
    postseason = postseason_games(
        inputs.plays, inputs.postseason_capture_id, inputs.clock
    )
    games = stage_games(stage, inputs.v2, postseason)
    v2s = _stage_rows(inputs.v2, games)
    plays = _stage_rows(inputs.plays, games)
    scored = score_v2_plays(
        v2s,
        plays,
        season=SEASON,
        ep=inputs.ep,
        fg=inputs.fg,
        recovered_clock=inputs.clock,
    )
    if stage != "regular-season" and inputs.r_reference is None:
        raise PilotError(f"Stage {stage} needs its R reference")
    companion = companion_from_scored(v2s, scored, inputs.ep)
    frame = analysis_frame(v2s, companion, scored, inputs.conferences)

    checks = {
        "companion_keys": companion_keys_check(companion, v2s),
        "identity": identity_check(
            inputs.v1,
            inputs.v2,
            games,
            inputs.collision,
            inputs.proof if stage == "regular-season" else None,
        ),
        "ppa_exact": ppa_check(
            companion, inputs.v2, inputs.v1, games, inputs.collision
        ),
        "r_parity": (
            r_parity_check(inputs.r_reference, companion)
            if stage != "regular-season"
            else {"status": "not_applicable", "passed": True}
        ),
    }
    report = build_report(
        stage,
        frame,
        hard_checks=checks,
        games=games,
        ppa_source={k: pins["byplay_v2"][k] for k in ("path", "sha256")},
        pins=pins,
    )
    report_json = canonical_json(report)
    base = f"{RUNS}/{identity}"
    children: list[ResearchArtifact] = [
        storage.write(key=f"{base}/{COMPANION_FILE}", data=_frame_bytes(companion)),
        storage.write(key=f"{base}/{REPORT_JSON}", data=report_json),
        storage.write(key=f"{base}/{REPORT_MD}", data=render_markdown(report).encode()),
    ]
    metadata = screen._json(
        {
            "schema_version": "epa_pilot_stage_v1",
            "stage": stage,
            "season": SEASON,
            "identity": identity,
            "passed": report["passed"],
            "checks": {name: check["passed"] for name, check in checks.items()},
            "pins": pins,
            "predecessor": (
                {"stage": PREDECESSOR[stage], "stage_sha256": predecessor_sha}
                if predecessor_sha
                else None
            ),
            "repository": code,
            "games": games,
            "rows": len(companion),
        }
    )
    stage_ref = storage.publish_stage(
        stage=STAGE_NAME, identity=identity, children=children, metadata=metadata
    )
    return {
        "stage": stage,
        "identity": identity,
        "stage_key": stage_ref.key,
        "stage_sha256": stage_ref.sha256,
        "passed": report["passed"],
        "checks": metadata["checks"],
        "rows": len(companion),
        "games": len(games),
    }


def run_stage(stage: str, *, season: int = SEASON, loader=None) -> dict:
    """Guards, then ``execute_stage``. Every refusal happens before any read or write."""
    if season != SEASON:
        raise PilotError(f"The pilot runs season {SEASON} only, not {season}")
    if stage not in STAGES:
        raise PilotError(f"Unknown stage {stage}; choose from {STAGES}")
    storage = benchmarks._local_storage()
    benchmarks._require_clean()
    code = repository_state()
    inputs = (loader or load_inputs)(stage)
    return execute_stage(storage, stage, inputs, code)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--season", type=int, default=SEASON)
    args = parser.parse_args(argv)
    result = run_stage(args.stage, season=args.season)
    print(json.dumps(result, indent=2, sort_keys=True))
    if not result["passed"]:
        raise SystemExit(f"Stage {args.stage} failed its hard checks")


if __name__ == "__main__":
    main()
