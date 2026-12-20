"""E2 look 13 scoring: pure functions from a structure and outcome frames to the look record.

Applies the expanding-window procedure E (`e2_supplement_worker.expanding_predictions`)
and `e2_decisions.evaluate` under the frozen feasibility contract. No storage handle,
no clock, no paths: the same inputs give the same bytes. Outcomes and predictions
are returned as separate frames and are never co-located.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_decisions
from cks_picks_cfb.ratings_lab.scoring import block_bootstrap
from scripts.research import e2_feasibility as e2
from scripts.research import e2_supplement_worker as sw
from scripts.research import e2_synthetic_worker as core
from scripts.research.e2_synthetic import plain

FAMILY = "v6_e2_matchup_interaction"
ARM = "e2_matchup_interaction"
EXPECTED_LOOK = 13
OUTPUT_NAMES = (
    "predictions.parquet",
    "outcomes.parquet",
    "evaluation.json",
    "folds.json",
    "amendment16.json",
    "spa_mcs.json",
    "decision.json",
)
METRICS = e2_decisions.STABILITY_METRICS
FIRST_HEADLINE = core.SEASONS_HEADLINE[0]
KEY = ["season", "game_id"]
GAME_COLUMNS = {"season", "game_id", "home_points", "away_points"}


# ------------------------------------------------------------------ outcomes
def _long_outcomes(frame: pd.DataFrame, label: str, *, headline: bool) -> pd.DataFrame:
    """One row per (season, game_id, is_home) with its points; validates the frame."""
    if not GAME_COLUMNS <= set(frame.columns):
        raise ValueError(f"{label}: needs columns {sorted(GAME_COLUMNS)}")
    if frame.duplicated(KEY).any():
        raise ValueError(f"{label}: duplicated (season, game_id)")
    if not np.isfinite(frame[["home_points", "away_points"]].to_numpy(float)).all():
        raise ValueError(f"{label}: non-finite points")
    if ((frame["season"] >= FIRST_HEADLINE) != headline).any():
        raise ValueError(f"{label}: wrong season range (frames swapped?)")
    keys = frame[KEY].astype(np.int64)
    return pd.concat(
        [
            keys.assign(is_home=True, points=frame["home_points"].to_numpy(float)),
            keys.assign(is_home=False, points=frame["away_points"].to_numpy(float)),
        ],
        ignore_index=True,
    )


def _joined(structure, training_targets, headline_targets):
    long = pd.concat(
        [
            _long_outcomes(training_targets, "training_targets", headline=False),
            _long_outcomes(headline_targets, "headline_targets", headline=True),
        ],
        ignore_index=True,
    )
    a = structure.arrays
    rows = pd.DataFrame({k: a[k] for k in ("season", "game_id", "is_home")}, copy=True)
    return rows.merge(long, on=[*KEY, "is_home"], how="left"), long


def build_outcome_vector(structure, training_targets, headline_targets) -> np.ndarray:
    """Outcome for EVERY structure row (training seasons and headline), joined by key."""
    joined, _ = _joined(structure, training_targets, headline_targets)
    missing = int(joined["points"].isna().sum())
    if missing:
        raise ValueError(f"{missing} structure rows have no outcome")
    return joined["points"].to_numpy(float)


def outcome_coverage(structure, training_targets, headline_targets) -> dict:
    """Counts only: matched rows by season, unmatched structure rows, extra frame games."""
    joined, long = _joined(structure, training_targets, headline_targets)
    matched = joined["points"].notna()
    known = joined[KEY].drop_duplicates()
    extra = long[KEY].drop_duplicates().merge(known, on=KEY, how="left", indicator=True)
    return {
        "matched_rows_by_season": {
            int(s): int(n)
            for s, n in joined.loc[matched].groupby("season").size().items()
        },
        "unmatched_structure_rows": int((~matched).sum()),
        "extra_frame_games": int((extra["_merge"] == "left_only").sum()),
    }


def align_v5_team_points(structure, v5: pd.DataFrame) -> np.ndarray:
    """V5 expected team points per headline row from its expected margin and total."""
    if not {*KEY, "target", "prediction"} <= set(v5.columns):
        raise ValueError("v5: needs columns season, game_id, target, prediction")
    if not v5["target"].isin(("margin", "total")).all():
        raise ValueError("v5: target must be 'margin' or 'total'")
    if not np.isfinite(v5["prediction"].to_numpy(float)).all():
        raise ValueError("v5: non-finite prediction")
    if v5.duplicated([*KEY, "target"]).any():
        raise ValueError("v5: duplicated (season, game_id, target)")
    wide = (
        v5.pivot(index=KEY, columns="target", values="prediction")
        .reindex(columns=["margin", "total"])
        .reset_index()
    )
    rows = structure.table[[*KEY, "is_home"]].merge(wide, on=KEY, how="left")
    if rows[["margin", "total"]].isna().to_numpy().any():
        raise ValueError("v5: a headline game lacks its margin or total")
    sign = np.where(rows["is_home"], 1.0, -1.0)
    return (rows["total"].to_numpy(float) + sign * rows["margin"].to_numpy(float)) / 2


# ------------------------------------------------------------------ Amendment 16
def _gate(games, blocks, index, reference: dict, fit: dict) -> dict:
    """V5-vs-fit gates per metric: gain, interval, worst season, weeks <= 4."""
    out = {}
    for name in METRICS:
        d = reference[name] - fit[name]
        ci = block_bootstrap(d, blocks, index)["ci95"]
        seasons = [float(d[games.season == s].mean()) for s in np.unique(games.season)]
        early = games.week <= e2_decisions.EARLY_WEEK_MAX
        early_gain = float(d[early].mean()) if early.any() else float("nan")
        out[name] = {
            "gain": float(d.mean()),
            "ci_lower": ci[0],
            "ci_upper": ci[1],
            "min_season_gain": min(seasons),
            "early_gain": early_gain,
            "passed": bool(
                ci[0] > 0
                and min(seasons) >= -e2_decisions.SEASON_TOLERANCE
                and early_gain >= 0
            ),
        }
    return out


def _mean_of_losses(games, actual, placebo) -> dict:
    """Aggregate control: the mean of the per-variant losses, never the loss of a mean."""
    per_variant = [e2_decisions._metrics(games, actual, p) for p in placebo]
    return {k: np.mean([m[k] for m in per_variant], axis=0) for k in METRICS}


def _clears(gates: dict) -> bool:
    return all(gates[name]["passed"] for name in METRICS)


def _amendment16(structure, actual, preds, v5_team) -> dict:
    games = e2_decisions._games(structure.table)
    blocks = games.season * 100 + games.week
    v5 = e2_decisions._metrics(games, actual, v5_team)
    out = {"status": "ok", "reference": "v5", "metrics": list(METRICS)}
    for side in ("int_plc", "add_plc"):
        fits = [
            _gate(
                games,
                blocks,
                structure.index,
                v5,
                e2_decisions._metrics(games, actual, p),
            )
            for p in preds[side]
        ]
        aggregate = _gate(
            games,
            blocks,
            structure.index,
            v5,
            _mean_of_losses(games, actual, preds[side]),
        )
        out[side] = {
            "fits": fits,
            "aggregate": {**aggregate, "clears": _clears(aggregate)},
            "n_fits": len(fits),
            "n_clear": sum(_clears(f) for f in fits),
        }
    return out


# ------------------------------------------------------------------ the look
def _comparison_detail(ev, key: str) -> dict:
    """Per comparison and metric: the `stability` field `key`, None when unavailable."""
    out = {}
    for name in sw.STABILITY_NAMES:
        c = ev.comparisons.get(name, {})
        out[name] = (
            {m: v[key] for m, v in c["stability"]["metrics"].items()}
            if c.get("available") and "stability" in c
            else None
        )
    return out


def _predictions_frame(structure, preds, v5_team) -> pd.DataFrame:
    frame = structure.table[["season", "week", "game_id", "is_home"]].copy()
    for arm in ("blend", "add", "int"):
        frame[arm] = preds[arm]
    for side in ("int_plc", "add_plc"):
        for m, column in enumerate(preds[side], start=1):
            frame[f"{side}_{m:02d}"] = column
    frame["v5"] = np.nan if v5_team is None else v5_team
    return frame


def compute_look(structure, y, v5_team, *, integrity=frozenset()) -> dict:
    """Score look 13 from a full outcome vector `y` (every structure row)."""
    y = np.asarray(y, float)
    if y.shape != (structure.n_rows,) or not np.isfinite(y).all():
        raise ValueError("y must be finite and cover every structure row")
    if v5_team is not None and len(v5_team) != len(structure.table):
        raise ValueError("v5_team must cover the headline rows")
    integrity = set(integrity) | ({"v5"} if v5_team is None else set())
    actual = y[structure.headline]
    with np.errstate(all="ignore"):
        preds, folds = sw.expanding_predictions(structure, y)
        ev = e2_decisions.evaluate(
            structure.table.assign(actual=actual),
            {arm: preds[arm] for arm in ("blend", "add", "int")},
            {"int_plc": preds["int_plc"], "add_plc": preds["add_plc"]},
            index=structure.index,
            integrity=integrity,
            v5=v5_team,
            with_spa_mcs=True,
        )
        amendment16 = (
            _amendment16(structure, actual, preds, np.asarray(v5_team, float))
            if "v5" not in integrity
            else {"status": "unavailable"}
        )
    evidence = {
        "fitted_rms": sw._fitted_rms(structure, preds),
        "early_share": sw._early_share(structure, preds),
        "folds": folds,
    }
    ok = ev.status == "ok"
    evaluation = (
        {
            **core._compact(ev),
            "stability_detail": sw._stability_detail(ev),
            **evidence,
        }
        if ok
        else {
            "status": ev.status,
            "integrity_failures": ev.integrity_failures,
            **evidence,
        }
    )
    support = ev.support
    return {
        "evaluation": sw._clean(evaluation),
        "spa_mcs": plain(ev.also_reported),
        "by_season": _comparison_detail(ev, "season_gain") if ok else {},
        "early_weeks": _comparison_detail(ev, "early_weeks_gain") if ok else {},
        "fcs": {
            "note": "FBS-vs-FCS games get no layer; counts only",
            "rows_modeled": int(structure.n_rows),
        },
        "decision": {
            "status": ev.status,
            "disposition": ev.interaction_disposition,
            "additive_label": ev.additive_label,
            "record": ev.record,
            "S_int": support.get("S_int"),
            "S_add": support.get("S_add"),
            "U": support.get("U"),
            "classes": ev.classes or None,
            "integrity_failures": ev.integrity_failures,
        },
        "folds": folds,
        "amendment16": amendment16,
        "predictions": _predictions_frame(structure, preds, v5_team),
        "outcomes": structure.table[["season", "game_id", "is_home"]].assign(
            points=actual
        ),
    }


def serialize_outputs(result: dict) -> dict[str, bytes]:
    """Deterministic bytes for every file in OUTPUT_NAMES."""
    files = {
        "predictions.parquet": e2.parquet_bytes(result["predictions"]),
        "outcomes.parquet": e2.parquet_bytes(result["outcomes"]),
    }
    for name in ("evaluation", "folds", "amendment16", "spa_mcs", "decision"):
        files[f"{name}.json"] = core.canonical_bytes(plain(result[name]))
    return {name: files[name] for name in OUTPUT_NAMES}
