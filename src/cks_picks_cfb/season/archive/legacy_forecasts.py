"""Outcome-blind preservation of legacy forecasts held only in Production Neon.

Scope: ``prediction_runs``, ``predictions`` and a projection of ``games`` (identity,
schedule, forecast values, provenance; NO market lines, NO timestamps). Nothing here may
ever read a score, result, grade, profit or cover column. Four layers enforce that:

1. ``LegacyForecastReader`` is the single choke point. Every SQL statement is built from
   the explicit per-table ``ALLOWED_COLUMNS`` allowlist; any other table or column raises
   ``ForbiddenReadError`` before SQL exists. Allowed catalog reads are limited to
   ``information_schema.columns``, enum labels, and counters for the three tables.
2. Live columns are classified against the allowlist. A live column that is not on it, or
   that is outcome-shaped (see ``OUTCOME_TOKEN_RE``), stops the run for owner review even
   when somebody adds it to the allowlist. ``prediction_runs.state`` (``'scored'`` is an
   allowed value) and ``scored_at`` are lifecycle metadata, and
   ``home/away_completed_games`` count PRIOR games; all three are allowed.
3. JSONB columns (``validation``, ``input_dataset_refs``) are surveyed by distinct key
   path only, then validated value-by-value at export time against ``JSONB_KEY_PATHS``.
4. Every exported file is scanned for secrets and absolute local paths before it is
   considered valid, again in preflight, and the write path re-hashes what it uploads.

Export is one ``REPEATABLE READ`` read-only transaction. Table data is Postgres text
``COPY`` output with a fixed column order and ``ORDER BY`` primary key (text keys use
``COLLATE "C"`` so a restored database orders identically), stored unmodified. Blobs,
metadata and manifest carry no wall-clock time and no snapshot id; those live only in the
separate ``receipt.local.json``. Two exports of an unchanged database are byte-identical.

Run groups: a group is ``prediction_runs.model_id`` plus ``prediction_runs.season``
(``run_group_key``). Because legacy runs are named ``legacy-<season>-w<week>``, discovery
also reports the ``run_id`` prefixes (``-w<week>`` removed) seen per model so the owner
can confirm the grouping. ``games`` rows are exported for every ``game_id`` referenced by
``predictions`` (``WHERE game_id IN (SELECT game_id FROM predictions)``); other games rows
are out of scope and only their total is recorded.

Remote layout (relative to ``archives/game-history/v1``)::

    sources/legacy-neon-forecasts/blobs/sha256/<digest>      3 table blobs + metadata
    sources/legacy-neon-forecasts/exports/<export_id>/_lock_sentinel.json
    sources/legacy-neon-forecasts/exports/<export_id>/manifest.json
    sources/legacy-neon-forecasts/exports/<export_id>/manifest.json.sha256   (LAST)
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from cks_picks_cfb.season.archive.errors import (
    ArchiveIntegrityError,
    ArchiveNotFoundError,
    ArchiveValidationError,
    SeasonArchiveError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    TempStagingTracker,
    atomic_link_publish_bytes,
    ensure_root_dir_nofollow,
)
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    CANONICAL_ARCHIVE_PREFIX,
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    GAME_HISTORY_ARCHIVE_PREFIX,
    SERVING_EXPORTS_ARCHIVE_PREFIX,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.archive.serving_exports import (
    MAX_MANIFEST_BYTES,
    PreserveReceipt,
    _canonical_json,
    _enumerate_regular_files,
    _read_export_file,
    commit_marker_bytes,
    scan_sensitive_content,
)

MANIFEST_SCHEMA = "legacy_forecast_manifest_v1"
METADATA_SCHEMA = "legacy_forecast_metadata_v1"
DISCOVERY_SCHEMA = "legacy_forecast_discovery_v1"
SENTINEL_SCHEMA = "legacy_forecast_lock_sentinel_v1"
MANIFEST_NAME = "manifest.json"
MARKER_NAME = "manifest.json.sha256"
SENTINEL_NAME = "_lock_sentinel.json"
RECEIPT_NAME = "receipt.local.json"  # never uploaded, never hashed into the export
SOURCE_PREFIX = "sources/legacy-neon-forecasts"
EXPORT_ID_PREFIX = "legacy-neon-forecasts-"

TABLES = ("prediction_runs", "games", "predictions")  # also the restore load order
PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "prediction_runs": ("run_id",),
    "games": ("game_id",),
    "predictions": ("run_id", "game_id"),
}
# Fixed export column order. Live ordinals differ (columns were added by migrations) and
# are recorded in the metadata DDL; the export order is this constant, never the catalog.
ALLOWED_COLUMNS: dict[str, tuple[str, ...]] = {
    "prediction_runs": (
        "run_id", "season", "week", "state", "expected_games", "predicted_games",
        "lined_games", "data_as_of", "source_config", "system_name", "model_id",
        "code_sha", "config_sha", "model_bundle_sha256", "rating_manifest_sha256",
        "artifact_uri", "artifact_sha256", "input_dataset_refs", "validation",
        "created_at", "published_at", "frozen_at", "scored_at", "evidence_class",
    ),
    "games": (
        "game_id", "season", "week", "start_date", "home_team", "away_team",
        "predicted_spread", "predicted_total", "predicted_spread_std_dev",
        "predicted_total_std_dev", "spread_lean", "total_lean", "edge_spread",
        "edge_total", "high_confidence", "source_config", "system_name", "model_id",
    ),
    "predictions": (
        "run_id", "game_id", "home_team_spread_line", "total_line",
        "predicted_spread", "predicted_total", "predicted_spread_std_dev",
        "predicted_total_std_dev", "spread_lean", "total_lean", "edge_spread",
        "edge_total", "high_confidence", "high_confidence_eligible",
        "home_completed_games", "away_completed_games", "regime",
        "spread_model_version", "total_model_version", "created_at",
        "market_snapshot_id",
    ),
}  # fmt: skip
# Known live games columns that are deliberately never read (market lines, timestamps).
EXCLUDED_COLUMNS: dict[str, tuple[str, ...]] = {
    "prediction_runs": (),
    "predictions": (),
    "games": ("home_team_spread_line", "total_line", "inserted_at", "updated_at"),
}
FORBIDDEN_TABLES = (
    "prediction_grades",
    "game_results",
    "game_outcomes",
    "season_release_history",
    "season_release_prediction_grades",
    "system_stats",
)
# Outcome-shaped column or JSON key: any underscore/camelCase token that names a score,
# result, profit, margin, cover, win/loss, grade or outcome. Whole tokens only, so
# ``predicted_spread``, ``edge_total``, ``line_coverage_complete``, ``scored_at`` and
# ``home_completed_games`` do not match.
OUTCOME_TOKEN_RE = re.compile(
    r"(?i)(points?|results?|profits?|margins?|cover(s|ed)?|won|wins?|ats|scores?"
    r"|outcomes?|grades?|graded|loss(es)?|push(es)?)"
)
# Approved nested key paths ('' root omitted; ``[]`` = array element), derived from the
# writers of these columns: projection_serving.py (validation: all_predictions_present,
# line_coverage_complete; refs: dataset/uri/sha256), the V5 release packet and
# forecast/shadow_verification.py (refs: dataset/version_id/schema_version/content_sha/
# uri) and migration 0002 (validation: synthetic_legacy_run). Owner-approved additions
# after the Production discovery run (2026-12-23, amendment A1): provenance and flag keys
# best_quote_selection_policy, display_only, freeze_coverage_complete, freeze_waiver,
# omitted_kicked_off_games (validation) and entity, year (input_dataset_refs).
JSONB_KEY_PATHS: dict[str, frozenset[str]] = {
    "validation": frozenset(
        {
            "all_predictions_present",
            "best_quote_selection_policy",
            "display_only",
            "freeze_coverage_complete",
            "freeze_waiver",
            "line_coverage_complete",
            "omitted_kicked_off_games",
            "synthetic_legacy_run",
        }
    ),
    "input_dataset_refs": frozenset(
        {
            "[]",
            "[].content_sha",
            "[].dataset",
            "[].entity",
            "[].schema_version",
            "[].sha256",
            "[].uri",
            "[].version_id",
            "[].year",
        }
    ),
}
SESSION_SETTINGS = (
    ("TimeZone", "UTC"),
    ("DateStyle", "ISO, MDY"),
    ("extra_float_digits", "1"),
    ("bytea_output", "hex"),
)


@dataclass(frozen=True, slots=True)
class NamedGroup:
    unique_games: int
    split: Mapping[str, int] | None = None


NAMED_RUN_GROUPS: dict[str, NamedGroup] = {
    "TW-V2-2025": NamedGroup(746, {"fbs_fbs": 714, "fbs_fcs": 32}),
    "v4-locked-test-replay-20260909b": NamedGroup(762),
}


class LegacyForecastError(SeasonArchiveError):
    """A legacy-forecast stop: policy, reconciliation, scan, or restore failure."""


class ForbiddenReadError(LegacyForecastError):
    """A read asked for a table or column that is not on the allowlist."""


class RunGroupMismatchError(LegacyForecastError):
    """A named run group differs from its expected unique-game count or split."""


def is_outcome_shaped(name: str) -> bool:
    """True when any token of a column or JSON key name is outcome-shaped."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return any(
        OUTCOME_TOKEN_RE.fullmatch(t) for t in re.split(r"[^A-Za-z0-9]+", spaced)
    )


def run_group_key(model_id: str | None, season: int) -> tuple[str, int]:
    """The run-group identity: ``model_id`` (``<null>`` when absent) plus season."""
    return (model_id if model_id is not None else "<null>", season)


def run_id_prefix(run_id: str) -> str:
    return re.sub(r"-w\d+$", "", run_id)


# ---------------------------------------------------------------------------
# Choke point
# ---------------------------------------------------------------------------

_FORBIDDEN_RE = re.compile(
    r"\b(" + "|".join(FORBIDDEN_TABLES) + r"|game_results|game_outcomes)\b"
)


# Relations a statement may read: the three tables, the recursive CTE, and the catalogs
# behind column classification, enum labels and the counters of those tables.
_RELATION_RE = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)\b(?!\s*\()")
_ALLOWED_RELATIONS = frozenset(
    {
        *ALLOWED_COLUMNS,
        "walk",
        "information_schema.columns",
        "pg_type",
        "pg_enum",
        "pg_namespace",
        "pg_stat_user_tables",
    }
)


def _table(name: str) -> str:
    if name not in ALLOWED_COLUMNS:
        raise ForbiddenReadError(f"table {name!r} is not on the read allowlist")
    return name


def _cols(table: str, *names: str) -> tuple[str, ...]:
    for name in names:
        if name not in ALLOWED_COLUMNS[_table(table)]:
            raise ForbiddenReadError(f"column {table}.{name} is not on the allowlist")
    return names


def _order_by(table: str) -> str:
    keys = _cols(table, *PRIMARY_KEYS[table])
    return ", ".join(f'{k} COLLATE "C"' if k == "run_id" else k for k in keys)


def copy_select_sql(table: str) -> str:
    """The exact export SELECT: fixed columns, ORDER BY primary key."""
    columns = _cols(table, *ALLOWED_COLUMNS[_table(table)])
    scope = ""
    if table == "games":
        _cols("predictions", "game_id")
        scope = " WHERE game_id IN (SELECT game_id FROM predictions)"
    return (
        f"SELECT {', '.join(columns)} FROM {table}{scope} ORDER BY {_order_by(table)}"
    )


def _count_sql(table: str) -> str:
    if table == "games":  # in scope: referenced by predictions
        return (
            "SELECT COUNT(*) FROM games "
            "WHERE game_id IN (SELECT game_id FROM predictions)"
        )
    return f"SELECT COUNT(*) FROM {_table(table)}"


def _run_rows_sql() -> str:
    _cols("prediction_runs", "run_id", "season", "model_id", "system_name")
    _cols("prediction_runs", "evidence_class", "state")
    _cols(
        "predictions",
        "run_id",
        "predicted_spread",
        "predicted_spread_std_dev",
        "predicted_total",
        "predicted_total_std_dev",
    )
    return (
        "SELECT r.run_id, r.season, r.model_id, r.system_name, r.evidence_class, "
        "r.state, COUNT(p.run_id), "
        "COUNT(*) FILTER (WHERE p.predicted_spread IS NOT NULL "
        "AND p.predicted_spread_std_dev IS NOT NULL), "
        "COUNT(*) FILTER (WHERE p.predicted_total IS NOT NULL "
        "AND p.predicted_total_std_dev IS NOT NULL) "
        "FROM prediction_runs r LEFT JOIN predictions p ON p.run_id = r.run_id "
        "GROUP BY r.run_id, r.season, r.model_id, r.system_name, r.evidence_class, "
        "r.state"
    )


def _unique_games_sql(group_by: str) -> str:
    _cols("prediction_runs", "run_id", "model_id", "season")
    _cols("predictions", "run_id", "game_id")
    return (
        f"SELECT {group_by}, COUNT(DISTINCT p.game_id) FROM prediction_runs r "
        f"JOIN predictions p ON p.run_id = r.run_id GROUP BY {group_by}"
    )


def _jsonb_paths_sql(column: str) -> str:
    _cols("prediction_runs", column)
    return (
        "WITH RECURSIVE walk(path, val) AS ("
        f"SELECT ''::text, {column} FROM prediction_runs "
        "UNION ALL "
        "SELECT CASE WHEN c.is_key THEN CASE WHEN w.path = '' THEN c.name "
        "ELSE w.path || '.' || c.name END ELSE w.path || '[]' END, c.value "
        "FROM walk w, LATERAL ("
        "SELECT true AS is_key, key AS name, value FROM jsonb_each("
        "CASE WHEN jsonb_typeof(w.val) = 'object' THEN w.val ELSE '{}'::jsonb END) "
        "UNION ALL "
        "SELECT false, ''::text, value FROM jsonb_array_elements("
        "CASE WHEN jsonb_typeof(w.val) = 'array' THEN w.val ELSE '[]'::jsonb END)"
        ") c) "
        "SELECT DISTINCT path FROM walk WHERE path <> ''"
    )


_COLUMNS_SQL = (
    "SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default, "
    "ordinal_position FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name = ANY(%s) "
    "ORDER BY table_name, ordinal_position"
)
_ENUM_SQL = (
    "SELECT t.typname, e.enumlabel FROM pg_type t "
    "JOIN pg_enum e ON e.enumtypid = t.oid "
    "JOIN pg_namespace n ON n.oid = t.typnamespace "
    "WHERE n.nspname = 'public' AND t.typname = ANY(%s) "
    "ORDER BY t.typname, e.enumsortorder"
)
_COUNTERS_SQL = (
    "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
    "WHERE schemaname = 'public' AND relname = ANY(%s) ORDER BY relname"
)


class LegacyForecastReader:
    """Every SQL statement for legacy-forecast preservation is built and run here."""

    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self._conn = conn
        self.statements: list[str] = []

    def _execute(self, query: str, params: Sequence[Any] | None = None) -> list[Any]:
        if _FORBIDDEN_RE.search(query):
            raise ForbiddenReadError("statement references a forbidden table")
        for relation in _RELATION_RE.findall(query):
            if relation not in _ALLOWED_RELATIONS:
                raise ForbiddenReadError(f"relation {relation!r} is not allowlisted")
        self.statements.append(query)
        with self._conn.cursor() as cur:
            cur.execute(query, params)  # type: ignore[arg-type]
            return cur.fetchall() if cur.description is not None else []

    @contextlib.contextmanager
    def snapshot(self) -> Iterator[dict[str, Any]]:
        """One REPEATABLE READ READ ONLY transaction with deterministic text output."""
        conn = self._conn
        if conn.autocommit:
            raise LegacyForecastError("snapshot requires a non-autocommit connection")
        conn.rollback()
        prior = conn.isolation_level, conn.read_only
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        try:
            for name, value in SESSION_SETTINGS:
                self._execute(f"SET LOCAL {name} = '{value}'")
            mode = tuple(
                self._execute(f"SHOW {name}")[0][0]
                for name in (
                    "transaction_isolation",
                    "transaction_read_only",
                    "client_encoding",
                )
            )
            if mode != ("repeatable read", "on", "UTF8"):
                raise LegacyForecastError(
                    "snapshot transaction mode is not as required"
                )
            yield {
                "pg_current_snapshot": self._execute(
                    "SELECT pg_current_snapshot()::text"
                )[0][0],
                "server_version": self._execute("SHOW server_version")[0][0],
                "server_transaction_start": self._execute("SELECT now()::text")[0][0],
            }
        finally:
            conn.rollback()
            conn.isolation_level, conn.read_only = prior

    # -- catalog ------------------------------------------------------------
    def live_columns(self) -> list[dict[str, Any]]:
        keys = ("table", "column", "data_type", "udt_name", "is_nullable", "default")
        return [
            {**dict(zip(keys, row[:6], strict=True)), "ordinal_position": row[6]}
            for row in self._execute(_COLUMNS_SQL, (list(TABLES),))
        ]

    def enum_labels(self, enum_names: Sequence[str]) -> dict[str, list[str]]:
        labels: dict[str, list[str]] = {}
        for name, label in self._execute(_ENUM_SQL, (sorted(enum_names),)):
            labels.setdefault(name, []).append(label)
        return labels

    def relation_sizes(self) -> dict[str, int]:
        return {
            t: self._execute(f"SELECT pg_total_relation_size('public.{_table(t)}')")[0][
                0
            ]
            for t in TABLES
        }

    def write_counters(self) -> dict[str, Any]:
        """Database size and write counters of the three allowed tables only."""
        try:
            size = self._execute("SELECT pg_database_size(current_database())")[0][0]
            rows = self._execute(_COUNTERS_SQL, (list(TABLES),))
        finally:
            self._conn.rollback()
        return {
            "database_size_bytes": int(size),
            "tables": {
                rel: {"n_tup_ins": i, "n_tup_upd": u, "n_tup_del": d}
                for rel, i, u, d in rows
            },
        }

    # -- counts -------------------------------------------------------------
    def row_count(self, table: str) -> int:
        return int(self._execute(_count_sql(table))[0][0])

    def games_table_total(self) -> int:
        return int(self._execute(f"SELECT COUNT(*) FROM {_table('games')}")[0][0])

    def run_rows(self) -> list[dict[str, Any]]:
        keys = (
            "run_id",
            "season",
            "model_id",
            "system_name",
            "evidence_class",
            "state",
        )
        extra = ("rows", "spread_targets", "total_targets")
        rows = [
            dict(zip(keys + extra, row, strict=True))
            for row in self._execute(_run_rows_sql())
        ]
        return sorted(rows, key=lambda r: r["run_id"])

    def unique_games(self, by: str) -> list[tuple[Any, ...]]:
        """Distinct games per ``model_season``, ``model`` or ``season``; Python-sorted."""
        group = {
            "model_season": "r.model_id, r.season",
            "model": "r.model_id",
            "season": "r.season",
        }[by]
        return [tuple(r) for r in self._execute(_unique_games_sql(group))]

    def total_distinct_games(self) -> int:
        _cols("predictions", "game_id")
        return int(
            self._execute("SELECT COUNT(DISTINCT game_id) FROM predictions")[0][0]
        )

    def model_game_ids(self, model_id: str) -> list[tuple[int, int]]:
        _cols("prediction_runs", "model_id", "season", "run_id")
        _cols("predictions", "game_id", "run_id")
        query = (
            "SELECT DISTINCT r.season, p.game_id FROM prediction_runs r "
            "JOIN predictions p ON p.run_id = r.run_id WHERE r.model_id = %s"
        )
        return sorted((s, g) for s, g in self._execute(query, (model_id,)))

    def jsonb_key_paths(self, column: str) -> list[str]:
        return sorted(r[0] for r in self._execute(_jsonb_paths_sql(column)))

    # -- data ---------------------------------------------------------------
    def copy_table(self, table: str) -> bytes:
        """Raw text-format COPY bytes of the fixed export SELECT, unmodified."""
        query = f"COPY ({copy_select_sql(table)}) TO STDOUT"
        self.statements.append(query)
        with self._conn.cursor() as cur, cur.copy(query) as copy:  # type: ignore[call-overload]
            return b"".join(bytes(chunk) for chunk in copy)


# ---------------------------------------------------------------------------
# Column classification and JSONB policy
# ---------------------------------------------------------------------------


def classify_columns(
    live: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, list[dict[str, str]]], list[dict[str, str]]]:
    """Classify every live column; returns (per-table report, stops)."""
    report: dict[str, list[dict[str, str]]] = {t: [] for t in TABLES}
    stops: list[dict[str, str]] = []

    def mark(table: str, column: str, status: str, reason: str = "") -> None:
        report[table].append({"column": column, "status": status, "reason": reason})
        if status == "stop":
            stops.append({"kind": reason, "detail": f"{table}.{column}"})

    seen: dict[str, set[str]] = {t: set() for t in TABLES}
    for row in live:
        table, column = row["table"], row["column"]
        seen[table].add(column)
        if is_outcome_shaped(column):
            mark(table, column, "stop", "outcome_shaped_column")
        elif column in ALLOWED_COLUMNS[table]:
            mark(table, column, "allowed")
        elif column in EXCLUDED_COLUMNS[table]:
            mark(table, column, "excluded")
        else:
            mark(table, column, "stop", "column_not_on_allowlist_owner_review")
    for table in TABLES:
        for column in ALLOWED_COLUMNS[table]:
            if column not in seen[table]:
                mark(table, column, "stop", "allowlisted_column_missing_live")
        report[table].sort(key=lambda r: r["column"])
    return report, stops


def _walk_jsonb(
    column: str, value: Any, path: str, allowed: frozenset[str], label: str
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if is_outcome_shaped(key):
                raise LegacyForecastError(f"{label}: outcome-shaped key in {column}")
            child_path = f"{path}.{key}" if path else key
            _check_path(column, child_path, allowed)
            _walk_jsonb(column, child, child_path, allowed, label)
    elif isinstance(value, list):
        for child in value:
            _check_path(column, f"{path}[]", allowed)
            _walk_jsonb(column, child, f"{path}[]", allowed, label)
    elif isinstance(value, str):
        findings = scan_sensitive_content(label, value.encode("utf-8"))
        if findings:
            raise LegacyForecastError(
                f"sensitive jsonb value blocked: {findings[0].pattern_class} in {column}"
            )
    elif value is not None and not isinstance(value, (bool, int, float)):
        raise LegacyForecastError(f"{label}: unsupported jsonb leaf in {column}")


def _check_path(column: str, path: str, allowed: frozenset[str]) -> None:
    if path not in allowed:
        raise LegacyForecastError(f"jsonb key path {path!r} in {column} not allowed")


def validate_jsonb_values(column: str, doc: Any) -> None:
    """Nested policy: allowlisted key paths, scalar leaves, no secrets or outcome keys."""
    _walk_jsonb(column, doc, "", JSONB_KEY_PATHS[column], f"jsonb:{column}")


_SIMPLE_ESCAPES = {b"b": 8, b"f": 12, b"n": 10, b"r": 13, b"t": 9, b"v": 11}


def _unescape_copy_field(field: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(field):
        byte = field[i]
        i += 1
        if byte != 0x5C:
            out.append(byte)
            continue
        if i >= len(field):
            raise LegacyForecastError("COPY text ends with a lone backslash")
        esc = field[i : i + 1]
        if esc in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[esc])
            i += 1
        elif esc in b"01234567":
            digits = re.match(rb"[0-7]{1,3}", field[i:])
            assert digits is not None
            out.append(int(digits.group(), 8) & 0xFF)
            i += len(digits.group())
        elif esc == b"x" and re.match(rb"[0-9A-Fa-f]", field[i + 1 : i + 2]):
            digits = re.match(rb"[0-9A-Fa-f]{1,2}", field[i + 1 :])
            assert digits is not None
            out.append(int(digits.group(), 16))
            i += 1 + len(digits.group())
        else:
            out.append(esc[0])
            i += 1
    return bytes(out)


def copy_rows(blob: bytes, width: int) -> list[list[bytes | None]]:
    """Parse Postgres text-format COPY output into fields (``None`` for ``\\N``)."""
    if blob and not blob.endswith(b"\n"):
        raise LegacyForecastError("COPY blob does not end with a newline")
    rows: list[list[bytes | None]] = []
    for line in blob.split(b"\n")[:-1]:
        fields = line.split(b"\t")
        if len(fields) != width:
            raise LegacyForecastError("COPY row has an unexpected column count")
        rows.append([None if f == b"\\N" else _unescape_copy_field(f) for f in fields])
    return rows


def validate_runs_blob(blob: bytes) -> int:
    """Apply the JSONB value policy to every ``prediction_runs`` row; return row count."""
    columns = ALLOWED_COLUMNS["prediction_runs"]
    rows = copy_rows(blob, len(columns))
    for column in JSONB_KEY_PATHS:
        index = columns.index(column)
        for row in rows:
            raw = row[index]
            if raw is None:
                continue
            try:
                doc = json.loads(raw.decode("utf-8"))
            except ValueError as err:
                raise LegacyForecastError(f"{column} holds invalid JSON") from err
            validate_jsonb_values(column, doc)
    return len(rows)


# ---------------------------------------------------------------------------
# Counts (four independent, reconciled)
# ---------------------------------------------------------------------------


def _by_group(rows: Sequence[Sequence[Any]]) -> dict[tuple[str, int], int]:
    return {run_group_key(model, season): n for model, season, n in rows}


def collect_counts(reader: LegacyForecastReader) -> dict[str, Any]:
    """(a) unique games, (b) runs, (c) targets per run, (d) physical rows."""
    runs = reader.run_rows()
    unique = _by_group(reader.unique_games("model_season"))
    groups: dict[tuple[str, int], dict[str, Any]] = {}
    for run in runs:
        key = run_group_key(run["model_id"], run["season"])
        group = groups.setdefault(
            key,
            {
                "model_id": run["model_id"],
                "season": run["season"],
                "unique_games": unique.get(key, 0),
                "runs": 0,
                "rows": 0,
                "spread_targets": 0,
                "total_targets": 0,
            },
        )
        group["runs"] += 1
        for field in ("rows", "spread_targets", "total_targets"):
            group[field] += run[field]
    prefixes: dict[str, dict[str, Any]] = {}
    for run in runs:
        entry = prefixes.setdefault(
            run_id_prefix(run["run_id"]), {"runs": 0, "model_ids": set()}
        )
        entry["runs"] += 1
        entry["model_ids"].add(run["model_id"] or "<null>")
    return {
        "physical_rows": {t: reader.row_count(t) for t in TABLES},
        "forecast_runs": runs,
        "run_groups": [groups[k] for k in sorted(groups)],
        "unique_games": {
            "total_distinct": reader.total_distinct_games(),
            "by_model": [
                {"model_id": m, "unique_games": n}
                for m, n in sorted(
                    reader.unique_games("model"),
                    key=lambda r: (r[0] is None, r[0] or ""),
                )
            ],
            "by_season": [
                {"season": s, "unique_games": n}
                for s, n in sorted(reader.unique_games("season"))
            ],
        },
        "run_id_prefixes": [
            {"prefix": p, "runs": e["runs"], "model_ids": sorted(e["model_ids"])}
            for p, e in sorted(prefixes.items())
        ],
    }


def reconcile_counts(counts: Mapping[str, Any]) -> list[str]:
    """Cross-check the independent counts; returns problem descriptions."""
    problems: list[str] = []
    physical = counts["physical_rows"]
    runs = counts["forecast_runs"]
    if len(runs) != physical["prediction_runs"]:
        problems.append("run count differs from prediction_runs row count")
    if sum(r["rows"] for r in runs) != physical["predictions"]:
        problems.append("per-run rows differ from predictions row count")
    if counts["unique_games"]["total_distinct"] != physical["games"]:
        problems.append("distinct predicted games differ from in-scope games rows")
    for run in runs:
        if max(run["spread_targets"], run["total_targets"]) > run["rows"]:
            problems.append(f"targets exceed rows for run {run['run_id']}")
    for group in counts["run_groups"]:
        if group["unique_games"] > group["rows"]:
            problems.append(f"unique games exceed rows for group {group['model_id']}")
    return problems


def check_named_groups(
    counts: Mapping[str, Any],
    expectations: Mapping[str, NamedGroup],
    splits: Mapping[str, Mapping[str, int]] | None = None,
) -> list[dict[str, Any]]:
    """Compare named groups to expectations; raises ``RunGroupMismatchError``."""
    actual = {
        r["model_id"]: r["unique_games"] for r in counts["unique_games"]["by_model"]
    }
    results: list[dict[str, Any]] = []
    bad: list[str] = []
    for model_id, expected in sorted(expectations.items()):
        got = actual.get(model_id, 0)
        split_state = "unchecked"
        if expected.split is not None and splits is not None:
            split_state = (
                "ok"
                if dict(splits.get(model_id, {})) == dict(expected.split)
                else "mismatch"
            )
        if got != expected.unique_games or split_state == "mismatch":
            bad.append(
                f"{model_id}: expected {expected.unique_games}, found {got}, split {split_state}"
            )
        results.append(
            {
                "model_id": model_id,
                "expected_unique_games": expected.unique_games,
                "actual_unique_games": got,
                "expected_split": dict(expected.split) if expected.split else None,
                "split": split_state if expected.split else "not_applicable",
            }
        )
    if bad:
        raise RunGroupMismatchError("; ".join(bad))
    return results


def load_classification(path: Path) -> dict[str, str]:
    """``{"<season>/<game_id>": "fbs_fbs" | "fbs_fcs" | other}``."""
    try:
        doc = json.loads(path.read_bytes())
    except (OSError, ValueError) as err:
        raise LegacyForecastError("classification file unreadable") from err
    if not isinstance(doc, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in doc.items()
    ):
        raise LegacyForecastError("classification file must map strings to strings")
    return doc


def _split_counts(
    reader: LegacyForecastReader,
    expectations: Mapping[str, NamedGroup],
    classification: Mapping[str, str] | None,
) -> dict[str, dict[str, int]] | None:
    if classification is None:
        return None
    splits: dict[str, dict[str, int]] = {}
    for model_id, expected in expectations.items():
        if expected.split is None:
            continue
        tally: dict[str, int] = {}
        for season, game_id in reader.model_game_ids(model_id):
            label = classification.get(f"{season}/{game_id}", "unclassified")
            tally[label] = tally.get(label, 0) + 1
        splits[model_id] = tally
    return splits


# ---------------------------------------------------------------------------
# Analysis (shared by discovery and export)
# ---------------------------------------------------------------------------


def analyze(
    reader: LegacyForecastReader,
    *,
    expectations: Mapping[str, NamedGroup] = NAMED_RUN_GROUPS,
    classification: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Classify columns, survey JSONB key paths, count, reconcile. Never reads values."""
    live = reader.live_columns()
    columns, stops = classify_columns(live)
    report: dict[str, Any] = {
        "columns": columns,
        "jsonb_key_paths": {},
        "jsonb_key_stops": [],
        "counts": None,
        "named_groups": None,
        "stops": stops,
        "live_ddl": live,
    }
    if stops:  # later queries name allowlisted columns that may not exist
        return report
    for column, allowed in sorted(JSONB_KEY_PATHS.items()):
        paths = reader.jsonb_key_paths(column)
        report["jsonb_key_paths"][column] = paths
        for path in sorted(set(paths) - allowed):
            report["jsonb_key_stops"].append({"column": column, "path": path[:200]})
            stops.append(
                {
                    "kind": "jsonb_key_path_owner_review",
                    "detail": f"{column}:{path[:200]}",
                }
            )
    counts = collect_counts(reader)
    report["counts"] = counts
    report["live_context"] = {"games_table_total_rows": reader.games_table_total()}
    for problem in reconcile_counts(counts):
        stops.append({"kind": "count_reconciliation", "detail": problem})
    try:
        splits = _split_counts(reader, expectations, classification)
        report["named_groups"] = check_named_groups(counts, expectations, splits)
    except RunGroupMismatchError as err:
        stops.append({"kind": "named_run_group_mismatch", "detail": str(err)})
    return report


def discover(
    reader: LegacyForecastReader,
    *,
    expectations: Mapping[str, NamedGroup] = NAMED_RUN_GROUPS,
    classification: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Read-only discovery report. Only counts, key paths and run identities."""
    before = reader.write_counters()
    with reader.snapshot():
        report = analyze(
            reader, expectations=expectations, classification=classification
        )
        sizes = reader.relation_sizes()
    report.pop("live_ddl")
    report.update(
        schema=DISCOVERY_SCHEMA,
        relation_sizes_bytes=sizes,
        neon_write_counters={"before": before, "after": reader.write_counters()},
    )
    return report


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

_PG_TYPES = {
    "text": "text",
    "integer": "integer",
    "bigint": "bigint",
    "boolean": "boolean",
    "double precision": "double precision",
    "jsonb": "jsonb",
    "timestamp with time zone": "timestamptz",
}
_IDENT_RE = re.compile(r"[a-z_][a-z0-9_]*")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def blob_rel(digest: str) -> str:
    return f"blobs/sha256/{digest}"


def derive_export_id(digests: Sequence[str]) -> str:
    return EXPORT_ID_PREFIX + _sha("\n".join(sorted(digests)).encode("ascii"))[:16]


def scan_files(files: Mapping[str, bytes]) -> None:
    """Stop on the first secret or local-path hit; reports file and rule only."""
    for name, data in sorted(files.items()):
        findings = scan_sensitive_content(name, data)
        if findings:
            raise LegacyForecastError(
                f"sensitive content blocked: {findings[0].describe()}"
            )


def _metadata_document(
    analysis: Mapping[str, Any], snapshot: Mapping[str, Any], enums: Mapping[str, Any]
) -> dict[str, Any]:
    exported = {t: set(ALLOWED_COLUMNS[t]) for t in TABLES}
    return {
        "schema": METADATA_SCHEMA,
        "server_version": snapshot["server_version"],
        "session_settings": dict(SESSION_SETTINGS),
        "ddl": {
            t: [
                {**c, "exported": c["column"] in exported[t]}
                for c in analysis["live_ddl"]
                if c["table"] == t
            ]
            for t in TABLES
        },
        "enum_labels": enums,
        "tables": {
            t: {
                "columns": list(ALLOWED_COLUMNS[t]),
                "primary_key": list(PRIMARY_KEYS[t]),
                "copy_query": copy_select_sql(t),
            }
            for t in TABLES
        },
        "counts": analysis["counts"],
        "live_context": analysis["live_context"],
        "named_groups": analysis["named_groups"],
        "jsonb_key_paths_observed": analysis["jsonb_key_paths"],
        "policy": {
            "outcome_blind": True,
            "allowed_columns": {t: list(c) for t, c in ALLOWED_COLUMNS.items()},
            "excluded_columns": {t: list(c) for t, c in EXCLUDED_COLUMNS.items()},
            "forbidden_tables": list(FORBIDDEN_TABLES),
            "outcome_token_regex": OUTCOME_TOKEN_RE.pattern,
            "jsonb_key_allowlist": {c: sorted(p) for c, p in JSONB_KEY_PATHS.items()},
            "games_scope": "game_id IN (SELECT game_id FROM predictions)",
        },
    }


def assemble_export(
    blobs: Mapping[str, bytes], row_counts: Mapping[str, int], metadata: bytes
) -> dict[str, bytes]:
    """Build every file of an export directory (rel path -> bytes); no scanning."""
    table_digests = [_sha(blobs[t]) for t in TABLES]
    export_id = derive_export_id([*table_digests, _sha(metadata)])
    manifest = _canonical_json(
        {
            "schema": MANIFEST_SCHEMA,
            "export_id": export_id,
            "metadata": {"sha256": _sha(metadata), "size_bytes": len(metadata)},
            "tables": {
                t: {
                    "sha256": _sha(blobs[t]),
                    "size_bytes": len(blobs[t]),
                    "row_count": row_counts[t],
                    "columns": list(ALLOWED_COLUMNS[t]),
                }
                for t in TABLES
            },
        }
    )
    files = {blob_rel(_sha(b)): b for b in (*(blobs[t] for t in TABLES), metadata)}
    files[MANIFEST_NAME] = manifest
    files[MARKER_NAME] = commit_marker_bytes(manifest)
    return files


def write_export_dir(files: Mapping[str, bytes], out_dir: Path) -> None:
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise LegacyForecastError("export directory must not exist or be empty")
    tracker = TempStagingTracker(CANONICAL_MAX_SINGLE_PART_BLOB_BYTES * 8)
    root_fd = ensure_root_dir_nofollow(out_dir)
    try:
        for rel, data in sorted(files.items()):
            if not atomic_link_publish_bytes(root_fd, rel, data, tracker=tracker):
                raise LegacyForecastError(f"export file already exists: {rel}")
    finally:
        os.close(root_fd)


def export_forecasts(
    reader: LegacyForecastReader,
    out_dir: Path,
    *,
    expectations: Mapping[str, NamedGroup] = NAMED_RUN_GROUPS,
    classification: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Export the three tables from one snapshot; writes only if every check passes."""
    started = datetime.now(timezone.utc)
    before = reader.write_counters()
    t0 = time.monotonic()
    with reader.snapshot() as snapshot:
        analysis = analyze(
            reader, expectations=expectations, classification=classification
        )
        if analysis["stops"]:
            raise LegacyForecastError(
                "owner review required: "
                + "; ".join(f"{s['kind']} ({s['detail']})" for s in analysis["stops"])
            )
        udts = {
            c["udt_name"]
            for c in analysis["live_ddl"]
            if c["data_type"] == "USER-DEFINED"
            and c["column"] in ALLOWED_COLUMNS[c["table"]]
        }
        enums = reader.enum_labels(sorted(udts))
        blobs = {t: reader.copy_table(t) for t in TABLES}
    row_counts = {t: blobs[t].count(b"\n") for t in TABLES}
    if row_counts != analysis["counts"]["physical_rows"]:
        raise LegacyForecastError("exported row counts differ from COUNT(*)")
    if validate_runs_blob(blobs["prediction_runs"]) != row_counts["prediction_runs"]:
        raise LegacyForecastError("prediction_runs row count differs after parsing")
    for table in TABLES:
        copy_rows(blobs[table], len(ALLOWED_COLUMNS[table]))
    metadata = _canonical_json(_metadata_document(analysis, snapshot, enums))
    files = assemble_export(blobs, row_counts, metadata)
    scan_files({**{f"table:{t}": blobs[t] for t in TABLES}, "metadata": metadata,
                MANIFEST_NAME: files[MANIFEST_NAME]})  # fmt: skip
    write_export_dir(files, out_dir)
    manifest = json.loads(files[MANIFEST_NAME])
    receipt = {
        "schema": "legacy_forecast_receipt_local_v1",
        "export_id": manifest["export_id"],
        "started_at_utc": started.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.monotonic() - t0, 3),
        "snapshot": snapshot,
        "neon_write_counters": {"before": before, "after": reader.write_counters()},
    }
    receipt["neon_write_counters_unchanged"] = (
        receipt["neon_write_counters"]["before"]["tables"]
        == receipt["neon_write_counters"]["after"]["tables"]
    )
    (out_dir / RECEIPT_NAME).write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {
        "export_id": manifest["export_id"],
        "manifest_sha256": _sha(files[MANIFEST_NAME]),
        "tables": manifest["tables"],
        "metadata": manifest["metadata"],
        "receipt": receipt,
    }


# ---------------------------------------------------------------------------
# Local export validation (offline)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExpectedFile:
    rel_path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class LegacyForecastPlan:
    export_dir: Path
    export_id: str
    files: tuple[ExpectedFile, ...]  # unique blobs only
    manifest: bytes

    def key(self, name: str) -> str:
        return f"{SOURCE_PREFIX}/exports/{self.export_id}/{name}"

    def blob_key(self, digest: str) -> str:
        return f"{SOURCE_PREFIX}/{blob_rel(digest)}"

    def planned_keys(self) -> tuple[str, ...]:
        keys = {self.key(n) for n in (SENTINEL_NAME, MANIFEST_NAME, MARKER_NAME)}
        keys.update(self.blob_key(f.sha256) for f in self.files)
        return tuple(sorted(keys))


def sentinel_bytes(export_id: str) -> bytes:
    return _canonical_json(
        {"schema": SENTINEL_SCHEMA, "export_id": export_id, "purpose": "lock probe"}
    )


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise LegacyForecastError(message)


def preflight_legacy_forecasts(export_dir: Path) -> LegacyForecastPlan:
    """Offline whole-export validation: file set, hashes, scan, manifest consistency."""
    present = _enumerate_regular_files(export_dir) - {RECEIPT_NAME}
    _require(
        {MANIFEST_NAME, MARKER_NAME} <= present, "manifest or commit marker missing"
    )
    limit = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    manifest = _read_export_file(export_dir, MANIFEST_NAME, MAX_MANIFEST_BYTES)
    marker = _read_export_file(export_dir, MARKER_NAME, 1024)
    _require(
        marker == commit_marker_bytes(manifest), "commit marker differs from manifest"
    )
    try:
        doc = json.loads(manifest)
        tables = doc["tables"]
        entries = {t: tables[t] for t in TABLES}
        meta_entry = doc["metadata"]
    except (ValueError, KeyError, TypeError) as err:
        raise LegacyForecastError("manifest is malformed") from err
    _require(doc.get("schema") == MANIFEST_SCHEMA, "manifest has an unexpected schema")

    blob_files: dict[str, ExpectedFile] = {}
    for item in (*entries.values(), meta_entry):
        digest = item["sha256"]
        _require(
            bool(re.fullmatch(r"[0-9a-f]{64}", digest)), "manifest digest malformed"
        )
        blob_files[digest] = ExpectedFile(blob_rel(digest), digest, item["size_bytes"])
    expected = {MANIFEST_NAME, MARKER_NAME, *(f.rel_path for f in blob_files.values())}
    if present != expected:
        raise LegacyForecastError(
            f"export file set differs: extra={sorted(present - expected)} "
            f"missing={sorted(expected - present)}"
        )
    data: dict[str, bytes] = {}
    for item in blob_files.values():
        raw = _read_export_file(export_dir, item.rel_path, limit)
        _require(
            len(raw) == item.size_bytes and _sha(raw) == item.sha256,
            f"{item.rel_path}: content differs from manifest",
        )
        data[item.sha256] = raw
    scan_files(
        {f"table:{t}": data[e["sha256"]] for t, e in entries.items()}
        | {"metadata": data[meta_entry["sha256"]], MANIFEST_NAME: manifest}
    )

    try:
        metadata = json.loads(data[meta_entry["sha256"]])
        _require(
            metadata["schema"] == METADATA_SCHEMA, "metadata has unexpected schema"
        )
        for table, entry in entries.items():
            rows = data[entry["sha256"]].count(b"\n")
            _require(
                entry["columns"] == list(ALLOWED_COLUMNS[table]),
                f"{table}: columns differ",
            )
            _require(
                rows
                == entry["row_count"]
                == metadata["counts"]["physical_rows"][table],
                f"{table}: row count differs from manifest or metadata",
            )
            _require(
                metadata["tables"][table]["columns"] == entry["columns"],
                f"{table}: metadata columns differ",
            )
            copy_rows(data[entry["sha256"]], len(entry["columns"]))
    except (ValueError, KeyError, TypeError) as err:
        raise LegacyForecastError("metadata is malformed") from err
    export_id = derive_export_id(
        [*(e["sha256"] for e in entries.values()), meta_entry["sha256"]]
    )
    _require(doc.get("export_id") == export_id, "export_id is not derived from digests")
    return LegacyForecastPlan(
        export_dir,
        export_id,
        tuple(sorted(blob_files.values(), key=lambda f: f.sha256)),
        manifest,
    )


# ---------------------------------------------------------------------------
# Preserve and readback (R2)
# ---------------------------------------------------------------------------

_BLOB_KEY_RE = re.compile(rf"{SOURCE_PREFIX}/blobs/sha256/([0-9a-f]{{64}})")
_OTHER_EXPORT_RE = re.compile(
    rf"{SOURCE_PREFIX}/exports/{EXPORT_ID_PREFIX}[0-9a-f]{{16}}/"
    rf"({SENTINEL_NAME}|{MANIFEST_NAME}|{re.escape(MARKER_NAME)})"
)


def _refuse_foreign_keys(
    plan: LegacyForecastPlan, reader: R2ArchiveStoreReader
) -> None:
    """Refuse any key under the source prefix that is not planned or recognisable."""
    planned = set(plan.planned_keys())
    foreign: list[str] = []
    for key in reader.list_raw_object_keys(SOURCE_PREFIX):
        if key in planned or _OTHER_EXPORT_RE.fullmatch(key):
            continue
        match = _BLOB_KEY_RE.fullmatch(key)
        if match is not None:  # another export's blob: its bytes must match its name
            data = reader.read_raw_object(
                key, max_bytes=CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
            )
            if _sha(data) == match.group(1):
                continue
        foreign.append(key)
    if foreign:
        raise ArchiveIntegrityError(
            f"unexpected objects under {SOURCE_PREFIX}/: {foreign}"
        )


def preserve_legacy_forecasts(
    plan: LegacyForecastPlan,
    writer: R2ArchiveStoreWriter,
    reader: R2ArchiveStoreReader,
) -> PreserveReceipt:
    """Upload in the fixed order sentinel, lock probe, blobs, manifest, commit marker."""
    receipt = PreserveReceipt()
    _refuse_foreign_keys(plan, reader)

    sentinel = sentinel_bytes(plan.export_id)
    sentinel_key = plan.key(SENTINEL_NAME)
    receipt.sentinel = writer.put_raw_object_once(
        sentinel_key, sentinel, _sha(sentinel), "application/json"
    )
    receipt.lock_probe = writer.probe_raw_object_lock(sentinel_key, sentinel)
    if receipt.lock_probe != "locked":
        raise ArchiveValidationError(
            f"prefix is not bucket-locked; only {sentinel_key!r} was written. "
            "Apply the lock on the export prefix and rerun."
        )
    for item in plan.files:
        # Read once, re-hash the exact buffer that is uploaded (no TOCTOU).
        data = _read_export_file(
            plan.export_dir, item.rel_path, CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
        )
        if len(data) != item.size_bytes or _sha(data) != item.sha256:
            raise ArchiveIntegrityError(
                f"{item.rel_path}: source changed since preflight"
            )
        outcome = writer.put_raw_object_once(
            plan.blob_key(item.sha256), data, item.sha256, "text/plain"
        )
        if outcome == "created":
            receipt.blobs_created += 1
        else:
            receipt.blobs_verified_existing += 1
    receipt.manifest = writer.put_raw_object_once(
        plan.key(MANIFEST_NAME), plan.manifest, _sha(plan.manifest), "application/json"
    )
    marker = commit_marker_bytes(plan.manifest)
    receipt.commit_marker = writer.put_raw_object_once(
        plan.key(MARKER_NAME), marker, _sha(marker), "text/plain"
    )
    receipt.manifest_sha256 = _sha(plan.manifest)
    receipt.keys = list(plan.planned_keys())
    return receipt


def verify_legacy_forecasts_readback(
    plan: LegacyForecastPlan, reader: R2ArchiveStoreReader
) -> dict[str, Any]:
    """Re-download everything, re-hash against the manifest and the local export."""
    try:
        marker = reader.read_raw_object(plan.key(MARKER_NAME), max_bytes=1024)
    except ArchiveNotFoundError as err:
        raise LegacyForecastError(
            f"export {plan.export_id} is incomplete: commit marker is absent"
        ) from err
    remote = reader.read_raw_object(
        plan.key(MANIFEST_NAME), max_bytes=MAX_MANIFEST_BYTES
    )
    if marker != commit_marker_bytes(remote):
        raise ArchiveIntegrityError("manifest.json does not match its commit marker")
    if remote != plan.manifest:
        raise ArchiveIntegrityError("remote manifest differs from the local export")
    for item in plan.files:
        data = reader.read_raw_object(
            plan.blob_key(item.sha256), max_bytes=CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
        )
        local = _read_export_file(
            plan.export_dir, item.rel_path, CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
        )
        if not (
            len(data) == item.size_bytes and _sha(data) == item.sha256 and data == local
        ):
            raise ArchiveIntegrityError(
                f"remote blob {item.rel_path!r} differs from manifest"
            )
    export_keys = set(
        reader.list_raw_object_keys(f"{SOURCE_PREFIX}/exports/{plan.export_id}")
    )
    wanted = {plan.key(n) for n in (SENTINEL_NAME, MANIFEST_NAME, MARKER_NAME)}
    if export_keys != wanted:
        raise ArchiveIntegrityError(
            f"remote key set differs: extra={sorted(export_keys - wanted)} "
            f"missing={sorted(wanted - export_keys)}"
        )
    _refuse_foreign_keys(plan, reader)
    return {
        "manifest_sha256": _sha(remote),
        "blobs_verified": len(plan.files),
        "key_count": len(plan.planned_keys()),
    }


# ---------------------------------------------------------------------------
# Restore from R2 (reader only) and bucket snapshots
# ---------------------------------------------------------------------------

_EXPORT_ID_RE = re.compile(rf"{EXPORT_ID_PREFIX}[0-9a-f]{{16}}")
SNAPSHOT_SCHEMA = "legacy_forecast_bucket_snapshot_v1"
SNAPSHOT_DIFF_SCHEMA = "legacy_forecast_bucket_snapshot_diff_v1"
_SNAPSHOT_PREFIXES = {
    "season_releases": CANONICAL_ARCHIVE_PREFIX,
    "serving_row_exports": SERVING_EXPORTS_ARCHIVE_PREFIX,
    "actions_artifacts": ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    "game_history": GAME_HISTORY_ARCHIVE_PREFIX,
}


def restore_legacy_forecasts_from_r2(
    export_id: str, reader: R2ArchiveStoreReader, out_dir: Path
) -> dict[str, Any]:
    """Rebuild an export directory from R2 alone; nothing is written unless all verifies.

    Reads the commit marker and manifest, re-hashes every blob against the manifest, then
    writes the same layout ``export_forecasts`` produces (no ``receipt.local.json``) and
    runs the offline preflight over the result.
    """
    _require(bool(_EXPORT_ID_RE.fullmatch(export_id)), "export id is malformed")
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise LegacyForecastError("restore directory must not exist or be empty")

    def key(name: str) -> str:
        return f"{SOURCE_PREFIX}/exports/{export_id}/{name}"

    try:
        marker = reader.read_raw_object(key(MARKER_NAME), max_bytes=1024)
    except ArchiveNotFoundError as err:
        raise LegacyForecastError(
            f"export {export_id} is incomplete: commit marker is absent"
        ) from err
    manifest = reader.read_raw_object(key(MANIFEST_NAME), max_bytes=MAX_MANIFEST_BYTES)
    if marker != commit_marker_bytes(manifest):
        raise ArchiveIntegrityError("manifest.json does not match its commit marker")
    try:
        doc = json.loads(manifest)
        items = [*(doc["tables"][t] for t in TABLES), doc["metadata"]]
        entries = {i["sha256"]: i["size_bytes"] for i in items}
    except (ValueError, KeyError, TypeError) as err:
        raise LegacyForecastError("manifest is malformed") from err
    _require(doc.get("schema") == MANIFEST_SCHEMA, "manifest has an unexpected schema")
    _require(doc.get("export_id") == export_id, "manifest export_id differs")
    files: dict[str, bytes] = {MANIFEST_NAME: manifest, MARKER_NAME: marker}
    for digest, size in sorted(entries.items()):
        _require(
            bool(re.fullmatch(r"[0-9a-f]{64}", digest)), "manifest digest malformed"
        )
        data = reader.read_raw_object(
            f"{SOURCE_PREFIX}/{blob_rel(digest)}",
            max_bytes=CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
        )
        if len(data) != size or _sha(data) != digest:
            raise ArchiveIntegrityError(f"remote blob {blob_rel(digest)!r} differs")
        files[blob_rel(digest)] = data
    write_export_dir(files, out_dir)
    plan = preflight_legacy_forecasts(out_dir)
    _require(plan.export_id == export_id, "restored export_id differs")
    return {
        "export_id": export_id,
        "blobs_restored": len(entries),
        "manifest_sha256": _sha(manifest),
    }


def _count_incomplete_multipart_uploads(client: Any, bucket: str) -> int | None:
    """Bucket-wide incomplete multipart uploads; ``None`` when the client cannot list."""
    lister = getattr(client, "list_multipart_uploads", None)
    if lister is None:
        return None
    total = 0
    kwargs: dict[str, Any] = {"Bucket": bucket}
    while True:
        try:
            resp = lister(**kwargs)
        except Exception:  # noqa: BLE001 - denied or unsupported: unknown, not zero
            return None
        total += len(resp.get("Uploads", []))
        if not resp.get("IsTruncated"):
            return total
        kwargs["KeyMarker"] = resp.get("NextKeyMarker")
        kwargs["UploadIdMarker"] = resp.get("NextUploadIdMarker")
        if not kwargs["KeyMarker"]:
            return None


def snapshot_archive_bucket(reader: R2ArchiveStoreReader, label: str) -> dict[str, Any]:
    """Whole-bucket listing (key, size, ETag, LastModified), sorted by key.

    The reader's prefix is fixed per mode, so the listing goes through its retrying page
    helper with an empty prefix. ``multipart_uploads_bucket_wide`` comes from the
    underlying client's ``ListMultipartUploads`` (the reader class does not expose it)
    and is ``null`` when that call is unavailable or denied.
    """
    objects: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        resp = reader._list_objects_page(  # noqa: SLF001
            prefix="", delimiter=None, continuation_token=token
        )
        for item in resp.get("Contents", []):
            etag, modified = item.get("ETag"), item.get("LastModified")
            objects.append(
                {
                    "key": str(item["Key"]),
                    "size": int(item.get("Size", 0)),
                    "etag": str(etag) if etag is not None else None,
                    "last_modified": (
                        modified.isoformat()
                        if hasattr(modified, "isoformat")
                        else (str(modified) if modified is not None else None)
                    ),
                }
            )
        if not resp.get("IsTruncated"):
            break
        token = str(resp.get("NextContinuationToken") or "")
        if not token:
            raise ArchiveIntegrityError(
                "listing truncated without a continuation token"
            )
    objects.sort(key=lambda o: o["key"])
    counts = {
        name: sum(o["key"].startswith(prefix + "/") for o in objects)
        for name, prefix in _SNAPSHOT_PREFIXES.items()
    }
    return {
        "schema": SNAPSHOT_SCHEMA,
        "label": label,
        "bucket_label": "archive",
        "object_count": len(objects),
        "prefix_counts": counts,
        "under_game_history": counts["game_history"],
        "multipart_uploads_bucket_wide": _count_incomplete_multipart_uploads(
            reader._client,  # noqa: SLF001
            reader.config.bucket,
        ),
        "objects": objects,
    }


def diff_bucket_snapshots(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> dict[str, Any]:
    """Added, removed and changed (size, ETag or LastModified) keys between snapshots."""
    old = {o["key"]: o for o in before["objects"]}
    new = {o["key"]: o for o in after["objects"]}
    removed = sorted(old.keys() - new.keys())
    changed = sorted(k for k in old.keys() & new.keys() if old[k] != new[k])
    return {
        "schema": SNAPSHOT_DIFF_SCHEMA,
        "before_label": before.get("label"),
        "after_label": after.get("label"),
        "added": sorted(new.keys() - old.keys()),
        "removed": removed,
        "changed": changed,
        "unchanged_count": len(old.keys() & new.keys()) - len(changed),
        "clean": not removed and not changed,
    }


# ---------------------------------------------------------------------------
# Restore verification (disposable PostgreSQL only)
# ---------------------------------------------------------------------------

RESTORE_SCHEMA = "legacy_restore"


def _create_restore_schema(
    cur: psycopg.Cursor[Any], metadata: Mapping[str, Any]
) -> None:
    ident = sql.Identifier
    cur.execute(sql.SQL("CREATE SCHEMA {}").format(ident(RESTORE_SCHEMA)))
    cur.execute(sql.SQL("SET LOCAL search_path = {}").format(ident(RESTORE_SCHEMA)))
    for name, labels in sorted(metadata["enum_labels"].items()):
        _require(bool(_IDENT_RE.fullmatch(name)), "enum name is malformed")
        cur.execute(
            sql.SQL("CREATE TYPE {} AS ENUM ({})").format(
                ident(name), sql.SQL(", ").join(sql.Literal(label) for label in labels)
            )
        )
    for table in TABLES:
        wanted = list(ALLOWED_COLUMNS[table])
        ddl = {c["column"]: c for c in metadata["ddl"][table] if c["exported"]}
        _require(sorted(ddl) == sorted(wanted), f"{table}: recorded DDL differs")
        parts: list[sql.Composable] = []
        for column in wanted:
            spec = ddl[column]
            if spec["data_type"] == "USER-DEFINED":
                _require(
                    spec["udt_name"] in metadata["enum_labels"], "enum labels missing"
                )
                type_sql: sql.Composable = ident(spec["udt_name"])
            else:
                type_sql = sql.SQL(_PG_TYPES[spec["data_type"]])
            null = sql.SQL("" if spec["is_nullable"] == "YES" else " NOT NULL")
            parts.append(sql.SQL("{} {}{}").format(ident(column), type_sql, null))
        parts.append(
            sql.SQL("PRIMARY KEY ({})").format(
                sql.SQL(", ").join(ident(k) for k in PRIMARY_KEYS[table])
            )
        )
        cur.execute(
            sql.SQL("CREATE TABLE {} ({})").format(
                ident(table), sql.SQL(", ").join(parts)
            )
        )


def restore_and_verify(
    conn: psycopg.Connection[Any],
    metadata: Mapping[str, Any],
    expected_digests: Mapping[str, str],
    blobs: Mapping[str, bytes],
) -> dict[str, Any]:
    """Restore blobs into a throwaway schema, re-export, and compare to the originals.

    Requires byte-identical re-exports (digest of each table's COPY output equals the
    manifest digest) AND equal recomputed four counts. Always rolled back.
    """
    conn.rollback()
    try:
        with conn.cursor() as cur:
            _create_restore_schema(cur, metadata)
            for table in TABLES:
                columns = sql.SQL(", ").join(
                    sql.Identifier(c) for c in ALLOWED_COLUMNS[table]
                )
                with cur.copy(
                    sql.SQL("COPY {} ({}) FROM STDIN").format(
                        sql.Identifier(table), columns
                    )
                ) as copy:
                    copy.write(blobs[table])
            reader = LegacyForecastReader(conn)
            for name, value in SESSION_SETTINGS:
                cur.execute(f"SET LOCAL {name} = '{value}'")
            digests: dict[str, str] = {}
            for table in TABLES:
                _require(
                    metadata["tables"][table]["copy_query"] == copy_select_sql(table),
                    f"{table}: recorded export query differs from the policy query",
                )
                digests[table] = _sha(reader.copy_table(table))
            counts = collect_counts(reader)
    finally:
        conn.rollback()
    if digests != dict(expected_digests):
        bad = sorted(t for t in TABLES if digests[t] != expected_digests[t])
        raise LegacyForecastError(f"restored re-export differs from blobs: {bad}")
    if counts != metadata["counts"]:
        raise LegacyForecastError("restored counts differ from the recorded counts")
    return {
        "tables": digests,
        "counts_equal": True,
        "physical_rows": counts["physical_rows"],
    }


def verify_export_restore(
    export_dir: Path, conn: psycopg.Connection[Any]
) -> dict[str, Any]:
    """Preflight a local export, then restore-verify it in a disposable database."""
    plan = preflight_legacy_forecasts(export_dir)
    manifest = json.loads(plan.manifest)
    read = lambda digest: _read_export_file(  # noqa: E731
        export_dir, blob_rel(digest), CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    )
    digests = {t: manifest["tables"][t]["sha256"] for t in TABLES}
    metadata = json.loads(read(manifest["metadata"]["sha256"]))
    return restore_and_verify(
        conn, metadata, digests, {t: read(d) for t, d in digests.items()}
    )
