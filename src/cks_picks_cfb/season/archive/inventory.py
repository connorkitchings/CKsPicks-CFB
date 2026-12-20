"""Read-only historical 2026 season-release inventory and classification engine (N1d Phase 1).

Design invariants
-----------------
1. Strictly read-only across every source:
   - Live Neon connections MUST enforce server-side ``default_transaction_read_only=on``
     verified via ``season_release._server_read_only(cur)``.
   - R2 archive inspection accepts ONLY strict ``ArchiveStoreReader`` handles
     (refuses ``ArchiveStoreWriter``).
   - Local prepared directories and prune exports are inspected via ``O_NOFOLLOW`` /
     read-only access and never mutated.
2. Zero artifact fabrication:
   - Missing prepared artifacts are reported explicitly; live Neon-only releases are
     classified ``NEON_ONLY_MISSING_PREPARED`` with ``neon_prune_blocked=True``.
   - Historical ``score_reconciliation_exceptions.json`` files overwritten in place in
     the working tree may be resolved from git history ONLY when exact SHA-256 matches
     ``revision-manifest.json`` 100% byte-for-byte; otherwise fail closed.
3. Secret-free and local-path-free reports:
   - Emits repo-relative or logical root locators only (never ``/Users/...``,
     ``/Volumes/...``, database URLs, or R2 credentials).
"""

from __future__ import annotations

import contextlib
import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

import psycopg

from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive.builder import inspect_local_prepared_candidate
from cks_picks_cfb.season.archive.codecs import DEFAULT_GZIP_COMPRESSLEVEL
from cks_picks_cfb.season.archive.contracts import (
    INVENTORY_CONTRACT_VERSION,
    ArchiveResourceLimits,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveValidationError,
    SeasonArchiveError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    open_nofollow_dir,
    read_regular_file_bytes_nofollow,
    validate_relative_posix_path,
)
from cks_picks_cfb.season.archive.identity import (
    compute_projection_checks_sha256,
    sha256_hex,
    strict_json_object_loads,
)
from cks_picks_cfb.season.archive.r2_store import (
    R2ArchiveStoreReader,
    audit_archive_orphans,
)
from cks_picks_cfb.season.archive.store import ArchiveStoreReader, ArchiveStoreWriter
from cks_picks_cfb.season.projection_common import recognized_projection_set

HISTORICAL_INVENTORY_SCHEMA_VERSION = "season_2026_inventory_v1"

DEFAULT_COMMITTED_PRUNE_JSON_EXPORTS: tuple[str, ...] = (
    "session_logs/2026-11-15/04-preview-release-prune-export.json",
    "session_logs/2026-12-07/01-neon-release-prune-export.json",
)
DEFAULT_CSV_PRUNE_EXPORT_REL_DIR = "artifacts/season/2026/prune-2026-12-13"

_ABS_PATH_SANITIZE_RE = re.compile(
    r"/(?:Users|Volumes|var/folders|private/var)/[^\s'\"]+"
)


class ReleaseInventoryClass(StrEnum):
    """Exhaustive deterministic classification of every 2026 season release."""

    COMPLETE_PREPARED_NEON_RETAINED = "COMPLETE_PREPARED_NEON_RETAINED"
    COMPLETE_PREPARED_PREVIOUSLY_PRUNED = "COMPLETE_PREPARED_PREVIOUSLY_PRUNED"
    COMPLETE_PREPARED_UNRELEASED_LOCAL = "COMPLETE_PREPARED_UNRELEASED_LOCAL"
    NEON_ONLY_MISSING_PREPARED = "NEON_ONLY_MISSING_PREPARED"
    PRUNED_WITH_CSV_ROW_EXPORT = "PRUNED_WITH_CSV_ROW_EXPORT"
    PRUNED_METADATA_ONLY_IRRECOVERABLE = "PRUNED_METADATA_ONLY_IRRECOVERABLE"
    PARTIAL_OR_INVALID_LOCAL_PREPARED = "PARTIAL_OR_INVALID_LOCAL_PREPARED"


ELIGIBLE_BACKFILL_CLASSES: frozenset[ReleaseInventoryClass] = frozenset(
    {
        ReleaseInventoryClass.COMPLETE_PREPARED_NEON_RETAINED,
        ReleaseInventoryClass.COMPLETE_PREPARED_PREVIOUSLY_PRUNED,
    }
)


def _sanitize_error_text(text: str) -> str:
    return _ABS_PATH_SANITIZE_RE.sub("<redacted-local-path>", text)


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _run_id_from_release_id(release_id: str, environment: str) -> str:
    prefix = f"{environment}-"
    if release_id.startswith(prefix):
        return release_id[len(prefix) :]
    return release_id


def _safe_recognized_projection_set(checks: Mapping[str, Any] | None) -> str | None:
    if not isinstance(checks, Mapping):
        return None
    try:
        return recognized_projection_set(checks)
    except ValueError:
        return None


def _safe_checks_sha256(checks: Mapping[str, Any] | None) -> str | None:
    if not isinstance(checks, Mapping):
        return None
    try:
        return compute_projection_checks_sha256(checks)
    except Exception:
        return None


def _streaming_gzip_size(path: Path, *, chunk_size: int = 1_048_576) -> int:
    """Measure deterministic gzip size (compresslevel=6, mtime=0) without writing to disk."""

    class _CountingSink:
        def __init__(self) -> None:
            self.total = 0

        def write(self, data: bytes | bytearray | memoryview) -> int:
            n = len(data)
            self.total += n
            return n

        def flush(self) -> None:
            return None

    sink = _CountingSink()
    with (
        path.open("rb") as src,
        gzip.GzipFile(
            filename="",
            mode="wb",
            fileobj=sink,  # type: ignore[arg-type]
            compresslevel=DEFAULT_GZIP_COMPRESSLEVEL,
            mtime=0,
        ) as gz,
    ):
        while chunk := src.read(chunk_size):
            gz.write(chunk)
    return sink.total


def _sha256_file_and_lines(
    path: Path, *, chunk_size: int = 1_048_576
) -> tuple[str, int, int]:
    hasher = hashlib.sha256()
    size = 0
    newlines = 0
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            hasher.update(chunk)
            size += len(chunk)
            newlines += chunk.count(b"\n")
    return hasher.hexdigest(), size, max(0, newlines - 1)


@contextlib.contextmanager
def open_readonly_postgres_connection(
    database_url: str,
) -> Iterator[psycopg.Connection[Any]]:
    """Open a server-enforced read-only PostgreSQL connection (never writes)."""
    if not database_url or not database_url.strip():
        raise ArchiveValidationError(
            "read-only PostgreSQL connection requires database_url"
        )
    conn = psycopg.connect(
        database_url,
        options="-c default_transaction_read_only=on",
        autocommit=False,
    )
    conn.read_only = True
    try:
        with conn.cursor() as cur:
            if not season_release._server_read_only(cur):
                raise ArchiveValidationError(
                    "refusing PostgreSQL inventory on non-read-only session"
                )
        conn.rollback()
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.rollback()
        conn.close()


@dataclass(frozen=True, slots=True)
class NeonBranchInventory:
    """Read-only inventory of one live Neon branch (Preview or Production)."""

    environment: str
    season: int
    pg_database_size_bytes: int
    season_release_tables_bytes: dict[str, int]
    releases: tuple[dict[str, Any], ...]
    history: tuple[dict[str, Any], ...]
    policies: tuple[dict[str, Any], ...]
    live_readback_verified: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "environment": self.environment,
            "season": self.season,
            "pg_database_size_bytes": self.pg_database_size_bytes,
            "pg_database_size_mb": round(
                self.pg_database_size_bytes / (1024 * 1024), 2
            ),
            "season_release_tables_bytes": dict(
                sorted(self.season_release_tables_bytes.items())
            ),
            "releases_count": len(self.releases),
            "history_count": len(self.history),
            "releases": list(self.releases),
            "history": list(self.history),
            "policies": list(self.policies),
            "live_readback_verified": self.live_readback_verified,
        }


def collect_neon_release_inventory(
    conn: psycopg.Connection[Any],
    *,
    environment: str,
    season: int = 2026,
    verify_live_readback: bool = True,
) -> NeonBranchInventory:
    """Collect read-only release, history, policy, and size metadata from a Postgres connection.

    Refuses any connection whose server-side read-only settings are not active.
    """
    if environment not in {"preview", "production"}:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")

    with conn.cursor() as cur:
        if not season_release._server_read_only(cur):
            raise ArchiveValidationError(
                f"collect_neon_release_inventory({environment}) requires a server-enforced "
                "read-only PostgreSQL session"
            )

        cur.execute("SELECT pg_database_size(current_database())")
        db_size_bytes = int(cur.fetchone()[0])

        cur.execute(
            "SELECT tablename, pg_total_relation_size(quote_ident(schemaname) || '.' || quote_ident(tablename)) "
            "FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename LIKE 'season\\_release%' "
            "ORDER BY tablename"
        )
        table_sizes = {str(name): int(sz) for name, sz in cur.fetchall()}

        cur.execute(
            "SELECT release_id, environment, season, model_manifest_sha256, "
            "revision_manifest_sha256, workflow_version, grading_policy_sha256, "
            "code_sha, config_sha, run_manifest_uri, run_manifest_sha256, "
            "verification_uri, verification_sha256, active_week, status, "
            "projection_checks, created_at, activated_at "
            "FROM season_releases "
            "WHERE environment = %s AND season = %s "
            "ORDER BY created_at, release_id",
            (environment, season),
        )
        rel_cols = [
            "release_id",
            "environment",
            "season",
            "model_manifest_sha256",
            "revision_manifest_sha256",
            "workflow_version",
            "grading_policy_sha256",
            "code_sha",
            "config_sha",
            "run_manifest_uri",
            "run_manifest_sha256",
            "verification_uri",
            "verification_sha256",
            "active_week",
            "status",
            "projection_checks",
            "created_at",
            "activated_at",
        ]
        raw_releases = [dict(zip(rel_cols, row, strict=True)) for row in cur.fetchall()]

        cur.execute(
            "SELECT activation_id, environment, season, prior_release_id, "
            "release_id, action, decision_ref, readback_sha256, created_at "
            "FROM season_release_history "
            "WHERE environment = %s AND season = %s "
            "ORDER BY activation_id",
            (environment, season),
        )
        hist_cols = [
            "activation_id",
            "environment",
            "season",
            "prior_release_id",
            "release_id",
            "action",
            "decision_ref",
            "readback_sha256",
            "created_at",
        ]
        history_rows = [
            {
                **dict(zip(hist_cols, row, strict=True)),
                "created_at": _iso_or_none(row[-1]),
            }
            for row in cur.fetchall()
        ]

        cur.execute(
            "SELECT environment, season, model_manifest_sha256, workflow_version, "
            "grading_policy_sha256, enabled, decision_ref "
            "FROM season_release_policies "
            "WHERE environment = %s AND season = %s "
            "ORDER BY environment, season",
            (environment, season),
        )
        pol_cols = [
            "environment",
            "season",
            "model_manifest_sha256",
            "workflow_version",
            "grading_policy_sha256",
            "enabled",
            "decision_ref",
        ]
        policies = [dict(zip(pol_cols, row, strict=True)) for row in cur.fetchall()]

    releases_out: list[dict[str, Any]] = []
    for rel in raw_releases:
        rel_id = str(rel["release_id"])
        checks = rel["projection_checks"]
        entry: dict[str, Any] = {
            "release_id": rel_id,
            "run_id": _run_id_from_release_id(rel_id, environment),
            "environment": str(rel["environment"]),
            "season": int(rel["season"]),
            "active_week": int(rel["active_week"]),
            "status": str(rel["status"]),
            "projection_set": _safe_recognized_projection_set(checks),
            "model_manifest_sha256": str(rel["model_manifest_sha256"]),
            "revision_manifest_sha256": str(rel["revision_manifest_sha256"]),
            "workflow_version": str(rel["workflow_version"]),
            "grading_policy_sha256": str(rel["grading_policy_sha256"]),
            "code_sha": str(rel["code_sha"]),
            "config_sha": str(rel["config_sha"]),
            "run_manifest_uri": str(rel["run_manifest_uri"]),
            "run_manifest_sha256": str(rel["run_manifest_sha256"]),
            "verification_uri": str(rel["verification_uri"]),
            "verification_sha256": str(rel["verification_sha256"]),
            "projection_checks_sha256": _safe_checks_sha256(checks),
            "projection_table_counts": {
                str(tbl): int(meta["rows"])
                for tbl, meta in sorted(checks.items())
                if isinstance(meta, Mapping) and "rows" in meta
            }
            if isinstance(checks, Mapping)
            else {},
            "created_at": _iso_or_none(rel["created_at"]),
            "activated_at": _iso_or_none(rel["activated_at"]),
        }
        if verify_live_readback:
            rb = season_release.verify_release_readback(
                conn,
                release_id=rel_id,
                environment=environment,
                expected_projection_checks=checks,
                require_read_only=True,
            )
            entry["live_readback_verified"] = True
            entry["live_readback_sha256"] = str(rb["readback_sha256"])
        else:
            entry["live_readback_verified"] = False
            entry["live_readback_sha256"] = None
        releases_out.append(entry)

    if not conn.autocommit:
        conn.rollback()

    return NeonBranchInventory(
        environment=environment,
        season=season,
        pg_database_size_bytes=db_size_bytes,
        season_release_tables_bytes=table_sizes,
        releases=tuple(releases_out),
        history=tuple(history_rows),
        policies=tuple(policies),
        live_readback_verified=verify_live_readback,
    )


def _git_show_file_bytes(repo_root: Path, rev: str, rel_uri: str) -> bytes | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{rev}:{rel_uri}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if res.returncode != 0:
        return None
    return res.stdout


def _git_commits_for_path(repo_root: Path, rel_uri: str) -> list[str]:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "log", "--format=%H", "--", rel_uri],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return []
    if res.returncode != 0:
        return []
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


@contextlib.contextmanager
def resolve_pinned_root_for_candidate(
    prepared_dir: Path,
    *,
    repo_root: Path,
    limits: ArchiveResourceLimits | None = None,
) -> Iterator[tuple[Path | None, str | None]]:
    """Resolve an exact SHA-256-verified ``pinned_root`` for a local prepared directory.

    If the candidate's ``revision-manifest.json`` declares ``score_reconciliation_exceptions``:
    1. If ``prepared_dir/pinned`` already exists, yields ``(None, "embedded_pinned")``.
    2. If ``repo_root/<uri>`` matches the exact pinned SHA-256, yields ``(repo_root, "working_tree")``.
    3. Otherwise searches ``git show <code_sha>:<uri>`` and git history of ``<uri>`` for
       bytes matching the exact pinned SHA-256 100% byte-for-byte, materializing them into
       a temporary ``0o700`` directory cleaned up on exit.
    4. Never fabricates bytes: if no exact SHA-256 match exists, yields
       ``(repo_root, "missing_exact_sha256")`` so ``inspect_local_prepared_candidate`` fails closed.
    """
    eff_limits = limits or ArchiveResourceLimits()
    prep_path = Path(prepared_dir)
    if not prep_path.is_dir():
        yield None, None
        return

    try:
        prep_fd = open_nofollow_dir(prep_path)
    except (OSError, SeasonArchiveError):
        yield None, None
        return

    try:
        try:
            rev_raw = read_regular_file_bytes_nofollow(
                prep_fd,
                "revision-manifest.json",
                max_bytes=eff_limits.max_control_json_bytes,
                chunk_size=eff_limits.chunk_size_bytes,
            )
            run_raw = read_regular_file_bytes_nofollow(
                prep_fd,
                "run-manifest.json",
                max_bytes=eff_limits.max_control_json_bytes,
                chunk_size=eff_limits.chunk_size_bytes,
            )
        except (OSError, SeasonArchiveError):
            yield None, None
            return
    finally:
        os.close(prep_fd)

    try:
        rev_doc = strict_json_object_loads(
            rev_raw,
            max_bytes=eff_limits.max_control_json_bytes,
            label="revision-manifest.json",
        )
        run_doc = strict_json_object_loads(
            run_raw,
            max_bytes=eff_limits.max_control_json_bytes,
            label="run-manifest.json",
        )
    except SeasonArchiveError:
        yield None, None
        return

    exc_ref = rev_doc.get("score_reconciliation_exceptions")
    if not isinstance(exc_ref, Mapping):
        yield None, None
        return
    uri = exc_ref.get("uri")
    expected_sha = exc_ref.get("sha256")
    if not isinstance(uri, str) or not isinstance(expected_sha, str):
        yield repo_root, "malformed_exception_ref"
        return
    try:
        segments = validate_relative_posix_path(uri)
    except SeasonArchiveError:
        yield repo_root, "invalid_exception_uri"
        return
    rel_uri = "/".join(segments)

    if (prep_path / "pinned").is_dir():
        yield None, "embedded_pinned"
        return

    # 1. Check current working tree copy first
    wt_file = repo_root / rel_uri
    if wt_file.is_file() and not wt_file.is_symlink():
        with contextlib.suppress(OSError):
            if sha256_hex(wt_file.read_bytes()) == expected_sha:
                yield repo_root, "working_tree"
                return

    # 2. Check exact git commit recorded in run-manifest.json (code_sha), then path history
    code_sha = str(run_doc.get("code_sha", "")).strip()
    matched_bytes: bytes | None = None
    matched_source: str | None = None
    if re.fullmatch(r"[0-9a-f]{7,40}", code_sha):
        cand = _git_show_file_bytes(repo_root, code_sha, rel_uri)
        if cand is not None and sha256_hex(cand) == expected_sha:
            matched_bytes = cand
            matched_source = f"git:{code_sha[:12]}"

    if matched_bytes is None:
        for commit in _git_commits_for_path(repo_root, rel_uri):
            cand = _git_show_file_bytes(repo_root, commit, rel_uri)
            if cand is not None and sha256_hex(cand) == expected_sha:
                matched_bytes = cand
                matched_source = f"git_history:{commit[:12]}"
                break

    if matched_bytes is None:
        yield repo_root, "missing_exact_sha256"
        return

    tmp_root = Path(tempfile.mkdtemp(prefix="cfb-git-pinned-"))
    os.chmod(tmp_root, 0o700)
    try:
        target = tmp_root / rel_uri
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(matched_bytes)
        yield tmp_root, matched_source
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


@dataclass(frozen=True, slots=True)
class LocalPreparedCandidateRecord:
    """Validated (or explicitly failed) inventory entry for one local prepared directory."""

    locator: str
    valid: bool
    run_id: str | None
    season: int | None
    active_week: int | None
    bundle_id: str | None
    bundle_sha256: str | None
    projection_set: str | None
    code_sha: str | None
    revision_manifest_sha256: str | None
    run_manifest_sha256: str | None
    verification_sha256: str | None
    projection_payload_sha256: str | None
    projection_checks_sha256: str | None
    scientific_content_sha256: str | None
    artifact_count: int
    raw_size_bytes: int
    measured_gzip_bytes: int | None
    pinned_exception_source: str | None
    artifact_raw_digests: dict[str, dict[str, Any]]
    failure_type: str | None = None
    failure_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "valid": self.valid,
            "run_id": self.run_id,
            "season": self.season,
            "active_week": self.active_week,
            "bundle_id": self.bundle_id,
            "bundle_sha256": self.bundle_sha256,
            "projection_set": self.projection_set,
            "code_sha": self.code_sha,
            "revision_manifest_sha256": self.revision_manifest_sha256,
            "run_manifest_sha256": self.run_manifest_sha256,
            "verification_sha256": self.verification_sha256,
            "projection_payload_sha256": self.projection_payload_sha256,
            "projection_checks_sha256": self.projection_checks_sha256,
            "scientific_content_sha256": self.scientific_content_sha256,
            "artifact_count": self.artifact_count,
            "raw_size_bytes": self.raw_size_bytes,
            "measured_gzip_bytes": self.measured_gzip_bytes,
            "pinned_exception_source": self.pinned_exception_source,
            "failure_type": self.failure_type,
            "failure_reason": self.failure_reason,
        }


def _discover_prepared_dirs(search_root: Path) -> list[Path]:
    """Find candidate prepared directories containing ``run-manifest.json`` (skipping symlinks)."""
    if not search_root.is_dir() or search_root.is_symlink():
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(search_root, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not (Path(dirpath) / d).is_symlink()
            and d not in {"weekly-automation", "__pycache__", ".git"}
            and not d.startswith("prune-")
        )
        if "run-manifest.json" in filenames:
            found.append(Path(dirpath))
            # Do not descend inside a prepared directory (only 'pinned/' may sit beneath it)
            dirnames[:] = []
    return sorted(found)


def collect_local_prepared_inventory(
    search_roots: Sequence[tuple[str, Path]],
    *,
    repo_root: Path,
    season: int = 2026,
    measure_compression: bool = False,
    limits: ArchiveResourceLimits | None = None,
) -> tuple[LocalPreparedCandidateRecord, ...]:
    """Inspect and validate every local prepared candidate directory under ``search_roots``."""
    eff_limits = limits or ArchiveResourceLimits()
    records: list[LocalPreparedCandidateRecord] = []

    for label, root in search_roots:
        root_path = Path(root)
        if not root_path.is_dir():
            continue
        for cand_dir in _discover_prepared_dirs(root_path):
            rel = cand_dir.relative_to(root_path).as_posix()
            locator = f"{label}:{rel}" if rel != "." else label

            # Best-effort metadata preview for failure reporting
            preview_run_id: str | None = None
            preview_season: int | None = None
            with contextlib.suppress(Exception):
                rm_doc = json.loads((cand_dir / "run-manifest.json").read_text("utf-8"))
                if isinstance(rm_doc, dict):
                    if isinstance(rm_doc.get("release_id"), str):
                        preview_run_id = rm_doc["release_id"]
                    if isinstance(rm_doc.get("season"), int):
                        preview_season = rm_doc["season"]

            if preview_season is not None and preview_season != season:
                continue

            with resolve_pinned_root_for_candidate(
                cand_dir, repo_root=repo_root, limits=eff_limits
            ) as (pinned_root, exc_source):
                try:
                    summary, descriptors = inspect_local_prepared_candidate(
                        cand_dir,
                        pinned_root=pinned_root,
                        inventory_contract_version=INVENTORY_CONTRACT_VERSION,
                        limits=eff_limits,
                    )
                    if summary.season != season:
                        continue
                    gzip_total: int | None = None
                    if measure_compression:
                        gz_sum = 0
                        for key, desc in sorted(descriptors.items()):
                            if key == "score_reconciliation_exceptions":
                                base_p = (
                                    pinned_root
                                    if pinned_root is not None
                                    else cand_dir / "pinned"
                                )
                                rel_exc = desc.relative_restore_path
                                if rel_exc.startswith("pinned/"):
                                    rel_exc = rel_exc[len("pinned/") :]
                                src_file = base_p / rel_exc
                            else:
                                src_file = cand_dir / desc.relative_restore_path
                            gz_sum += _streaming_gzip_size(
                                src_file, chunk_size=eff_limits.chunk_size_bytes
                            )
                        gzip_total = gz_sum

                    records.append(
                        LocalPreparedCandidateRecord(
                            locator=locator,
                            valid=True,
                            run_id=summary.run_id,
                            season=summary.season,
                            active_week=int(summary.identity["active_week"]),
                            bundle_id=summary.bundle_id,
                            bundle_sha256=summary.bundle_sha256,
                            projection_set=summary.projection_set,
                            code_sha=str(summary.identity["code_sha"]),
                            revision_manifest_sha256=str(
                                summary.identity["revision_manifest_sha256"]
                            ),
                            run_manifest_sha256=summary.run_manifest_sha256,
                            verification_sha256=summary.verification_sha256,
                            projection_payload_sha256=summary.projection_payload_sha256,
                            projection_checks_sha256=summary.projection_checks_sha256,
                            scientific_content_sha256=summary.scientific_content_sha256,
                            artifact_count=len(descriptors),
                            raw_size_bytes=sum(
                                d.raw_size_bytes for d in descriptors.values()
                            ),
                            measured_gzip_bytes=gzip_total,
                            pinned_exception_source=exc_source,
                            artifact_raw_digests={
                                k: {
                                    "raw_sha256": d.raw_sha256,
                                    "raw_size_bytes": d.raw_size_bytes,
                                }
                                for k, d in sorted(descriptors.items())
                            },
                        )
                    )
                except Exception as err:
                    records.append(
                        LocalPreparedCandidateRecord(
                            locator=locator,
                            valid=False,
                            run_id=preview_run_id or cand_dir.name,
                            season=preview_season,
                            active_week=None,
                            bundle_id=None,
                            bundle_sha256=None,
                            projection_set=None,
                            code_sha=None,
                            revision_manifest_sha256=None,
                            run_manifest_sha256=None,
                            verification_sha256=None,
                            projection_payload_sha256=None,
                            projection_checks_sha256=None,
                            scientific_content_sha256=None,
                            artifact_count=0,
                            raw_size_bytes=0,
                            measured_gzip_bytes=None,
                            pinned_exception_source=exc_source,
                            artifact_raw_digests={},
                            failure_type=type(err).__name__,
                            failure_reason=_sanitize_error_text(str(err)),
                        )
                    )
    return tuple(records)


def _normalize_exported_release_row(
    row: Mapping[str, Any],
    *,
    environment: str,
    source_label: str,
    export_kind: str,
) -> dict[str, Any]:
    rel_id = str(row["release_id"])
    checks_raw = row.get("projection_checks")
    checks: Mapping[str, Any] | None
    if isinstance(checks_raw, str):
        try:
            parsed = json.loads(checks_raw)
            checks = parsed if isinstance(parsed, Mapping) else None
        except json.JSONDecodeError:
            checks = None
    elif isinstance(checks_raw, Mapping):
        checks = checks_raw
    else:
        checks = None

    return {
        "release_id": rel_id,
        "run_id": _run_id_from_release_id(rel_id, environment),
        "environment": environment,
        "season": int(row["season"]),
        "active_week": int(row["active_week"]),
        "status": str(row.get("status", "")),
        "projection_set": _safe_recognized_projection_set(checks),
        "model_manifest_sha256": str(row.get("model_manifest_sha256", "")),
        "revision_manifest_sha256": str(row.get("revision_manifest_sha256", "")),
        "workflow_version": str(row.get("workflow_version", "")),
        "grading_policy_sha256": str(row.get("grading_policy_sha256", "")),
        "code_sha": str(row.get("code_sha", "")),
        "config_sha": str(row.get("config_sha", "")),
        "run_manifest_sha256": str(row.get("run_manifest_sha256", "")),
        "verification_sha256": str(row.get("verification_sha256", "")),
        "projection_checks_sha256": _safe_checks_sha256(checks),
        "created_at": _iso_or_none(row.get("created_at")),
        "activated_at": _iso_or_none(row.get("activated_at")),
        "source_label": source_label,
        "export_kind": export_kind,
    }


def collect_prune_export_inventory(
    repo_root: Path,
    *,
    json_export_rel_paths: Sequence[str] = DEFAULT_COMMITTED_PRUNE_JSON_EXPORTS,
    csv_export_rel_dir: str = DEFAULT_CSV_PRUNE_EXPORT_REL_DIR,
    season: int = 2026,
) -> dict[str, Any]:
    """Read committed JSON prune exports and local CSV prune exports (strictly read-only)."""
    exported_releases: list[dict[str, Any]] = []
    exported_history: list[dict[str, Any]] = []
    json_sources: list[dict[str, Any]] = []

    for rel_path in json_export_rel_paths:
        full_path = repo_root / rel_path
        if not full_path.is_file():
            json_sources.append({"path": rel_path, "present": False})
            continue
        raw_bytes = full_path.read_bytes()
        doc = json.loads(raw_bytes.decode("utf-8"))
        file_sha = sha256_hex(raw_bytes)
        file_releases_count = 0

        if "season_releases" in doc and "environment" in doc:
            env = str(doc["environment"])
            for r in doc["season_releases"]:
                if int(r["season"]) == season:
                    exported_releases.append(
                        _normalize_exported_release_row(
                            r,
                            environment=env,
                            source_label=rel_path,
                            export_kind="json_metadata_only",
                        )
                    )
                    file_releases_count += 1
            for h in doc.get("season_release_history", []):
                if int(h.get("season", season)) == season:
                    exported_history.append({**h, "source_label": rel_path})
        else:
            for env in ("production", "preview"):
                sec = doc.get(env)
                if not isinstance(sec, Mapping):
                    continue
                for r in sec.get("season_releases", []):
                    if int(r["season"]) == season:
                        exported_releases.append(
                            _normalize_exported_release_row(
                                r,
                                environment=env,
                                source_label=rel_path,
                                export_kind="json_metadata_only",
                            )
                        )
                        file_releases_count += 1
                for h in sec.get("season_release_history", []):
                    if int(h.get("season", season)) == season:
                        exported_history.append({**h, "source_label": rel_path})

        json_sources.append(
            {
                "path": rel_path,
                "present": True,
                "sha256": file_sha,
                "size_bytes": len(raw_bytes),
                "releases_count": file_releases_count,
            }
        )

    csv_export_summary: dict[str, Any] = {
        "path": csv_export_rel_dir,
        "present": False,
        "environments": {},
    }
    csv_root = repo_root / csv_export_rel_dir
    if csv_root.is_dir() and not csv_root.is_symlink():
        csv_export_summary["present"] = True
        for env in ("preview", "production"):
            env_dir = csv_root / env
            if not env_dir.is_dir() or env_dir.is_symlink():
                continue
            files_meta: list[dict[str, Any]] = []
            env_total_bytes = 0
            for csv_file in sorted(env_dir.glob("*.csv")):
                if csv_file.is_symlink():
                    continue
                f_sha, f_size, row_count = _sha256_file_and_lines(csv_file)
                env_total_bytes += f_size
                files_meta.append(
                    {
                        "filename": csv_file.name,
                        "size_bytes": f_size,
                        "data_rows": row_count,
                        "sha256": f_sha,
                    }
                )
            rel_csv = env_dir / "season_releases.csv"
            csv_release_ids: list[str] = []
            if rel_csv.is_file() and not rel_csv.is_symlink():
                with rel_csv.open("r", encoding="utf-8", newline="") as fh:
                    for row in csv.DictReader(fh):
                        if int(row.get("season", 0)) == season:
                            norm = _normalize_exported_release_row(
                                row,
                                environment=env,
                                source_label=f"{csv_export_rel_dir}/{env}/season_releases.csv",
                                export_kind="csv_full_serving_rows",
                            )
                            exported_releases.append(norm)
                            csv_release_ids.append(norm["release_id"])
            hist_csv = env_dir / "season_release_history.csv"
            if hist_csv.is_file() and not hist_csv.is_symlink():
                with hist_csv.open("r", encoding="utf-8", newline="") as fh:
                    for row in csv.DictReader(fh):
                        if int(row.get("season", 0)) == season:
                            exported_history.append(
                                {
                                    **row,
                                    "source_label": f"{csv_export_rel_dir}/{env}/season_release_history.csv",
                                }
                            )
            csv_export_summary["environments"][env] = {
                "files_count": len(files_meta),
                "total_bytes": env_total_bytes,
                "release_ids": sorted(csv_release_ids),
                "files": files_meta,
            }

    return {
        "json_sources": json_sources,
        "csv_export": csv_export_summary,
        "exported_releases": exported_releases,
        "exported_history": exported_history,
    }


def collect_r2_archive_inventory(
    reader: ArchiveStoreReader,
    *,
    lake_bucket_probes: Sequence[tuple[str, Any, str]] = (),
) -> dict[str, Any]:
    """Inspect canonical R2 archive state (strictly read-only; refuses writers)."""
    if isinstance(reader, ArchiveStoreWriter):
        raise ArchiveValidationError(
            "collect_r2_archive_inventory requires a strict read-only ArchiveStoreReader"
        )
    result: dict[str, Any] = {
        "reader_type": type(reader).__name__,
        "canonical_prefix_empty": None,
        "orphan_report": None,
        "bucket_top_prefixes": [],
        "lake_probes": [],
    }
    if isinstance(reader, R2ArchiveStoreReader):
        is_empty = reader.is_namespace_empty()
        result["bucket"] = reader.config.bucket
        result["prefix"] = reader.config.prefix
        result["mode"] = reader.config.mode
        result["canonical_prefix_empty"] = is_empty
        if not is_empty:
            result["orphan_report"] = audit_archive_orphans(reader).to_dict()
        # List top-level prefixes on the archive bucket (e.g. archives/, rehearsal/)
        with contextlib.suppress(Exception):
            resp = reader._client.list_objects_v2(
                Bucket=reader.config.bucket, Delimiter="/", MaxKeys=50
            )
            result["bucket_top_prefixes"] = sorted(
                str(cp["Prefix"])
                for cp in resp.get("CommonPrefixes", [])
                if "Prefix" in cp
            )
        result["reader_metrics"] = reader.metrics.snapshot()

    for label, client, bucket_name in lake_bucket_probes:
        probe_out: dict[str, Any] = {
            "label": label,
            "bucket": bucket_name,
            "prepared_prefixes_found": [],
        }
        for pfx in ("season-runs/", "season/", "prepared/", "artifacts/season/"):
            with contextlib.suppress(Exception):
                resp = client.list_objects_v2(Bucket=bucket_name, Prefix=pfx, MaxKeys=5)
                count = int(resp.get("KeyCount", len(resp.get("Contents", []))))
                if count > 0:
                    probe_out["prepared_prefixes_found"].append(
                        {"prefix": pfx, "sample_count": count}
                    )
        result["lake_probes"].append(probe_out)
    return result


@dataclass(frozen=True, slots=True)
class HistoricalInventoryReport:
    """Sanitized, secret-free, local-path-free N1d Phase 1 historical 2026 inventory report."""

    schema_version: str
    season: int
    generated_at_utc: str
    neon_branches: dict[str, dict[str, Any]]
    prune_exports: dict[str, Any]
    r2_archive: dict[str, Any]
    local_prepared_candidates: tuple[dict[str, Any], ...]
    runs: tuple[dict[str, Any], ...]
    summary_by_class: dict[str, int]
    eligible_backfill_run_ids: tuple[str, ...]
    neon_prune_blocked_release_ids: tuple[str, ...]
    storage_estimate: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "season": self.season,
            "generated_at_utc": self.generated_at_utc,
            "summary_by_class": dict(sorted(self.summary_by_class.items())),
            "eligible_backfill_run_ids": list(self.eligible_backfill_run_ids),
            "neon_prune_blocked_release_ids": list(self.neon_prune_blocked_release_ids),
            "storage_estimate": dict(self.storage_estimate),
            "neon_branches": dict(self.neon_branches),
            "prune_exports": {
                "json_sources": self.prune_exports["json_sources"],
                "csv_export": self.prune_exports["csv_export"],
                "exported_releases_count": len(self.prune_exports["exported_releases"]),
                "exported_history_count": len(self.prune_exports["exported_history"]),
            },
            "r2_archive": dict(self.r2_archive),
            "local_prepared_candidates_count": len(self.local_prepared_candidates),
            "local_prepared_candidates": list(self.local_prepared_candidates),
            "runs_count": len(self.runs),
            "runs": list(self.runs),
        }


def build_2026_release_inventory(
    *,
    neon_inventories: Mapping[str, NeonBranchInventory],
    prune_exports: Mapping[str, Any],
    local_candidates: Sequence[LocalPreparedCandidateRecord],
    r2_archive: Mapping[str, Any],
    season: int = 2026,
) -> HistoricalInventoryReport:
    """Reconcile all read-only sources and deterministically classify every 2026 release."""
    # Group evidence by run_id
    live_by_run: dict[str, dict[str, dict[str, Any]]] = {}
    for env, branch in neon_inventories.items():
        for rel in branch.releases:
            live_by_run.setdefault(rel["run_id"], {})[env] = rel

    pruned_by_run: dict[str, list[dict[str, Any]]] = {}
    for exp in prune_exports.get("exported_releases", []):
        pruned_by_run.setdefault(exp["run_id"], []).append(exp)

    local_by_run: dict[str, list[LocalPreparedCandidateRecord]] = {}
    for cand in local_candidates:
        if cand.run_id:
            local_by_run.setdefault(cand.run_id, []).append(cand)

    all_run_ids = sorted(set(live_by_run) | set(pruned_by_run) | set(local_by_run))

    classified_runs: list[dict[str, Any]] = []
    class_counts: dict[str, int] = {cls.value: 0 for cls in ReleaseInventoryClass}
    eligible_run_ids: list[str] = []
    prune_blocked_release_ids: list[str] = []

    # Track unique artifacts across eligible bundles for dedup storage math
    eligible_unique_raw_digests: dict[str, int] = {}
    eligible_total_raw_bytes = 0
    eligible_total_artifact_slots = 0
    eligible_measured_gzip_bytes = 0
    eligible_all_gzip_measured = True

    for run_id in all_run_ids:
        live_envs = live_by_run.get(run_id, {})
        pruned_recs = pruned_by_run.get(run_id, [])
        locals_for_run = local_by_run.get(run_id, [])

        valid_locals = [c for c in locals_for_run if c.valid]
        invalid_locals = [c for c in locals_for_run if not c.valid]

        # Build authoritative reference digests from live Neon (first) or prune exports
        ref_records: list[dict[str, Any]] = [
            *live_envs.values(),
            *pruned_recs,
        ]
        envs_observed = sorted(
            set(live_envs) | {str(r["environment"]) for r in pruned_recs}
        )
        release_ids_by_env: dict[str, str] = {}
        for env, r in live_envs.items():
            release_ids_by_env[env] = str(r["release_id"])
        for r in pruned_recs:
            release_ids_by_env.setdefault(str(r["environment"]), str(r["release_id"]))

        # Select primary valid local candidate (if any) and verify exact digest match to Neon/export
        chosen_local: LocalPreparedCandidateRecord | None = (
            valid_locals[0] if valid_locals else None
        )
        digest_mismatches: list[str] = []
        if chosen_local is not None and ref_records:
            for ref in ref_records:
                env_tag = f"{ref['environment']}:{ref['release_id']}"
                if (
                    ref.get("run_manifest_sha256")
                    and ref["run_manifest_sha256"] != chosen_local.run_manifest_sha256
                ):
                    digest_mismatches.append(f"{env_tag}:run_manifest_sha256")
                if (
                    ref.get("verification_sha256")
                    and ref["verification_sha256"] != chosen_local.verification_sha256
                ):
                    digest_mismatches.append(f"{env_tag}:verification_sha256")
                if (
                    ref.get("projection_checks_sha256")
                    and ref["projection_checks_sha256"]
                    != chosen_local.projection_checks_sha256
                ):
                    digest_mismatches.append(f"{env_tag}:projection_checks_sha256")

        has_live = bool(live_envs)
        has_pruned = bool(pruned_recs)
        has_csv_export = any(
            r.get("export_kind") == "csv_full_serving_rows" for r in pruned_recs
        )

        missing_evidence: list[str] = []
        if chosen_local is not None and not digest_mismatches:
            if has_live:
                cls = ReleaseInventoryClass.COMPLETE_PREPARED_NEON_RETAINED
            elif has_pruned:
                cls = ReleaseInventoryClass.COMPLETE_PREPARED_PREVIOUSLY_PRUNED
            else:
                cls = ReleaseInventoryClass.COMPLETE_PREPARED_UNRELEASED_LOCAL
        elif invalid_locals or digest_mismatches:
            cls = ReleaseInventoryClass.PARTIAL_OR_INVALID_LOCAL_PREPARED
            for inv in invalid_locals:
                missing_evidence.append(
                    f"invalid_local({inv.locator}): {inv.failure_type}: {inv.failure_reason}"
                )
            for mm in digest_mismatches:
                missing_evidence.append(f"digest_mismatch({mm})")
        elif has_live:
            cls = ReleaseInventoryClass.NEON_ONLY_MISSING_PREPARED
            missing_evidence.append(
                "no complete 18/19-file local prepared directory (original run-manifest.json, "
                "verification.json, correction-report.json, and 12 Parquet frames unavailable)"
            )
        elif has_csv_export:
            cls = ReleaseInventoryClass.PRUNED_WITH_CSV_ROW_EXPORT
            missing_evidence.append(
                "serving-table CSV export only (original prepared Parquets, control manifests, "
                "and raw serving-projections.json unavailable)"
            )
        else:
            cls = ReleaseInventoryClass.PRUNED_METADATA_ONLY_IRRECOVERABLE
            missing_evidence.append(
                "metadata-only prune export (all 18/19 prepared artifacts and serving rows pruned)"
            )

        eligible = cls in ELIGIBLE_BACKFILL_CLASSES
        neon_prune_blocked = has_live and not eligible
        if neon_prune_blocked:
            for rel in live_envs.values():
                prune_blocked_release_ids.append(str(rel["release_id"]))

        if eligible and chosen_local is not None:
            eligible_run_ids.append(run_id)
            eligible_total_raw_bytes += chosen_local.raw_size_bytes
            eligible_total_artifact_slots += chosen_local.artifact_count
            for meta in chosen_local.artifact_raw_digests.values():
                eligible_unique_raw_digests[meta["raw_sha256"]] = int(
                    meta["raw_size_bytes"]
                )
            if chosen_local.measured_gzip_bytes is not None:
                eligible_measured_gzip_bytes += chosen_local.measured_gzip_bytes
            else:
                eligible_all_gzip_measured = False

        class_counts[cls.value] += 1

        # Determine active_week, projection_set, code_sha from best available authoritative source
        best_meta = (
            next(iter(live_envs.values()))
            if live_envs
            else (pruned_recs[0] if pruned_recs else None)
        )
        active_week = (
            chosen_local.active_week
            if chosen_local is not None
            else (int(best_meta["active_week"]) if best_meta is not None else None)
        )
        projection_set = (
            chosen_local.projection_set
            if chosen_local is not None
            else (best_meta.get("projection_set") if best_meta is not None else None)
        )
        code_sha = (
            chosen_local.code_sha
            if chosen_local is not None
            else (best_meta.get("code_sha") if best_meta is not None else None)
        )

        classified_runs.append(
            {
                "run_id": run_id,
                "season": season,
                "active_week": active_week,
                "projection_set": projection_set,
                "code_sha": code_sha,
                "classification": cls.value,
                "eligible_for_canonical_backfill": eligible,
                "neon_prune_blocked": neon_prune_blocked,
                "environments_observed": envs_observed,
                "live_neon_environments": sorted(live_envs),
                "release_ids_by_environment": dict(sorted(release_ids_by_env.items())),
                "live_neon_statuses": {
                    env: str(r["status"]) for env, r in sorted(live_envs.items())
                },
                "prune_export_sources": sorted(
                    {str(r["source_label"]) for r in pruned_recs}
                ),
                "local_prepared_locator": (
                    chosen_local.locator if chosen_local is not None else None
                ),
                "bundle_id": (
                    chosen_local.bundle_id if chosen_local is not None else None
                ),
                "run_manifest_sha256": (
                    chosen_local.run_manifest_sha256
                    if chosen_local is not None
                    else (
                        best_meta.get("run_manifest_sha256")
                        if best_meta is not None
                        else None
                    )
                ),
                "verification_sha256": (
                    chosen_local.verification_sha256
                    if chosen_local is not None
                    else (
                        best_meta.get("verification_sha256")
                        if best_meta is not None
                        else None
                    )
                ),
                "projection_payload_sha256": (
                    chosen_local.projection_payload_sha256
                    if chosen_local is not None
                    else None
                ),
                "projection_checks_sha256": (
                    chosen_local.projection_checks_sha256
                    if chosen_local is not None
                    else (
                        best_meta.get("projection_checks_sha256")
                        if best_meta is not None
                        else None
                    )
                ),
                "pinned_exception_source": (
                    chosen_local.pinned_exception_source
                    if chosen_local is not None
                    else None
                ),
                "raw_size_bytes": (
                    chosen_local.raw_size_bytes if chosen_local is not None else None
                ),
                "measured_gzip_bytes": (
                    chosen_local.measured_gzip_bytes
                    if chosen_local is not None
                    else None
                ),
                "missing_evidence": missing_evidence,
            }
        )

    unique_raw_bytes = sum(eligible_unique_raw_digests.values())
    dedup_ratio = (
        round(unique_raw_bytes / eligible_total_raw_bytes, 4)
        if eligible_total_raw_bytes > 0
        else 1.0
    )
    est_dedup_gzip_bytes = (
        int(round(eligible_measured_gzip_bytes * dedup_ratio))
        if (eligible_all_gzip_measured and eligible_measured_gzip_bytes > 0)
        else int(round(unique_raw_bytes * 0.22))
    )

    storage_estimate = {
        "eligible_bundles_count": len(eligible_run_ids),
        "eligible_total_artifact_slots": eligible_total_artifact_slots,
        "eligible_unique_artifacts_count": len(eligible_unique_raw_digests),
        "eligible_reused_artifact_slots": max(
            0, eligible_total_artifact_slots - len(eligible_unique_raw_digests)
        ),
        "eligible_total_raw_bytes": eligible_total_raw_bytes,
        "eligible_unique_raw_bytes": unique_raw_bytes,
        "raw_dedup_factor": dedup_ratio,
        "eligible_measured_gzip_bytes": (
            eligible_measured_gzip_bytes if eligible_all_gzip_measured else None
        ),
        "estimated_stored_r2_bytes": est_dedup_gzip_bytes,
        "estimated_stored_r2_mb": round(est_dedup_gzip_bytes / (1024 * 1024), 2),
        "projected_2027_season_releases": 38,
        "projected_2027_season_stored_gb_range": [0.35, 0.75],
    }

    return HistoricalInventoryReport(
        schema_version=HISTORICAL_INVENTORY_SCHEMA_VERSION,
        season=season,
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        neon_branches={
            env: inv.to_dict() for env, inv in sorted(neon_inventories.items())
        },
        prune_exports=dict(prune_exports),
        r2_archive=dict(r2_archive),
        local_prepared_candidates=tuple(c.to_dict() for c in local_candidates),
        runs=tuple(classified_runs),
        summary_by_class=class_counts,
        eligible_backfill_run_ids=tuple(sorted(eligible_run_ids)),
        neon_prune_blocked_release_ids=tuple(sorted(prune_blocked_release_ids)),
        storage_estimate=storage_estimate,
    )


def assert_sanitized_inventory_json(
    raw_json: str,
    *,
    forbidden_secrets: Sequence[str] = (),
) -> None:
    """Fail closed if serialized inventory output contains local paths, DB URLs, or secrets."""
    for bad in (
        "/Users/",
        "/Volumes/",
        "/var/folders/",
        "postgresql://",
        "postgres://",
        "r2.cloudflarestorage.com",
    ):
        if bad in raw_json:
            raise ArchiveValidationError(
                f"inventory output contains forbidden sensitive/path substring: {bad!r}"
            )
    for secret in forbidden_secrets:
        if secret and len(secret) >= 6 and secret in raw_json:
            raise ArchiveValidationError(
                "inventory output leaked a configured secret value"
            )
