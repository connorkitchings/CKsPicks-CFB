"""``forecast_parent_v1``: pregame forecast-parent schema, manifest and validator.

One row per ``(season, week, game_id)``. Rows may be a ``pandas.DataFrame`` or a
list of dicts; both are normalised to records. Outcomes never appear here.

``verify_completed_counts(rows, schedule)`` takes ``schedule`` as a
``pandas.DataFrame`` with columns ``season``, ``week``, ``game_id``, ``home_id``,
``away_id``, ``completed`` (bool) and ``start_date`` (parseable timestamp),
typically the regular-season rows of ``fbs_involved_games``.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from cks_picks_cfb.data.data_first_phase2d import DEVELOPMENT_SEASONS, FORBIDDEN_SEASONS
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256

SCHEMA_VERSION = "forecast_parent_v1"
ORIENTATION = "home_minus_away_points"
CLASSIFICATIONS = ("fbs", "fcs")
POPULATIONS = ("fbs_fbs", "fbs_fcs")
COMPONENT_TOLERANCE = 1e-9
REFUSED_SEASONS = frozenset(FORBIDDEN_SEASONS) | {2026}  # 2026 is the sealed holdout
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_KEY = ("season", "week", "game_id")
_TIMESTAMPS = ("cutoff_utc", "kickoff_utc", "inputs_available_at")
_INTEGERS = (
    "season",
    "week",
    "game_id",
    "fit_through_season",
    "home_team_id",
    "away_team_id",
)
_FINITE = ("mu_margin", "mu_total")
_POSITIVE = ("margin_outcome_variance", "total_outcome_variance")
_MANIFEST_FIELDS = (
    "schema_version",
    "producer",
    "model_id",
    "code_sha256",
    "input_sha256",
    "fcs_mean_term_provenance",
    "mean_components_additive",
    "row_count",
    "season_counts",
    "fold_counts",
    "rows_sha256",
)


class ForecastParentError(ValueError):
    """Raised by ``ValidationReport.raise_if_invalid``."""


@dataclass
class ValidationReport:
    violations: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def raise_if_invalid(self) -> None:
        if self.violations:
            raise ForecastParentError(
                f"{len(self.violations)} forecast_parent_v1 violation(s):\n"
                + "\n".join(self.violations)
            )


# --------------------------------------------------------------------------
# Normalisation helpers
# --------------------------------------------------------------------------


def to_records(rows: pd.DataFrame | Sequence[Mapping[str, Any]]) -> list[dict]:
    if isinstance(rows, pd.DataFrame):
        return rows.to_dict("records")
    return [dict(r) for r in rows]


def _missing(v: Any) -> bool:
    if v is None or v is pd.NA or v is pd.NaT:
        return True
    return isinstance(v, (float, np.floating)) and math.isnan(v)


def _is_int(v: Any) -> bool:
    return isinstance(v, (int, np.integer)) and not isinstance(v, (bool, np.bool_))


def _is_real(v: Any) -> bool:
    return (
        isinstance(v, (int, float, np.integer, np.floating))
        and not isinstance(v, (bool, np.bool_))
        and math.isfinite(float(v))
    )


def _is_hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(_HEX64.match(v))


def _timestamp(v: Any) -> datetime | None:
    """Timezone-aware UTC datetime, or None when naive, non-UTC or unparseable."""
    if isinstance(v, str):
        try:
            v = pd.Timestamp(v)
        except (ValueError, TypeError):
            return None
    if v is pd.NaT or not isinstance(v, datetime):
        return None
    if v.tzinfo is None or v.utcoffset() != timedelta(0):
        return None
    return v


def _components(v: Any) -> dict | None:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return None
    return dict(v) if isinstance(v, Mapping) else None


def _jsonable(v: Any) -> Any:
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [_jsonable(x) for x in v]
    if _missing(v):
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            raise ValueError("naive timestamp cannot be hashed")
        return pd.Timestamp(v).tz_convert("UTC").isoformat(timespec="microseconds")
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return float(v)
    return v


def _sort_key(r: Mapping[str, Any]) -> tuple:
    return tuple(int(r[k]) if _is_int(r.get(k)) else -1 for k in _KEY)


def compute_rows_sha256(rows: pd.DataFrame | Sequence[Mapping[str, Any]]) -> str:
    """SHA-256 of canonical JSON over rows sorted by key (ISO UTC times, NaN as null)."""
    out = []
    for r in sorted(to_records(rows), key=_sort_key):
        row = {k: _jsonable(v) for k, v in r.items()}
        if "mean_components" in row:
            row["mean_components"] = _jsonable(_components(r["mean_components"]))
        out.append(row)
    return sha256(canonical_json(out))


def scoring_rows(rows: pd.DataFrame | Sequence[Mapping[str, Any]]):
    """Rows eligible for scoring: warm-up rows removed. Same container type as input."""
    if isinstance(rows, pd.DataFrame):
        return rows.loc[~rows["is_warmup"].astype(bool)].reset_index(drop=True)
    return [dict(r) for r in rows if not bool(r.get("is_warmup"))]


# --------------------------------------------------------------------------
# Manifest
# --------------------------------------------------------------------------


def _counts(records: list[dict]) -> tuple[dict[str, int], dict[str, int]]:
    seasons: dict[str, int] = {}
    folds: dict[str, int] = {}
    for r in records:
        s, f = str(r.get("season")), str(r.get("fold"))
        seasons[s] = seasons.get(s, 0) + 1
        folds[f] = folds.get(f, 0) + 1
    return dict(sorted(seasons.items())), dict(sorted(folds.items()))


def build_manifest(
    rows: pd.DataFrame | Sequence[Mapping[str, Any]],
    *,
    producer: str,
    model_id: str,
    code_sha256: str,
    input_sha256: Mapping[str, str],
    fcs_mean_term_provenance: Mapping[str, Any],
    mean_components_additive: bool,
) -> dict:
    records = to_records(rows)
    season_counts, fold_counts = _counts(records)
    return {
        "schema_version": SCHEMA_VERSION,
        "producer": producer,
        "model_id": model_id,
        "code_sha256": code_sha256,
        "input_sha256": dict(input_sha256),
        "fcs_mean_term_provenance": _jsonable(dict(fcs_mean_term_provenance)),
        "mean_components_additive": bool(mean_components_additive),
        "row_count": len(records),
        "season_counts": season_counts,
        "fold_counts": fold_counts,
        "rows_sha256": compute_rows_sha256(records),
    }


def validate_manifest(manifest: Mapping[str, Any]) -> list[str]:
    """Structural violations of a manifest (no row comparison)."""
    v: list[str] = []
    missing = [k for k in _MANIFEST_FIELDS if k not in manifest]
    if missing:
        v.append(f"manifest: missing fields {missing}")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        v.append(f"manifest: schema_version must be {SCHEMA_VERSION!r}")
    for k in ("producer", "model_id"):
        if not (isinstance(manifest.get(k), str) and manifest[k].strip()):
            v.append(f"manifest: {k} must be a non-empty string")
    for k in ("code_sha256", "rows_sha256"):
        if not _is_hex64(manifest.get(k)):
            v.append(f"manifest: {k} must be a 64-hex string")
    inputs = manifest.get("input_sha256")
    if not (
        isinstance(inputs, Mapping)
        and inputs
        and all(isinstance(k, str) and k and _is_hex64(x) for k, x in inputs.items())
    ):
        v.append("manifest: input_sha256 must be a non-empty map of name to 64-hex")
    prov = manifest.get("fcs_mean_term_provenance")
    if not isinstance(prov, Mapping):
        v.append("manifest: fcs_mean_term_provenance must be an object")
    else:
        if prov.get("orientation") != ORIENTATION:
            v.append(
                f"manifest: fcs_mean_term_provenance.orientation must be {ORIENTATION!r}"
            )
        if not _is_int(prov.get("fit_through_season")):
            v.append(
                "manifest: fcs_mean_term_provenance.fit_through_season must be an integer"
            )
        if not _is_hex64(prov.get("parent_sha256")):
            v.append("manifest: fcs_mean_term_provenance.parent_sha256 must be 64-hex")
    if not isinstance(manifest.get("mean_components_additive"), bool):
        v.append("manifest: mean_components_additive must be a boolean")
    if not (_is_int(manifest.get("row_count")) and manifest["row_count"] >= 0):
        v.append("manifest: row_count must be a non-negative integer")
    for k in ("season_counts", "fold_counts"):
        counts = manifest.get(k)
        if not (
            isinstance(counts, Mapping) and all(_is_int(x) for x in counts.values())
        ):
            v.append(f"manifest: {k} must map labels to integer counts")
    return v


# --------------------------------------------------------------------------
# Row validation
# --------------------------------------------------------------------------


def _label(r: Mapping[str, Any]) -> str:
    return "(" + ",".join(str(r.get(k)) for k in _KEY) + ")"


def _validate_row(
    r: Mapping[str, Any], manifest: Mapping[str, Any], input_digest: str
) -> list[str]:
    errs: list[str] = []

    def bad(msg: str) -> None:
        errs.append(f"{_label(r)}: {msg}")

    for k in _INTEGERS:
        if not _is_int(r.get(k)):
            bad(f"{k} must be an integer")
    season = r.get("season")
    if _is_int(season):
        if int(season) in REFUSED_SEASONS:
            bad(f"season {int(season)} is forbidden")
        elif int(season) not in DEVELOPMENT_SEASONS:
            bad(f"season {int(season)} is not a development season")
        fts = r.get("fit_through_season")
        if _is_int(fts) and int(fts) >= int(season):
            bad("fit_through_season must be < season")

    if _is_int(r.get("home_team_id")) and r.get("home_team_id") == r.get(
        "away_team_id"
    ):
        bad("home_team_id and away_team_id must be distinct")

    if _missing(r.get("fold")):
        bad("fold is required")
    warm = r.get("is_warmup")
    if not isinstance(warm, (bool, np.bool_)):
        bad("is_warmup must be a boolean")
    elif warm:
        reason = r.get("warmup_reason")
        if not (isinstance(reason, str) and reason.strip()):
            bad("warm-up row needs a non-empty warmup_reason")

    ts = {k: _timestamp(r.get(k)) for k in _TIMESTAMPS}
    for k, t in ts.items():
        if t is None:
            bad(f"{k} must be a timezone-aware UTC timestamp")
    if all(t is not None for t in ts.values()):
        if not ts["inputs_available_at"] <= ts["cutoff_utc"]:
            bad("late row: inputs_available_at is after cutoff_utc")
        if not ts["cutoff_utc"] < ts["kickoff_utc"]:
            bad("cutoff_utc must be before kickoff_utc")

    hc, ac, pop = (
        r.get(k) for k in ("home_classification", "away_classification", "population")
    )
    if hc not in CLASSIFICATIONS or ac not in CLASSIFICATIONS:
        bad(
            "home/away classification must be 'fbs' or 'fcs' (quarantine unknowns first)"
        )
    if pop not in POPULATIONS:
        bad("population must be 'fbs_fbs' or 'fbs_fcs'")
    elif hc in CLASSIFICATIONS and ac in CLASSIFICATIONS:
        expected = {
            ("fbs", "fbs"): "fbs_fbs",
            ("fbs", "fcs"): "fbs_fcs",
            ("fcs", "fbs"): "fbs_fcs",
        }
        if expected.get((hc, ac)) != pop:
            bad(f"population {pop!r} disagrees with classes ({hc}, {ac})")

    for k in ("home_completed_games", "away_completed_games"):
        if not (_is_int(r.get(k)) and r[k] >= 0):
            bad(f"{k} must be a non-negative integer")
    for k in _FINITE:
        if not _is_real(r.get(k)):
            bad(f"{k} must be finite")
    for k in _POSITIVE:
        if not (_is_real(r.get(k)) and r[k] > 0):
            bad(f"{k} must be finite and > 0")

    comps = _components(r.get("mean_components"))
    if comps is None or not all(_is_real(x) for x in comps.values()):
        bad("mean_components must be an object of finite numbers")
    elif manifest.get("mean_components_additive") and _is_real(r.get("mu_margin")):
        gap = abs(sum(float(x) for x in comps.values()) - float(r["mu_margin"]))
        if gap > COMPONENT_TOLERANCE:
            bad(f"mean_components sum differs from mu_margin by {gap:.3g}")

    applied, term = r.get("fcs_mean_term_applied"), r.get("fcs_mean_term")
    reason = r.get("fcs_suppressed_reason")
    has_reason = isinstance(reason, str) and bool(reason.strip())
    if pop == "fbs_fcs":
        if _is_int(applied) and applied == 1:
            if not _is_real(term):
                bad("fcs_mean_term must be finite when applied")
        elif _is_int(applied) and applied == 0:
            if not has_reason:
                bad("fcs_mean_term suppressed without fcs_suppressed_reason")
        else:
            bad(
                "fcs_mean_term_applied must be 1 (applied exactly once) or 0 (suppressed)"
            )
    elif pop == "fbs_fbs" and not (
        _missing(applied) or (_is_int(applied) and applied == 0)
    ):
        bad("fbs_fbs rows must not apply an FCS mean term")

    if not _is_hex64(r.get("code_sha256")) or r.get("code_sha256") != manifest.get(
        "code_sha256"
    ):
        bad("code_sha256 disagrees with manifest")
    if not _is_hex64(r.get("input_sha256")) or r.get("input_sha256") != input_digest:
        bad("input_sha256 disagrees with manifest input_sha256 digest")
    return errs


def validate(
    rows: pd.DataFrame | Sequence[Mapping[str, Any]], manifest: Mapping[str, Any]
) -> ValidationReport:
    """Validate rows against the schema and manifest; collects every violation."""
    report = ValidationReport(violations=validate_manifest(manifest))
    records = to_records(rows)
    try:
        input_digest = sha256(canonical_json(manifest.get("input_sha256")))
    except (TypeError, ValueError):
        input_digest = ""

    seen: dict[tuple, int] = {}
    for r in records:
        key = tuple(r.get(k) for k in _KEY)
        seen[key] = seen.get(key, 0) + 1
        report.violations.extend(_validate_row(r, manifest, input_digest))
    report.violations.extend(
        f"{k}: duplicate key ({n} rows)" for k, n in seen.items() if n > 1
    )

    if manifest.get("row_count") != len(records):
        report.violations.append(
            f"manifest: row_count {manifest.get('row_count')} != {len(records)} rows"
        )
    season_counts, fold_counts = _counts(records)
    for name, observed in (
        ("season_counts", season_counts),
        ("fold_counts", fold_counts),
    ):
        declared = manifest.get(name)
        if (
            isinstance(declared, Mapping)
            and {str(a): b for a, b in declared.items()} != observed
        ):
            report.violations.append(f"manifest: {name} disagree with rows")
    try:
        if manifest.get("rows_sha256") != compute_rows_sha256(records):
            report.violations.append("manifest: rows_sha256 disagrees with rows")
    except (TypeError, ValueError) as exc:
        report.violations.append(f"manifest: rows cannot be hashed ({exc})")
    return report


# --------------------------------------------------------------------------
# Schedule cross-check
# --------------------------------------------------------------------------


def verify_completed_counts(
    rows: pd.DataFrame | Sequence[Mapping[str, Any]], schedule: pd.DataFrame
) -> ValidationReport:
    """Recompute FBS-side completed-game counts from ``schedule`` and compare.

    Also checks each row's home/away IDs against the schedule, which catches a
    team reversal. A side's count is the number of completed schedule games in the
    same season, involving that team, with ``start_date`` strictly before the
    row's ``kickoff_utc``. FCS-side counts cannot be recomputed (FCS-vs-FCS games
    are absent) and are listed in ``unverified``, not as violations.
    """
    report = ValidationReport()
    sched = schedule.copy()
    sched["_start"] = pd.to_datetime(sched["start_date"], utc=True)
    completed = sched[sched["completed"].astype(bool)]
    by_game = sched.drop_duplicates(["season", "game_id"]).set_index(
        ["season", "game_id"]
    )

    for r in to_records(rows):
        label = _label(r)
        key = (r.get("season"), r.get("game_id"))
        if key not in by_game.index:
            report.violations.append(f"{label}: game not in schedule")
            continue
        game = by_game.loc[key]
        for side, col in (("home", "home_id"), ("away", "away_id")):
            if r.get(f"{side}_team_id") != game[col]:
                report.violations.append(
                    f"{label}: {side}_team_id {r.get(f'{side}_team_id')} != schedule {game[col]}"
                    " (team reversal or wrong ID)"
                )
        kickoff = _timestamp(r.get("kickoff_utc"))
        if kickoff is None:
            report.violations.append(f"{label}: kickoff_utc unusable for count check")
            continue
        prior = completed[
            (completed["season"] == r.get("season")) & (completed["_start"] < kickoff)
        ]
        for side in ("home", "away"):
            tid = r.get(f"{side}_team_id")
            if r.get(f"{side}_classification") != "fbs":
                report.unverified.append(f"{label}: {side} count (FCS side)")
                continue
            n = int(((prior["home_id"] == tid) | (prior["away_id"] == tid)).sum())
            if r.get(f"{side}_completed_games") != n:
                report.violations.append(
                    f"{label}: {side}_completed_games {r.get(f'{side}_completed_games')}"
                    f" != recomputed {n}"
                )
    return report
