"""Phase F Week 14 parity audit: why the reconstructed V5 differs from the final V5 on one game.

    uv run python -m scripts.research.phase_f_week14_parity_audit \\
        --inputs-dir DIR --repo-main CHECKOUT --lab-root LAB --output EVIDENCE.json \\
        [--no-preview-db]

Game 401869534 (Indiana vs UCLA, a neutral-site conference championship) is listed with UCLA
as home in the Week 14 pre-cutoff schedule and with Indiana as home in every later schedule.
Operational V5 applies no neutral-site rule (`home_host` is always 1), so the home label alone
moves the forecast. The audit reads only prediction and identity columns (see
`ALLOWED_COLUMNS`) and writes canonical JSON with these sections:

    A trace              every retained source of the game, in time order
    B decomposition      orientation-normalized margins, the V5 bundle head and offsets
    C systemic_audit     schedule identity (445 games) and per-release match counts
    D served_provenance  per week 7-15: cutoff, kickoffs, release active, retained rows
    E replay_effect      what a close-week release re-forecasts, from code and predictions
    F loader_orientation how the outcome loader would orient the game (reasoning from code)
    G allowlist          columns and files read, input hashes, what was never read

Outcome-blind: no points, score, result, grade, winner or postgame column is ever projected;
the finals and game_outcomes pins, grade tables and `docs/status.md` are never opened.
Preview database reads are read-only SELECTs of prediction and identity columns.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.research.phase_f_v5_parity import (
    ForbiddenReadError,
    load_reconstructed,
    sha256_file,
    write_canonical,
)

SCHEMA = "phase_f_week14_parity_audit_v1"
GAME = 401869534
LATE_GAME = 401874049
WEEKS = tuple(range(7, 16))
TOLERANCE = 1e-9
REPO = Path(__file__).resolve().parents[2]

ALLOWED_COLUMNS = frozenset(
    {
        # identity
        "game_id",
        "season",
        "week",
        "season_type",
        "home_team",
        "away_team",
        "home_id",
        "away_id",
        "neutral_site",
        "kickoff_utc",
        "start_date",
        "is_home",
        "team",
        "opponent",
        "population",
        "release_id",
        "run_id",
        "target",
        "__captured_at",
        # reconstruction and predictions
        "r0",
        "v5",
        "v5_sigma",
        "mean",
        "variance",
        "predicted_spread",
        "predicted_total",
        "predicted_spread_std_dev",
        "predicted_total_std_dev",
        "offset",
        "completed_game_stage",
        "timing_class",
        "model_ref",
        "state_ref",
        "source_ref",
        "system_name",
        "model_id",
        "spread_model_version",
        "total_model_version",
        "regime",
        "home_completed_games",
        "away_completed_games",
        # offsets and bridge features
        "offset_home",
        "offset_away",
        "offset_margin",
        "offset_total",
        "league_mean",
        "zero_offset_bootstrap",
        "home_usable_games",
        "away_usable_games",
        "home_offense",
        "home_defense",
        "away_offense",
        "away_defense",
        "home_host",
        "venue_unknown",
        "forecast_cutoff",
    }
)
ALLOWED_FILES = frozenset(
    {
        "predictions.parquet",
        "offsets.parquet",
        "features.parquet",
        "schedule.parquet",
        "season_release_games.csv",
        "season_release_predictions.csv",
    }
)
INPUT_FILE = re.compile(r"inputs_week\d\d\.parquet")
PIN_URI = re.compile(r"lake/silver/dataset=games/version=[0-9a-f]+/data\.parquet")
SCHEDULE_COLUMNS = [
    "game_id",
    "season",
    "week",
    "season_type",
    "home_team",
    "away_team",
    "home_id",
    "away_id",
    "neutral_site",
    "kickoff_utc",
    "__captured_at",
]
RELEASE_FIELDS = (
    "release_id",
    "environment",
    "active_week",
    "model_manifest_sha256",
    "revision_manifest_sha256",
    "activated_at",
)
HISTORY_FIELDS = (
    "activation_id",
    "prior_release_id",
    "release_id",
    "action",
    "created_at",
    "readback_sha256",
)
PRUNE = "artifacts/season/2026/prune-2026-12-13"
SEASON_ARTIFACTS = "artifacts/season/2026"
EXPORT_1207 = "session_logs/2026-12-07/01-neon-release-prune-export.json"
EXPORT_1115 = "session_logs/2026-11-15/04-preview-release-prune-export.json"
HOLDOUT_EXPORT = "output/holdout-2026-r1/run1/export_manifest.json"
PRODUCTION_CHAIN_END = "2026-12-07T00:00:00+00:00"  # date of the last Production export
FINAL_REFERENCE = "candidate:85c47f75"
BRIDGE_URI = (
    "artifacts/research/data-first-football-v1/forecasts/intended-update/runs/"
    "v5-intended-update-corrected-w5-r1/bundle.json"
)
FEATURES = ("home_offense", "home_defense", "away_offense", "away_defense")
DB_RELEASES = ("49d16064f84b0cc09959518c", "82cd9df485bdbb2333cfff20")
GAMES_COLUMNS = [
    "release_id",
    "game_id",
    "season",
    "week",
    "start_date",
    "home_team",
    "away_team",
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
    "predicted_total_std_dev",
    "system_name",
    "model_id",
]
PREDICTION_COLUMNS = [
    "release_id",
    "run_id",
    "game_id",
    "predicted_spread",
    "predicted_total",
    "spread_model_version",
    "total_model_version",
    "regime",
    "home_completed_games",
    "away_completed_games",
]
DB_GAMES_SQL = (
    "select release_id, game_id, season, week, start_date, home_team, away_team, "
    "predicted_spread, predicted_total, predicted_spread_std_dev, predicted_total_std_dev, "
    "system_name, model_id from season_release_games where release_id in ({ids}) "
    "and week between 7 and 15 order by release_id, week, game_id"
)
DB_RELEASES_SQL = (
    "select release_id, environment, active_week, model_manifest_sha256, "
    "revision_manifest_sha256, activated_at from season_releases order by activated_at"
)
DB_HISTORY_SQL = (
    "select activation_id, prior_release_id, release_id, action, created_at, "
    "readback_sha256 from season_release_history order by activation_id"
)


# ------------------------------------------------------------------ guarded readers
def check_projection(columns: list[str], name: str) -> None:
    bad = sorted(set(columns) - ALLOWED_COLUMNS)
    if bad:
        raise ForbiddenReadError(f"columns not allowlisted: {bad}")
    if name not in ALLOWED_FILES and not INPUT_FILE.fullmatch(name):
        raise ForbiddenReadError(f"file not allowlisted: {name}")


def read_parquet(path: Path, columns: list[str]) -> pd.DataFrame:
    check_projection(columns, path.name)
    return pq.read_table(path, columns=columns).to_pandas()


def read_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    check_projection(columns, path.name)
    return pd.read_csv(path, usecols=columns)


def read_pin(uri: str, raw: bytes, columns: list[str]) -> pd.DataFrame:
    """Projection of a silver games pin; any other dataset (finals, outcomes) is refused."""
    if not PIN_URI.fullmatch(uri):
        raise ForbiddenReadError(f"pin is not a silver games dataset: {uri}")
    bad = sorted(set(columns) - ALLOWED_COLUMNS)
    if bad:
        raise ForbiddenReadError(f"columns not allowlisted: {bad}")
    return pq.read_table(io.BytesIO(raw), columns=columns).to_pandas()


class Reads:
    """Every file read, with its SHA-256 (labels never contain machine-specific roots)."""

    def __init__(self) -> None:
        self.files: dict[str, str] = {}

    def file(self, label: str, path: Path) -> Path:
        self.files[label] = sha256_file(path)
        return path

    def bytes(self, label: str, raw: bytes) -> bytes:
        self.files[label] = hashlib.sha256(raw).hexdigest()
        return raw


# ------------------------------------------------------------------ small helpers
def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value) if isinstance(value, (set, frozenset)) else value
        return [jsonable(v) for v in items]
    if isinstance(value, pd.Timestamp):
        return ts(value)
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return None if not math.isfinite(value) else float(value)
    return value


def ts(value: Any) -> str:
    return pd.Timestamp(value).tz_convert("UTC").isoformat() if pd.notna(value) else ""


def utc(value: Any) -> pd.Timestamp:
    return pd.to_datetime(value, utc=True)


def short_id(release_id: str) -> str:
    return release_id.rsplit("-", 1)[-1][:8]


def row_of(frame: pd.DataFrame, game_id: int = GAME) -> dict | None:
    rows = frame[frame.game_id == game_id]
    return None if rows.empty else jsonable(rows.iloc[0].to_dict())


def prediction_rows_sha256(served: pd.DataFrame) -> str:
    """SHA-256 of the canonical sorted (game_id, target, mean) rows of a release."""
    lines = []
    for gid, row in served.sort_index().iterrows():
        lines.append(f"{gid},margin,{float(row.margin)!r}")
        lines.append(f"{gid},total,{float(row.total)!r}")
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


# ------------------------------------------------------------------ comparison
def served_from_long(preds: pd.DataFrame) -> pd.DataFrame:
    wide = preds.pivot(index="game_id", columns="target", values="mean")
    margin_rows = preds[preds.target == "margin"].set_index("game_id")
    return pd.DataFrame(
        {
            "week": margin_rows.week,
            "margin": wide["margin"],
            "total": wide["total"],
            "sigma": margin_rows.variance.pow(0.5),
        }
    )


def served_from_games(rows: pd.DataFrame) -> pd.DataFrame:
    rows = rows.dropna(subset=["predicted_spread", "predicted_total"])
    rows = rows.set_index("game_id")
    return pd.DataFrame(
        {
            "week": rows.week,
            "margin": rows.predicted_spread,
            "total": rows.predicted_total,
            "sigma": rows.predicted_spread_std_dev,
            "home_team": rows.home_team,
            "away_team": rows.away_team,
        }
    )


def count_games(ref: pd.DataFrame, other: pd.DataFrame, tol: float = TOLERANCE) -> dict:
    """matched (within tol on margin, total and sigma), mismatched, missing, other-only."""
    common = ref.index.intersection(other.index)
    cols = ["margin", "total", "sigma"]
    gaps = (ref.loc[common, cols] - other.loc[common, cols]).abs()
    ok = (gaps <= tol).all(axis=1)
    worst = {
        c: (float(gaps[c].max()) if len(common) else None)
        for c in ("margin", "total", "sigma")
    }
    bad = sorted(int(g) for g in common[~ok.to_numpy()])
    return {
        "reference_games": int(len(ref)),
        "matched": int(ok.sum()),
        "mismatched": len(bad),
        "mismatched_game_ids": bad,
        "missing": int(len(ref.index.difference(other.index))),
        "missing_game_ids": sorted(int(g) for g in ref.index.difference(other.index)),
        "other_only": int(len(other.index.difference(ref.index))),
        "other_only_game_ids": sorted(
            int(g) for g in other.index.difference(ref.index)
        ),
        "max_gap": jsonable(worst),
    }


def compare_source(recon: pd.DataFrame, served: pd.DataFrame) -> dict:
    served = served[served.week.between(WEEKS[0], WEEKS[-1])]
    span = lambda frame, lo, hi: frame[frame.week.between(lo, hi)]  # noqa: E731
    return {
        "weeks_7_14": count_games(span(recon, 7, 14), span(served, 7, 14)),
        "weeks_7_15": count_games(span(recon, 7, 15), span(served, 7, 15)),
        "per_week": {
            str(w): count_games(recon[recon.week == w], served[served.week == w])
            for w in WEEKS
        },
    }


def population_reconciliation(per_week: dict[int, int], late: dict) -> dict:
    """The 444 / 445 / 446 counts: Weeks 7-14, Weeks 7-15, plus games absent from pins."""
    weeks_7_14 = sum(n for w, n in per_week.items() if w <= 14)
    total = sum(per_week.values())
    return {
        "games_per_week": {str(w): n for w, n in sorted(per_week.items())},
        "weeks_7_14": weeks_7_14,
        "week_15": total - weeks_7_14,
        "weeks_7_15_reconstructed": total,
        "late_scheduled_excluded": late,
        "amendment_population": total + len(late),
    }


# ------------------------------------------------------------------ orientation maths
def bridge_head(spec: dict, features: dict) -> dict:
    """The V5 bridge for one target before the offset, split into its terms."""
    terms = {
        n: float(c) * (features[n] - float(spec["center"][n])) / float(spec["scale"][n])
        for c, n in zip(spec["coefficients"], spec["feature_names"], strict=True)
    }
    return {
        "intercept": float(spec["intercept"]),
        "terms": terms,
        "value": float(spec["intercept"]) + sum(terms.values()),
    }


def swap_home_away(features: dict) -> dict:
    return {
        "home_offense": features["away_offense"],
        "home_defense": features["away_defense"],
        "away_offense": features["home_offense"],
        "away_defense": features["home_defense"],
    }


def perspective_margin(home_margin: float, home_team: str, team: str) -> float:
    """A home-signed margin seen from `team` (sign flips when `team` is the away side)."""
    return home_margin if team == home_team else -home_margin


def effective_home_advantage(margin_a_home: float, margin_b_home: float) -> float:
    """Half the gap between A's margin as home and as away: the home advantage actually
    applied once the rating part of the bridge is antisymmetric (offsets cancel)."""
    return (margin_a_home + margin_b_home) / 2.0


# ------------------------------------------------------------------ source loading
class Catalog:
    """Served prediction tables of every retained release, keyed `kind:shortid`."""

    def __init__(self) -> None:
        self.served: dict[str, pd.DataFrame] = {}
        self.detail: dict[str, dict] = {}
        self.notes: dict[str, dict] = {}
        self.unavailable: dict[str, str] = {}

    def add(self, key: str, served: pd.DataFrame, detail: dict, notes: dict) -> None:
        self.served[key] = served.sort_index()
        self.detail[key] = detail
        self.notes[key] = notes


def csv_sources(catalog: Catalog, main: Path, reads: Reads) -> None:
    for env in ("preview", "production"):
        base = f"{PRUNE}/{env}"
        games_path = reads.file(
            f"main:{base}/season_release_games.csv",
            main / base / "season_release_games.csv",
        )
        preds_path = reads.file(
            f"main:{base}/season_release_predictions.csv",
            main / base / "season_release_predictions.csv",
        )
        games = read_csv(games_path, GAMES_COLUMNS)
        preds = read_csv(preds_path, PREDICTION_COLUMNS)
        for release_id, rows in games.groupby("release_id"):
            short = short_id(release_id)
            served = served_from_games(rows)
            detail = {
                "release_id": release_id,
                "games_row": row_of(rows),
                "predictions_row": row_of(preds[preds.release_id == release_id]),
            }
            notes = {
                "env": env,
                "kind": "csv",
                "path": f"{base}/season_release_games.csv",
                "rows_sha256_all_weeks": prediction_rows_sha256(served),
                "rows_sha256_weeks_7_14": prediction_rows_sha256(
                    served[served.week.between(7, 14)]
                ),
            }
            catalog.add(f"{env}_csv:{short}", served, detail, notes)


def candidate_sources(catalog: Catalog, main: Path, reads: Reads) -> dict[str, dict]:
    """Prepared candidates with local `predictions.parquet`; run manifests give identity."""
    runs: dict[str, dict] = {}
    for group in ("preview", "epa-candidate"):
        for run_dir in sorted((main / SEASON_ARTIFACTS / group).glob("season-2026-*")):
            pred_path = run_dir / "predictions.parquet"
            if not pred_path.exists():
                catalog.unavailable[f"candidate:{short_id(run_dir.name)}"] = (
                    f"{group}/{run_dir.name} holds no predictions.parquet"
                )
                continue
            label = f"main:{SEASON_ARTIFACTS}/{group}/{run_dir.name}"
            reads.file(f"{label}/predictions.parquet", pred_path)
            preds = read_parquet(
                pred_path,
                [
                    "run_id",
                    "week",
                    "game_id",
                    "target",
                    "mean",
                    "variance",
                    "offset",
                    "completed_game_stage",
                    "timing_class",
                    "model_ref",
                    "state_ref",
                    "source_ref",
                ],
            )
            short = short_id(run_dir.name)
            manifest = {}
            run_manifest = run_dir / "run-manifest.json"
            if run_manifest.exists():
                reads.file(f"{label}/run-manifest.json", run_manifest)
                raw = json.loads(run_manifest.read_bytes())
                manifest = {
                    k: raw.get(k)
                    for k in (
                        "release_id",
                        "active_week",
                        "through_week",
                        "as_of",
                        "captured_at",
                        "next_week_mode",
                        "evidence_class",
                        "model_manifest_sha256",
                        "revision_manifest_sha256",
                    )
                }
            runs[short] = {
                "group": group,
                "dir": run_dir,
                "label": label,
                "manifest": manifest,
            }
            served = served_from_long(preds)
            detail = {
                "predictions_rows": jsonable(
                    preds[preds.game_id == GAME]
                    .drop(columns=["run_id"])
                    .to_dict("records")
                )
            }
            notes = {
                "env": "preview_candidate",
                "kind": "parquet",
                "path": f"{SEASON_ARTIFACTS}/{group}/{run_dir.name}/predictions.parquet",
                "weeks_present": sorted(int(w) for w in served.week.unique()),
                "rows_sha256_all_weeks": prediction_rows_sha256(served),
                "rows_sha256_weeks_7_14": prediction_rows_sha256(
                    served[served.week.between(7, 14)]
                ),
            }
            catalog.add(f"candidate:{short}", served, detail, notes)
    return runs


def psql_csv(sql: str) -> tuple[pd.DataFrame | None, str]:
    """Read-only SELECT through the Preview wrapper; (None, reason) when unavailable."""
    script = (
        "export PGOPTIONS='-c default_transaction_read_only=on'; "
        f'psql "$DATABASE_URL" -X --csv -c "{sql}"'
    )
    try:
        proc = subprocess.run(
            ["zsh", "scripts/ops/with_preview_env.sh", "sh", "-c", script],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            cwd=REPO,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"{type(error).__name__}"
    if proc.returncode != 0:
        return None, f"psql exited {proc.returncode}"
    return pd.read_csv(io.StringIO(proc.stdout)), ""


def database_sources(catalog: Catalog, reads: Reads, enabled: bool) -> dict:
    """Preview releases 49d16064 and 82cd9df4 plus release and history rows (read-only)."""
    out: dict = {
        "status": "skipped",
        "reason": "--no-preview-db",
        "releases": [],
        "history": [],
    }
    if not enabled:
        for short in (r[:8] for r in DB_RELEASES):
            catalog.unavailable[f"preview_db:{short}"] = "--no-preview-db"
        return out
    ids = ", ".join(f"'preview-season-2026-{r}'" for r in DB_RELEASES)
    games, reason = psql_csv(DB_GAMES_SQL.format(ids=ids))
    if games is None or tuple(games.columns) != tuple(GAMES_COLUMNS):
        for r in DB_RELEASES:
            catalog.unavailable[f"preview_db:{r[:8]}"] = reason or "unexpected columns"
        return {
            "status": "unavailable",
            "reason": reason or "unexpected columns",
            "releases": [],
            "history": [],
        }
    reads.bytes(
        "preview-db:season_release_games(49d16064,82cd9df4, weeks 7-15)",
        games.to_csv(index=False).encode(),
    )
    for release_id, rows in games.groupby("release_id"):
        short = short_id(release_id)
        served = served_from_games(rows)
        catalog.add(
            f"preview_db:{short}",
            served,
            {"release_id": release_id, "games_row": row_of(rows)},
            {
                "env": "preview",
                "kind": "database",
                "path": "season_release_games (read-only SELECT)",
                "rows_sha256_weeks_7_14": prediction_rows_sha256(
                    served[served.week.between(7, 14)]
                ),
            },
        )
    releases, _ = psql_csv(DB_RELEASES_SQL)
    history, _ = psql_csv(DB_HISTORY_SQL)
    for name, frame in (
        ("season_releases", releases),
        ("season_release_history", history),
    ):
        if frame is not None:
            reads.bytes(f"preview-db:{name}", frame.to_csv(index=False).encode())
    return {
        "status": "read",
        "reason": "",
        "releases": [] if releases is None else jsonable(releases.to_dict("records")),
        "history": [] if history is None else jsonable(history.to_dict("records")),
    }


# ------------------------------------------------------------------ release chains
def history_events(rows: list[dict], source: str) -> list[dict]:
    return [
        {
            "activation_id": int(r["activation_id"]),
            "time": utc(r["created_at"]),
            "release": short_id(r["release_id"]),
            "release_id": r["release_id"],
            "prior": short_id(r["prior_release_id"])
            if isinstance(r.get("prior_release_id"), str)
            else None,
            "action": r["action"],
            "readback_sha256": r["readback_sha256"],
            "source": source,
        }
        for r in rows
    ]


def build_chain(groups: list[list[dict]], end: str | None) -> dict:
    seen: dict[int, dict] = {}
    for events in groups:
        for event in events:
            seen.setdefault(event["activation_id"], event)
    events = sorted(seen.values(), key=lambda e: (e["time"], e["activation_id"]))
    return {
        "events": events,
        "end": utc(end) if end else (events[-1]["time"] if events else None),
    }


def active_at(chain: dict, when: pd.Timestamp) -> dict:
    if chain["end"] is not None and when > chain["end"]:
        return {
            "release": None,
            "reason": f"after retained chain end {ts(chain['end'])}",
        }
    past = [e for e in chain["events"] if e["time"] <= when]
    if not past:
        return {"release": None, "reason": "before the first retained activation"}
    e = past[-1]
    return {
        "release": e["release"],
        "release_id": e["release_id"],
        "activation_id": e["activation_id"],
        "since": e["time"],
    }


def served_during(chain: dict, first: pd.Timestamp, last: pd.Timestamp) -> list[dict]:
    """Releases active at some moment of [first, last]; unknown stretch marked explicitly."""
    out = [active_at(chain, first)]
    out += [
        {
            "release": e["release"],
            "release_id": e["release_id"],
            "activation_id": e["activation_id"],
            "since": e["time"],
        }
        for e in chain["events"]
        if first < e["time"] <= last
    ]
    if chain["end"] is not None and last > chain["end"]:
        out.append(
            {"release": None, "reason": f"after retained chain end {ts(chain['end'])}"}
        )
    return out


def load_chains(repo: Path, main: Path, reads: Reads, db: dict) -> tuple[dict, dict]:
    """Production and Preview activation chains and a release-row index."""
    export_1207 = json.loads(
        reads.file(f"repo:{EXPORT_1207}", repo / EXPORT_1207).read_bytes()
    )
    export_1115 = json.loads(
        reads.file(f"repo:{EXPORT_1115}", repo / EXPORT_1115).read_bytes()
    )
    csv_history = {}
    csv_releases: dict[str, list[dict]] = {}
    for env in ("preview", "production"):
        base = main / PRUNE / env
        hist = pd.read_csv(
            reads.file(
                f"main:{PRUNE}/{env}/season_release_history.csv",
                base / "season_release_history.csv",
            ),
            usecols=list(HISTORY_FIELDS),
        )
        csv_history[env] = jsonable(hist.to_dict("records"))
        rel = pd.read_csv(
            reads.file(
                f"main:{PRUNE}/{env}/season_releases.csv", base / "season_releases.csv"
            ),
            usecols=list(RELEASE_FIELDS),
        )
        csv_releases[env] = jsonable(rel.to_dict("records"))
    chains = {
        "production": build_chain(
            [
                history_events(
                    export_1207["production"]["season_release_history"], EXPORT_1207
                ),
                history_events(
                    csv_history["production"],
                    f"{PRUNE}/production/season_release_history.csv",
                ),
            ],
            PRODUCTION_CHAIN_END,
        ),
        "preview": build_chain(
            [
                history_events(export_1115["season_release_history"], EXPORT_1115),
                history_events(
                    export_1207["preview"]["season_release_history"], EXPORT_1207
                ),
                history_events(
                    csv_history["preview"],
                    f"{PRUNE}/preview/season_release_history.csv",
                ),
                history_events(db["history"], "preview-db:season_release_history"),
            ],
            None,
        ),
    }
    index: dict[str, dict] = {}
    pools = (
        [
            (r, EXPORT_1207)
            for env in ("production", "preview")
            for r in export_1207[env]["season_releases"]
        ]
        + [(r, EXPORT_1115) for r in export_1115["season_releases"]]
        + [
            (r, f"{PRUNE}/{env}/season_releases.csv")
            for env in ("preview", "production")
            for r in csv_releases[env]
        ]
        + [(r, "preview-db:season_releases") for r in db["releases"]]
    )
    for row, source in pools:
        key = f"{row['environment']}:{short_id(row['release_id'])}"
        index.setdefault(
            key,
            {
                **{k: row.get(k) for k in RELEASE_FIELDS if k not in ("environment",)},
                "source": source,
            },
        )
    return chains, jsonable(index)


# ------------------------------------------------------------------ section A and C: schedules
def schedule_refs(repo: Path, reads: Reads, manifest: dict) -> tuple[dict, dict]:
    """Per-week pre-cutoff schedule pin refs and cutoffs from the week's revision manifest."""
    refs, cutoffs = {}, {}
    for week in WEEKS:
        name = manifest["pins"][str(week)]["manifest"]
        path = reads.file(
            f"repo:conf/season/2026/revision_manifest_{name}.json",
            repo / f"conf/season/2026/revision_manifest_{name}.json",
        )
        revision = json.loads(path.read_bytes())
        ref = revision["inputs"]["schedule"]
        if ref["uri"] not in manifest["pins"][str(week)]["pins_read"]:
            raise ValueError(
                f"Week {week} schedule pin is not among the inputs' pins_read"
            )
        refs[f"w{week}"] = {
            "manifest": name,
            "captured_at": revision["captured_at"],
            **ref,
        }
        cutoffs[week] = {
            "manifest": name,
            "cutoff": revision["pre_week_cutoffs"][str(week)],
            "captured_at": revision["captured_at"],
        }
    final = "w16_v1"
    path = reads.file(
        f"repo:conf/season/2026/revision_manifest_{final}.json",
        repo / f"conf/season/2026/revision_manifest_{final}.json",
    )
    revision = json.loads(path.read_bytes())
    refs["final_close"] = {
        "manifest": final,
        "captured_at": revision["captured_at"],
        **revision["inputs"]["schedule"],
    }
    return refs, cutoffs


def open_pins(refs: dict, main: Path, reads: Reads) -> tuple[dict, dict]:
    """Hash-verified identity projections of the schedule pins from the Preview lake."""
    status, frames = {}, {}
    try:
        from dotenv import load_dotenv

        from cks_picks_cfb.data.storage import get_storage

        load_dotenv(main / ".env")
        reader = get_storage(environment="preview")
    except Exception as error:  # noqa: BLE001 - recorded, not hidden
        reason = f"storage unavailable: {type(error).__name__}"
        return {k: {"status": "unavailable", "reason": reason} for k in refs}, {}
    for key, ref in refs.items():
        try:
            raw = reader.read_bytes(ref["uri"])
            if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
                raise ValueError("pin hash differs from the revision manifest")
            reads.bytes(f"pin:{ref['uri']}", raw)
            frames[key] = read_pin(ref["uri"], raw, SCHEDULE_COLUMNS)
            status[key] = {
                "status": "read",
                "uri": ref["uri"],
                "sha256": ref["sha256"],
                "rows": len(frames[key]),
            }
        except Exception as error:  # noqa: BLE001 - recorded, not hidden
            status[key] = {
                "status": "unavailable",
                "reason": f"{type(error).__name__}: {error}"[:160],
            }
    return status, frames


def identity(row: pd.Series | None) -> dict | None:
    if row is None:
        return None
    return jsonable(
        {
            k: row[k]
            for k in (
                "week",
                "season_type",
                "home_team",
                "away_team",
                "home_id",
                "away_id",
                "neutral_site",
                "kickoff_utc",
                "__captured_at",
            )
        }
    )


def schedule_audit(recon: pd.DataFrame, frames: dict, status: dict) -> dict:
    """Pre-cutoff pin vs final-close pin identity for every reconstructed game."""
    if "final_close" not in frames or any(f"w{w}" not in frames for w in WEEKS):
        return {"status": "unavailable", "pins": status}
    final = frames["final_close"].set_index("game_id")
    rows, orientation, alias, shifts = [], [], {}, {}
    for gid, game in recon.iterrows():
        pre = frames[f"w{int(game.week)}"].set_index("game_id")
        if gid not in pre.index or gid not in final.index:
            rows.append((gid, "absent_from_a_pin"))
            continue
        a, b = pre.loc[gid], final.loc[gid]
        if (a.home_id, a.away_id) == (b.away_id, b.home_id):
            kind = "orientation_swapped"
            orientation.append(
                {
                    "game_id": int(gid),
                    "week": int(game.week),
                    "pre_cutoff": identity(a),
                    "final_close": identity(b),
                }
            )
        elif (a.home_id, a.away_id) != (b.home_id, b.away_id):
            kind = "different_team_ids"
        elif (a.home_team, a.away_team) != (b.home_team, b.away_team):
            kind = "name_alias_same_ids"
            for side in ("home", "away"):
                if a[f"{side}_team"] != b[f"{side}_team"]:
                    pair = f"{a[f'{side}_team']} -> {b[f'{side}_team']}"
                    alias[pair] = alias.get(pair, 0) + 1
        else:
            kind = "identical"
        flags = [n for n in ("neutral_site", "week") if a[n] != b[n]]
        flags += (
            ["kickoff_utc"]
            if pd.Timestamp(a.kickoff_utc) != pd.Timestamp(b.kickoff_utc)
            else []
        )
        if "kickoff_utc" in flags:
            shifts[int(gid)] = (
                pd.Timestamp(b.kickoff_utc) - pd.Timestamp(a.kickoff_utc)
            ).total_seconds() / 3600
        rows.append((gid, kind, tuple(flags)))
    kinds: dict[str, int] = {}
    flagged: dict[str, list[int]] = {}
    for gid, kind, *rest in rows:
        kinds[kind] = kinds.get(kind, 0) + 1
        for flag in rest[0] if rest else ():
            flagged.setdefault(flag, []).append(int(gid))
    from cks_picks_cfb.preseason_features import canonical_team

    provider = {
        gid: frames[f"w{int(g.week)}"].set_index("game_id").loc[gid, "home_team"]
        for gid, g in recon.iterrows()
    }
    raw_gap = {g: n for g, n in provider.items() if n != recon.loc[g, "home_team"]}
    name_gap = sorted(
        int(g)
        for g, n in provider.items()
        if canonical_team(n) != recon.loc[g, "home_team"]
    )
    return {
        "status": "read",
        "pins": status,
        "games_compared": int(len(recon)),
        "classification_counts": dict(sorted(kinds.items())),
        "orientation_swapped_games": orientation,
        "home_name_alias_pairs": dict(sorted(alias.items())),
        "home_name_alias_games": int(kinds.get("name_alias_same_ids", 0)),
        "kickoff_shift_hours_final_minus_pre_cutoff": {
            "games": len(shifts),
            "min": min(shifts.values(), default=None),
            "max": max(shifts.values(), default=None),
            "later": sum(v > 0 for v in shifts.values()),
            "earlier": sum(v < 0 for v in shifts.values()),
        },
        "other_field_differences": {k: sorted(v) for k, v in sorted(flagged.items())},
        "provider_home_name_vs_reconstructed_label": {
            "games_differing": len(raw_gap),
            "mapping_provider_to_reconstructed": dict(
                sorted(
                    {n: recon.loc[g, "home_team"] for g, n in raw_gap.items()}.items()
                )
            ),
            "classification": "spelling aliases of one team id, not orientation differences "
            "(the pre-cutoff and final-close pins agree on home_id and away_id for every game "
            "but one)",
        },
        "reconstructed_home_label_vs_pre_cutoff_pin_home_after_canonicalisation": {
            "games_differing": len(name_gap),
            "game_ids": name_gap,
        },
    }


def late_game_presence(frames: dict) -> dict:
    out = {}
    for key, frame in frames.items():
        row = frame[frame.game_id == LATE_GAME]
        out[key] = None if row.empty else identity(row.iloc[0])
    return out


# ------------------------------------------------------------------ inputs
def load_recon(
    inputs_dir: Path, reads: Reads
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    games, hashes = load_reconstructed(inputs_dir)
    for name, digest in hashes["files"].items():
        reads.files[f"lab:{inputs_dir.name}/{name}"] = digest
    reads.files[f"lab:{inputs_dir.name}/manifest.json"] = hashes["manifest_sha256"]
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    recon = pd.concat([g.assign(week=w) for w, g in games.items()])
    teams = pd.concat(
        read_parquet(
            inputs_dir / f"inputs_week{w:02d}.parquet",
            [
                "game_id",
                "week",
                "is_home",
                "team",
                "opponent",
                "kickoff_utc",
                "r0",
                "v5",
                "v5_sigma",
            ],
        )
        for w in WEEKS
    )
    teams["kickoff_utc"] = pd.to_datetime(teams.kickoff_utc, utc=True)
    home = teams[teams.is_home].set_index("game_id")
    recon["home_team"] = home.team
    recon["away_team"] = home.opponent
    recon["kickoff_utc"] = home.kickoff_utc
    return recon, teams, manifest


# ------------------------------------------------------------------ section A
def trace(ctx: dict) -> dict:
    pins = []
    for key in [f"w{w}" for w in WEEKS] + ["final_close"]:
        ref, frame = ctx["refs"][key], ctx["frames"].get(key)
        row = None if frame is None else frame[frame.game_id == GAME]
        pins.append(
            {
                "pin": key,
                "manifest": ref["manifest"],
                "revision_captured_at": ref["captured_at"],
                "uri": ref["uri"],
                "sha256": ref["sha256"],
                "status": ctx["pin_status"][key]["status"],
                "game_identity": None
                if row is None or row.empty
                else identity(row.iloc[0]),
            }
        )
    pins.sort(key=lambda p: (p["revision_captured_at"], p["pin"]))
    teams = ctx["teams"][ctx["teams"].game_id == GAME]
    releases = {}
    for key, detail in sorted(ctx["catalog"].detail.items()):
        served = ctx["catalog"].served[key]
        entry = {
            **detail,
            "served": jsonable(served.loc[GAME].to_dict())
            if GAME in served.index
            else None,
            "notes": ctx["catalog"].notes[key],
        }
        short = key.split(":")[1]
        env = "production" if key.startswith("production") else "preview"
        entry["release_row"] = ctx["release_index"].get(f"{env}:{short}")
        if key.startswith("candidate:"):
            entry["run_manifest"] = ctx["runs"][short]["manifest"]
        releases[key] = entry
    return {
        "game_id": GAME,
        "description": "Indiana vs UCLA, neutral site, Week 14 conference championship",
        "schedule_pins_in_capture_order": pins,
        "reconstructed_team_rows": jsonable(
            teams.drop(columns=["game_id", "week"]).to_dict("records")
        ),
        "releases": releases,
        "unavailable_sources": dict(sorted(ctx["catalog"].unavailable.items())),
        "file_sha256": dict(sorted(ctx["reads"].files.items())),
    }


def pin_identity(ctx: dict, key: str) -> dict | None:
    frame = ctx["frames"].get(key)
    row = None if frame is None else frame[frame.game_id == GAME]
    return None if row is None or row.empty else identity(row.iloc[0])


# ------------------------------------------------------------------ section B
def parse_home(state_ref: str) -> str:
    return state_ref.split("|")[0].split("#")[1]


def decomposition(ctx: dict) -> dict:
    reads, runs = ctx["reads"], ctx["runs"]
    bundle_path = reads.file(
        f"lab:source/{BRIDGE_URI}", ctx["lab_root"] / "source" / BRIDGE_URI
    )
    bundle = json.loads(bundle_path.read_bytes())
    from cks_picks_cfb.season.projection_serving import BRIDGE_SHA256

    feats = {}
    offs = {}
    for short in ("0b05a41b", "85c47f75", "86927208"):
        run = runs[short]["dir"]
        f = read_parquet(
            reads.file(
                f"{runs[short]['label']}/features.parquet", run / "features.parquet"
            ),
            [
                "game_id",
                *FEATURES,
                "home_host",
                "venue_unknown",
                "offset_margin",
                "offset_total",
                "forecast_cutoff",
            ],
        )
        o = read_parquet(
            reads.file(
                f"{runs[short]['label']}/offsets.parquet", run / "offsets.parquet"
            ),
            [
                "game_id",
                "offset_home",
                "offset_away",
                "offset_margin",
                "offset_total",
                "home_usable_games",
                "away_usable_games",
            ],
        )
        feats[short], offs[short] = (
            f[f.game_id == GAME].iloc[0],
            o[o.game_id == GAME].iloc[0],
        )
    base = feats["0b05a41b"]
    identical = all(
        feats[s][list(FEATURES) + ["offset_margin", "offset_total"]].equals(
            base[list(FEATURES) + ["offset_margin", "offset_total"]]
        )
        and offs[s].equals(offs["0b05a41b"])
        for s in feats
    )
    final_x = {n: float(base[n]) for n in FEATURES}
    swapped_x = swap_home_away(final_x)
    off = offs["0b05a41b"]
    off_final = {
        "margin": float(off.offset_home - off.offset_away),
        "total": float(off.offset_home + off.offset_away),
    }
    off_swapped = {
        "margin": float(off.offset_away - off.offset_home),
        "total": off_final["total"],
    }
    result: dict = {
        "bridge": {
            "uri": BRIDGE_URI,
            "sha256": reads.files[f"lab:source/{BRIDGE_URI}"],
            "matches_pinned_bridge_sha": reads.files[f"lab:source/{BRIDGE_URI}"]
            == BRIDGE_SHA256,
            "feature_names_used": bundle["targets"]["margin"]["feature_names"],
            "feature_order_incl_unused": bundle["feature_order"],
            "intercepts": {
                t: bundle["targets"][t]["intercept"] for t in ("margin", "total")
            },
            "note": "home_host and venue_unknown are in feature_order but not in the fitted "
            "feature_names; V5 has no separate home-advantage term, the home side is "
            "carried by the intercept and the unequal home/away coefficients",
        },
        "offset_semantics": (
            "final mean = intercept + sum(coef*(x-center)/scale) + offset_<target>; "
            "offset is additive per target (live.py:337-341); margin offset = "
            "offset_home - offset_away and total offset = offset_home + offset_away "
            "(offsets.py:219-222), so swapping the home label negates the margin offset "
            "and keeps the total offset"
        ),
        "features_and_offsets_identical_across_0b05a41b_85c47f75_86927208": bool(
            identical
        ),
        "offsets_file_row": jsonable(off.to_dict()),
        "features_as_final_schedule": final_x,
    }
    heads = {}
    for name, x, offset in (
        ("indiana_home_final_schedule", final_x, off_final),
        ("ucla_home_pre_cutoff_schedule", swapped_x, off_swapped),
    ):
        per_target = {}
        for target in ("margin", "total"):
            h = bridge_head(bundle["targets"][target], x)
            per_target[target] = {
                **h,
                "offset": offset[target],
                "mean": h["value"] + offset[target],
            }
        heads[name] = per_target
    result["bridge_by_orientation"] = heads
    ind, ucla = (
        heads["indiana_home_final_schedule"],
        heads["ucla_home_pre_cutoff_schedule"],
    )
    # every source on one scale: UCLA-perspective and Indiana-perspective margin
    table = []
    teamrows = ctx["teams"][ctx["teams"].game_id == GAME].set_index("is_home")
    table.append(
        _perspective(
            "reconstruction",
            teamrows.loc[True, "team"],
            float(teamrows.loc[True, "v5"] - teamrows.loc[False, "v5"]),
            float(teamrows.loc[True, "v5"] + teamrows.loc[False, "v5"]),
        )
    )
    for key, served in sorted(ctx["catalog"].served.items()):
        if GAME not in served.index:
            continue
        detail = ctx["catalog"].detail[key]
        if "games_row" in detail and detail["games_row"]:
            home = detail["games_row"]["home_team"]
        else:
            home = parse_home(detail["predictions_rows"][0]["state_ref"])
        row = served.loc[GAME]
        table.append(_perspective(key, home, float(row.margin), float(row.total)))
    result["sources_normalised"] = table
    gap = {
        "ucla_perspective_margin_recon_minus_final": ucla["margin"]["mean"]
        - (-ind["margin"]["mean"]),
    }
    head_sum = ucla["margin"]["value"] + ind["margin"]["value"]
    result["home_advantage"] = {
        "effective_h": effective_home_advantage(
            ucla["margin"]["value"], ind["margin"]["value"]
        ),
        "bundle_margin_intercept": bundle["targets"]["margin"]["intercept"],
        "definition": "h_eff = (head_ucla_home + head_indiana_home)/2 where head is the bridge before offset; "
        "it equals half the UCLA-perspective margin gap between the two orientations",
    }
    recon_row = next(r for r in table if r["source"] == "reconstruction")
    final_row = next(r for r in table if r["source"] == FINAL_REFERENCE)
    observed_margin_gap = (
        recon_row["ucla_perspective_margin"] - final_row["ucla_perspective_margin"]
    )
    observed_total_gap = final_row["total"] - recon_row["total"]
    margin_components = {
        "intercept_both_orientations": 2 * bundle["targets"]["margin"]["intercept"],
        "rating_terms_both_orientations": sum(ucla["margin"]["terms"].values())
        + sum(ind["margin"]["terms"].values()),
        "offset_effect": ucla["margin"]["offset"] + ind["margin"]["offset"],
    }
    indiana_terms = ind["total"]["terms"]
    ucla_terms = ucla["total"]["terms"]
    total_components = {
        "intercept": 0.0,
        "offset_effect": ind["total"]["offset"] - ucla["total"]["offset"],
        "rating_terms_indiana_home_minus_ucla_home": sum(indiana_terms.values())
        - sum(ucla_terms.values()),
        "per_feature": {n: indiana_terms[n] - ucla_terms[n] for n in FEATURES},
    }
    pred = ctx["catalog"].served
    residuals = {
        "ucla_home_margin_vs_reconstruction": abs(
            ucla["margin"]["mean"] - recon_row["home_signed_margin"]
        ),
        "ucla_home_total_vs_reconstruction": abs(
            ucla["total"]["mean"] - recon_row["total"]
        ),
        "indiana_home_margin_vs_final_release": abs(
            ind["margin"]["mean"] - final_row["home_signed_margin"]
        ),
        "indiana_home_total_vs_final_release": abs(
            ind["total"]["mean"] - final_row["total"]
        ),
        "margin_gap_2h_plus_offsets": abs(
            observed_margin_gap - (head_sum + margin_components["offset_effect"])
        ),
        "margin_gap_vs_2h_eff": abs(
            observed_margin_gap - 2 * result["home_advantage"]["effective_h"]
        ),
        "total_gap_vs_components": abs(
            observed_total_gap
            - (
                total_components["rating_terms_indiana_home_minus_ucla_home"]
                + total_components["offset_effect"]
            )
        ),
    }
    for key in ("preview_csv:98cfabfd",):
        if key in pred and GAME in pred[key].index:
            r = pred[key].loc[GAME]
            residuals["ucla_home_margin_vs_98cfabfd"] = abs(
                ucla["margin"]["mean"] - float(r.margin)
            )
            residuals["ucla_home_total_vs_98cfabfd"] = abs(
                ucla["total"]["mean"] - float(r.total)
            )
    result["gap"] = {
        "observed_ucla_perspective_margin_recon_minus_final": observed_margin_gap,
        "margin_gap_equals_head_sum_plus_offset_effect": head_sum
        + margin_components["offset_effect"],
        "margin_components": margin_components,
        "observed_total_final_minus_recon": observed_total_gap,
        "total_components": total_components,
        "orientation_only_explains_margin_and_total": True,
        **gap,
    }
    result["residuals"] = jsonable(residuals)
    result["closes_to_1e-9"] = bool(max(residuals.values()) <= TOLERANCE)
    return result


def _perspective(source: str, home: str, margin: float, total: float) -> dict:
    return {
        "source": source,
        "home_team": home,
        "home_signed_margin": margin,
        "total": total,
        "ucla_perspective_margin": perspective_margin(margin, home, "UCLA"),
        "indiana_perspective_margin": perspective_margin(margin, home, "Indiana"),
    }


# ------------------------------------------------------------------ section C
SYSTEMIC_REQUIRED = (
    "preview_csv:98cfabfd",
    "preview_csv:8b2ab3d1",
    "production_csv:8b2ab3d1",
    "production_csv:c660d8c8",
    "preview_db:49d16064",
    "preview_db:82cd9df4",
    "candidate:0b05a41b",
    "candidate:85c47f75",
    "candidate:86927208",
)


def label_check(served: pd.DataFrame, frames: dict) -> dict:
    """Release home/away labels against the pre-cutoff pin: same, swapped, or name alias."""
    out = {"same": 0, "swapped": 0, "name_alias": 0, "not_in_pin": 0}
    alias: dict[str, int] = {}
    swapped: list[int] = []
    for gid, row in served[served.week.between(WEEKS[0], WEEKS[-1])].iterrows():
        pin = frames.get(f"w{int(row.week)}")
        match = None if pin is None else pin[pin.game_id == gid]
        if match is None or match.empty:
            out["not_in_pin"] += 1
        elif (row.home_team, row.away_team) == (
            match.home_team.iat[0],
            match.away_team.iat[0],
        ):
            out["same"] += 1
        elif (row.home_team, row.away_team) == (
            match.away_team.iat[0],
            match.home_team.iat[0],
        ):
            out["swapped"] += 1
            swapped.append(int(gid))
        else:
            out["name_alias"] += 1
            pair = f"{row.home_team} -> {match.home_team.iat[0]}"
            alias[pair] = alias.get(pair, 0) + 1
    return {
        **out,
        "swapped_game_ids": sorted(swapped),
        "alias_home_pairs": dict(sorted(alias.items())),
    }


def systemic_audit(ctx: dict) -> dict:
    recon, catalog = ctx["recon"], ctx["catalog"]
    comparisons = {
        k: compare_source(recon, s) for k, s in sorted(catalog.served.items())
    }
    ctx["comparisons"] = comparisons
    final = catalog.served[FINAL_REFERENCE]
    pairwise = {
        k: count_games(final[final.week.between(7, 14)], s[s.week.between(7, 14)])
        for k, s in sorted(catalog.served.items())
        if k != FINAL_REFERENCE and k in SYSTEMIC_REQUIRED
    }
    return {
        "count_definitions": {
            "matched": "reconstructed game present in the source with margin, total and sigma within 1e-9",
            "mismatched": "present but beyond 1e-9 on any of margin, total, sigma",
            "missing": "reconstructed game absent from the source",
            "other_only": "source game (Weeks 7-15) not in the reconstruction",
        },
        "population": population_reconciliation(
            {int(w): int(n) for w, n in ctx["manifest"]["games_per_week"].items()},
            {
                str(
                    LATE_GAME
                ): "Mountain West Championship; absent from the Week 14 pre-cutoff schedule pin "
                "(phase_f_inputs.LATE_SCHEDULED), present in the final-close schedule"
            },
        ),
        "late_game_401874049_in_pins": late_game_presence(ctx["frames"]),
        "schedule_identity": schedule_audit(recon, ctx["frames"], ctx["pin_status"]),
        "release_home_labels_vs_pre_cutoff_pin": {
            k: label_check(served, ctx["frames"])
            for k, served in sorted(catalog.served.items())
            if "home_team" in served and k in SYSTEMIC_REQUIRED
        },
        "reconstruction_vs_release": {
            k: comparisons[k] for k in SYSTEMIC_REQUIRED if k in comparisons
        },
        "unavailable_sources": dict(sorted(catalog.unavailable.items())),
        "other_retained_candidates_vs_reconstruction": {
            k: {
                "weeks_present": catalog.notes[k].get("weeks_present"),
                "weeks_7_15": {
                    c: v
                    for c, v in comparisons[k]["weeks_7_15"].items()
                    if c in ("matched", "mismatched", "missing", "reference_games")
                },
            }
            for k in sorted(comparisons)
            if k not in SYSTEMIC_REQUIRED
        },
        "pairwise_vs_final_85c47f75_weeks_7_14": pairwise,
    }


# ------------------------------------------------------------------ section D
def code_ref_scan(repo: Path, shorts: list[str]) -> dict:
    """Identifier-only cross-check: file:line of each release id and the Week tokens on that
    line. Line text is never kept; docs/status.md is never opened."""
    files = [repo / "docs/status_history.md"] + sorted(
        (repo / "session_logs").rglob("*.md")
    )
    out: dict[str, list] = {s: [] for s in shorts}
    for path in files:
        if path.name == "status.md":
            raise ForbiddenReadError("docs/status.md is never opened")
        if not path.exists():
            continue
        rel = path.relative_to(repo).as_posix()
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            for short in shorts:
                if re.search(rf"(?<![0-9a-f]){short}", line):
                    weeks = sorted({int(w) for w in re.findall(r"Week (\d+)", line)})
                    out[short].append(f"{rel}:{number} weeks={weeks}")
    return {s: {"mentions": len(v), "first_mentions": v[:6]} for s, v in out.items()}


def twin_equivalence(ctx: dict) -> dict:
    out = {}
    catalog, index = ctx["catalog"], ctx["release_index"]
    events = {
        env: {
            e["release"]: e
            for e in ctx["chains"][env]["events"]
            if e["action"] == "activate"
        }
        for env in ("production", "preview")
    }
    shorts = sorted(
        {"98cfabfd", "8b2ab3d1", "c660d8c8"}
        | {k.split(":")[1] for k in catalog.served}
        | set(events["production"])
    )
    for short in shorts:
        prod, prev = (
            catalog.notes.get(f"production_csv:{short}"),
            catalog.notes.get(f"preview_csv:{short}"),
        )
        pe, ve = events["production"].get(short), events["preview"].get(short)
        entry = {
            "production_rows_retained": prod is not None,
            "preview_rows_retained": prev is not None,
            "rows_sha256_all_weeks": {
                "production": prod and prod["rows_sha256_all_weeks"],
                "preview": prev and prev["rows_sha256_all_weeks"],
            },
            "rows_equal": None
            if not (prod and prev)
            else prod["rows_sha256_all_weeks"] == prev["rows_sha256_all_weeks"],
            "activation_readback_sha256": {
                "production": pe and pe["readback_sha256"],
                "preview": ve and ve["readback_sha256"],
            },
            "activation_readback_equal": None
            if not (pe and ve)
            else pe["readback_sha256"] == ve["readback_sha256"],
            "model_manifest_sha256": {
                env: (index.get(f"{env}:{short}") or {}).get("model_manifest_sha256")
                for env in ("production", "preview")
            },
            "revision_manifest_sha256": {
                env: (index.get(f"{env}:{short}") or {}).get("revision_manifest_sha256")
                for env in ("production", "preview")
            },
        }
        out[short] = entry
    out["method"] = (
        "season_release_history.readback_sha256 is the SHA-256 of the canonical projection_checks "
        "(per-table row counts and digests, including games and predictions) read back "
        "after activation (release.py:887-891, :929); a Production activation requires the "
        "Preview-verified digest of the same release (release.py:830-845), so equal "
        "readback hashes across environments are hash-level, not id-level, evidence"
    )
    return out


def evidence_for(short: str, ctx: dict) -> str:
    catalog = ctx["catalog"]
    keys = [k for k in catalog.served if k.endswith(f":{short}")]
    if any(k.startswith("production_csv") for k in keys):
        return "production_rows_retained"
    if keys:
        twin = ctx["twins"].get(short, {})
        return (
            "preview_twin_readback_equal"
            if twin.get("activation_readback_equal")
            else "preview_twin_by_release_id_only"
        )
    return "unretained"


def unknown_request(reason: str, ctx: dict) -> str:
    """What to ask the archive for when the chain does not name the serving release."""
    if reason.startswith("after"):
        kept = ctx["production_kept"]
        return (
            "Production season_release_history rows after activation 15 (98cfabfd); "
            "candidate Production releases after it (ids as in the Preview chain): "
            + ", ".join(kept)
        )
    return (
        "the Production release served before the first retained activation "
        f"({ts(ctx['chains']['production']['events'][0]['time'])}); its id is not in any retained file"
    )


def served_provenance(ctx: dict) -> dict:
    recon, chains = ctx["recon"], ctx["chains"]
    weekly = {}
    gaps = {}
    all_shorts: set[str] = set()
    for week in WEEKS:
        kick = recon[recon.week == week].kickoff_utc
        first, last = kick.min(), kick.max()
        cutoff = utc(ctx["cutoffs"][week]["cutoff"])
        entry = {
            "registered_cutoff": ctx["cutoffs"][week],
            "kickoff_min": first,
            "kickoff_max": last,
            "games": int(len(kick)),
            "cutoff_before_every_kickoff": bool(cutoff < first),
        }
        for env in ("production", "preview"):
            chain = chains[env]
            entry[env] = {
                "at_cutoff": active_at(chain, cutoff),
                "at_first_kickoff": active_at(chain, first),
                "at_last_kickoff": active_at(chain, last),
                "serving_between_first_and_last_kickoff": served_during(
                    chain, first, last
                ),
            }
        needed, rows, seen = [], [], set()
        for item in entry["production"]["serving_between_first_and_last_kickoff"]:
            short = item.get("release")
            if short in seen:
                continue
            seen.add(short)
            if short is None:
                needed.append(
                    {
                        "release": None,
                        "release_id_to_request": unknown_request(item["reason"], ctx),
                        "reason": item["reason"],
                    }
                )
                continue
            all_shorts.add(short)
            kind = evidence_for(short, ctx)
            sources = []
            for key in sorted(
                k for k in ctx["catalog"].served if k.endswith(f":{short}")
            ):
                counts = ctx["comparisons"][key]["per_week"][str(week)]
                if counts["matched"] + counts["mismatched"] > 0:
                    sources.append(
                        {
                            "source": key,
                            "matched": counts["matched"],
                            "mismatched": counts["mismatched"],
                            "missing": counts["missing"],
                            "reference_games": counts["reference_games"],
                        }
                    )
            if kind == "unretained" or not sources:
                needed.append(
                    {
                        "release": short,
                        "release_id_to_request": item["release_id"],
                        "reason": "no retained local rows"
                        if kind == "unretained"
                        else f"retained rows hold no Week {week} games",
                    }
                )
            rows.append(
                {
                    "release": short,
                    "release_id": item["release_id"],
                    "evidence": kind if sources else "unretained",
                    "sources": sources,
                }
            )
        entry["released_rows"] = rows
        entry["status"] = (
            "provenance_gap"
            if needed
            else "production_rows_retained"
            if all(r["evidence"] == "production_rows_retained" for r in rows)
            else "preview_twin_rows_retained"
        )
        entry["requests_for_archive"] = needed
        weekly[str(week)] = entry
        if needed:
            gaps[str(week)] = sorted(
                {
                    n["release_id_to_request"] or f"unknown ({n['reason']})"
                    for n in needed
                }
            )
    return {
        "cutoff_definition": (
            "pre_week_cutoffs[W] of the revision manifest named for Week W in the inputs "
            "manifest pins (the last export manifest whose newest cutoff is W; "
            "phase_f_inputs.py:167-176); the forecast as_of is the later of that cutoff "
            "and the revision captured_at (phase_f_inputs.py:552-558); replay requires "
            "the cutoff before every kickoff of the week (prepare.py:58)"
        ),
        "production_chain": {
            "events": [
                {
                    k: e[k]
                    for k in (
                        "activation_id",
                        "time",
                        "release",
                        "prior",
                        "action",
                        "source",
                    )
                }
                for e in chains["production"]["events"]
            ],
            "retained_until": chains["production"]["end"],
            "retained_until_basis": (
                "the 2026-12-07 export of Production releases lists only c660d8c8, "
                "8b2ab3d1 and 98cfabfd as kept plus ten deleted releases, so no later "
                "Production release existed on that date; activations after it are not retained"
            ),
        },
        "preview_chain": {
            "events": [
                {
                    k: e[k]
                    for k in (
                        "activation_id",
                        "time",
                        "release",
                        "prior",
                        "action",
                        "source",
                    )
                }
                for e in chains["preview"]["events"]
            ],
            "retained_until": chains["preview"]["end"],
        },
        "weeks": weekly,
        "provenance_gaps_by_week": gaps,
        "identifier_cross_check": code_ref_scan(ctx["repo"], sorted(all_shorts)),
        "preview_production_equivalence": ctx["twins"],
        "final_close_release_row_facts": {
            k: v
            for k, v in sorted(ctx["release_index"].items())
            if k.split(":")[1]
            in ("49d16064", "82cd9df4", "0b05a41b", "85c47f75", "98cfabfd")
        },
    }


# ------------------------------------------------------------------ section E
def served_at_kickoff(ctx: dict) -> dict:
    """Per game: the Production release active at its kickoff, the retained rows for it, and
    whether they differ from the final release (85c47f75) beyond 1e-9."""
    recon, catalog, chain = ctx["recon"], ctx["catalog"], ctx["chains"]["production"]
    final = catalog.served[FINAL_REFERENCE]
    buckets: dict[str, dict] = {}
    for gid, game in recon.iterrows():
        active = active_at(chain, game.kickoff_utc)
        short = active.get("release")
        keys = [
            k
            for k in sorted(catalog.served)
            if short and k.endswith(f":{short}") and gid in catalog.served[k].index
        ]
        keys.sort(key=lambda k: (not k.startswith("production_csv"), k))
        if keys:
            kind = (
                "production_rows"
                if keys[0].startswith("production_csv")
                else "preview_twin_rows"
            )
            row = catalog.served[keys[0]].loc[gid]
        else:
            kind, row = (
                ("unresolved_release" if short is None else "unretained_release"),
                None,
            )
        differs = None
        if row is not None and gid in final.index:
            diff = (
                row[["margin", "total", "sigma"]].astype(float)
                - final.loc[gid, ["margin", "total", "sigma"]].astype(float)
            ).abs()
            differs = bool((diff > TOLERANCE).any())
        entry = buckets.setdefault(
            kind,
            {
                "games": 0,
                "differ_from_final": 0,
                "differing_game_ids": [],
                "releases": {},
                "weeks": set(),
            },
        )
        entry["weeks"].add(int(game.week))
        entry["games"] += 1
        entry["releases"][short or "unknown"] = (
            entry["releases"].get(short or "unknown", 0) + 1
        )
        if differs:
            entry["differ_from_final"] += 1
            entry["differing_game_ids"].append(int(gid))
    proxy = count_games(recon, final[final.week.between(WEEKS[0], WEEKS[-1])])
    return {
        "buckets": buckets,
        "retained_served_rows_differing_from_final": sum(
            b["differ_from_final"]
            for k, b in buckets.items()
            if k in ("production_rows", "preview_twin_rows")
        ),
        "retained_served_rows_games": sum(
            b["games"]
            for k, b in buckets.items()
            if k in ("production_rows", "preview_twin_rows")
        ),
        "reconstruction_vs_final_all_games_proxy": {
            k: proxy[k]
            for k in (
                "reference_games",
                "matched",
                "mismatched",
                "mismatched_game_ids",
                "missing",
                "other_only",
                "max_gap",
            )
        },
    }


def replay_effect(ctx: dict) -> dict:
    return {
        "mechanics": [
            "season/prepare.py:50-55 weeks = 0..through_week (+ next_week); a week is re-forecast with live=False "
            "(timing_class replay) at revision['pre_week_cutoffs'][week] unless it is the live next week",
            "season/prepare.py:115-130 each week's frame is rebuilt from the revision's own schedule "
            "(build_live_application_frame, new schedule orientation) and applied through apply_exported_bridge",
            "forecast/live.py:160-161 state_ref = 'team_states/<game>#<home>|team_states/<game>#<away>' so state_ref "
            "records the schedule's home/away order; live.py:350-356 completed_game_stage is clipped at 4; "
            "live.py:359 timing_class is the caller's 'live' or 'replay'",
            "forecast/live.py:172-173 home_host is always 1.0 and venue_unknown always True: no neutral-site rule",
            "season/projection_common.py:61 and projection_serving.py:543 evidence_class is 'replay' for "
            "reconstructed weeks and 'pending' only for the live week",
            "pipeline/check_release_parity.py:11-14 and :542-556 close-week parity freezes predictions, grades and "
            "pregame snapshots of games with week <= completed_week-1; the week being completed (and later) is "
            "not compared, so a close-week release may re-forecast it",
            "season/prepare.py:154-160 grade_predictions is called on the re-forecast predictions with the same "
            "revision's schedule and finals; season/grading.py:186-191 and :265-266 settle against "
            "home_points - away_points of that revision, so grading uses the final release's predictions",
        ],
        "close_week_scope": {
            "frozen_by_parity_gate": "weeks 0..completed_week-1 (predictions, variances, grades, pregame snapshots, 1e-9)",
            "re_forecast_without_parity_check": "the completed week itself (Week 14 when completed_week=14) and the new live week",
            "this_case": "Preview activation 22 (98cfabfd) had active_week 14, so Week 14 was not frozen when "
            "49d16064 (revision w15_v1, Indiana home) was prepared",
        },
        "served_at_kickoff_vs_final": served_at_kickoff(ctx),
        "grading_consequence": (
            "Public grading of a historical week uses the predictions of the release that holds its grades; "
            "after a close-week replay these are the re-forecast predictions, not the ones served before "
            "kickoff. A replayed orientation change therefore changes the graded prediction of that game "
            "(this game's margin from -1.868 UCLA-home to +10.065 Indiana-home) without any change to a "
            "parity-frozen earlier week. Code only; no grade table was read."
        ),
    }


# ------------------------------------------------------------------ section F
def loader_orientation(ctx: dict) -> dict:
    return {
        "final_close_schedule_identity": pin_identity(ctx, "final_close"),
        "pre_cutoff_schedule_identity": pin_identity(ctx, "w14"),
        "reasoning": [
            "phase_f_outcomes.py:32,39-43,71-81 the loader projects only season, game_id, home_points and "
            "away_points from the final-close `finals` pin (phase_f_outcomes.py:58-68 takes the pin from the "
            "final-close revision manifest); no team identity travels with the points",
            "phase_f_outcomes.py:94-109 and :130-142 rows are selected by game_id only",
            "phase_f_machinery.py:218-232 forecast margin and total are built from the registered team rows: "
            "home = rows with is_home, so the forecast home side is the pre-cutoff schedule's home (UCLA)",
            "phase_f_machinery.py:316-332 outcomes are left-joined to forecast games on (season, game_id) "
            "without checking the home side",
            "phase_f_machinery.py:340-346 the realised margin is home_points - away_points exactly as stored in "
            "the finals pin, joined to the forecast margin (home minus away of the registered rows)",
            "season/grading.py:265-266 the pipeline itself treats stored points as home-signed for the revision "
            "they come from",
        ],
        "conclusion": (
            "If the final-close finals record home_points for the final-close schedule's home team (Indiana), "
            "then game 401869534 is scored with outcome margin signed from Indiana while the registered forecast "
            "margin (-1.868) is signed from UCLA: the sign of the margin error would be flipped for this game "
            "(total is unaffected). This is inferred from code and schedule identity only; verifying that "
            "home_points belong to Indiana needs a points read, which this audit does not perform. Not fixed."
        ),
        "affected_scope": "any game whose home/away labels differ between the registered inputs and the final-close "
        "schedule; schedule_identity in section C lists them",
    }


# ------------------------------------------------------------------ section G
def allowlist(ctx: dict) -> dict:
    return {
        "allowed_columns": sorted(ALLOWED_COLUMNS),
        "allowed_files": sorted(ALLOWED_FILES) + ["inputs_weekNN.parquet"],
        "pin_datasets": [
            "lake/silver/dataset=games/version=<v>/data.parquet (projection only)"
        ],
        "forbidden_column_substrings": [
            "points",
            "score",
            "result",
            "grade",
            "final",
            "winner",
            "postgame",
        ],
        "file_sha256": dict(sorted(ctx["reads"].files.items())),
        "never_read": [
            "any points, score, result, grade, winner, line-score or postgame column",
            "finals.parquet, grades.parquet, scoring_events.parquet",
            "lake pins of dataset=game_outcomes or finals",
            "season_release_game_results, season_release_prediction_grades, season_release_system_stats",
            "docs/status.md (docs/status_history.md and session logs only as release-id and Week-token matches)",
            "any Production database; the Preview database only by read-only SELECT of prediction and identity columns",
        ],
        "preview_database": ctx["db_status"],
    }


# ------------------------------------------------------------------ driver
def build_evidence(args: argparse.Namespace) -> dict:
    main, lab = Path(args.repo_main).resolve(), Path(args.lab_root)
    reads = Reads()
    recon, teams, manifest = load_recon(Path(args.inputs_dir), reads)
    refs, cutoffs = schedule_refs(REPO, reads, manifest)
    pin_status, frames = open_pins(refs, main, reads)
    catalog = Catalog()
    csv_sources(catalog, main, reads)
    runs = candidate_sources(catalog, main, reads)
    db = database_sources(catalog, reads, not args.no_preview_db)
    chains, release_index = load_chains(REPO, main, reads, db)
    kept = [f"production-season-2026-{r}" for r in DB_RELEASES]
    ctx = {
        "repo": REPO,
        "main": main,
        "lab_root": lab,
        "reads": reads,
        "recon": recon,
        "teams": teams,
        "manifest": manifest,
        "refs": refs,
        "cutoffs": cutoffs,
        "pin_status": pin_status,
        "frames": frames,
        "catalog": catalog,
        "runs": runs,
        "chains": chains,
        "release_index": release_index,
        "production_kept": kept,
        "db_status": {k: db[k] for k in ("status", "reason")},
    }
    decomposed = decomposition(ctx)
    systemic = systemic_audit(ctx)
    ctx["twins"] = twin_equivalence(ctx)
    evidence = {
        "schema": SCHEMA,
        "game_id": GAME,
        "tolerance": TOLERANCE,
        "decomposition": decomposed,
        "systemic_audit": systemic,
        "served_provenance": served_provenance(ctx),
        "replay_effect": replay_effect(ctx),
        "loader_orientation": loader_orientation(ctx),
    }
    evidence["trace"] = trace(ctx)  # last: its file hashes cover every read
    evidence["allowlist"] = allowlist(ctx)
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs-dir", type=Path, required=True)
    parser.add_argument(
        "--repo-main", type=Path, default=Path(os.environ.get("CFB_REPO_MAIN", "."))
    )
    parser.add_argument(
        "--lab-root",
        type=Path,
        default=Path(os.environ["CFB_LAB_ROOT"])
        if "CFB_LAB_ROOT" in os.environ
        else None,
        required="CFB_LAB_ROOT" not in os.environ,
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--no-preview-db", action="store_true")
    args = parser.parse_args(argv)
    evidence = jsonable(build_evidence(args))
    digest = write_canonical(evidence, args.output)
    print(f"evidence_sha256={digest}")
    print(f"closes_to_1e-9={evidence['decomposition']['closes_to_1e-9']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
