"""Phase F read-only Production readback (restricted role, fixed statements only).

    zsh scripts/ops/with_production_pipeline_env.sh \\
        uv run python -m scripts.research.phase_f_production_readback \\
        --repo-main DIR --out-dir DIR            # or CFB_PROVENANCE_OUT for --out-dir
    uv run python -m scripts.research.phase_f_production_readback --dry-run

The restricted `cks_prod_pipeline` wrapper supplies DATABASE_URL; the owner credential
must never be used and no credential is printed or logged. The connection is read-only
(PGOPTIONS, BEGIN READ ONLY, statement timeout), and every executed statement must be
byte-identical to one in `STATEMENTS`. Only allowlisted, outcome-free columns are read.

Target identity is verified before any history or prediction query, using evidence that
is independent of the facts under investigation: a read-only transaction, the exact
restricted role (`assert_v5_database_environment`), the allowlisted columns, and a
pinned anchor (the single active release and the latest history row's readback hash).
The investigated facts (lowest retained activation id, which of activations 1..15 still
exist, whether their retained hashes differ, and the pre-recorded prediction for
activations 16 and 17) are reported as `findings`, never used as identity checks; a
mismatch there is a finding (status 0), not a target failure. Locally retained hashes
are optional.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from cks_picks_cfb.season.database_role import (
    V5ReleaseError,
    assert_v5_database_environment,
)
from cks_picks_cfb.season.release import projection_check
from scripts.research.phase_f_v5_parity import sha256_file, write_canonical

SCHEMA = "phase_f_production_readback_v1"
ROLE = "cks_prod_pipeline"
ENVIRONMENT = "production"
RETAINED_MAX_ACTIVATION = 15
ANCHOR_RELEASE_ID = "production-season-2026-85c47f754f2351405181a679"
ANCHOR_READBACK_SHA256 = (
    "256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14"
)
# Pre-recorded prediction: activation id -> (prior short id, new short id).
F1_PREDICTION = {16: ("98cfabfd", "49d16064"), 17: ("49d16064", "82cd9df4")}
APPROVED_SHORT_IDS = ("98cfabfd", "49d16064")
ROLLBACK_WINDOW_END = "2026-12-06T23:30:38Z"
STATEMENT_TIMEOUT = "60s"

EXPORT_1207 = "session_logs/2026-12-07/01-neon-release-prune-export.json"
PRUNE_HISTORY_CSV = (
    "artifacts/season/2026/prune-2026-12-13/production/season_release_history.csv"
)

HISTORY_COLUMNS = (
    "activation_id",
    "environment",
    "season",
    "prior_release_id",
    "release_id",
    "action",
    "decision_ref",
    "readback_sha256",
    "created_at",
)
RELEASE_COLUMNS = (
    "release_id",
    "environment",
    "season",
    "model_manifest_sha256",
    "revision_manifest_sha256",
    "active_week",
    "status",
    "projection_checks",
    "created_at",
    "activated_at",
)
# Prediction and market-line columns only (the Preview CSV header); no outcome fields.
PREDICTION_COLUMNS = (
    "market_snapshot_id",
    "release_id",
    "run_id",
    "game_id",
    "home_team_spread_line",
    "total_line",
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
    "predicted_total_std_dev",
    "spread_lean",
    "total_lean",
    "edge_spread",
    "edge_total",
    "high_confidence",
    "high_confidence_eligible",
    "home_completed_games",
    "away_completed_games",
    "regime",
    "spread_model_version",
    "total_model_version",
    "created_at",
)
OUTCOME_WORDS = ("points", "score", "result", "grade", "final", "winner", "postgame")

ALLOWLIST = {
    "season_release_history": HISTORY_COLUMNS,
    "season_releases": RELEASE_COLUMNS,
    "season_release_predictions": PREDICTION_COLUMNS,
}

_H = ", ".join(HISTORY_COLUMNS)
_R = ", ".join(RELEASE_COLUMNS)
_P = ", ".join(PREDICTION_COLUMNS)

SQL_BEGIN = "BEGIN READ ONLY"
SQL_TIMEOUT = f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"
SQL_ROLLBACK = "ROLLBACK"
SQL_TARGET = (
    "SELECT session_user, current_user, "
    "current_setting('transaction_read_only'), current_database()"
)
SQL_COLUMNS = (
    "SELECT table_name, column_name FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name IN (%s, %s, %s) "
    "ORDER BY table_name, ordinal_position"
)
SQL_IDENTITY = "SELECT session_user, current_user"
SQL_ACTIVE = (
    "SELECT release_id FROM public.season_releases "
    "WHERE environment = %s AND status = 'active'"
)
SQL_HISTORY_LATEST = (
    "SELECT activation_id, release_id, action, readback_sha256 "
    "FROM public.season_release_history "
    "WHERE environment = %s ORDER BY activation_id DESC LIMIT 1"
)
SQL_HISTORY = (
    f"SELECT {_H} FROM public.season_release_history "
    "WHERE environment = %s ORDER BY activation_id"
)
SQL_RELEASES = (
    f"SELECT {_R} FROM public.season_releases "
    "WHERE environment = %s AND (release_id LIKE %s OR release_id LIKE %s) "
    "ORDER BY release_id"
)
SQL_PREDICTIONS = (
    f"SELECT {_P} FROM public.season_release_predictions "
    "WHERE release_id = %s ORDER BY game_id"
)
STATEMENTS = (
    SQL_BEGIN,
    SQL_TIMEOUT,
    SQL_TARGET,
    SQL_COLUMNS,
    SQL_IDENTITY,
    SQL_ACTIVE,
    SQL_HISTORY_LATEST,
    SQL_HISTORY,
    SQL_RELEASES,
    SQL_PREDICTIONS,
    SQL_ROLLBACK,
)


class ReadbackAbortError(RuntimeError):
    """Target verification or guard failure; nothing further is queried."""


class GuardedCursor:
    """Executes only statements byte-identical to a member of `STATEMENTS`."""

    def __init__(self, cursor: Any):
        self._cursor = cursor
        self.executed: list[str] = []

    def execute(self, sql: str, params: tuple = ()) -> None:
        if sql not in STATEMENTS:
            raise ReadbackAbortError("refused: statement is not in the fixed allowlist")
        self.executed.append(sql)
        self._cursor.execute(sql, params)

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


# ----------------------------------------------------------------------- retained
def load_retained_hashes(repo_main: Path) -> dict[int, str] | None:
    """Activation readback hashes 1..15 from the retained export and prune CSV.

    Returns None when the retained files are absent; the hashes are only compared
    in `findings`, never used to verify the target.
    """
    export_path = repo_main / EXPORT_1207
    csv_path = repo_main / PRUNE_HISTORY_CSV
    if not (export_path.is_file() and csv_path.is_file()):
        return None
    export = json.loads(export_path.read_text())
    hashes = {
        int(r["activation_id"]): r["readback_sha256"]
        for r in export["production"]["season_release_history"]
    }
    with csv_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            activation = int(row["activation_id"])
            if (
                hashes.setdefault(activation, row["readback_sha256"])
                != row["readback_sha256"]
            ):
                raise ReadbackAbortError(f"retained sources conflict at {activation}")
    return {k: v for k, v in hashes.items() if k <= RETAINED_MAX_ACTIVATION}


# ------------------------------------------------------------------------ helpers
def short_id(release_id: str) -> str:
    return release_id.rsplit("-", 1)[-1][:8]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def _as_dicts(columns: tuple[str, ...], rows: list) -> list[dict]:
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_cell(row[c]) for c in columns])
    return {"file": path.name, "rows": len(rows), "sha256": sha256_file(path)}


def _iso(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


def _utc(value: Any) -> datetime:
    ts = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return ts.astimezone(timezone.utc)


# ---------------------------------------------------------------- verification
def verify_target(
    cur: GuardedCursor, anchor_release_id: str, anchor_sha256: str
) -> dict:
    """Verify the target database before any history or prediction query."""
    if not anchor_release_id or not anchor_sha256:
        raise ReadbackAbortError("anchor release id and readback sha256 are required")

    cur.execute(SQL_TARGET)
    session_user, current_user, read_only, database = cur.fetchone()
    if read_only != "on":
        raise ReadbackAbortError("transaction is not read-only")

    if not (session_user == current_user == ROLE):
        raise ReadbackAbortError("target role is not the restricted pipeline role")
    try:
        assert_v5_database_environment(cur, ENVIRONMENT)
    except V5ReleaseError as exc:
        raise ReadbackAbortError(f"database role check failed: {exc}") from exc

    cur.execute(SQL_COLUMNS, tuple(ALLOWLIST))
    found: dict[str, set[str]] = {t: set() for t in ALLOWLIST}
    for table, column in cur.fetchall():
        found.setdefault(table, set()).add(column)
    for table, columns in ALLOWLIST.items():
        absent = sorted(set(columns) - found[table])
        if absent:
            raise ReadbackAbortError(
                f"allowlisted columns missing in {table}: {absent}"
            )

    cur.execute(SQL_ACTIVE, (ENVIRONMENT,))
    active = [r[0] for r in cur.fetchall()]
    if active != [anchor_release_id]:
        raise ReadbackAbortError(
            f"anchor mismatch: {len(active)} active release(s), "
            "not exactly the pinned anchor release"
        )
    cur.execute(SQL_HISTORY_LATEST, (ENVIRONMENT,))
    latest = cur.fetchone()
    if not latest or latest[1] != anchor_release_id or latest[3] != anchor_sha256:
        raise ReadbackAbortError(
            "anchor mismatch: latest history row is not the pinned anchor activation"
        )
    return {
        "session_user": session_user,
        "current_user": current_user,
        "transaction_read_only": read_only,
        "database": database,
        "allowlisted_columns_present": True,
        "predictions_table_columns_equal_allowlist": found["season_release_predictions"]
        == set(PREDICTION_COLUMNS),
        "anchor_release_id": anchor_release_id,
        "anchor_readback_sha256": anchor_sha256,
        "anchor_activation_id": int(latest[0]),
    }


def findings(history: list[dict], retained: dict[int, str] | None) -> dict:
    """Investigated facts, compared and reported; never target-identity checks."""
    by_id = {h["activation_id"]: h for h in history}
    ids = sorted(by_id)
    first = ids[0] if ids else None
    present = [i for i in ids if i <= RETAINED_MAX_ACTIVATION]
    hash_differs: list[int] | None = None
    if retained is not None:
        hash_differs = [
            i
            for i in present
            if i in retained and by_id[i]["readback_sha256"] != retained[i]
        ]
    comparison = {}
    for activation, (prior, new) in F1_PREDICTION.items():
        row = by_id.get(activation)
        comparison[str(activation)] = {
            "row_present": row is not None,
            "prior_matches": bool(row)
            and short_id(str(row["prior_release_id"] or "")) == prior,
            "release_matches": bool(row) and short_id(row["release_id"]) == new,
        }
    return {
        "min_activation_id": first,
        "min_activation_gt_15": first is not None and first > RETAINED_MAX_ACTIVATION,
        "retained_hashes_available": retained is not None,
        "retained_rows_present": present,
        "retained_hash_differs": hash_differs,
        "f1_prediction_comparison": {
            "predicted": {str(k): f"{p} -> {n}" for k, (p, n) in F1_PREDICTION.items()},
            "observed": comparison,
            "all_match": all(all(v.values()) for v in comparison.values()),
        },
    }


# ------------------------------------------------------------------------ analysis
def serving_release(history: list[dict]) -> dict:
    last = max(history, key=lambda h: h["activation_id"])
    return {
        "release_id": last["release_id"],
        "short_id": short_id(last["release_id"]),
        "activation_id": last["activation_id"],
        "action": last["action"],
        "activated_at": _iso(last["created_at"]),
        "approved": short_id(last["release_id"]) in APPROVED_SHORT_IDS,
    }


def rollback_detection(after_15: list[dict]) -> dict:
    end = datetime.fromisoformat(ROLLBACK_WINDOW_END.replace("Z", "+00:00"))
    non_activate = [h for h in after_15 if h["action"] != "activate"]
    in_window = [h for h in non_activate if _utc(h["created_at"]) <= end]
    return {
        "window_end": ROLLBACK_WINDOW_END,
        "history_rows_after_activation_15": len(after_15),
        "non_activate_rows_after_activation_15": len(non_activate),
        "rollback_in_window": bool(in_window),
        "non_activate_in_window": [
            {"activation_id": h["activation_id"], "action": h["action"]}
            for h in in_window
        ],
    }


def digest_comparison(release: dict, pred_rows: list[dict]) -> dict:
    registered = release["projection_checks"]
    if isinstance(registered, str):
        registered = json.loads(registered)
    registered = (registered or {}).get("predictions") or {}
    recomputed = projection_check(pred_rows)
    return {
        "release_id": release["release_id"],
        "registered": {k: registered.get(k) for k in ("rows", "sha256")},
        "recomputed": recomputed,
        "rows_match": registered.get("rows") == recomputed["rows"],
        "sha256_match": registered.get("sha256") == recomputed["sha256"],
    }


# ---------------------------------------------------------------------------- run
def run(
    connect: Callable[[], Any],
    retained: dict[int, str] | None,
    out_dir: Path,
    anchor_release_id: str = ANCHOR_RELEASE_ID,
    anchor_sha256: str = ANCHOR_READBACK_SHA256,
) -> tuple[dict, int]:
    status = 0
    conn = connect()
    cur = GuardedCursor(conn.cursor())
    evidence: dict[str, Any] = {
        "schema": SCHEMA,
        "environment": ENVIRONMENT,
        "approved_short_ids": list(APPROVED_SHORT_IDS),
    }
    try:
        cur.execute(SQL_BEGIN)
        cur.execute(SQL_TIMEOUT)
        evidence["target_verification"] = verify_target(
            cur, anchor_release_id, anchor_sha256
        )

        cur.execute(SQL_HISTORY, (ENVIRONMENT,))
        history = _as_dicts(HISTORY_COLUMNS, cur.fetchall())
        if not history:
            raise ReadbackAbortError("history is empty after target verification")
        after_15 = [h for h in history if h["activation_id"] > RETAINED_MAX_ACTIVATION]
        serving = serving_release(history)
        evidence["findings"] = findings(history, retained)
        evidence["rollback_detection"] = rollback_detection(after_15)
        evidence["week15_serving_release"] = serving

        cur.execute(
            SQL_RELEASES,
            (ENVIRONMENT, *(f"%-{s}%" for s in APPROVED_SHORT_IDS)),
        )
        releases = _as_dicts(RELEASE_COLUMNS, cur.fetchall())
        for release in releases:
            if short_id(release["release_id"]) not in APPROVED_SHORT_IDS:
                raise ReadbackAbortError("fetched a release outside the approved set")

        files = {
            "season_release_history_after_15": _write_csv(
                out_dir / "season_release_history_after_15.csv",
                HISTORY_COLUMNS,
                after_15,
            ),
            "season_releases_approved": _write_csv(
                out_dir / "season_releases_approved.csv", RELEASE_COLUMNS, releases
            ),
        }
        evidence["files"] = files
        evidence["approved_releases_found"] = [r["release_id"] for r in releases]

        if not serving["approved"]:
            evidence["stopped_for_approval"] = (
                "Week 15 serving release is outside the approved set; its prediction "
                "rows were not retrieved. Separate approval is required."
            )
            status = 3
        else:
            digests = []
            for release in releases:
                cur.execute(SQL_PREDICTIONS, (release["release_id"],))
                rows = _as_dicts(PREDICTION_COLUMNS, cur.fetchall())
                name = f"season_release_predictions_{short_id(release['release_id'])}"
                files[name] = _write_csv(
                    out_dir / f"{name}.csv", PREDICTION_COLUMNS, rows
                )
                digests.append(digest_comparison(release, rows))
            evidence["projection_digests"] = digests
        cur.execute(SQL_ROLLBACK)
    except ReadbackAbortError as exc:
        evidence["aborted"] = str(exc)
        status = 2
    finally:
        conn.close()
    evidence["statements_executed"] = cur.executed
    write_canonical(evidence, out_dir / "production-readback-evidence.json")
    return evidence, status


def default_connect() -> Any:
    """Connect with the restricted role's DATABASE_URL, forced read-only."""
    import psycopg

    os.environ["PGOPTIONS"] = "-c default_transaction_read_only=on"
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise ReadbackAbortError(
            "DATABASE_URL missing; use with_production_pipeline_env.sh"
        )
    return psycopg.connect(url, autocommit=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo-main", type=Path, default=os.environ.get("CFB_REPO_MAIN")
    )
    parser.add_argument(
        "--out-dir", type=Path, default=os.environ.get("CFB_PROVENANCE_OUT")
    )
    parser.add_argument("--anchor-release-id", default=ANCHOR_RELEASE_ID)
    parser.add_argument("--anchor-readback-sha256", default=ANCHOR_READBACK_SHA256)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        print("\n".join(STATEMENTS))
        return 0
    if not args.out_dir:
        parser.error("--out-dir (or CFB_PROVENANCE_OUT) is required")
    try:
        retained = (
            load_retained_hashes(Path(args.repo_main)) if args.repo_main else None
        )
        if not args.anchor_release_id or not args.anchor_readback_sha256:
            raise ReadbackAbortError(
                "anchor release id and readback sha256 are required"
            )
        evidence, status = run(
            default_connect,
            retained,
            Path(args.out_dir),
            args.anchor_release_id,
            args.anchor_readback_sha256,
        )
    except ReadbackAbortError as exc:
        print(json.dumps({"aborted": str(exc)}))
        return 2
    print(
        json.dumps(
            {
                k: evidence[k]
                for k in evidence
                if k in ("aborted", "stopped_for_approval")
            }
        )
    )
    return status


if __name__ == "__main__":
    sys.exit(main())
