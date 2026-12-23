"""Outcome-blind source adapters for the Step 1.4 game-level coverage inventory.

This is the single I/O boundary feeding ``coverage.py``. Every adapter returns a
``SourceResult(entries, inspections, digests)``: identity-keyed ``EvidenceEntry`` records,
one ``SourceInspection`` per coverage category the source can speak to, and named source
digests. An incomplete inspection makes the affected games ``NOT_VERIFIED`` downstream; a
complete inspection that finds nothing establishes absence only for that source.

Outcome blindness (contract section 6)
--------------------------------------
* Parquet is read only through ``read_identity_frame`` (explicit per-dataset column
  allowlists; outcome-bearing columns raise ``ForbiddenReadError``) or
  ``outcome_presence`` (reads each outcome column ALONE, keeps only its validity mask joined
  to ``game_id`` and returns ``dict[game_id -> bool]``). File bytes are SHA-256 verified
  before parsing and every parquet failure is re-raised as a reason-code-only error.
* SQL is composed with ``psycopg.sql`` from table and column allowlists. Outcome columns
  appear only inside ``IS NOT NULL`` expressions, never as selected values, and each
  per-row indicator is reconciled against one window ``count(*) FILTER`` from the same
  statement.
* CSV export tables are projected by header index; outcome columns are reduced to a
  non-empty flag immediately.
* No adapter writes anywhere, downloads E2-held objects, or logs paths, values or matched
  text: every diagnostic is a reason code.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
from psycopg import sql

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive.codecs import decompress_stream
from cks_picks_cfb.season.archive.contracts import ArchiveManifest
from cks_picks_cfb.season.archive.coverage import (
    ROLE_FREEZE_RECEIPT,
    ROLE_MODEL_DIGEST,
    ROLE_REVISION_PIN,
    ApplicableSources,
    Category,
    EvidenceEntry,
    EvidenceKind,
    EvidenceStatus,
    ForbiddenReadError,
    GameUniverse,
    LineSnapshotPolicy,
    LineTag,
    ScheduleVersion,
    SourceInspection,
    StorageDurability,
    assert_projectable,
    classify_line_tag,
    schedule_version_from_frame,
    schedule_version_from_records,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveValidationError,
    SeasonArchiveError,
)
from cks_picks_cfb.season.archive.serving_exports import EXPORT_ID, MANIFEST_SCHEMA
from cks_picks_cfb.season.archive.store import ArchiveStoreReader
from cks_picks_cfb.season.archive.verifier import (
    inspect_archive_bundle,
    verify_archive_bundle,
)
from cks_picks_cfb.season.database_role import V5_PIPELINE_ROLE_BY_ENVIRONMENT

S = EvidenceStatus
K = EvidenceKind
D = StorageDurability
C = Category

_SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_LOCAL_FILE_BYTES = 256 * 1024 * 1024
PREDICTION_DIGEST_DECIMALS = 6
ENVIRONMENTS = ("preview", "production")


class CoverageSourceError(ArchiveValidationError):
    """A source could not be read; the message is a reason code only."""


class SourceResult(NamedTuple):
    entries: list[EvidenceEntry]
    inspections: tuple[SourceInspection, ...]
    digests: dict[str, str]


def _inspections(
    source_id: str,
    categories: Iterable[Category],
    seasons: Iterable[int],
    storage: StorageDurability,
    *,
    complete: bool,
    reason: str | None = None,
) -> tuple[SourceInspection, ...]:
    seasons = frozenset(seasons)
    return tuple(
        SourceInspection(
            source_id,
            category,
            seasons,
            complete,
            storage,
            None if complete else reason,
        )
        for category in categories
    )


def unverifiable_source(
    source_id: str,
    categories: Iterable[Category],
    seasons: Iterable[int],
    storage: StorageDurability,
    reason: str,
) -> SourceResult:
    """A source that exists or may exist but was not inspected (R1): NOT_VERIFIED."""
    return SourceResult(
        [],
        _inspections(
            source_id, categories, seasons, storage, complete=False, reason=reason
        ),
        {},
    )


ALL_CATEGORIES = (C.FORECAST, C.MARKET, C.RESULT_AND_GRADING, C.REPRODUCIBILITY)


def unmounted_data_root(seasons: Iterable[int]) -> SourceResult:
    return unverifiable_source(
        "local_data_root",
        ALL_CATEGORIES,
        seasons,
        D.LOCAL_ONLY,
        "data_root_not_mounted",
    )


def actions_artifacts(seasons: Iterable[int]) -> SourceResult:
    """GitHub Actions artifacts are known from metadata only and never downloaded."""
    return unverifiable_source(
        "actions_artifacts",
        (C.FORECAST, C.REPRODUCIBILITY),
        seasons,
        D.EXPIRING_ACTIONS_ARTIFACT,
        "metadata_only_not_downloaded",
    )


# ----------------------------------------------------------------- restricted parquet reader

_GAMES_COLUMNS = frozenset(
    {
        "season", "year", "game_id", "id", "week", "kickoff_utc", "start_date",
        "startDate", "home_team", "homeTeam", "away_team", "awayTeam", "season_type",
        "seasonType", "home_classification", "homeClassification",
        "away_classification", "awayClassification", "neutral_site", "neutralSite",
        "home_id", "homeId", "away_id", "awayId", "completed",
    }
)  # fmt: skip
_QUOTE_COLUMNS = frozenset(
    {"game_id", "provider", "captured_at", "spread", "total", "over_under"}
)

#: Identity and metadata columns that may be read as values, per dataset. Outcome-bearing
#: columns are absent by construction and are refused again by ``assert_projectable``.
IDENTITY_ALLOWLIST: dict[str, frozenset[str]] = {
    "schedule": frozenset(
        {
            "season",
            "week",
            "game_id",
            "home_team",
            "away_team",
            "kickoff_utc",
            "neutral_site",
            "population",
            "home_id",
            "away_id",
        }
    ),  # fmt: skip
    "predictions": frozenset(
        {"season", "week", "game_id", "target", "mean", "variance", "run_id"}
    ),
    "finals": frozenset({"season", "game_id"}),
    "grades": frozenset({"season", "week", "game_id", "target", "benchmark_type"}),
    "games": _GAMES_COLUMNS,
    "game_outcomes": frozenset({"season", "game_id", "completed"}),
    "market_quotes": _QUOTE_COLUMNS,
    "betting_lines": _QUOTE_COLUMNS,
}

#: Outcome columns whose validity mask may be derived, per dataset (logical names).
OUTCOME_PRESENCE_COLUMNS: dict[str, tuple[str, ...]] = {
    "finals": ("home_points", "away_points"),
    "games": ("home_points", "away_points"),
    "game_outcomes": ("home_points", "away_points"),
    "grades": ("result",),
}
_ALIASES = {
    "home_points": ("home_points", "homePoints"),
    "away_points": ("away_points", "awayPoints"),
    "result": ("result",),
    "game_id": ("game_id", "id"),
}
_PARQUET_ERRORS = (
    pa.ArrowException,
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
)


def _guarded(code: str, fn: Callable[[], Any]) -> Any:
    """Run ``fn``; any parquet failure becomes ``CoverageSourceError(code)`` with no context."""
    try:
        return fn()
    except _PARQUET_ERRORS:
        pass
    raise CoverageSourceError(code)


def _checked_parquet(payload: bytes, expected_sha256: str) -> pq.ParquetFile:
    if not isinstance(expected_sha256, str) or not _SHA256.fullmatch(expected_sha256):
        raise CoverageSourceError("expected_digest_invalid")
    if hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise CoverageSourceError("digest_mismatch")
    return _guarded("parquet_unreadable", lambda: pq.ParquetFile(io.BytesIO(payload)))


def _resolve(names: Sequence[str], logical: str) -> str | None:
    return next((n for n in _ALIASES.get(logical, (logical,)) if n in names), None)


def read_identity_frame(
    payload: bytes,
    *,
    expected_sha256: str,
    dataset: str,
    columns: Iterable[str] = (),
    optional: Iterable[str] = (),
) -> pd.DataFrame:
    """Hash-verified read of allowlisted identity columns only."""
    required, extra = tuple(columns), tuple(optional)
    assert_projectable((*required, *extra))
    allowed = IDENTITY_ALLOWLIST.get(dataset)
    if allowed is None or not set((*required, *extra)) <= allowed:
        raise ForbiddenReadError("forbidden_read:column_not_allowlisted")
    pf = _checked_parquet(payload, expected_sha256)
    names = set(pf.schema_arrow.names)
    if not set(required) <= names:
        raise CoverageSourceError("column_missing")
    use = [c for c in (*required, *extra) if c in names]
    return _guarded("parquet_unreadable", lambda: pf.read(columns=use).to_pandas())


def _validity_mask(pf: pq.ParquetFile, column: str) -> list[bool]:
    return pf.read(columns=[column]).column(0).is_valid().to_pylist()


def _footer_null_count(pf: pq.ParquetFile, column: str) -> int | None:
    total = 0
    for group in range(pf.metadata.num_row_groups):
        meta = pf.metadata.row_group(group)
        for index in range(meta.num_columns):
            chunk = meta.column(index)
            if chunk.path_in_schema == column:
                stats = chunk.statistics
                if stats is None or not stats.has_null_count:
                    return None
                total += stats.null_count
    return total


def outcome_presence(
    payload: bytes, *, expected_sha256: str, dataset: str
) -> dict[int, bool]:
    """Per-game flag: every outcome column of ``dataset`` is non-null for some row.

    Each outcome column is read alone and reduced to its validity mask before the next read;
    only ``dict[game_id -> bool]`` leaves this function. Parquet footer null counts are used
    solely to reconcile the masks.
    """
    logical = OUTCOME_PRESENCE_COLUMNS.get(dataset)
    if logical is None:
        raise ForbiddenReadError("forbidden_read:presence_not_defined")
    pf = _checked_parquet(payload, expected_sha256)
    names = pf.schema_arrow.names
    id_column = _resolve(names, "game_id")
    if id_column is None:
        raise CoverageSourceError("column_missing")
    ids = _guarded(
        "parquet_unreadable", lambda: pf.read(columns=[id_column]).column(0).to_pylist()
    )
    present = [True] * len(ids)
    for name in logical:
        column = _resolve(names, name)
        if column is None:
            raise CoverageSourceError("column_missing")
        mask = _guarded("parquet_unreadable", lambda c=column: _validity_mask(pf, c))
        footer = _guarded(
            "parquet_unreadable", lambda c=column: _footer_null_count(pf, c)
        )
        if footer is not None and footer != mask.count(False):
            raise CoverageSourceError("footer_null_count_mismatch")
        present = [a and b for a, b in zip(present, mask, strict=True)]
    flags: dict[int, bool] = {}
    for game_id, ok in zip(ids, present, strict=True):
        if game_id is not None:
            flags[int(game_id)] = flags.get(int(game_id), False) or ok
    return flags


# ----------------------------------------------------------------- digests and orientation


def _round(value: float) -> float:
    return round(float(value), PREDICTION_DIGEST_DECIMALS) + 0.0


def prediction_digest(
    *,
    spread_mean: float | None,
    total_mean: float | None,
    spread_sd: float | None,
    total_sd: float | None,
    flipped: bool = False,
) -> str | None:
    """SHA-256 over football-prediction fields only, in the identity orientation.

    Administrative fields (run, release, model reference, timing) never enter the digest;
    the home margin changes sign when the record is oriented opposite to the identity.
    """
    fields = (spread_mean, total_mean, spread_sd, total_sd)
    if any(v is None or not math.isfinite(float(v)) for v in fields):
        return None
    margin = -float(spread_mean) if flipped else float(spread_mean)
    canonical = {
        "spread_mean": _round(margin),
        "total_mean": _round(total_mean),
        "spread_sd": _round(spread_sd),
        "total_sd": _round(total_sd),
    }
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def is_flipped(
    universe: GameUniverse, season: int, game_id: int, home: Any, away: Any
) -> bool:
    identity = universe.games.get((season, game_id))
    if identity is None:
        return False
    pair = (canonical_team(home), canonical_team(away))
    return pair == (identity.away_team, identity.home_team) and pair != (
        identity.home_team,
        identity.away_team,
    )


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso(value: Any) -> str | None:
    """ISO text; aware datetimes are rendered in UTC so the session zone never leaks in."""
    if value is None:
        return None
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _model_id(manifest_sha256: str) -> str:
    return f"manifest-{manifest_sha256[:12]}"


def _published_status(
    environment: str, evidence_class: str | None = None
) -> EvidenceStatus:
    """Production live rows are original publications; preview and replay rows are not."""
    live = evidence_class in (None, "live")
    return (
        S.ORIGINAL_PUBLISHED
        if environment == "production" and live
        else S.RECONSTRUCTED
    )


# --------------------------------------------------------------------------------- SQL layer

#: Columns that may be selected as values, per table. Outcome columns are absent.
SQL_VALUE_COLUMNS: dict[str, frozenset[str]] = {
    "season_releases": frozenset(
        {
            "release_id",
            "environment",
            "season",
            "model_manifest_sha256",
            "revision_manifest_sha256",
            "created_at",
        }
    ),
    "season_release_games": frozenset(
        {
            "release_id",
            "game_id",
            "season",
            "week",
            "start_date",
            "home_team",
            "away_team",
        }
    ),
    "season_release_predictions": frozenset(
        {
            "release_id",
            "run_id",
            "game_id",
            "market_snapshot_id",
            "predicted_spread",
            "predicted_total",
            "predicted_spread_std_dev",
            "predicted_total_std_dev",
        }
    ),  # fmt: skip
    "season_release_game_results": frozenset({"release_id", "game_id"}),
    "season_release_prediction_grades": frozenset(
        {"release_id", "run_id", "game_id", "target"}
    ),
    "season_release_market_snapshots": frozenset(
        {"release_id", "snapshot_id", "game_id", "captured_at", "policy_version"}
    ),
    "games": frozenset(
        {"game_id", "season", "week", "start_date", "home_team", "away_team"}
    ),
    "prediction_runs": frozenset(
        {
            "run_id",
            "season",
            "week",
            "state",
            "model_id",
            "data_as_of",
            "evidence_class",
        }
    ),
    "predictions": frozenset(
        {
            "run_id",
            "game_id",
            "market_snapshot_id",
            "predicted_spread",
            "predicted_total",
            "predicted_spread_std_dev",
            "predicted_total_std_dev",
        }
    ),  # fmt: skip
    "game_results": frozenset({"game_id"}),
    "prediction_grades": frozenset({"run_id", "game_id", "target"}),
    "market_snapshots": frozenset(
        {"snapshot_id", "game_id", "captured_at", "policy_version"}
    ),
    "prospective_week_records": frozenset(
        {
            "season",
            "week",
            "run_id",
            "freeze_receipt_uri",
            "freeze_receipt_sha256",
            "frozen_at",
        }
    ),  # fmt: skip
}
#: Columns whose NULL-ness (never value) may be tested, per table.
SQL_PRESENCE_COLUMNS: dict[str, frozenset[str]] = {
    "season_release_game_results": frozenset({"home_points", "away_points"}),
    "game_results": frozenset({"home_points", "away_points"}),
    "season_release_prediction_grades": frozenset({"result"}),
    "prediction_grades": frozenset({"result"}),
    "season_release_market_snapshots": frozenset({"spread", "total"}),
    "market_snapshots": frozenset({"spread", "total"}),
}


def _col(table: str, column: str) -> sql.Identifier:
    allowed = SQL_VALUE_COLUMNS.get(table)
    if allowed is None:
        raise ForbiddenReadError("forbidden_read:table_not_allowlisted")
    assert_projectable((column,))
    if column not in allowed:
        raise ForbiddenReadError("forbidden_read:column_not_allowlisted")
    return sql.Identifier(table, column)


def _presence(table: str, columns: Sequence[str]) -> sql.Composable:
    allowed = SQL_PRESENCE_COLUMNS.get(table, frozenset())
    if not columns or not set(columns) <= allowed:
        raise ForbiddenReadError("forbidden_read:presence_not_allowlisted")
    return sql.SQL(" AND ").join(
        sql.SQL("{} IS NOT NULL").format(sql.Identifier(table, c)) for c in columns
    )


def _query(
    table: str,
    joins: Sequence[
        tuple[str, Sequence[tuple[str, str]]]
    ],  # (table, [("t.col", "col")])
    selected: Sequence[sql.Composable],
    presence: Sequence[Sequence[str]] = (),
    where: sql.Composable | None = None,
    order: Sequence[sql.Composable] = (),
) -> sql.Composed:
    """``SELECT <values>, (<flag>, count(*) FILTER (WHERE <flag>) OVER ()) ... JOIN ...``."""
    parts = list(selected)
    for columns in presence:
        flag = _presence(table, columns)
        parts += [
            sql.SQL("({})").format(flag),
            sql.SQL("count(*) FILTER (WHERE {}) OVER ()").format(flag),
        ]
    query = sql.SQL("SELECT {} FROM {}").format(
        sql.SQL(", ").join(parts), sql.Identifier(table)
    )
    for other, pairs in joins:
        on = sql.SQL(" AND ").join(
            sql.SQL("{} = {}").format(_col(other, other_column), _col(*left.split(".")))
            for left, other_column in pairs
        )
        query += sql.SQL(" JOIN {} ON {}").format(sql.Identifier(other), on)
    if where is not None:
        query += sql.SQL(" WHERE {}").format(where)
    if order:
        query += sql.SQL(" ORDER BY {}").format(sql.SQL(", ").join(order))
    return query


def assert_neon_identity(conn: psycopg.Connection[Any], env_label: str) -> None:
    """Refuse any connection that is not the branch's restricted, read-only pipeline login.

    This is the first statement on a Neon connection (A1 item 4). ``session_user`` and
    ``current_user`` must both be the pipeline role of ``env_label`` (Preview:
    ``cks_preview_pipeline``, Production: ``cks_prod_pipeline``), the server must report
    read-only defaults and transaction, and the client must have ``conn.read_only`` set.
    """
    expected = V5_PIPELINE_ROLE_BY_ENVIRONMENT.get(env_label)
    if expected is None:
        raise CoverageSourceError("neon_identity_wrong_role")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT session_user, current_user")
            roles = cur.fetchone()
            server_read_only = season_release._server_read_only(cur)
    finally:
        conn.rollback()
    if roles != (expected, expected):
        raise CoverageSourceError("neon_identity_wrong_role")
    if not server_read_only:
        raise CoverageSourceError("neon_not_read_only")
    if conn.read_only is not True:
        raise CoverageSourceError("neon_connection_not_read_only")


def _fetch(
    conn: psycopg.Connection[Any], query: sql.Composable, params: Sequence[Any] = ()
) -> list[tuple[Any, ...]]:
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()
    finally:
        conn.rollback()


def _reconciled(
    rows: Sequence[tuple[Any, ...]], width: int, groups: int
) -> list[tuple[bool, ...]]:
    """Per-row flags from the trailing (flag, total) pairs; require flag sums == window totals."""
    flags = [tuple(bool(r[width + 2 * g]) for g in range(groups)) for r in rows]
    for g in range(groups):
        totals = {int(r[width + 2 * g + 1]) for r in rows}
        if totals and (len(totals) != 1 or totals.pop() != sum(f[g] for f in flags)):
            raise CoverageSourceError("aggregate_presence_mismatch")
    return flags


_NEON_IDENTITY_REASONS = frozenset(
    {"neon_identity_wrong_role", "neon_not_read_only", "neon_connection_not_read_only"}
)


def _neon_run(
    source_id: str,
    categories: Sequence[Category],
    seasons: Iterable[int],
    conn: psycopg.Connection[Any],
    collect: Callable[[], list[EvidenceEntry]],
    environment: str,
) -> SourceResult:
    seasons = frozenset(seasons)
    try:
        assert_neon_identity(conn, environment)  # before any other query
        entries = collect()
    except (psycopg.Error, CoverageSourceError) as err:
        reason = str(err) if str(err) in _NEON_IDENTITY_REASONS else "neon_query_failed"
        return unverifiable_source(source_id, categories, seasons, D.NEON_ONLY, reason)
    return SourceResult(
        entries,
        _inspections(source_id, categories, seasons, D.NEON_ONLY, complete=True),
        {},
    )


def _snapshot_entries(
    rows: Sequence[tuple[Any, ...]],
    *,
    source_id: str,
    locator_prefix: str,
    release_index: int | None,
) -> list[EvidenceEntry]:
    """Market entries from ``(game_id, season, snapshot_id, captured_at, policy, prekickoff, ...flags)``."""
    flags = _reconciled(rows, 6 + (release_index is not None), 2)
    entries = []
    for row, (has_spread, has_total) in zip(rows, flags, strict=True):
        game_id, season, snapshot_id, captured_at, policy, prekickoff = row[:6]
        release_id = row[6] if release_index is not None else None
        for target, present in (("spread", has_spread), ("total", has_total)):
            if present:
                entries.append(
                    EvidenceEntry(
                        season=int(season),
                        game_id=int(game_id),
                        status=S.RAW_INPUTS_ONLY,
                        kind=K.MARKET,
                        locator=f"{locator_prefix}/{snapshot_id}",
                        source_id=source_id,
                        storage=D.NEON_ONLY,
                        release_id=release_id,
                        provider=policy,
                        captured_at=_iso(captured_at),
                        line_tag=LineTag.RETAINED_PREKICKOFF
                        if prekickoff
                        else LineTag.CFBD_RETROSPECTIVE,
                        market_snapshot_id=snapshot_id,
                        market_target=target,
                    )
                )
    return entries


def neon_release_adapter(
    conn: psycopg.Connection[Any],
    environment: str,
    universe: GameUniverse,
    *,
    bundles: BundleSet | None = None,
    lake: Any = None,
    lake_bucket: str | None = None,
) -> SourceResult:
    """``season_release_*`` rows on one read-only branch: forecasts, result/grade presence, lines.

    A release pins its revision and model manifests by SHA-256 only. When ``bundles`` holds
    a verified bundle with the same manifest SHA-256, that bundle's copy supplies the
    registered ``pre_week_cutoffs`` (forecast cutoff) and the pinned lake inputs, which are
    stream-hashed through ``lake`` (class B). Without a matching bundle ``cutoff_at`` stays
    ``None`` and no pin entries are emitted, so class B stays false with a reason.
    """
    source_id = f"neon_release_{environment}"
    seasons = {s for s, _ in universe.games}
    rel, games = "season_releases", "season_release_games"

    def joins(table: str):
        return [
            (
                games,
                (
                    (f"{table}.release_id", "release_id"),
                    (f"{table}.game_id", "game_id"),
                ),
            ),
            (rel, ((f"{table}.release_id", "release_id"),)),
        ]

    env_filter = sql.SQL("{} = %s").format(_col(rel, "environment"))

    def collect() -> list[EvidenceEntry]:
        entries: list[EvidenceEntry] = []
        t = "season_release_predictions"
        rows = _fetch(
            conn,
            _query(
                t,
                joins(t),
                [
                    _col(t, c)
                    for c in (
                        "release_id",
                        "run_id",
                        "game_id",
                        "market_snapshot_id",
                        "predicted_spread",
                        "predicted_total",
                        "predicted_spread_std_dev",
                        "predicted_total_std_dev",
                    )
                ]
                + [_col(games, c) for c in ("season", "home_team", "away_team")]
                + [_col(rel, c) for c in ("model_manifest_sha256", "created_at")]
                + [_col(rel, "revision_manifest_sha256"), _col(games, "week")],
                where=env_filter,
            ),
            (environment,),
        )
        by_revision = {
            b.manifest.revision_manifest_sha256: b
            for b in (bundles.bundles if bundles else ())
        }
        by_model = {
            b.manifest.model_manifest_sha256: b
            for b in (bundles.bundles if bundles else ())
        }
        release_games: dict[str, tuple[str, str, list[tuple[int, int]]]] = {}
        for (release_id, run_id, game_id, snapshot, sp, tot, sp_sd, tot_sd, season,
             home, away, model_sha, created, revision_sha, week) in rows:  # fmt: skip
            flipped = is_flipped(universe, season, game_id, home, away)
            registered = by_revision.get(revision_sha)
            release_games.setdefault(release_id, (revision_sha, model_sha, []))[
                2
            ].append((int(season), int(game_id)))
            entries.append(
                EvidenceEntry(
                    season=int(season),
                    game_id=int(game_id),
                    status=_published_status(environment),
                    kind=K.FORECAST,
                    locator=f"neon:{environment}/{t}/{release_id}",
                    source_id=source_id,
                    storage=D.NEON_ONLY,
                    model_id=_model_id(model_sha),
                    run_id=run_id,
                    release_id=release_id,
                    created_at=_iso(created),
                    cutoff_at=registered.pre_week_cutoffs.get(str(week))
                    if registered
                    else None,
                    market_snapshot_id=snapshot,
                    orientation="flipped" if flipped else "as_identity",
                    prediction_digest=prediction_digest(
                        spread_mean=_num(sp),
                        total_mean=_num(tot),
                        spread_sd=_num(sp_sd),
                        total_sd=_num(tot_sd),
                        flipped=flipped,
                    ),  # fmt: skip
                    prediction_values=_values(
                        _num(sp), _num(tot), _num(sp_sd), _num(tot_sd), flipped
                    ),
                    precision_ref=SERVING_PRECISION_REF,
                    precision_tolerance=SERVING_PRECISION_TOLERANCE,
                )
            )
        pin_cache: dict[tuple[str, str], str] = {}
        for release_id, (revision_sha, model_sha, games_) in sorted(
            release_games.items()
        ):
            for role, sha_, bundle, key, pins in (
                (ROLE_REVISION_PIN, revision_sha, by_revision.get(revision_sha),
                 "revision_manifest", "revision_pins"),
                (ROLE_MODEL_DIGEST, model_sha, by_model.get(model_sha),
                 "model_manifest", "model_pins"),
            ):  # fmt: skip
                if bundle is None:
                    continue
                check = verify_pins(lake, lake_bucket, getattr(bundle, pins), pin_cache)
                entries += [
                    _pin_entry(
                        check,
                        role=role,
                        sha256=sha_,
                        season=season,
                        game_id=game_id,
                        locator=f"archive:{bundle.manifest.bundle_id}/{key}",
                        source_id=source_id,
                        storage=D.LOCKED_ARCHIVE,
                        release_id=release_id,
                    )
                    for season, game_id in sorted(set(games_))
                ]
        for table, kind, presence, extra in (
            (
                "season_release_game_results",
                K.RESULT,
                ("home_points", "away_points"),
                (),
            ),
            (
                "season_release_prediction_grades",
                K.GRADE,
                ("result",),
                ("run_id", "target"),
            ),
        ):
            rows = _fetch(
                conn,
                _query(
                    table,
                    joins(table),
                    [_col(table, c) for c in ("release_id", "game_id", *extra)]
                    + [_col(games, "season")],
                    presence=[presence],
                    where=env_filter,
                ),
                (environment,),
            )
            width = 3 + len(extra)
            for row, (ok,) in zip(rows, _reconciled(rows, width, 1), strict=True):
                if ok:
                    entries.append(
                        EvidenceEntry(
                            season=int(row[width - 1]),
                            game_id=int(row[1]),
                            status=_published_status(environment),
                            kind=kind,
                            locator=f"neon:{environment}/{table}/{row[0]}",
                            source_id=source_id,
                            storage=D.NEON_ONLY,
                            release_id=row[0],
                            run_id=row[2] if extra else None,
                            result_present=True if kind is K.RESULT else None,
                            grade_present=True if kind is K.GRADE else None,
                        )
                    )
        m = "season_release_market_snapshots"
        rows = _fetch(
            conn,
            _query(
                m,
                joins(m),
                [_col(m, "game_id"), _col(games, "season"), _col(m, "snapshot_id"),
                 _col(m, "captured_at"), _col(m, "policy_version"),
                 sql.SQL("({} < {})").format(_col(m, "captured_at"), _col(games, "start_date")),
                 _col(m, "release_id")],
                presence=[("spread",), ("total",)],
                where=env_filter,
            ),
            (environment,),
        )  # fmt: skip
        return entries + _snapshot_entries(
            rows,
            source_id=source_id,
            locator_prefix=f"neon:{environment}/{m}",
            release_index=6,
        )

    return _neon_run(
        source_id,
        (C.FORECAST, C.MARKET, C.RESULT_AND_GRADING),
        seasons,
        conn,
        collect,
        environment,
    )


def neon_legacy_adapter(
    conn: psycopg.Connection[Any], environment: str, universe: GameUniverse
) -> SourceResult:
    """Legacy ``prediction_runs``/``predictions``/``game_results``/``prediction_grades``/``market_snapshots``."""
    source_id = f"neon_legacy_{environment}"
    seasons = {s for s, _ in universe.games}
    games, runs = "games", "prediction_runs"

    def on_game(table: str):
        return (games, ((f"{table}.game_id", "game_id"),))

    def collect() -> list[EvidenceEntry]:
        entries: list[EvidenceEntry] = []
        t = "predictions"
        rows = _fetch(
            conn,
            _query(
                t,
                [on_game(t), (runs, ((f"{t}.run_id", "run_id"),))],
                [_col(t, c) for c in ("run_id", "game_id", "market_snapshot_id", "predicted_spread",
                                      "predicted_total", "predicted_spread_std_dev",
                                      "predicted_total_std_dev")]
                + [_col(games, c) for c in ("season", "home_team", "away_team")]
                + [_col(runs, c) for c in ("model_id", "data_as_of", "evidence_class")],
            ),
        )  # fmt: skip
        for (run_id, game_id, snapshot, sp, tot, sp_sd, tot_sd, season, home, away,
             model_id, data_as_of, evidence_class) in rows:  # fmt: skip
            flipped = is_flipped(universe, season, game_id, home, away)
            entries.append(
                EvidenceEntry(
                    season=int(season),
                    game_id=int(game_id),
                    status=_published_status(environment, evidence_class),
                    kind=K.FORECAST,
                    locator=f"neon:{environment}/{t}/{run_id}",
                    source_id=source_id,
                    storage=D.NEON_ONLY,
                    model_id=model_id,
                    run_id=run_id,
                    cutoff_at=_iso(data_as_of),
                    market_snapshot_id=snapshot,
                    orientation="flipped" if flipped else "as_identity",
                    prediction_digest=prediction_digest(
                        spread_mean=_num(sp),
                        total_mean=_num(tot),
                        spread_sd=_num(sp_sd),
                        total_sd=_num(tot_sd),
                        flipped=flipped,
                    ),  # fmt: skip
                    # No documented serialization path for legacy rows: values only,
                    # so a digest mismatch against them stays ``precision_unresolved``.
                    prediction_values=_values(
                        _num(sp), _num(tot), _num(sp_sd), _num(tot_sd), flipped
                    ),
                )
            )
        for table, kind, presence, extra in (
            ("game_results", K.RESULT, ("home_points", "away_points"), ()),
            ("prediction_grades", K.GRADE, ("result",), ("run_id",)),
        ):
            rows = _fetch(
                conn,
                _query(
                    table,
                    [on_game(table)],
                    [_col(table, c) for c in ("game_id", *extra)]
                    + [_col(games, "season")],
                    presence=[presence],
                ),
            )
            width = 2 + len(extra)
            for row, (ok,) in zip(rows, _reconciled(rows, width, 1), strict=True):
                if ok:
                    entries.append(
                        EvidenceEntry(
                            season=int(row[width - 1]),
                            game_id=int(row[0]),
                            status=_published_status(environment),
                            kind=kind,
                            locator=f"neon:{environment}/{table}",
                            source_id=source_id,
                            storage=D.NEON_ONLY,
                            run_id=row[1] if extra else None,
                            result_present=True if kind is K.RESULT else None,
                            grade_present=True if kind is K.GRADE else None,
                        )
                    )
        m = "market_snapshots"
        rows = _fetch(
            conn,
            _query(
                m,
                [on_game(m)],
                [_col(m, "game_id"), _col(games, "season"), _col(m, "snapshot_id"),
                 _col(m, "captured_at"), _col(m, "policy_version"),
                 sql.SQL("({} < {})").format(_col(m, "captured_at"), _col(games, "start_date"))],
                presence=[("spread",), ("total",)],
            ),
        )  # fmt: skip
        return entries + _snapshot_entries(
            rows,
            source_id=source_id,
            locator_prefix=f"neon:{environment}/{m}",
            release_index=None,
        )

    return _neon_run(
        source_id,
        (C.FORECAST, C.MARKET, C.RESULT_AND_GRADING),
        seasons,
        conn,
        collect,
        environment,
    )


MAX_RECEIPT_BYTES = 1024 * 1024


def _fetch_receipt(
    lake: Any, bucket: str | None, uri: str, expected_sha: str
) -> tuple[str, Any]:
    """``(outcome, document)``: ``ok``, ``digest_mismatch`` or a failure reason code."""
    try:
        payload = lake.get_bounded(lake_uri_for(bucket, uri), MAX_RECEIPT_BYTES)
    except CoverageSourceError as err:
        return str(err), None
    if hashlib.sha256(payload).hexdigest() != expected_sha:
        return "digest_mismatch", None
    try:
        return "ok", json.loads(payload)
    except ValueError:
        return "receipt_unparseable", None


def _receipt_blockers(
    document: Any, *, run_id: str, week: int, game_id: int, frozen_at: Any
) -> tuple[str, ...]:
    """Association of a fetched receipt with the run, week, game and freeze time.

    Assumed receipt shape (confirm against a real receipt before the live run):
    ``{"run_id": str, "week": int, "game_ids": [int, ...], "frozen_at": ISO-8601 with zone}``.
    A missing or malformed field is a mismatch, never a pass.
    """
    doc = document if isinstance(document, dict) else {}
    games = doc.get("game_ids")
    stamp = doc.get("frozen_at")
    blockers = []
    if doc.get("run_id") != run_id:
        blockers.append("run_mismatch")
    if isinstance(doc.get("week"), bool) or doc.get("week") != week:
        blockers.append("week_mismatch")
    if not (isinstance(games, list) and game_id in games):
        blockers.append("game_mismatch")
    expected = _as_utc(_iso(frozen_at) or "")
    if not isinstance(stamp, str) or expected is None or _as_utc(stamp) != expected:
        blockers.append("frozen_at_mismatch")
    return tuple(sorted(blockers))


def neon_prospective_adapter(
    conn: psycopg.Connection[Any],
    environment: str,
    universe: GameUniverse,
    *,
    lake: Any = None,
    lake_bucket: str | None = None,
) -> SourceResult:
    """Freeze receipts recorded in ``prospective_week_records``, attached to the run's games.

    With a ``LakeReader`` the receipt is fetched through it (held and unauthorized objects
    are refused there), its SHA-256 is compared with the recorded digest and its content is
    associated with the run, week, game and freeze time (class C). A fetch failure leaves
    the entry ``NOT_VERIFIED`` with the reason code. Without a reader the receipt is not
    fetched, ``digest_verified`` stays false and class C is not claimed.
    """
    source_id = f"neon_prospective_{environment}"
    seasons = {s for s, _ in universe.games}
    w, p, g = "prospective_week_records", "predictions", "games"

    def collect() -> list[EvidenceEntry]:
        rows = _fetch(
            conn,
            _query(
                w,
                [(p, ((f"{w}.run_id", "run_id"),)), (g, ((f"{p}.game_id", "game_id"),))],
                [_col(p, "game_id"), _col(g, "season"), _col(w, "run_id"), _col(w, "week"),
                 _col(w, "freeze_receipt_sha256"), _col(w, "frozen_at"),
                 _col(w, "freeze_receipt_uri")],
            ),
        )  # fmt: skip
        fetched: dict[tuple[str, str], tuple[str, Any]] = {}
        entries = []
        for game_id, season, run_id, week, sha, frozen_at, receipt_uri in rows:
            fields: dict[str, Any] = {}
            if lake is not None:
                outcome, document = fetched.setdefault(
                    (receipt_uri, sha),
                    _fetch_receipt(lake, lake_bucket, receipt_uri, sha),
                )
                if outcome == "ok":
                    fields = {
                        "digest_verified": True,
                        "class_c_blockers": _receipt_blockers(
                            document,
                            run_id=run_id,
                            week=int(week),
                            game_id=int(game_id),
                            frozen_at=frozen_at,
                        ),
                    }
                elif outcome == "digest_mismatch":
                    fields = {"class_c_blockers": ("digest_mismatch",)}
                else:
                    fields = {"status": S.NOT_VERIFIED, "reason": outcome}
            entries.append(
                EvidenceEntry(
                    **(
                        {
                            "season": int(season),
                            "game_id": int(game_id),
                            "status": S.ORIGINAL_PUBLISHED,
                            "kind": K.SOURCE,
                            "locator": f"neon:{environment}/{w}/{season}/{week}",
                            "source_id": source_id,
                            "storage": D.NEON_ONLY,
                            "sha256": sha,
                            "run_id": run_id,
                            "cutoff_at": _iso(frozen_at),
                            "artifact_role": ROLE_FREEZE_RECEIPT,
                        }
                        | fields
                    )
                )
            )
        return entries

    return _neon_run(
        source_id, (C.REPRODUCIBILITY,), seasons, conn, collect, environment
    )


# ------------------------------------------------------------- lake pins and catalog refs


def _lake() -> Any:
    """``coverage_lake`` imports this module (for ``CoverageSourceError``); import lazily."""
    from cks_picks_cfb.season.archive import coverage_lake

    return coverage_lake


def lake_uri_for(bucket: str | None, value: str, *, prefix: bool = False) -> str:
    """Canonical lake URI for a schemed URI (strictly parsed) or a bucket-relative key."""
    lake = _lake()
    if not isinstance(value, str) or not value:
        raise CoverageSourceError("lake_uri_malformed")
    if "://" in value:
        parsed_bucket, key = lake.parse_lake_uri(value, prefix=prefix)
        return lake.canonical_uri(parsed_bucket, key)
    if bucket is None:
        raise CoverageSourceError("lake_bucket_unmapped")
    uri = lake.canonical_uri(bucket, value)
    lake.parse_lake_uri(uri, prefix=prefix)  # rejects escapes and ambiguous keys
    return uri


class PinRef(NamedTuple):
    """One ``{uri, sha256}`` input pinned by a revision or model manifest."""

    name: str
    uri: str
    sha256: str


class PinCheck(NamedTuple):
    """``blockers``: held/absent/digest_mismatch claims; ``failure``: why we could not tell."""

    blockers: tuple[str, ...]
    failure: str | None


def _check_pin(reader: Any, bucket: str | None, pin: PinRef) -> str:
    """HEAD, then stream-hash. Held objects are only ever HEADed, never read."""
    if not _SHA256.fullmatch(pin.sha256):
        return "pin_digest_invalid"
    try:
        uri = lake_uri_for(bucket, pin.uri)
        if reader.head(uri) is None:
            return "absent"
        digest, _ = reader.stream_sha256(uri)
    except CoverageSourceError as err:
        return "held" if str(err) == "lake_object_held" else str(err)
    return "ok" if digest == pin.sha256 else "digest_mismatch"


def verify_pins(
    reader: Any,
    bucket: str | None,
    pins: Sequence[PinRef] | None,
    cache: dict[tuple[str, str], str] | None = None,
) -> PinCheck:
    """Streamed-hash every pin against its recorded digest (class B, A1 item 5)."""
    if reader is None:
        return PinCheck((), "lake_reader_unavailable")
    if pins is None:
        return PinCheck((), "pin_manifest_unreadable")
    cache = {} if cache is None else cache
    blockers: set[str] = set()
    failure: str | None = None
    for pin in pins:
        outcome = cache.setdefault(
            (pin.uri, pin.sha256), _check_pin(reader, bucket, pin)
        )
        if outcome in ("held", "absent", "digest_mismatch"):
            blockers.add(outcome)
        elif outcome != "ok":
            failure = failure or outcome
    return PinCheck(tuple(sorted(blockers)), failure)


def _manifest_pins(payload: bytes) -> tuple[PinRef, ...] | None:
    """Pins of a revision or model manifest (``inputs: {name: {uri, sha256}}``)."""
    try:
        inputs = json.loads(payload)["inputs"]
        pins = tuple(
            PinRef(str(name), item["uri"], item["sha256"])
            for name, item in sorted(inputs.items())
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return pins if all(isinstance(p.uri, str) for p in pins) else None


def _pre_week_cutoffs(payload: bytes) -> dict[str, str]:
    try:
        raw = json.loads(payload)["pre_week_cutoffs"]
        return {str(k): v for k, v in raw.items() if isinstance(v, str)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def _pin_entry(
    check: PinCheck, *, role: str, sha256: str, **fields: Any
) -> EvidenceEntry:
    """A pin SOURCE entry: NOT_VERIFIED when the pins could not be checked."""
    if check.failure is not None:
        return EvidenceEntry(
            kind=K.SOURCE,
            status=S.NOT_VERIFIED,
            sha256=sha256,
            artifact_role=role,
            reason=check.failure,
            class_b_blockers=check.blockers,
            **fields,
        )
    return EvidenceEntry(
        kind=K.SOURCE,
        status=S.VERIFIED_EQUIVALENT_COPY,
        sha256=sha256,
        digest_verified=True,
        artifact_role=role,
        class_b_blockers=check.blockers,
        **fields,
    )


#: Documented serialization path for archive and served forecast values (A1 item 9):
#: ``projection_serving._forecasts`` stores ``(mean, math.sqrt(variance))`` unrounded in
#: DOUBLE PRECISION columns, and ``prediction_digest`` rounds every field to
#: ``PREDICTION_DIGEST_DECIMALS``; a rounding-boundary flip can move a value by at most one
#: unit in the last digest decimal.
SERVING_PRECISION_REF = (
    "projection_serving._forecasts:sqrt(variance)+double_precision;"
    f"digest_round_{PREDICTION_DIGEST_DECIMALS}dp"
)
SERVING_PRECISION_TOLERANCE = 10.0**-PREDICTION_DIGEST_DECIMALS


def _values(
    spread_mean: float | None,
    total_mean: float | None,
    spread_sd: float | None,
    total_sd: float | None,
    flipped: bool,
) -> tuple[float, float, float, float] | None:
    fields = (spread_mean, total_mean, spread_sd, total_sd)
    if any(v is None or not math.isfinite(float(v)) for v in fields):
        return None
    margin = -float(spread_mean) if flipped else float(spread_mean)
    return (margin + 0.0, float(total_mean), float(spread_sd), float(total_sd))


# Catalog resolution (A1 item 3). Allowlisted, read-only; never selects row payloads.
CATALOG_COLUMNS = ("dataset", "version_id", "content_sha", "uri", "as_of", "partitions")
CATALOG_DATASETS = ("games", "market_quotes", "betting_lines")
_CATALOG_QUERY = (
    "SELECT dataset, version_id, content_sha, uri, as_of, partitions "
    "FROM catalog.dataset_versions "
    "WHERE tier = 'silver' AND state = 'validated' AND dataset = ANY(%s)"
)
#: Bucket prefix whose complete, empty listing (with an empty catalog) allows MISSING.
LAKE_DATASET_PREFIX = "lake/silver/dataset={dataset}/"


class CatalogRef(NamedTuple):
    dataset: str
    version_id: str
    content_sha: str
    uri: str
    as_of: str
    seasons: tuple[int, ...]


class CatalogRefs(NamedTuple):
    refs: tuple[CatalogRef, ...]
    complete: bool
    reason: str | None = None


def catalog_dataset_refs(conn: psycopg.Connection[Any], branch: str) -> CatalogRefs:
    """Validated Silver dataset refs of one branch; identity is asserted first."""
    assert_neon_identity(conn, branch)
    try:
        rows = _fetch(conn, sql.SQL(_CATALOG_QUERY), (list(CATALOG_DATASETS),))
    except psycopg.Error:
        return CatalogRefs((), False, "catalog_query_failed")
    refs = []
    for dataset, version_id, content_sha, uri, as_of, partitions in rows:
        raw = (
            (partitions or {}).get("seasons", [])
            if isinstance(partitions, dict)
            else []
        )
        refs.append(
            CatalogRef(
                str(dataset),
                str(version_id),
                str(content_sha),
                str(uri),
                _iso(as_of) or "",
                tuple(sorted(int(s) for s in raw if isinstance(s, int))),
            )
        )
    return CatalogRefs(tuple(refs), True)


class LakeRef(NamedTuple):
    uri: str
    content_sha: str


@dataclass(frozen=True)
class LakeRefResolution:
    """Per ``(dataset, season)``: a usable ref, an unresolved reason, or established absence."""

    refs: Mapping[tuple[str, int], LakeRef]
    unresolved: Mapping[tuple[str, int], str]  # NOT_VERIFIED, never MISSING
    absent: frozenset[tuple[str, int]]  # catalog and bucket listing complete and empty


def resolve_lake_refs(
    conn: psycopg.Connection[Any],
    branch: str,
    reader: Any,
    bucket: str | None,
    seasons: Iterable[int],
    datasets: Sequence[str] = CATALOG_DATASETS,
) -> LakeRefResolution:
    """Resolve each ``(dataset, season)`` to a HEAD-verified object in the branch bucket."""
    catalog = catalog_dataset_refs(conn, branch)
    seasons, datasets = sorted(set(seasons)), tuple(datasets)
    refs: dict[tuple[str, int], LakeRef] = {}
    unresolved: dict[tuple[str, int], str] = {}
    absent: set[tuple[str, int]] = set()
    listings: dict[str, tuple[list[Any], bool]] = {}
    for dataset in datasets:
        for season in seasons:
            slot = (dataset, season)
            if not catalog.complete:
                unresolved[slot] = catalog.reason or "catalog_query_failed"
                continue
            found = [
                r for r in catalog.refs if r.dataset == dataset and season in r.seasons
            ]
            if not found:
                if dataset not in listings:
                    listings[dataset] = _list_dataset(reader, bucket, dataset)
                objects, complete = listings[dataset]
                if complete and not objects:
                    absent.add(slot)
                else:
                    unresolved[slot] = (
                        "lake_list_incomplete"
                        if not complete
                        else "catalog_ref_unresolvable"
                    )
                continue
            newest = max(r.as_of for r in found)
            top = [r for r in found if r.as_of == newest]
            if len(top) != 1:
                unresolved[slot] = "catalog_ref_ambiguous"
                continue
            ref = top[0]
            try:
                uri = lake_uri_for(bucket, ref.uri)
                if not _SHA256.fullmatch(ref.content_sha):
                    raise CoverageSourceError("catalog_content_sha_invalid")
                if reader.head(uri) is None:
                    raise CoverageSourceError("lake_object_absent")
            except CoverageSourceError as err:
                unresolved[slot] = str(err)
                continue
            refs[slot] = LakeRef(uri, ref.content_sha)
    return LakeRefResolution(refs, unresolved, frozenset(absent))


def _list_dataset(
    reader: Any, bucket: str | None, dataset: str
) -> tuple[list[Any], bool]:
    try:
        prefix = lake_uri_for(
            bucket, LAKE_DATASET_PREFIX.format(dataset=dataset), prefix=True
        )
        return reader.list(prefix)
    except CoverageSourceError:
        return [], False


# ---------------------------------------------------------------------------- archive bundles


@dataclass(frozen=True)
class LoadedBundle:
    manifest: ArchiveManifest
    schedule: pd.DataFrame
    predictions: pd.DataFrame
    results: dict[int, bool]
    grades: dict[int, bool]
    # Lake inputs pinned by the bundle's revision and model manifests (``None``: the
    # manifest could not be parsed) and the revision's registered per-week cutoffs.
    revision_pins: tuple[PinRef, ...] | None = None
    model_pins: tuple[PinRef, ...] | None = None
    pre_week_cutoffs: Mapping[str, str] = dataclass_field(default_factory=dict)


@dataclass(frozen=True)
class BundleSet:
    bundles: tuple[LoadedBundle, ...]
    failed: int


def list_bundle_ids(reader: Any) -> tuple[str, ...]:
    """Complete listing of committed bundles (R2 readers only)."""
    keys = (key for key, _ in reader.list_objects_under_rel_prefix("bundles"))
    return tuple(
        sorted(
            key.split("/")[1]
            for key in keys
            if key.endswith("/archive-manifest.json") and key.count("/") == 2
        )
    )


def _artifact_bytes(
    reader: ArchiveStoreReader, manifest: ArchiveManifest, key: str
) -> bytes:
    rec = manifest.artifacts[key]
    chunks: list[bytes] = []
    decompress_stream(
        reader.stream_blob(rec.stored_sha256),
        chunks.append,
        codec=rec.codec,
        limits=reader.limits,
        expected_stored_sha256=rec.stored_sha256,
        expected_stored_size_bytes=rec.stored_size_bytes,
        expected_raw_sha256=rec.raw_sha256,
        expected_raw_size_bytes=rec.raw_size_bytes,
        label=f"{manifest.bundle_id}:{key}",
    )
    return b"".join(chunks)


def _load_bundle(reader: ArchiveStoreReader, bundle_id: str) -> LoadedBundle:
    verify_archive_bundle(reader, bundle_id)
    manifest = inspect_archive_bundle(reader, bundle_id).manifest

    def raw(key: str) -> tuple[bytes, str]:
        return _artifact_bytes(reader, manifest, key), manifest.artifacts[
            key
        ].raw_sha256

    def identity(
        key: str, dataset: str, columns: Sequence[str], optional=()
    ) -> pd.DataFrame:
        payload, digest = raw(key)
        return read_identity_frame(
            payload,
            expected_sha256=digest,
            dataset=dataset,
            columns=columns,
            optional=optional,
        )

    def presence(key: str, dataset: str) -> dict[int, bool]:
        payload, digest = raw(key)
        return outcome_presence(payload, expected_sha256=digest, dataset=dataset)

    revision_raw = raw("revision_manifest")[0]
    return LoadedBundle(
        manifest=manifest,
        schedule=identity(
            "schedule",
            "schedule",
            ("season", "week", "game_id", "home_team", "away_team", "kickoff_utc"),
            ("population", "neutral_site", "home_id", "away_id"),
        ),
        predictions=identity(
            "predictions",
            "predictions",
            ("season", "game_id", "target", "mean", "variance"),
            ("week",),
        ),
        results=presence("finals", "finals"),
        grades=presence("grades", "grades"),
        revision_pins=_manifest_pins(revision_raw),
        model_pins=_manifest_pins(raw("model_manifest")[0]),
        pre_week_cutoffs=_pre_week_cutoffs(revision_raw),
    )


def load_bundles(reader: ArchiveStoreReader, bundle_ids: Sequence[str]) -> BundleSet:
    """Verify and read each bundle once; a bundle that cannot be verified is only counted."""
    loaded, failed = [], 0
    for bundle_id in bundle_ids:
        try:
            loaded.append(_load_bundle(reader, bundle_id))
        except (SeasonArchiveError, CoverageSourceError):
            failed += 1
    loaded.sort(
        key=lambda b: (str(b.manifest.identity.get("as_of", "")), b.manifest.bundle_id)
    )
    return BundleSet(tuple(loaded), failed)


def bundle_schedule_versions(bundles: BundleSet) -> list[ScheduleVersion]:
    """One schedule version per bundle, oldest first; population defaults to ``fbs_fbs``."""
    versions = []
    for b in bundles.bundles:
        frame = b.schedule.copy()
        if "population" not in frame:
            frame["population"] = "fbs_fbs"
        versions.append(
            schedule_version_from_frame(f"schedule@{b.manifest.bundle_id}", frame)
        )
    return versions


def archive_adapter(
    bundles: BundleSet,
    universe: GameUniverse,
    *,
    listing_complete: bool = True,
    lake: Any = None,
    lake_bucket: str | None = None,
) -> SourceResult:
    """Forecast, result/grade presence and reproducibility pins from verified bundles.

    ``lake`` (a ``LakeReader``) stream-hashes every lake input the revision and model
    manifests pin (class B). ``lake_bucket`` resolves bucket-relative pin keys. Without a
    reader the pin entries are ``NOT_VERIFIED`` (``lake_reader_unavailable``).

    ``created_at`` is the run's registered ``as_of`` (the bundle records no separate
    creation time); ``cutoff_at`` is the revision manifest's registered ``pre_week_cutoffs``
    entry for the game's forecast week, ``None`` when the manifest registers none.
    """
    source_id = "release_archive"
    entries: list[EvidenceEntry] = []
    pin_cache: dict[tuple[str, str], str] = {}
    seasons = {b.manifest.season for b in bundles.bundles} | {
        s for s, _ in universe.games
    }
    for b in bundles.bundles:
        m = b.manifest
        as_of = _iso(m.identity.get("as_of"))
        homes = {
            int(r.game_id): (r.home_team, r.away_team) for r in b.schedule.itertuples()
        }
        schedule_weeks = {int(r.game_id): int(r.week) for r in b.schedule.itertuples()}
        weeks = (
            {int(r.game_id): int(r.week) for r in b.predictions.itertuples()}
            if "week" in b.predictions
            else {}
        )
        common = {
            "source_id": source_id,
            "storage": D.LOCKED_ARCHIVE,
            "run_id": m.run_id,
        }
        per_game: dict[int, dict[str, tuple[float, float]]] = defaultdict(dict)
        for row in b.predictions.itertuples():
            per_game[int(row.game_id)][str(row.target)] = (
                float(row.mean),
                float(row.variance),
            )
        for game_id, targets in sorted(per_game.items()):
            home, away = homes.get(game_id, (None, None))
            flipped = is_flipped(universe, m.season, game_id, home, away)
            margin, total = targets.get("margin"), targets.get("total")
            entries.append(
                EvidenceEntry(
                    season=m.season,
                    game_id=game_id,
                    status=S.VERIFIED_EQUIVALENT_COPY,
                    kind=K.FORECAST,
                    locator=f"archive:{m.bundle_id}/predictions",
                    sha256=m.artifacts["predictions"].raw_sha256,
                    digest_verified=True,
                    model_id=_model_id(m.model_manifest_sha256),
                    created_at=as_of,
                    cutoff_at=b.pre_week_cutoffs.get(
                        str(weeks.get(game_id, schedule_weeks.get(game_id)))
                    ),
                    orientation="flipped" if flipped else "as_identity",
                    prediction_digest=prediction_digest(
                        spread_mean=margin and margin[0],
                        total_mean=total and total[0],
                        spread_sd=margin and math.sqrt(margin[1]),
                        total_sd=total and math.sqrt(total[1]),
                        flipped=flipped,
                    ),
                    prediction_values=_values(
                        margin and margin[0],
                        total and total[0],
                        margin and math.sqrt(margin[1]),
                        total and math.sqrt(total[1]),
                        flipped,
                    ),
                    precision_ref=SERVING_PRECISION_REF,
                    precision_tolerance=SERVING_PRECISION_TOLERANCE,
                    **common,
                )
            )
        for kind, key, flags, status, field in (
            (K.RESULT, "finals", b.results, S.RAW_INPUTS_ONLY, "result_present"),
            (K.GRADE, "grades", b.grades, S.RECONSTRUCTED, "grade_present"),
        ):
            entries += [
                EvidenceEntry(
                    season=m.season,
                    game_id=game_id,
                    status=status,
                    kind=kind,
                    locator=f"archive:{m.bundle_id}/{key}",
                    sha256=m.artifacts[key].raw_sha256,
                    digest_verified=True,
                    **{field: True},
                    **common,
                )
                for game_id, present in sorted(flags.items())
                if present
            ]
        for role, key, pins in (
            (ROLE_REVISION_PIN, "revision_manifest", b.revision_pins),
            (ROLE_MODEL_DIGEST, "model_manifest", b.model_pins),
        ):
            check = verify_pins(lake, lake_bucket, pins, pin_cache)
            entries += [
                _pin_entry(
                    check,
                    role=role,
                    sha256=m.artifacts[key].raw_sha256,
                    season=m.season,
                    game_id=game_id,
                    locator=f"archive:{m.bundle_id}/{key}",
                    cutoff_at=as_of,
                    **common,
                )
                for game_id in sorted(homes)
            ]
    complete = listing_complete and not bundles.failed and bool(bundles.bundles)
    reason = (
        None
        if complete
        else "bundle_unverifiable"
        if bundles.failed
        else "bundle_listing_incomplete"
    )
    return SourceResult(
        entries,
        _inspections(
            source_id,
            (C.FORECAST, C.RESULT_AND_GRADING, C.REPRODUCIBILITY),
            seasons,
            D.LOCKED_ARCHIVE,
            complete=complete,
            reason=reason,
        ),
        {},
    )


# ----------------------------------------------------------------------------- local files


def read_local_file(path: Path, *, max_bytes: int = MAX_LOCAL_FILE_BYTES) -> bytes:
    """Read one regular file without following a final symlink; reason-code errors only."""
    failed = False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            failed = not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes
            data = b"" if failed else _read_fd(fd)
        finally:
            os.close(fd)
    except OSError:
        failed = True
    if failed:
        raise CoverageSourceError("local_file_unreadable")
    return data


def _read_fd(fd: int) -> bytes:
    with os.fdopen(os.dup(fd), "rb") as handle:
        return handle.read()


# ------------------------------------------------------------------------ CSV export, JSON

CSV_TABLES = (
    "season_release_games",
    "season_release_predictions",
    "season_release_game_results",
    "season_release_prediction_grades",
    "season_release_market_snapshots",
)


def _csv_project(
    data: bytes, columns: Sequence[str], presence: Sequence[str] = ()
) -> Iterable[tuple[Any, ...]]:
    """Yield ``(*columns, *non_empty_flags)`` by header index; presence values are never kept."""
    assert_projectable(columns)
    reader = csv.reader(io.StringIO(data.decode("utf-8"), newline=""))
    header = next(reader, None) or []
    try:
        value_idx = [header.index(c) for c in columns]
        flag_idx = [header.index(c) for c in presence]
    except ValueError:
        raise CoverageSourceError("column_missing") from None
    for row in reader:
        yield (
            *(row[i] for i in value_idx),
            *(bool(row[i].strip()) for i in flag_idx),
        )


def _as_utc(value: str) -> pd.Timestamp | None:
    try:
        return pd.Timestamp(value).tz_convert("UTC")
    except (ValueError, TypeError):
        return None


def _csv_entries(
    env: str,
    tables: Mapping[str, bytes],
    digests: Mapping[str, str],
    universe: GameUniverse,
) -> list[EvidenceEntry]:
    source_id = f"csv_export_{env}"
    games: dict[tuple[str, int], tuple[int, Any, Any, pd.Timestamp | None]] = {}
    for rel, gid, season, start, home, away in _csv_project(
        tables["season_release_games"],
        ("release_id", "game_id", "season", "start_date", "home_team", "away_team"),
    ):
        games[(rel, int(gid))] = (int(season), home, away, _as_utc(start))

    def entry(table: str, rel: str, gid: str, **fields: Any) -> EvidenceEntry | None:
        season = games.get((rel, int(gid)))
        if season is None:
            return None
        return EvidenceEntry(
            season=season[0],
            game_id=int(gid),
            storage=D.LOCKED_ARCHIVE,
            source_id=source_id,
            locator=f"serving-export:{EXPORT_ID}/{env}/{table}",
            sha256=digests[table],
            digest_verified=True,
            release_id=rel,
            **fields,
        )

    out: list[EvidenceEntry | None] = []
    t = "season_release_predictions"
    for rel, run, gid, snap, sp, tot, sp_sd, tot_sd in _csv_project(
        tables[t],
        ("release_id", "run_id", "game_id", "market_snapshot_id", "predicted_spread",
         "predicted_total", "predicted_spread_std_dev", "predicted_total_std_dev"),
    ):  # fmt: skip
        season, home, away, _ = games.get((rel, int(gid)), (0, None, None, None))
        flipped = is_flipped(universe, season, int(gid), home, away)
        out.append(
            entry(
                t, rel, gid,
                status=_published_status(env), kind=K.FORECAST, run_id=run,
                market_snapshot_id=snap or None,
                orientation="flipped" if flipped else "as_identity",
                prediction_digest=prediction_digest(
                    spread_mean=_num(sp), total_mean=_num(tot), spread_sd=_num(sp_sd),
                    total_sd=_num(tot_sd), flipped=flipped,
                ),
            )
        )  # fmt: skip
    for table, kind, cols, flags, field in (
        ("season_release_game_results", K.RESULT, ("release_id", "game_id"),
         ("home_points", "away_points"), "result_present"),
        ("season_release_prediction_grades", K.GRADE, ("release_id", "game_id", "run_id"),
         ("result",), "grade_present"),
    ):  # fmt: skip
        for row in _csv_project(tables[table], cols, flags):
            if all(row[len(cols) :]):
                out.append(
                    entry(
                        table, row[0], row[1], status=_published_status(env), kind=kind,
                        run_id=row[2] if len(cols) > 2 else None, **{field: True},
                    )
                )  # fmt: skip
    m = "season_release_market_snapshots"
    for rel, gid, snap, captured, policy, has_spread, has_total in _csv_project(
        tables[m],
        ("release_id", "game_id", "snapshot_id", "captured_at", "policy_version"),
        ("spread", "total"),
    ):
        start = games.get((rel, int(gid)), (0, 0, 0, None))[3]
        stamp = _as_utc(captured)
        tag = (
            LineTag.RETAINED_PREKICKOFF
            if start is not None and stamp is not None and stamp < start
            else LineTag.CFBD_RETROSPECTIVE
        )
        for target, present in (("spread", has_spread), ("total", has_total)):
            if present:
                out.append(
                    entry(
                        m, rel, gid, status=S.RAW_INPUTS_ONLY, kind=K.MARKET, provider=policy,
                        captured_at=stamp.isoformat() if stamp is not None else None,
                        line_tag=tag, market_snapshot_id=snap, market_target=target,
                    )
                )  # fmt: skip
    return [e for e in out if e is not None]


def csv_export_adapter(
    export_dir: Path, manifest_bytes: bytes, universe: GameUniverse
) -> SourceResult:
    """Local CSV serving-row export, cross-checked file by file against the export manifest."""
    seasons = {s for s, _ in universe.games}
    failed = False
    try:
        manifest = json.loads(manifest_bytes)
        if manifest.get("schema") != MANIFEST_SCHEMA:
            raise ValueError
        pins = {f["relative_path"]: f["sha256"] for f in manifest["files"]}
    except (ValueError, KeyError, TypeError):
        failed = True
    if failed:
        return unverifiable_source(
            "csv_export", (C.FORECAST,), seasons, D.LOCKED_ARCHIVE, "manifest_invalid"
        )
    entries: list[EvidenceEntry] = []
    inspections: list[SourceInspection] = []
    digests: dict[str, str] = {}
    for env in ENVIRONMENTS:
        source_id = f"csv_export_{env}"
        categories = (C.FORECAST, C.MARKET, C.RESULT_AND_GRADING)
        tables: dict[str, bytes] = {}
        reason = None
        for table in CSV_TABLES:
            rel = f"{env}/{table}.csv"
            try:
                data = read_local_file(export_dir / rel)
            except CoverageSourceError:
                reason = "csv_file_unreadable"
                break
            if pins.get(rel) != hashlib.sha256(data).hexdigest():
                reason = "csv_digest_mismatch"
                break
            tables[table] = data
            digests[f"{source_id}:{table}"] = pins[rel]
        if reason is None:
            try:
                entries += _csv_entries(
                    env,
                    tables,
                    {t: digests[f"{source_id}:{t}"] for t in tables},
                    universe,
                )
            except (CoverageSourceError, ValueError, UnicodeDecodeError):
                reason = "csv_unparseable"
        inspections += _inspections(
            source_id, categories, seasons, D.LOCKED_ARCHIVE,
            complete=reason is None, reason=reason,
        )  # fmt: skip
    return SourceResult(entries, tuple(inspections), digests)


def prune_json_digests(repo_root: Path, rel_paths: Sequence[str]) -> dict[str, str]:
    """Digests of committed prune JSON exports (release-level metadata; no per-game rows)."""
    digests = {}
    for rel in rel_paths:
        try:
            data = read_local_file(repo_root / rel)
            json.loads(data)
        except (CoverageSourceError, ValueError):
            continue
        digests[f"prune_json:{rel}"] = hashlib.sha256(data).hexdigest()
    return digests


# ------------------------------------------------------------------------------------- lake


class ScheduleLoad(NamedTuple):
    """Lake schedule versions plus the seasons whose ``games`` could not be read."""

    versions: list[ScheduleVersion]
    incomplete_reasons: dict[int, str]  # season -> reason; pass to ``build_inventory``


def lake_schedule_universe(
    storage: Any,
    refs: Mapping[int, Any],
    unresolved: Mapping[int, str] | None = None,
) -> ScheduleLoad:
    """FBS-involved universe per season via ``normalize_fbs_involved_games``.

    A season whose ``games`` ref is unresolved (``unresolved``) or unreadable is never
    narrowed or fabricated: it is reported in ``incomplete_reasons`` (``universe_incomplete``,
    A1 item 10) and contributes no schedule version.
    """
    versions: list[ScheduleVersion] = []
    incomplete = dict(unresolved or {})
    for season, ref in sorted(refs.items()):
        try:
            frame = read_identity_frame(
                storage.read_bytes(ref.uri),
                expected_sha256=ref.content_sha,
                dataset="games",
                optional=IDENTITY_ALLOWLIST["games"],
            )
        except CoverageSourceError as err:
            incomplete[season] = str(err)
            continue
        versions.append(
            schedule_version_from_records(
                f"games@{ref.content_sha[:12]}", frame.to_dict("records")
            )
        )
    return ScheduleLoad(versions, incomplete)


def lake_schedule_versions(
    storage: Any, refs: Mapping[int, Any]
) -> list[ScheduleVersion]:
    """Strict variant of ``lake_schedule_universe``: an unreadable season raises."""
    load = lake_schedule_universe(storage, refs)
    if load.incomplete_reasons:
        raise CoverageSourceError(next(iter(load.incomplete_reasons.values())))
    return load.versions


def _unverified_entries(
    universe: GameUniverse,
    season: int,
    kind: EvidenceKind,
    source_id: str,
    reason: str,
) -> list[EvidenceEntry]:
    return [
        EvidenceEntry(
            season=season,
            game_id=game_id,
            status=S.NOT_VERIFIED,
            kind=kind,
            locator=f"lake-unresolved:{source_id}/{season}",
            source_id=source_id,
            storage=D.LAKE,
            reason=reason,
        )
        for (s, game_id) in sorted(universe.games)
        if s == season
    ]


def _lake_result(
    source_id: str,
    category: Category,
    entries: list[EvidenceEntry],
    complete_seasons: Iterable[int],
    failed: Mapping[int, str],
) -> SourceResult:
    """Complete inspection for the seasons read; one incomplete inspection per failure."""
    inspections = list(
        _inspections(source_id, (category,), complete_seasons, D.LAKE, complete=True)
        if complete_seasons
        else ()
    )
    for season, reason in sorted(failed.items()):
        inspections += _inspections(
            source_id, (category,), (season,), D.LAKE, complete=False, reason=reason
        )
    return SourceResult(entries, tuple(inspections), {})


def lake_games_adapter(
    storage: Any,
    refs: Mapping[int, Any],
    universe: GameUniverse,
    *,
    unresolved: Mapping[int, str] | None = None,
    absent: Iterable[int] = (),
) -> SourceResult:
    """Result presence per game from lake ``games`` through the null-mask path only.

    ``unresolved`` (season -> reason, from ``resolve_lake_refs``) and any read failure leave
    that season ``NOT_VERIFIED``; ``absent`` seasons (catalog and bucket listing complete and
    empty) are complete inspections with no entries, the only way a lake MISSING can arise.
    """
    source_id, entries = "lake_games", []
    failed = dict(unresolved or {})
    for season, reason in failed.items():
        entries += _unverified_entries(universe, season, K.RESULT, source_id, reason)
    done = set(absent)
    for season, ref in sorted(refs.items()):
        try:
            flags = outcome_presence(
                storage.read_bytes(ref.uri),
                expected_sha256=ref.content_sha,
                dataset="games",
            )
        except CoverageSourceError as err:
            failed[season] = str(err)
            entries += _unverified_entries(
                universe, season, K.RESULT, source_id, str(err)
            )
            continue
        done.add(season)
        entries += [
            EvidenceEntry(
                season=season,
                game_id=game_id,
                status=S.RAW_INPUTS_ONLY,
                kind=K.RESULT,
                locator=f"lake:games@{ref.content_sha[:12]}",
                source_id=source_id,
                storage=D.LAKE,
                sha256=ref.content_sha,
                digest_verified=True,
                result_present=True,
            )
            for game_id, present in sorted(flags.items())
            if present and (season, game_id) in universe.games
        ]
    return _lake_result(
        source_id, C.RESULT_AND_GRADING, entries, done - set(failed), failed
    )


#: Snapshot policy default (A1 item 7). No document in this repository establishes that
#: ``market_quotes`` retains pre-kickoff snapshots (only this plan, section A1.2 item 7,
#: defines the tag), so no row is tagged ``retained_prekickoff`` unless the caller passes a
#: policy that says so.
DEFAULT_LINE_POLICY = LineSnapshotPolicy(retained_snapshots=False)
BETTING_LINES_SOURCE = (
    "betting_lines"  # a retrospective source regardless of row provider
)


def market_total_column(frame: pd.DataFrame) -> str:
    """Name of the total column; neither ``total`` nor ``over_under`` is an error."""
    for name in ("total", "over_under"):
        if name in frame.columns:
            return name
    raise CoverageSourceError("market_total_column_missing")


def lake_markets_adapter(
    storage: Any,
    refs: Mapping[tuple[str, int], Any],
    universe: GameUniverse,
    *,
    policy: LineSnapshotPolicy = DEFAULT_LINE_POLICY,
    unresolved: Mapping[tuple[str, int], str] | None = None,
    absent: Iterable[tuple[str, int]] = (),
) -> SourceResult:
    """Line entries per (game, provider, target, tag) from ``market_quotes``/``betting_lines``.

    Each row is tagged by ``classify_line_tag`` from its provider, capture time and the
    game's kickoff; ``betting_lines`` rows are always the retrospective ``betting_lines``
    source. ``unresolved``/``absent`` follow ``lake_games_adapter`` per (dataset, season).
    """
    source_id, entries = "lake_markets", []
    failed: dict[int, str] = {}
    for (dataset, season), reason in sorted((unresolved or {}).items()):
        failed.setdefault(season, reason)
        entries += _unverified_entries(universe, season, K.MARKET, source_id, reason)
    seasons = {season for _, season in refs} | {s for _, s in absent} | set(failed)
    for (dataset, season), ref in sorted(refs.items()):
        try:
            frame = read_identity_frame(
                storage.read_bytes(ref.uri),
                expected_sha256=ref.content_sha,
                dataset=dataset,
                columns=("game_id",),
                optional=("provider", "captured_at", "spread", "total", "over_under"),
            )
            market_total_column(frame)
        except CoverageSourceError as err:
            failed.setdefault(season, str(err))
            entries += _unverified_entries(
                universe, season, K.MARKET, source_id, str(err)
            )
            continue
        latest: dict[tuple[int, str, str, LineTag], Any] = {}
        for row in frame.to_dict("records"):
            game_id = int(row["game_id"])
            identity = universe.games.get((season, game_id))
            if identity is None:
                continue
            provider = row.get("provider")
            provider = provider if isinstance(provider, str) and provider else "unknown"
            tag = classify_line_tag(
                BETTING_LINES_SOURCE if dataset == "betting_lines" else provider,
                row.get("captured_at"),
                identity.kickoff,
                policy,
            )
            for target, value in (
                ("spread", row.get("spread")),
                # Existing per-row rule kept: ``total`` wins whenever that column exists.
                ("total", row.get("total", row.get("over_under"))),
            ):
                if _num(value) is not None:
                    key = (game_id, provider, target, tag)
                    stamp = _iso(row.get("captured_at"))
                    latest[key] = max(latest.get(key) or "", stamp or "") or None
        entries += [
            EvidenceEntry(
                season=season,
                game_id=game_id,
                status=S.RAW_INPUTS_ONLY,
                kind=K.MARKET,
                locator=f"lake:{dataset}@{ref.content_sha[:12]}",
                source_id=source_id,
                storage=D.LAKE,
                sha256=ref.content_sha,
                digest_verified=True,
                provider=provider,
                captured_at=stamp,
                line_tag=tag,
                market_target=target,
            )
            for (game_id, provider, target, tag), stamp in sorted(
                latest.items(), key=lambda kv: (*kv[0][:3], kv[0][3].value)
            )
        ]
    return _lake_result(source_id, C.MARKET, entries, seasons - set(failed), failed)


# ------------------------------------------------------------------------------ E2-held keys


def _client_head(client: Any, bucket: str) -> Callable[[str], Any]:
    """Compatibility shim for a raw S3 client (exposes ``head_object`` only)."""

    def head(uri: str) -> Any:
        key = uri.split("/", 3)[3]
        try:
            return client.head_object(Bucket=bucket, Key=key)
        except Exception as err:  # noqa: BLE001 - reduced to a reason code
            response = getattr(err, "response", {}) or {}
            status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status == 404:
                return None
            raise CoverageSourceError("lake_head_failed") from None

    return head


def e2_held_keys_adapter(
    head: Any, bucket: str, held: Mapping[str, Sequence[tuple[int, int]]]
) -> SourceResult:
    """Existence checks only (E2): HEAD each held key, never GET, always NOT_VERIFIED.

    ``head`` is ``LakeReader.head`` (``uri -> ObjectMeta | None``); no other reader method is
    touched. A raw S3 client is accepted for the existing CLI wiring and reduced to HEAD.
    """
    if hasattr(head, "head_object"):
        head = _client_head(head, bucket)
    entries = []
    for key, games in sorted(held.items()):
        try:
            found = head(_lake().canonical_uri(bucket, key))
            reason = (
                "e2_held_absent_on_head"
                if found is None
                else "e2_held_exists_not_downloaded"
            )
        except CoverageSourceError:
            reason = "e2_held_head_failed"
        entries += [
            EvidenceEntry(
                season=season,
                game_id=game_id,
                status=S.NOT_VERIFIED,
                kind=K.FORECAST,
                locator=f"r2-held:{hashlib.sha256(key.encode()).hexdigest()[:16]}",
                source_id="e2_held_keys",
                storage=D.LOCKED_ARCHIVE,
                reason=reason,
            )
            for season, game_id in games
        ]
    seasons = {season for games in held.values() for season, _ in games}
    return SourceResult(
        entries,
        _inspections(
            "e2_held_keys",
            (C.FORECAST,),
            seasons,
            D.LOCKED_ARCHIVE,
            complete=False,
            reason="e2_held_not_downloaded",
        ),  # fmt: skip
        {},
    )


# ---------------------------------------------------------------------------------- registry

_NEON_SOURCES = tuple(
    f"{p}_{e}" for p in ("neon_release", "neon_legacy") for e in ENVIRONMENTS
)
_CSV_SOURCES = tuple(f"csv_export_{e}" for e in ENVIRONMENTS)
FORECAST_SEASON_SOURCES: Mapping[Category, frozenset[str]] = {
    C.FORECAST: frozenset({"release_archive", *_NEON_SOURCES, *_CSV_SOURCES}),
    C.MARKET: frozenset({*_NEON_SOURCES, *_CSV_SOURCES, "lake_markets"}),
    C.RESULT_AND_GRADING: frozenset(
        {"release_archive", *_NEON_SOURCES, *_CSV_SOURCES, "lake_games"}
    ),
    C.REPRODUCIBILITY: frozenset(
        {"release_archive", *(f"neon_prospective_{e}" for e in ENVIRONMENTS)}
    ),
}
HISTORICAL_SOURCES: Mapping[Category, frozenset[str]] = {
    C.MARKET: frozenset({"lake_markets"}),
    C.RESULT_AND_GRADING: frozenset({"lake_games"}),
}


def build_applicable_sources(
    seasons: Iterable[int],
    results: Iterable[SourceResult] = (),
    *,
    forecast_seasons: Iterable[int] = (2026,),
) -> ApplicableSources:
    """Sources that must be completely inspected before a game can be globally MISSING.

    The static policy (the real sources a season depends on) is unioned with every source
    that was actually attempted, so an unmounted or held source blocks MISSING everywhere
    it speaks to, and a configured-but-unattempted source blocks it as well.
    """
    forecast_seasons = frozenset(forecast_seasons)
    applicable: dict[tuple[Category, int], set[str]] = defaultdict(set)
    for season in set(seasons):
        policy = (
            FORECAST_SEASON_SOURCES
            if season in forecast_seasons
            else HISTORICAL_SOURCES
        )
        for category, ids in policy.items():
            applicable[(category, season)] |= ids
    for result in results:
        for ins in result.inspections:
            for season in ins.seasons:
                applicable[(ins.category, season)].add(ins.source_id)
    return {k: frozenset(v) for k, v in applicable.items()}
