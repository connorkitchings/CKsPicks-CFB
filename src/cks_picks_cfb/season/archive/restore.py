"""Isolated disposable PostgreSQL restoration and serving-state equivalence engine (N1c).

Design invariants
-----------------
1. Strict read-only archive separation: refuses any ``ArchiveStoreWriter`` handle
   (``LocalArchiveStore`` or ``R2ArchiveStoreWriter``); accepts only strict
   ``ArchiveStoreReader`` instances (``R2ArchiveStoreReader`` or ``ReadOnlyArchiveStore``).
2. Pre-database full-bundle verification: verifies and extracts all 18/19 bundle
   artifacts (every Parquet frame, JSON manifest, serving projections, and optional
   pinned score exceptions) into a private ``0o700`` scratch directory before touching
   PostgreSQL.
3. Air-gapped disposable PostgreSQL only: delegates exclusively to ``DisposablePgCluster``
   (zero TCP sockets, private ``0o700`` Unix socket, stripped ``PG*`` / ``*DATABASE_URL*``).
4. Canonical release logic only: stages, activates, rolls back, and reads back using
   ``cks_picks_cfb.season.release`` (``stage_release``, ``activate_release``,
   ``rollback_release``, ``verify_release_readback``) with zero duplicate SQL staging.
5. Static ``ArchiveManifest.capabilities`` remain unchanged (``N1A_CAPABILITIES``);
   PostgreSQL restoration and serving-state equivalence are reported exclusively in
   ``ArchiveRestoreReport`` receipts.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from psycopg import sql

from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive.builder import (
    bind_release_to_bundle,
    create_prepared_archive,
    inspect_local_prepared_candidate,
)
from cks_picks_cfb.season.archive.contracts import (
    SUPPORTED_ENVIRONMENTS,
    ArchiveManifest,
    ArchiveResourceLimits,
    ReleaseBindingRecord,
    TrustedArchiveAnchor,
    TrustStatus,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveConflictError,
    ArchiveIntegrityError,
    ArchiveRestoreClusterError,
    ArchiveRestoreEquivalenceError,
    ArchiveRestoreSchemaError,
    ArchiveRestoreStageError,
    ArchiveValidationError,
    UntrustedArchiveError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    open_nofollow_dir,
    read_regular_file_bytes_nofollow,
)
from cks_picks_cfb.season.archive.identity import (
    compute_release_id,
    sha256_hex,
    strict_json_object_loads,
)
from cks_picks_cfb.season.archive.pg_disposable import (
    DISPOSABLE_OWNER_ROLE,
    DISPOSABLE_PIPELINE_ROLES,
    DISPOSABLE_WEB_ROLE,
    DisposablePgCluster,
)
from cks_picks_cfb.season.archive.r2_store import (
    ArchiveOrphanReport,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    R2TransportMetrics,
    S3ArchiveClient,
    audit_archive_orphans,
    create_hermetic_r2_client,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.rehearsal import build_local_candidate_anchor
from cks_picks_cfb.season.archive.store import ArchiveStoreReader, ArchiveStoreWriter
from cks_picks_cfb.season.archive.verifier import (
    extract_archive_bundle,
    resolve_release_binding,
    resolve_run_bundle,
)
from cks_picks_cfb.season.projection_common import (
    PROJECTION_SETS,
    epa_source,
)

RESTORE_REPORT_SCHEMA_VERSION = "season_archive_pg_restore_v1"
RESTORE_REHEARSAL_RECEIPT_SCHEMA_VERSION = "r2_pg_restore_rehearsal_receipt_v1"
DISPOSABLE_POLICY_DECISION_REF = "disposable_pg_restore_rehearsal_only"
DISPOSABLE_ROLLBACK_DECISION_REF = "disposable_pg_rollback_rehearsal"


class RestoredCapability(StrEnum):
    """Runtime capabilities proven by disposable PostgreSQL restoration (never in static manifests)."""

    DISPOSABLE_PG_RESTORATION_VERIFIED = "DISPOSABLE_PG_RESTORATION_VERIFIED"
    SERVING_STATE_READBACK_EQUIVALENT = "SERVING_STATE_READBACK_EQUIVALENT"


N1C_CAPABILITIES: tuple[RestoredCapability, ...] = (
    RestoredCapability.DISPOSABLE_PG_RESTORATION_VERIFIED,
    RestoredCapability.SERVING_STATE_READBACK_EQUIVALENT,
)

MANDATORY_RESTORE_SCENARIO_A_CHECKS: tuple[str, ...] = (
    "n1b_resume_v2_19file_binding_restore",
    "n1b_core_v1_18file_restore",
    "cluster_teardown_verified",
)

MANDATORY_RESTORE_SCENARIO_B_CHECKS: tuple[str, ...] = (
    "cold_start_prefix_empty",
    "readonly_positive_read_list",
    "era_core_v1_preview_restore",
    "era_charts_v1_preview_restore",
    "era_charts_v2_pre_0029_preview_restore",
    "era_charts_v2_post_0029_preview_restore",
    "era_charts_v3_preview_restore",
    "era_resume_v1_pre_0029_preview_restore",
    "era_resume_v1_post_0029_preview_restore",
    "era_resume_v2_19file_preview_stage_only",
    "era_resume_v2_19file_preview_activated_binding",
    "era_resume_v2_19file_production_activated_with_preview_proof",
    "multi_era_upgrade_and_owner_rollback_roundtrip",
    "cluster_teardown_verified",
)

# Canonical chart-set registry (mirrors contracts/projection_sets.json and web/src/lib/season-release-query.ts).
_PROJECTION_REGISTRY_PATH = (
    Path(__file__).resolve().parents[4] / "contracts" / "projection_sets.json"
)
_PROJECTION_REGISTRY = json.loads(_PROJECTION_REGISTRY_PATH.read_text(encoding="utf-8"))
EXPECTED_CHART_SET_BY_PROJECTION_SET: dict[str, str | None] = {
    name: entry["chart_set"] for name, entry in _PROJECTION_REGISTRY["sets"].items()
}
_CHART_SET_PROJECTIONS: dict[str, tuple[str, ...]] = {
    "charts_v1": (
        "season_release_team_season_roster",
        "season_release_team_game_stats",
        "season_release_team_adjusted_epa",
    ),
    "charts_v2": (
        "season_release_team_season_roster",
        "season_release_team_game_stats",
        "season_release_team_adjusted_epa",
        "season_release_team_game_yardage",
    ),
    "charts_v3": (
        "season_release_team_season_roster",
        "season_release_team_game_stats",
        "season_release_team_game_yardage",
        "season_release_team_game_epa",
        "season_release_team_epa_snapshots",
    ),
}
_CORE_RELEASE_PROJECTIONS: tuple[str, ...] = tuple(
    f"season_release_{t}" for t in PROJECTION_SETS["core_v1"]
)
_PREDICTION_RUN_AUDIT_STAMPS: frozenset[str] = frozenset(
    {"state", "published_at", "frozen_at", "scored_at", "created_at"}
)


@dataclass(frozen=True, slots=True)
class ServingEquivalenceSummary:
    """Verified PostgreSQL serving-state equivalence read back as ``cks_web_reader``."""

    release_id: str
    environment: str
    season: int
    active_week: int
    status: str
    projection_set: str
    expected_chart_set: str | None
    resolved_chart_set: str | None
    epa_source: str
    readback_sha256: str
    projection_checks_sha256_match: bool
    logical_uris_verified: bool
    table_row_counts: dict[str, int]
    unpopulated_schema_tables_zero_verified: bool
    prediction_runs_verified_count: int
    web_context_verified: bool
    role_privilege_checks_passed: bool
    immutability_trigger_checks_passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "release_id": self.release_id,
            "environment": self.environment,
            "season": self.season,
            "active_week": self.active_week,
            "status": self.status,
            "projection_set": self.projection_set,
            "expected_chart_set": self.expected_chart_set,
            "resolved_chart_set": self.resolved_chart_set,
            "epa_source": self.epa_source,
            "readback_sha256": self.readback_sha256,
            "projection_checks_sha256_match": self.projection_checks_sha256_match,
            "logical_uris_verified": self.logical_uris_verified,
            "table_row_counts": dict(sorted(self.table_row_counts.items())),
            "unpopulated_schema_tables_zero_verified": self.unpopulated_schema_tables_zero_verified,
            "prediction_runs_verified_count": self.prediction_runs_verified_count,
            "web_context_verified": self.web_context_verified,
            "role_privilege_checks_passed": self.role_privilege_checks_passed,
            "immutability_trigger_checks_passed": self.immutability_trigger_checks_passed,
        }


@dataclass(frozen=True, slots=True)
class ArchiveRestoreReport:
    """Sanitized, secret-free, local-path-free receipt of one disposable PG restoration."""

    schema_version: str
    bundle_id: str
    archive_manifest_sha256: str
    run_id: str
    release_id: str
    environment: str
    season: int
    active_week: int
    projection_set: str
    trust_status: str
    content_authenticated: bool
    manifest_representation_authenticated: bool
    resolved_via: str
    binding_verified: bool
    stage_only: bool
    synthetic_disposable_policy_installed: bool
    preview_proof_verified: bool
    schema_migrations_count: int
    latest_migration_version: str
    triggers_verified_count: int
    equivalence: ServingEquivalenceSummary
    cluster_cleaned_up: bool
    durations_ms: dict[str, float]
    peak_temp_staging_bytes: int
    capabilities_proven: tuple[str, ...]
    capabilities_not_proven: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "bundle_id": self.bundle_id,
            "archive_manifest_sha256": self.archive_manifest_sha256,
            "run_id": self.run_id,
            "release_id": self.release_id,
            "environment": self.environment,
            "season": self.season,
            "active_week": self.active_week,
            "projection_set": self.projection_set,
            "trust_status": self.trust_status,
            "content_authenticated": self.content_authenticated,
            "manifest_representation_authenticated": self.manifest_representation_authenticated,
            "resolved_via": self.resolved_via,
            "binding_verified": self.binding_verified,
            "stage_only": self.stage_only,
            "synthetic_disposable_policy_installed": self.synthetic_disposable_policy_installed,
            "preview_proof_verified": self.preview_proof_verified,
            "schema_migrations_count": self.schema_migrations_count,
            "latest_migration_version": self.latest_migration_version,
            "triggers_verified_count": self.triggers_verified_count,
            "equivalence": self.equivalence.to_dict(),
            "cluster_cleaned_up": self.cluster_cleaned_up,
            "durations_ms": dict(self.durations_ms),
            "peak_temp_staging_bytes": self.peak_temp_staging_bytes,
            "capabilities_proven": list(self.capabilities_proven),
            "capabilities_not_proven": list(self.capabilities_not_proven),
        }


@dataclass(frozen=True, slots=True)
class MultiReleaseLifecycleReport:
    """Verified multi-era upgrade and owner rollback round-trip in disposable PostgreSQL."""

    environment: str
    season: int
    transitions: tuple[dict[str, Any], ...]
    history_actions: tuple[str, ...]
    final_active_release_id: str
    cluster_cleaned_up: bool
    durations_ms: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "environment": self.environment,
            "season": self.season,
            "transitions": list(self.transitions),
            "history_actions": list(self.history_actions),
            "final_active_release_id": self.final_active_release_id,
            "cluster_cleaned_up": self.cluster_cleaned_up,
            "durations_ms": dict(self.durations_ms),
        }


@dataclass(frozen=True, slots=True)
class RestoreRehearsalReceipt:
    """Sanitized operational receipt for N1c synthetic R2-to-disposable-PG rehearsal."""

    schema_version: str
    overall_passed: bool
    mandatory_checks_complete: bool
    missing_mandatory_checks: tuple[str, ...]
    bucket: str
    n1b_existing_prefix: str | None
    n1c_rehearsal_prefix: str | None
    started_at_utc: str
    completed_at_utc: str
    checks: dict[str, dict[str, Any]]
    reader_metrics: dict[str, Any]
    writer_metrics: dict[str, Any] | None
    orphan_report: dict[str, Any] | None
    durations_ms: dict[str, float]
    peak_temp_staging_bytes: dict[str, int]
    capabilities_proven: tuple[str, ...]
    capabilities_not_proven: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "overall_passed": self.overall_passed,
            "mandatory_checks_complete": self.mandatory_checks_complete,
            "missing_mandatory_checks": list(self.missing_mandatory_checks),
            "bucket": self.bucket,
            "n1b_existing_prefix": self.n1b_existing_prefix,
            "n1c_rehearsal_prefix": self.n1c_rehearsal_prefix,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "checks": self.checks,
            "reader_metrics": self.reader_metrics,
            "writer_metrics": self.writer_metrics,
            "orphan_report": self.orphan_report,
            "durations_ms": dict(self.durations_ms),
            "peak_temp_staging_bytes": dict(self.peak_temp_staging_bytes),
            "capabilities_proven": list(self.capabilities_proven),
            "capabilities_not_proven": list(self.capabilities_not_proven),
        }


@dataclass(frozen=True, slots=True)
class _ExtractedStagingBundle:
    bundle_id: str
    archive_manifest_sha256: str
    run_id: str
    season: int
    active_week: int
    projection_set: str
    projection_checks_sha256: str
    trust_status: TrustStatus
    content_authenticated: bool
    manifest_representation_authenticated: bool
    resolved_via: str
    binding: ReleaseBindingRecord | None
    manifest_raw: bytes
    verification_raw: bytes
    projection_raw: bytes
    revision_raw: bytes
    manifest_doc: dict[str, Any]
    verification_doc: dict[str, Any]
    projection_doc: dict[str, Any]


def _assert_strict_readonly_reader(reader: ArchiveStoreReader) -> None:
    if isinstance(reader, ArchiveStoreWriter):
        raise ArchiveValidationError(
            "disposable PostgreSQL restoration requires a strict read-only ArchiveStoreReader "
            "(R2ArchiveStoreReader or ReadOnlyArchiveStore), not an ArchiveStoreWriter"
        )


def _install_disposable_policy(
    cluster: DisposablePgCluster,
    dbname: str,
    *,
    environment: str,
    manifest_doc: Mapping[str, Any],
) -> None:
    """Install a candidate-scoped policy strictly inside the disposable cluster DB."""
    with cluster.connect(dbname, user=DISPOSABLE_OWNER_ROLE) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO season_release_policies ("
                "environment, season, model_manifest_sha256, workflow_version, "
                "grading_policy_sha256, enabled, decision_ref"
                ") VALUES (%s, %s, %s, %s, %s, TRUE, %s) "
                "ON CONFLICT (environment, season) DO UPDATE SET "
                "model_manifest_sha256 = EXCLUDED.model_manifest_sha256, "
                "workflow_version = EXCLUDED.workflow_version, "
                "grading_policy_sha256 = EXCLUDED.grading_policy_sha256, "
                "enabled = TRUE, "
                "decision_ref = EXCLUDED.decision_ref",
                (
                    environment,
                    int(manifest_doc["season"]),
                    str(manifest_doc["model_manifest_sha256"]),
                    str(manifest_doc["workflow_version"]),
                    str(manifest_doc["grading_policy_sha256"]),
                    DISPOSABLE_POLICY_DECISION_REF,
                ),
            )
        conn.commit()


def _extract_verified_staging_bundle(
    reader: ArchiveStoreReader,
    *,
    environment: str,
    bundle_id: str | None = None,
    season: int | None = None,
    run_id: str | None = None,
    release_id: str | None = None,
    anchor: TrustedArchiveAnchor | None = None,
    allow_unanchored: bool = False,
) -> _ExtractedStagingBundle:
    _assert_strict_readonly_reader(reader)
    if environment not in SUPPORTED_ENVIRONMENTS:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")

    locators_specified = sum(
        (
            bundle_id is not None,
            season is not None or run_id is not None,
            release_id is not None,
        )
    )
    if locators_specified != 1:
        raise ArchiveValidationError(
            "supply exactly one target locator: bundle_id, (season, run_id), or release_id"
        )
    if (season is None) != (run_id is None):
        raise ArchiveValidationError("season and run_id must be supplied together")

    if anchor is None and not allow_unanchored:
        raise UntrustedArchiveError(
            "disposable PostgreSQL restoration requires a TrustedArchiveAnchor "
            "(pass allow_unanchored=True only for explicit diagnostic inspection)"
        )
    if anchor is not None:
        anchor.validate_well_formed()

    binding: ReleaseBindingRecord | None = None
    if release_id is not None:
        binding = resolve_release_binding(
            reader, environment, release_id, anchor=anchor
        )
        resolved_bundle_id = binding.bundle_id
        resolved_via = "release_binding"
    elif run_id is not None:
        assert season is not None
        resolved_bundle_id = resolve_run_bundle(reader, season, run_id, anchor=anchor)
        resolved_via = "run_id"
    else:
        assert bundle_id is not None
        resolved_bundle_id = bundle_id
        resolved_via = "bundle_id"

    extract_parent = Path(tempfile.mkdtemp(prefix="cfb-archive-restore-"))
    os.chmod(extract_parent, 0o700)
    extract_dir = extract_parent / "bundle"
    try:
        extraction = extract_archive_bundle(
            reader,
            resolved_bundle_id,
            extract_dir,
            anchor=anchor,
            require_registered=True,
        )
        ver_report = extraction.verification_report
        if run_id is not None and (
            ver_report.season != season or ver_report.run_id != run_id
        ):
            raise ArchiveIntegrityError(
                f"verified bundle {resolved_bundle_id} scope "
                f"({ver_report.season}/{ver_report.run_id}) != requested ({season}/{run_id})"
            )
        if binding is not None:
            if (
                ver_report.bundle_id != binding.bundle_id
                or ver_report.archive_manifest_sha256 != binding.archive_manifest_sha256
                or ver_report.run_id != binding.run_id
                or ver_report.season != binding.season
                or ver_report.run_manifest_sha256 != binding.run_manifest_sha256
                or ver_report.verification_sha256 != binding.verification_sha256
                or ver_report.projection_payload_sha256
                != binding.projection_payload_sha256
                or ver_report.projection_checks_sha256
                != binding.projection_checks_sha256
            ):
                raise ArchiveIntegrityError(
                    f"verified bundle {resolved_bundle_id} disagrees with release binding "
                    f"{binding.environment}/{binding.release_id}"
                )

        limits = reader.limits
        dir_fd = open_nofollow_dir(extract_dir)
        try:
            manifest_raw = read_regular_file_bytes_nofollow(
                dir_fd,
                "run-manifest.json",
                max_bytes=limits.max_control_json_bytes,
                chunk_size=limits.chunk_size_bytes,
            )
            verification_raw = read_regular_file_bytes_nofollow(
                dir_fd,
                "verification.json",
                max_bytes=limits.max_control_json_bytes,
                chunk_size=limits.chunk_size_bytes,
            )
            revision_raw = read_regular_file_bytes_nofollow(
                dir_fd,
                "revision-manifest.json",
                max_bytes=limits.max_control_json_bytes,
                chunk_size=limits.chunk_size_bytes,
            )
            projection_raw = read_regular_file_bytes_nofollow(
                dir_fd,
                "serving-projections.json",
                max_bytes=limits.max_projection_json_bytes,
                chunk_size=limits.chunk_size_bytes,
            )
        finally:
            os.close(dir_fd)

        if sha256_hex(manifest_raw) != ver_report.run_manifest_sha256:
            raise ArchiveIntegrityError("extracted run-manifest.json sha256 mismatch")
        if sha256_hex(verification_raw) != ver_report.verification_sha256:
            raise ArchiveIntegrityError("extracted verification.json sha256 mismatch")
        if sha256_hex(projection_raw) != ver_report.projection_payload_sha256:
            raise ArchiveIntegrityError(
                "extracted serving-projections.json sha256 mismatch"
            )

        manifest_doc = strict_json_object_loads(
            manifest_raw,
            max_bytes=limits.max_control_json_bytes,
            label="run-manifest.json",
        )
        verification_doc = strict_json_object_loads(
            verification_raw,
            max_bytes=limits.max_control_json_bytes,
            label="verification.json",
        )
        projection_doc = strict_json_object_loads(
            projection_raw,
            max_bytes=limits.max_projection_json_bytes,
            label="serving-projections.json",
        )
        if sha256_hex(revision_raw) != manifest_doc["revision_manifest_sha256"]:
            raise ArchiveIntegrityError(
                "extracted revision-manifest.json sha256 mismatch"
            )

        return _ExtractedStagingBundle(
            bundle_id=ver_report.bundle_id,
            archive_manifest_sha256=ver_report.archive_manifest_sha256,
            run_id=ver_report.run_id,
            season=ver_report.season,
            active_week=int(manifest_doc["active_week"]),
            projection_set=ver_report.projection_set,
            projection_checks_sha256=ver_report.projection_checks_sha256,
            trust_status=ver_report.trust_status,
            content_authenticated=ver_report.content_authenticated,
            manifest_representation_authenticated=ver_report.manifest_representation_authenticated,
            resolved_via=resolved_via,
            binding=binding,
            manifest_raw=manifest_raw,
            verification_raw=verification_raw,
            projection_raw=projection_raw,
            revision_raw=revision_raw,
            manifest_doc=manifest_doc,
            verification_doc=verification_doc,
            projection_doc=projection_doc,
        )
    finally:
        shutil.rmtree(extract_parent, ignore_errors=True)


def _check_web_release_context_sql(
    cur: psycopg.Cursor[Any],
    *,
    release_id: str,
    environment: str,
    season: int,
    active_week: int,
    expected_status: str,
    expected_chart_set: str | None,
) -> str | None:
    """Execute the exact SQL shape of ``web/src/lib/season-release-context.ts`` as ``cks_web_reader``."""
    cur.execute(
        "SELECT release_id, environment, season, active_week, status, activated_at, "
        "ARRAY(SELECT jsonb_object_keys(projection_checks) ORDER BY 1) AS projection_keys, "
        "(SELECT bool_and(to_regclass('public.' || name) IS NOT NULL) "
        " FROM unnest(%s::text[]) AS names(name)) AS charts_v1_relations, "
        "(SELECT bool_and(to_regclass('public.' || name) IS NOT NULL) "
        " FROM unnest(%s::text[]) AS names(name)) AS charts_v2_relations, "
        "(SELECT bool_and(to_regclass('public.' || name) IS NOT NULL) "
        " FROM unnest(%s::text[]) AS names(name)) AS charts_v3_relations, "
        "ARRAY(SELECT name FROM unnest(%s::text[]) AS names(name) "
        " WHERE to_regclass('public.' || name) IS NULL) AS missing_projections "
        "FROM season_releases WHERE release_id = %s",
        (
            list(_CHART_SET_PROJECTIONS["charts_v1"]),
            list(_CHART_SET_PROJECTIONS["charts_v2"]),
            list(_CHART_SET_PROJECTIONS["charts_v3"]),
            list(_CORE_RELEASE_PROJECTIONS),
            release_id,
        ),
    )
    row = cur.fetchone()
    if row is None:
        raise ArchiveRestoreEquivalenceError(
            f"cks_web_reader could not resolve season_releases row for {release_id!r}"
        )
    (
        got_rel_id,
        got_env,
        got_season,
        got_week,
        got_status,
        got_activated_at,
        projection_keys,
        v1_ok,
        v2_ok,
        v3_ok,
        missing_core,
    ) = row
    if (
        str(got_rel_id) != release_id
        or str(got_env) != environment
        or int(got_season) != season
        or int(got_week) != active_week
        or str(got_status) != expected_status
    ):
        raise ArchiveRestoreEquivalenceError(
            f"web context metadata mismatch for {release_id!r}: "
            f"got=({got_rel_id}, {got_env}, {got_season}, {got_week}, {got_status})"
        )
    if expected_status == "active":
        if (
            not isinstance(got_activated_at, datetime)
            or got_activated_at.tzinfo is None
        ):
            raise ArchiveRestoreEquivalenceError(
                f"active release {release_id!r} missing timezone-aware activated_at: "
                f"{got_activated_at!r}"
            )
    elif expected_status == "staged" and got_activated_at is not None:
        raise ArchiveRestoreEquivalenceError(
            f"staged release {release_id!r} unexpectedly has activated_at={got_activated_at!r}"
        )
    if missing_core:
        raise ArchiveRestoreEquivalenceError(
            f"web context reported missing core projections: {missing_core!r}"
        )

    rel_flags = {
        "charts_v1": bool(v1_ok),
        "charts_v2": bool(v2_ok),
        "charts_v3": bool(v3_ok),
    }
    sorted_keys = sorted(str(k) for k in projection_keys)
    resolved_chart_set: str | None = None
    for pset_name, tables in PROJECTION_SETS.items():
        if sorted_keys == sorted(tables):
            cset = EXPECTED_CHART_SET_BY_PROJECTION_SET[pset_name]
            if cset is not None and rel_flags.get(cset) is True:
                resolved_chart_set = cset
            break

    if resolved_chart_set != expected_chart_set:
        raise ArchiveRestoreEquivalenceError(
            f"web context chart_set mismatch for {release_id!r}: "
            f"resolved={resolved_chart_set!r} != expected={expected_chart_set!r}"
        )

    if expected_status == "active":
        cur.execute(
            "SELECT release_id FROM season_releases "
            "WHERE environment = %s AND season = %s AND status = 'active'",
            (environment, season),
        )
        active_rows = [str(r[0]) for r in cur.fetchall()]
        if active_rows != [release_id]:
            raise ArchiveRestoreEquivalenceError(
                f"active pointer mismatch for {environment}/{season}: "
                f"got {active_rows!r}, expected {[release_id]!r}"
            )
    return resolved_chart_set


def _verify_prediction_runs_equivalence(
    cur: psycopg.Cursor[Any],
    *,
    release_id: str,
    expected_runs: Sequence[Mapping[str, Any]],
    strict_audit_stamps: bool = True,
) -> int:
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'prediction_runs' "
        "ORDER BY ordinal_position"
    )
    columns = [str(r[0]) for r in cur.fetchall()]
    if not columns:
        raise ArchiveRestoreEquivalenceError("public.prediction_runs schema missing")

    cur.execute(
        sql.SQL(
            "SELECT {} FROM public.prediction_runs "
            "WHERE run_id IN ("
            "  SELECT run_id FROM season_release_site_week_selections WHERE release_id = %s"
            ") ORDER BY run_id"
        ).format(sql.SQL(", ").join(map(sql.Identifier, columns))),
        (release_id,),
    )
    actual_rows = [dict(zip(columns, row, strict=True)) for row in cur.fetchall()]
    expected_sorted = sorted(
        (dict(r) for r in expected_runs), key=lambda r: str(r["run_id"])
    )
    if len(actual_rows) != len(expected_sorted):
        raise ArchiveRestoreEquivalenceError(
            f"prediction_runs count mismatch for {release_id!r}: "
            f"db={len(actual_rows)} != archive={len(expected_sorted)}"
        )

    compare_cols = (
        columns
        if strict_audit_stamps
        else [c for c in columns if c not in _PREDICTION_RUN_AUDIT_STAMPS]
    )
    for actual, expected in zip(actual_rows, expected_sorted, strict=True):
        norm_actual = season_release._normal({c: actual[c] for c in compare_cols})
        norm_expected = season_release._normal({c: expected[c] for c in compare_cols})
        if norm_actual != norm_expected:
            raise ArchiveRestoreEquivalenceError(
                f"prediction_runs row content mismatch for run_id={expected.get('run_id')!r}"
            )
    return len(actual_rows)


def _verify_runtime_privilege_and_trigger_guards(
    cluster: DisposablePgCluster,
    dbname: str,
    *,
    environment: str,
    release_id: str,
) -> tuple[bool, bool]:
    # 1. Web read-only role isolation checks
    with cluster.connect(dbname, user=DISPOSABLE_WEB_ROLE, read_only=True) as web_conn:
        with web_conn.cursor() as cur:
            for stmt in (
                "SELECT 1 FROM season_release_policies",
                "SELECT 1 FROM season_release_history",
            ):
                cur.execute("SAVEPOINT sp_web_acl")
                try:
                    cur.execute(stmt)
                except pg_errors.InsufficientPrivilege:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_web_acl")
                else:
                    raise ArchiveRestoreEquivalenceError(
                        f"SECURITY VIOLATION: {DISPOSABLE_WEB_ROLE} unexpectedly succeeded on: {stmt}"
                    )
        web_conn.rollback()

    # Probe write denials on a writable session so ReadOnlySqlTransaction cannot mask bad grants.
    with cluster.connect(
        dbname, user=DISPOSABLE_WEB_ROLE, read_only=False
    ) as web_rw_conn:
        with web_rw_conn.cursor() as cur:
            for stmt, params in (
                (
                    "DELETE FROM season_releases WHERE release_id = %s",
                    (release_id,),
                ),
                (
                    "UPDATE season_release_games SET week = week WHERE release_id = %s",
                    (release_id,),
                ),
            ):
                cur.execute("SAVEPOINT sp_web_write")
                try:
                    cur.execute(stmt, params)
                except pg_errors.InsufficientPrivilege:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_web_write")
                else:
                    raise ArchiveRestoreEquivalenceError(
                        f"SECURITY VIOLATION: {DISPOSABLE_WEB_ROLE} unexpectedly succeeded on: {stmt}"
                    )
        web_rw_conn.rollback()

    # 2. Pipeline role privilege boundaries
    pipeline_role = DISPOSABLE_PIPELINE_ROLES[environment]
    with cluster.connect(dbname, user=pipeline_role) as pipe_conn:
        with pipe_conn.cursor() as cur:
            for stmt, params in (
                (
                    "UPDATE season_releases SET code_sha = 'tampered' WHERE release_id = %s",
                    (release_id,),
                ),
                (
                    "DELETE FROM season_release_games WHERE release_id = %s",
                    (release_id,),
                ),
            ):
                cur.execute("SAVEPOINT sp_pipe_acl")
                try:
                    cur.execute(stmt, params)
                except pg_errors.InsufficientPrivilege:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_pipe_acl")
                else:
                    raise ArchiveRestoreEquivalenceError(
                        f"SECURITY VIOLATION: {pipeline_role} unexpectedly succeeded on: {stmt}"
                    )
        pipe_conn.rollback()

    # 3. Owner immutability triggers (rolled back inside savepoints)
    with cluster.connect(dbname, user=DISPOSABLE_OWNER_ROLE) as own_conn:
        with own_conn.cursor() as cur:
            cur.execute("SAVEPOINT sp_trig_rel")
            try:
                cur.execute(
                    "DELETE FROM season_releases WHERE release_id = %s", (release_id,)
                )
            except pg_errors.RaiseException as exc:
                if "retained" not in str(exc):
                    raise ArchiveRestoreEquivalenceError(
                        f"unexpected trigger message on season_releases DELETE: {exc}"
                    ) from exc
                cur.execute("ROLLBACK TO SAVEPOINT sp_trig_rel")
            else:
                raise ArchiveRestoreEquivalenceError(
                    "immutability trigger did not block DELETE on season_releases"
                )

            for stmt, label in (
                (
                    "UPDATE season_release_games SET week = week WHERE release_id = %s",
                    "UPDATE",
                ),
                (
                    "DELETE FROM season_release_games WHERE release_id = %s",
                    "DELETE",
                ),
            ):
                cur.execute("SAVEPOINT sp_trig_proj")
                try:
                    cur.execute(stmt, (release_id,))
                except pg_errors.RaiseException as exc:
                    if "immutable" not in str(exc):
                        raise ArchiveRestoreEquivalenceError(
                            f"unexpected trigger message on season_release_games {label}: {exc}"
                        ) from exc
                    cur.execute("ROLLBACK TO SAVEPOINT sp_trig_proj")
                else:
                    raise ArchiveRestoreEquivalenceError(
                        f"immutability trigger did not block {label} on season_release_games"
                    )
        own_conn.rollback()

    return True, True


def verify_restored_serving_state(
    cluster: DisposablePgCluster,
    dbname: str,
    *,
    release_id: str,
    environment: str,
    season: int,
    active_week: int,
    run_id: str,
    projection_set: str,
    expected_projection_checks: Mapping[str, Any],
    expected_readback_sha256: str,
    expected_prediction_runs: Sequence[Mapping[str, Any]],
    expected_manifest_doc: Mapping[str, Any] | None = None,
    expected_run_manifest_sha256: str | None = None,
    expected_verification_sha256: str | None = None,
    expected_status: str = "active",
    strict_prediction_run_stamps: bool = True,
    verify_security_guards: bool = True,
) -> ServingEquivalenceSummary:
    """Verify full PostgreSQL serving-state equivalence as read-only ``cks_web_reader``."""
    expected_chart_set = EXPECTED_CHART_SET_BY_PROJECTION_SET[projection_set]
    expected_epa = epa_source(projection_set)

    with cluster.connect(dbname, user=DISPOSABLE_WEB_ROLE, read_only=True) as ro_conn:
        try:
            db_readback = season_release.verify_release_readback(
                ro_conn,
                release_id=release_id,
                environment=environment,
                expected_projection_checks=expected_projection_checks,
                require_read_only=True,
            )
        except season_release.SeasonReleaseError as err:
            raise ArchiveRestoreEquivalenceError(
                f"season/release.py verify_release_readback failed for {release_id!r}: {err}"
            ) from err

        if db_readback["projection_set"] != projection_set:
            raise ArchiveRestoreEquivalenceError(
                f"restored projection_set {db_readback['projection_set']!r} != {projection_set!r}"
            )
        if db_readback["readback_sha256"] != expected_readback_sha256:
            raise ArchiveRestoreEquivalenceError(
                f"restored readback_sha256 {db_readback['readback_sha256']} != "
                f"expected {expected_readback_sha256}"
            )
        if expected_manifest_doc is not None:
            for field in season_release.IDENTITY_FIELDS:
                if db_readback.get(field) != expected_manifest_doc.get(field):
                    raise ArchiveRestoreEquivalenceError(
                        f"restored season_releases.{field} {db_readback.get(field)!r} != "
                        f"archived {expected_manifest_doc.get(field)!r}"
                    )
        if (
            expected_run_manifest_sha256 is not None
            and db_readback.get("run_manifest_sha256") != expected_run_manifest_sha256
        ):
            raise ArchiveRestoreEquivalenceError(
                "restored season_releases.run_manifest_sha256 differs from archived manifest"
            )
        if (
            expected_verification_sha256 is not None
            and db_readback.get("verification_sha256") != expected_verification_sha256
        ):
            raise ArchiveRestoreEquivalenceError(
                "restored season_releases.verification_sha256 differs from archived verification"
            )

        expected_run_uri = f"season-run:{run_id}/run-manifest.json"
        expected_ver_uri = f"season-run:{run_id}/verification.json"
        logical_uris_ok = (
            db_readback["run_manifest_uri"] == expected_run_uri
            and db_readback["verification_uri"] == expected_ver_uri
            and not str(db_readback["run_manifest_uri"]).startswith("/")
            and not str(db_readback["verification_uri"]).startswith("/")
        )
        if not logical_uris_ok:
            raise ArchiveRestoreEquivalenceError(
                f"non-logical URIs recorded in season_releases: "
                f"{db_readback['run_manifest_uri']!r}, {db_readback['verification_uri']!r}"
            )

        with ro_conn.cursor() as cur:
            pred_runs_count = _verify_prediction_runs_equivalence(
                cur,
                release_id=release_id,
                expected_runs=expected_prediction_runs,
                strict_audit_stamps=strict_prediction_run_stamps,
            )

            unpopulated = sorted(
                set(season_release.PROJECTION_KEYS)
                - set(PROJECTION_SETS[projection_set])
            )
            for base in unpopulated:
                cur.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE release_id = %s").format(
                        sql.Identifier(f"season_release_{base}")
                    ),
                    (release_id,),
                )
                count = int(cur.fetchone()[0])
                if count != 0:
                    raise ArchiveRestoreEquivalenceError(
                        f"unexpected {count} row(s) in unpopulated table season_release_{base} "
                        f"for {projection_set} release {release_id!r}"
                    )

            resolved_chart_set = _check_web_release_context_sql(
                cur,
                release_id=release_id,
                environment=environment,
                season=season,
                active_week=active_week,
                expected_status=expected_status,
                expected_chart_set=expected_chart_set,
            )
        ro_conn.rollback()

    role_ok = False
    trig_ok = False
    if verify_security_guards:
        role_ok, trig_ok = _verify_runtime_privilege_and_trigger_guards(
            cluster, dbname, environment=environment, release_id=release_id
        )

    return ServingEquivalenceSummary(
        release_id=release_id,
        environment=environment,
        season=season,
        active_week=active_week,
        status=str(db_readback["status"]),
        projection_set=projection_set,
        expected_chart_set=expected_chart_set,
        resolved_chart_set=resolved_chart_set,
        epa_source=expected_epa,
        readback_sha256=str(db_readback["readback_sha256"]),
        projection_checks_sha256_match=True,
        logical_uris_verified=logical_uris_ok,
        table_row_counts=dict(db_readback["table_row_counts"]),
        unpopulated_schema_tables_zero_verified=True,
        prediction_runs_verified_count=pred_runs_count,
        web_context_verified=True,
        role_privilege_checks_passed=role_ok,
        immutability_trigger_checks_passed=trig_ok,
    )


def _stage_and_maybe_activate(
    cluster: DisposablePgCluster,
    dbname: str,
    extracted: _ExtractedStagingBundle,
    *,
    environment: str,
    activate: bool,
    expected_previous_release_id: str | None = None,
    preview_conn: psycopg.Connection | None = None,
) -> tuple[str, dict[str, Any] | None]:
    pipeline_role = DISPOSABLE_PIPELINE_ROLES[environment]
    if activate:
        _install_disposable_policy(
            cluster,
            dbname,
            environment=environment,
            manifest_doc=extracted.manifest_doc,
        )

    try:
        with cluster.connect(dbname, user=pipeline_role) as conn:
            staged_id = season_release.stage_release(
                conn,
                manifest_raw=extracted.manifest_raw,
                run_manifest_uri=str(
                    extracted.manifest_doc["run_manifest_logical_uri"]
                ),
                verification_raw=extracted.verification_raw,
                projection_raw=extracted.projection_raw,
                revision_raw=extracted.revision_raw,
                environment=environment,
                projection_set=extracted.projection_set,
                expected_active_release_id=expected_previous_release_id,
            )
            activation_receipt: dict[str, Any] | None = None
            if activate:
                activation_receipt = season_release.activate_release(
                    conn,
                    environment=environment,
                    season=extracted.season,
                    release_id=staged_id,
                    expected_previous_release_id=expected_previous_release_id,
                    preview_conn=preview_conn,
                )
            conn.commit()
    except (season_release.SeasonReleaseError, psycopg.Error) as err:
        msg = str(err)
        if (
            isinstance(
                err,
                (
                    pg_errors.UndefinedTable,
                    pg_errors.UndefinedColumn,
                    pg_errors.UndefinedFunction,
                ),
            )
            or "projection schema missing" in msg
        ):
            raise ArchiveRestoreSchemaError(
                f"disposable PostgreSQL schema incompatible with {extracted.projection_set}: {err}"
            ) from err
        raise ArchiveRestoreStageError(
            f"season/release.py staging/activation failed for {extracted.bundle_id} "
            f"in {environment}: {err}"
        ) from err

    if activation_receipt is not None:
        if activation_receipt["readback_sha256"] != extracted.projection_checks_sha256:
            raise ArchiveRestoreEquivalenceError(
                f"activation readback_sha256 {activation_receipt['readback_sha256']} != "
                f"archive projection_checks_sha256 {extracted.projection_checks_sha256}"
            )
    return staged_id, activation_receipt


def restore_archive_bundle_to_disposable_pg(
    reader: ArchiveStoreReader,
    *,
    environment: str = "preview",
    bundle_id: str | None = None,
    season: int | None = None,
    run_id: str | None = None,
    release_id: str | None = None,
    anchor: TrustedArchiveAnchor | None = None,
    allow_unanchored: bool = False,
    activate: bool = True,
    cluster: DisposablePgCluster | None = None,
    migrations_dir: Path | None = None,
    pg_bin_dir: Path | None = None,
    post_stage_hook: Callable[[DisposablePgCluster, str, str], None] | None = None,
) -> ArchiveRestoreReport:
    """Verify, extract, restore, and prove serving-state equivalence in disposable PostgreSQL."""
    t_total = time.perf_counter()

    # Phase 1: Pre-DB read-only verification and extraction (all 18/19 artifacts)
    t0 = time.perf_counter()
    extracted = _extract_verified_staging_bundle(
        reader,
        environment=environment,
        bundle_id=bundle_id,
        season=season,
        run_id=run_id,
        release_id=release_id,
        anchor=anchor,
        allow_unanchored=allow_unanchored,
    )
    extract_verify_ms = (time.perf_counter() - t0) * 1000.0

    owns_cluster = cluster is None
    eff_cluster = (
        DisposablePgCluster(pg_bin_dir=pg_bin_dir, migrations_dir=migrations_dir)
        if owns_cluster
        else cluster
    )
    assert eff_cluster is not None

    created_dbs: list[str] = []
    cluster_cleaned_up = False
    try:
        # Phase 2: Disposable cluster bootstrap / isolated DB creation
        t_boot = time.perf_counter()
        if not eff_cluster.is_running:
            eff_cluster.start()
        audit = eff_cluster.catalog_audit
        if audit is None:
            raise ArchiveRestoreClusterError(
                "disposable PostgreSQL cluster catalog audit missing"
            )
        target_db = eff_cluster.create_database(prefix=f"restore_{environment}")
        created_dbs.append(target_db)
        preview_proof_db: str | None = None
        if environment == "production" and activate:
            preview_proof_db = eff_cluster.create_database(
                prefix="restore_preview_proof"
            )
            created_dbs.append(preview_proof_db)
        cluster_bootstrap_ms = (time.perf_counter() - t_boot) * 1000.0

        # Phase 3: Stage & optionally activate via real season/release.py
        t_stage = time.perf_counter()
        preview_proof_verified = False
        if environment == "production" and activate:
            assert preview_proof_db is not None
            _stage_and_maybe_activate(
                eff_cluster,
                preview_proof_db,
                extracted,
                environment="preview",
                activate=True,
            )
            with eff_cluster.connect(
                preview_proof_db,
                user=DISPOSABLE_PIPELINE_ROLES["preview"],
                read_only=True,
            ) as ro_preview_conn:
                staged_rel_id, _act = _stage_and_maybe_activate(
                    eff_cluster,
                    target_db,
                    extracted,
                    environment="production",
                    activate=True,
                    preview_conn=ro_preview_conn,
                )
            preview_proof_verified = True
        else:
            staged_rel_id, _act = _stage_and_maybe_activate(
                eff_cluster,
                target_db,
                extracted,
                environment=environment,
                activate=activate,
            )

        stage_activate_ms = (time.perf_counter() - t_stage) * 1000.0

        # Optional deterministic test hook (e.g. simulating post-stage corruption before readback)
        if post_stage_hook is not None:
            post_stage_hook(eff_cluster, target_db, staged_rel_id)

        # Phase 4: Independent read-only serving-state equivalence check as cks_web_reader
        t_verify = time.perf_counter()
        with eff_cluster.connect(
            target_db, user=DISPOSABLE_OWNER_ROLE, autocommit=True
        ) as hist_conn:
            hist_rows = hist_conn.execute(
                "SELECT environment, season, prior_release_id, release_id, action, readback_sha256 "
                "FROM season_release_history ORDER BY activation_id"
            ).fetchall()
            active_count = int(
                hist_conn.execute(
                    "SELECT count(*) FROM season_releases WHERE status = 'active'"
                ).fetchone()[0]
            )
            if not activate:
                if len(hist_rows) != 0 or active_count != 0:
                    raise ArchiveRestoreEquivalenceError(
                        f"stage_only restore expected 0 history/active rows, got "
                        f"history={len(hist_rows)}, active={active_count}"
                    )
            else:
                expected_hist = [
                    (
                        environment,
                        extracted.season,
                        None,
                        staged_rel_id,
                        "activate",
                        extracted.projection_checks_sha256,
                    )
                ]
                if hist_rows != expected_hist or active_count != 1:
                    raise ArchiveRestoreEquivalenceError(
                        f"persisted season_release_history mismatch for {staged_rel_id!r}: "
                        f"got={hist_rows!r}, expected={expected_hist!r}, active_count={active_count}"
                    )

        equivalence = verify_restored_serving_state(
            eff_cluster,
            target_db,
            release_id=staged_rel_id,
            environment=environment,
            season=extracted.season,
            active_week=extracted.active_week,
            run_id=extracted.run_id,
            projection_set=extracted.projection_set,
            expected_projection_checks=extracted.verification_doc["projection_checks"],
            expected_readback_sha256=extracted.projection_checks_sha256,
            expected_prediction_runs=extracted.projection_doc["prediction_runs"],
            expected_manifest_doc=extracted.manifest_doc,
            expected_run_manifest_sha256=sha256_hex(extracted.manifest_raw),
            expected_verification_sha256=sha256_hex(extracted.verification_raw),
            expected_status="active" if activate else "staged",
            strict_prediction_run_stamps=True,
            verify_security_guards=True,
        )
        readback_verify_ms = (time.perf_counter() - t_verify) * 1000.0
    finally:
        if owns_cluster:
            cluster_cleaned_up = eff_cluster.stop()
        else:
            drop_ok = True
            for dbname in reversed(created_dbs):
                try:
                    eff_cluster.drop_database(dbname)
                except Exception:
                    drop_ok = False
            cluster_cleaned_up = drop_ok

    if not cluster_cleaned_up:
        raise ArchiveRestoreClusterError(
            "disposable PostgreSQL cleanup did not complete cleanly"
        )

    total_ms = (time.perf_counter() - t_total) * 1000.0
    return ArchiveRestoreReport(
        schema_version=RESTORE_REPORT_SCHEMA_VERSION,
        bundle_id=extracted.bundle_id,
        archive_manifest_sha256=extracted.archive_manifest_sha256,
        run_id=extracted.run_id,
        release_id=staged_rel_id,
        environment=environment,
        season=extracted.season,
        active_week=extracted.active_week,
        projection_set=extracted.projection_set,
        trust_status=extracted.trust_status.value,
        content_authenticated=extracted.content_authenticated,
        manifest_representation_authenticated=extracted.manifest_representation_authenticated,
        resolved_via=extracted.resolved_via,
        binding_verified=extracted.binding is not None,
        stage_only=not activate,
        synthetic_disposable_policy_installed=activate,
        preview_proof_verified=preview_proof_verified,
        schema_migrations_count=audit.schema_migrations_count,
        latest_migration_version=audit.latest_migration_version,
        triggers_verified_count=audit.triggers_verified_count,
        equivalence=equivalence,
        cluster_cleaned_up=cluster_cleaned_up,
        durations_ms={
            "extract_verify_ms": round(extract_verify_ms, 2),
            "cluster_bootstrap_ms": round(cluster_bootstrap_ms, 2),
            "stage_activate_ms": round(stage_activate_ms, 2),
            "readback_verify_ms": round(readback_verify_ms, 2),
            "total_ms": round(total_ms, 2),
        },
        peak_temp_staging_bytes=reader.temp_tracker.peak_bytes,
        capabilities_proven=tuple(c.value for c in N1C_CAPABILITIES),
        capabilities_not_proven=(
            "HISTORICAL_2026_CERTIFICATION (deferred to N1d)",
            "BUCKET_LOCK_409_LIVE_PROOF (deferred follow-up before N1d)",
            "NEON_PRUNING_ELIGIBILITY (deferred to N2 after N1d/N1e)",
        ),
    )


def verify_multi_release_lifecycle_in_disposable_pg(
    reader: ArchiveStoreReader,
    bundle_targets: Sequence[tuple[str, TrustedArchiveAnchor | None]],
    *,
    environment: str = "preview",
    allow_unanchored: bool = False,
    cluster: DisposablePgCluster | None = None,
    migrations_dir: Path | None = None,
    pg_bin_dir: Path | None = None,
) -> MultiReleaseLifecycleReport:
    """Restore an ordered sequence of bundles and prove upgrade + owner rollback equivalence."""
    if len(bundle_targets) < 2:
        raise ArchiveValidationError(
            "multi-release lifecycle verification requires at least 2 archived bundles"
        )
    if environment != "preview":
        raise ArchiveValidationError(
            "multi-release lifecycle verification supports environment='preview' only"
        )
    _assert_strict_readonly_reader(reader)
    t_start = time.perf_counter()

    extracted_seq = [
        _extract_verified_staging_bundle(
            reader,
            environment=environment,
            bundle_id=bid,
            anchor=anc,
            allow_unanchored=allow_unanchored,
        )
        for bid, anc in bundle_targets
    ]
    seasons = {item.season for item in extracted_seq}
    if len(seasons) != 1:
        raise ArchiveValidationError(
            f"multi-release lifecycle requires one common season, got {sorted(seasons)}"
        )
    season = extracted_seq[0].season

    owns_cluster = cluster is None
    eff_cluster = (
        DisposablePgCluster(pg_bin_dir=pg_bin_dir, migrations_dir=migrations_dir)
        if owns_cluster
        else cluster
    )
    assert eff_cluster is not None

    dbname: str | None = None
    transitions: list[dict[str, Any]] = []
    history_actions: list[str] = []
    final_active = ""
    cluster_cleaned_up = False
    try:
        if not eff_cluster.is_running:
            eff_cluster.start()
        dbname = eff_cluster.create_database(prefix="restore_lifecycle")

        staged_ids: list[str] = []
        prior_id: str | None = None
        for idx, item in enumerate(extracted_seq):
            rel_id, act = _stage_and_maybe_activate(
                eff_cluster,
                dbname,
                item,
                environment=environment,
                activate=True,
                expected_previous_release_id=prior_id,
            )
            assert act is not None
            eq = verify_restored_serving_state(
                eff_cluster,
                dbname,
                release_id=rel_id,
                environment=environment,
                season=season,
                active_week=item.active_week,
                run_id=item.run_id,
                projection_set=item.projection_set,
                expected_projection_checks=item.verification_doc["projection_checks"],
                expected_readback_sha256=item.projection_checks_sha256,
                expected_prediction_runs=item.projection_doc["prediction_runs"],
                expected_manifest_doc=item.manifest_doc,
                expected_run_manifest_sha256=sha256_hex(item.manifest_raw),
                expected_verification_sha256=sha256_hex(item.verification_raw),
                expected_status="active",
                strict_prediction_run_stamps=False,
                verify_security_guards=(idx == 0),
            )
            transitions.append(
                {
                    "step": f"activate_{idx + 1}",
                    "action": "activate",
                    "release_id": rel_id,
                    "prior_release_id": prior_id,
                    "projection_set": item.projection_set,
                    "resolved_chart_set": eq.resolved_chart_set,
                    "readback_sha256": eq.readback_sha256,
                }
            )
            staged_ids.append(rel_id)
            prior_id = rel_id

        # Roll back step-by-step from latest back to oldest as cks_owner
        current_active = staged_ids[-1]
        for idx in range(len(extracted_seq) - 2, -1, -1):
            target_id = staged_ids[idx]
            target_item = extracted_seq[idx]
            try:
                with eff_cluster.connect(
                    dbname, user=DISPOSABLE_OWNER_ROLE
                ) as own_conn:
                    rb = season_release.rollback_release(
                        own_conn,
                        environment=environment,
                        season=season,
                        release_id=target_id,
                        expected_previous_release_id=current_active,
                        owner_authorized=True,
                        decision_ref=f"{DISPOSABLE_ROLLBACK_DECISION_REF}:back:{idx}",
                    )
                    own_conn.commit()
            except (season_release.SeasonReleaseError, psycopg.Error) as err:
                raise ArchiveRestoreStageError(
                    f"owner rollback to {target_id!r} failed: {err}"
                ) from err
            if rb["readback_sha256"] != target_item.projection_checks_sha256:
                raise ArchiveRestoreEquivalenceError(
                    f"rollback readback_sha256 mismatch for {target_id!r}"
                )
            eq = verify_restored_serving_state(
                eff_cluster,
                dbname,
                release_id=target_id,
                environment=environment,
                season=season,
                active_week=target_item.active_week,
                run_id=target_item.run_id,
                projection_set=target_item.projection_set,
                expected_projection_checks=target_item.verification_doc[
                    "projection_checks"
                ],
                expected_readback_sha256=target_item.projection_checks_sha256,
                expected_prediction_runs=target_item.projection_doc["prediction_runs"],
                expected_manifest_doc=target_item.manifest_doc,
                expected_run_manifest_sha256=sha256_hex(target_item.manifest_raw),
                expected_verification_sha256=sha256_hex(target_item.verification_raw),
                expected_status="active",
                strict_prediction_run_stamps=False,
                verify_security_guards=False,
            )
            transitions.append(
                {
                    "step": f"rollback_to_{idx + 1}",
                    "action": "rollback",
                    "release_id": target_id,
                    "prior_release_id": current_active,
                    "projection_set": target_item.projection_set,
                    "resolved_chart_set": eq.resolved_chart_set,
                    "readback_sha256": eq.readback_sha256,
                }
            )
            current_active = target_id

        # Roll forward back to the latest release as cks_owner
        latest_id = staged_ids[-1]
        latest_item = extracted_seq[-1]
        try:
            with eff_cluster.connect(dbname, user=DISPOSABLE_OWNER_ROLE) as own_conn:
                rb_fwd = season_release.rollback_release(
                    own_conn,
                    environment=environment,
                    season=season,
                    release_id=latest_id,
                    expected_previous_release_id=current_active,
                    owner_authorized=True,
                    decision_ref=f"{DISPOSABLE_ROLLBACK_DECISION_REF}:forward",
                )
                own_conn.commit()
        except (season_release.SeasonReleaseError, psycopg.Error) as err:
            raise ArchiveRestoreStageError(
                f"owner roll-forward to {latest_id!r} failed: {err}"
            ) from err
        if rb_fwd["readback_sha256"] != latest_item.projection_checks_sha256:
            raise ArchiveRestoreEquivalenceError(
                "roll-forward readback_sha256 mismatch"
            )
        eq_fwd = verify_restored_serving_state(
            eff_cluster,
            dbname,
            release_id=latest_id,
            environment=environment,
            season=season,
            active_week=latest_item.active_week,
            run_id=latest_item.run_id,
            projection_set=latest_item.projection_set,
            expected_projection_checks=latest_item.verification_doc[
                "projection_checks"
            ],
            expected_readback_sha256=latest_item.projection_checks_sha256,
            expected_prediction_runs=latest_item.projection_doc["prediction_runs"],
            expected_manifest_doc=latest_item.manifest_doc,
            expected_run_manifest_sha256=sha256_hex(latest_item.manifest_raw),
            expected_verification_sha256=sha256_hex(latest_item.verification_raw),
            expected_status="active",
            strict_prediction_run_stamps=False,
            verify_security_guards=True,
        )
        transitions.append(
            {
                "step": "rollback_forward_latest",
                "action": "rollback",
                "release_id": latest_id,
                "prior_release_id": current_active,
                "projection_set": latest_item.projection_set,
                "resolved_chart_set": eq_fwd.resolved_chart_set,
                "readback_sha256": eq_fwd.readback_sha256,
            }
        )
        final_active = latest_id

        with eff_cluster.connect(
            dbname, user=DISPOSABLE_OWNER_ROLE, autocommit=True
        ) as conn:
            persisted_history = conn.execute(
                "SELECT environment, season, prior_release_id, release_id, action, readback_sha256 "
                "FROM season_release_history ORDER BY activation_id"
            ).fetchall()
            expected_history = [
                (
                    environment,
                    season,
                    t["prior_release_id"],
                    t["release_id"],
                    t["action"],
                    t["readback_sha256"],
                )
                for t in transitions
            ]
            if persisted_history != expected_history:
                raise ArchiveRestoreEquivalenceError(
                    f"multi-release season_release_history mismatch: "
                    f"got={persisted_history!r}, expected={expected_history!r}"
                )
            statuses = {
                str(r[0]): str(r[1])
                for r in conn.execute(
                    "SELECT release_id, status FROM season_releases"
                ).fetchall()
            }
            if statuses.get(latest_id) != "active" or any(
                statuses.get(rid) != "rolled_back" for rid in staged_ids[:-1]
            ):
                raise ArchiveRestoreEquivalenceError(
                    f"unexpected final multi-release statuses: {statuses!r}"
                )
            history_actions = [str(row[4]) for row in persisted_history]
    finally:
        if owns_cluster:
            cluster_cleaned_up = eff_cluster.stop()
        elif dbname is not None:
            try:
                eff_cluster.drop_database(dbname)
                cluster_cleaned_up = True
            except Exception:
                cluster_cleaned_up = False
        else:
            cluster_cleaned_up = True

    if not cluster_cleaned_up:
        raise ArchiveRestoreClusterError(
            "disposable PostgreSQL multi-release cleanup did not complete cleanly"
        )

    total_ms = (time.perf_counter() - t_start) * 1000.0
    return MultiReleaseLifecycleReport(
        environment=environment,
        season=season,
        transitions=tuple(transitions),
        history_actions=tuple(history_actions),
        final_active_release_id=final_active,
        cluster_cleaned_up=cluster_cleaned_up,
        durations_ms={"total_ms": round(total_ms, 2)},
    )


def _build_n1b_cross_session_anchor(
    reader: R2ArchiveStoreReader,
    *,
    work_dir: Path,
    label: str,
    projection_set: str,
    include_score_exceptions: bool,
    expected_run_id: str,
    expected_bundle_id: str,
    expected_archive_manifest_sha256: str | None = None,
) -> TrustedArchiveAnchor:
    """Derive a cross-session TrustedArchiveAnchor from deterministic N1b fixture + receipt pins.

    Because N1b's ephemeral temp dir affected only local ``uri`` strings inside
    ``run-manifest.json`` and ``verification.json``, all scientific digests
    (``projection_payload_sha256``, ``expected_readback_sha256``,
    ``model_manifest_sha256``, ``revision_manifest_sha256``, ``scientific_content_sha256``)
    are recomputed locally from deterministic synthetic fixtures, while the external N1b
    receipt pins ``bundle_id`` (and ``archive_manifest_sha256`` for the primary bundle).
    """
    from tests.season_archive_fixtures import write_synthetic_prepared_run

    local_fix = write_synthetic_prepared_run(
        work_dir / f"n1b_ref_{label}",
        label=label,
        projection_set=projection_set,
        include_score_exceptions=include_score_exceptions,
    )
    local_summary, local_descriptors = inspect_local_prepared_candidate(
        local_fix.run_dir,
        pinned_root=local_fix.pinned_root,
        limits=reader.limits,
    )
    if local_summary.run_id != expected_run_id:
        raise ArchiveIntegrityError(
            f"deterministic N1b fixture run_id {local_summary.run_id!r} != receipt {expected_run_id!r}"
        )

    raw_manifest = reader.read_archive_manifest_bytes(expected_bundle_id)
    observed_manifest_sha = sha256_hex(raw_manifest)
    if (
        expected_archive_manifest_sha256 is not None
        and observed_manifest_sha != expected_archive_manifest_sha256
    ):
        raise UntrustedArchiveError(
            f"remote archive-manifest.json sha256 {observed_manifest_sha} != "
            f"N1b receipt pin {expected_archive_manifest_sha256}"
        )
    manifest_doc = strict_json_object_loads(
        raw_manifest,
        max_bytes=reader.limits.max_manifest_bytes,
        label=f"bundles/{expected_bundle_id}/archive-manifest.json",
    )
    manifest = ArchiveManifest.from_dict(manifest_doc)
    expected_invariants: list[tuple[str, Any, Any]] = [
        ("bundle_id", manifest.bundle_id, expected_bundle_id),
        ("run_id", manifest.run_id, expected_run_id),
        ("season", manifest.season, local_summary.season),
        ("projection_set", manifest.projection_set, local_summary.projection_set),
        (
            "model_manifest_sha256",
            manifest.model_manifest_sha256,
            local_descriptors["model_manifest"].raw_sha256,
        ),
        (
            "revision_manifest_sha256",
            manifest.revision_manifest_sha256,
            local_descriptors["revision_manifest"].raw_sha256,
        ),
        (
            "correction_report_sha256",
            manifest.correction_report_sha256,
            local_summary.correction_report_sha256,
        ),
        (
            "projection_payload_sha256",
            manifest.projection_payload_sha256,
            local_summary.projection_payload_sha256,
        ),
        (
            "projection_checks_sha256",
            manifest.projection_checks_sha256,
            local_summary.projection_checks_sha256,
        ),
        (
            "scientific_content_sha256",
            manifest.scientific_content_sha256,
            local_summary.scientific_content_sha256,
        ),
        (
            "control_allowlist_invariant_sha256",
            manifest.control_allowlist_invariant_sha256,
            local_summary.control_allowlist_invariant_sha256,
        ),
    ]
    for field_name, actual, expected in expected_invariants:
        if actual != expected:
            raise UntrustedArchiveError(
                f"remote bundle {expected_bundle_id} failed deterministic N1b anchor invariant "
                f"on {field_name}: remote={actual!r}, expected={expected!r}"
            )
    return TrustedArchiveAnchor(
        run_id=local_summary.run_id,
        season=local_summary.season,
        run_manifest_sha256=manifest.run_manifest_sha256,
        verification_sha256=manifest.verification_sha256,
        projection_payload_sha256=local_summary.projection_payload_sha256,
        expected_readback_sha256=local_summary.projection_checks_sha256,
        bundle_id=expected_bundle_id,
        archive_manifest_sha256=expected_archive_manifest_sha256,
        model_manifest_sha256=local_descriptors["model_manifest"].raw_sha256,
        revision_manifest_sha256=local_descriptors["revision_manifest"].raw_sha256,
        scientific_content_sha256=local_summary.scientific_content_sha256,
    )


def run_r2_pg_restore_rehearsal(
    *,
    work_dir: Path,
    n1b_reader_config: R2ArchiveConfig | None = None,
    n1b_receipt: Mapping[str, Any] | None = None,
    n1c_reader_config: R2ArchiveConfig | None = None,
    n1c_writer_config: R2ArchiveConfig | None = None,
    reader_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    writer_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    limits: ArchiveResourceLimits | None = None,
    pg_bin_dir: Path | None = None,
    migrations_dir: Path | None = None,
) -> RestoreRehearsalReceipt:
    """Execute N1c Scenario A (read-only N1b prefix restore) and/or Scenario B (multi-era N1c matrix).

    Structurally refuses any non-rehearsal ``R2ArchiveConfig`` mode so canonical archive
    namespaces are unreachable. Uses local air-gapped ``DisposablePgCluster`` exclusively.
    """
    run_scenario_a = n1b_reader_config is not None
    run_scenario_b = n1c_reader_config is not None or n1c_writer_config is not None
    if not run_scenario_a and not run_scenario_b:
        raise ArchiveValidationError(
            "run_r2_pg_restore_rehearsal requires Scenario A (n1b_reader_config), "
            "Scenario B (n1c_reader_config + n1c_writer_config), or both"
        )
    if run_scenario_a:
        assert n1b_reader_config is not None
        if n1b_reader_config.mode != "rehearsal":
            raise ArchiveValidationError("Scenario A requires mode='rehearsal'")
        if not n1b_reader_config.prefix.startswith("rehearsal/n1b/"):
            raise ArchiveValidationError(
                f"Scenario A requires an existing 'rehearsal/n1b/' prefix, "
                f"got {n1b_reader_config.prefix!r}"
            )
        if n1b_receipt is None:
            raise ArchiveValidationError(
                "Scenario A requires an external N1b receipt dict to anchor cross-session verification"
            )
    if run_scenario_b:
        if n1c_reader_config is None or n1c_writer_config is None:
            raise ArchiveValidationError(
                "Scenario B requires both n1c_reader_config and n1c_writer_config"
            )
        if (
            n1c_reader_config.mode != "rehearsal"
            or n1c_writer_config.mode != "rehearsal"
        ):
            raise ArchiveValidationError("Scenario B requires mode='rehearsal'")
        if not n1c_reader_config.prefix.startswith(
            "rehearsal/n1c/"
        ) or not n1c_writer_config.prefix.startswith("rehearsal/n1c/"):
            raise ArchiveValidationError(
                f"Scenario B requires a dedicated 'rehearsal/n1c/' prefix, "
                f"got reader={n1c_reader_config.prefix!r}, writer={n1c_writer_config.prefix!r}"
            )
        validate_reader_writer_pair(n1c_reader_config, n1c_writer_config)

    try:
        from tests.season_archive_fixtures import write_synthetic_prepared_run
    except ImportError as err:
        raise ArchiveValidationError(
            "synthetic restore rehearsal requires repository root on PYTHONPATH so "
            "tests.season_archive_fixtures is importable"
        ) from err

    r_factory = reader_client_factory or create_hermetic_r2_client
    w_factory = writer_client_factory or create_hermetic_r2_client
    eff_limits = limits or ArchiveResourceLimits()

    started_at = datetime.now(timezone.utc).isoformat()
    t_total_start = time.perf_counter()

    work_path = Path(work_dir)
    work_path.mkdir(parents=True, exist_ok=True)

    reader_metrics = R2TransportMetrics()
    writer_metrics = R2TransportMetrics() if run_scenario_b else None
    checks: dict[str, dict[str, Any]] = {}
    orphan_report_dict: dict[str, Any] | None = None
    peak_writer_temp = 0
    peak_reader_temp = 0

    def _fresh_reader(cfg: R2ArchiveConfig) -> R2ArchiveStoreReader:
        return R2ArchiveStoreReader(
            cfg,
            client=r_factory(cfg),
            limits=eff_limits,
            metrics=reader_metrics,
        )

    def _fresh_writer(cfg: R2ArchiveConfig) -> R2ArchiveStoreWriter:
        assert writer_metrics is not None
        return R2ArchiveStoreWriter(
            cfg,
            client=w_factory(cfg),
            limits=eff_limits,
            metrics=writer_metrics,
        )

    cluster = DisposablePgCluster(
        pg_bin_dir=pg_bin_dir,
        migrations_dir=migrations_dir,
    )
    cluster_cleaned_up = False
    try:
        cluster.start()

        # ---------------- Scenario A: Read-only cross-session N1b live prefix restore ----------------
        if run_scenario_a:
            assert n1b_reader_config is not None and n1b_receipt is not None
            n1b_checks = n1b_receipt.get("checks")
            if not isinstance(n1b_checks, Mapping):
                raise ArchiveValidationError(
                    "N1b receipt missing 'checks' mapping for Scenario A"
                )
            p_info = n1b_checks.get("primary_resume_v2_19file")
            c_info = n1b_checks.get("historical_core_v1_18file")
            if (
                not isinstance(p_info, Mapping)
                or not isinstance(c_info, Mapping)
                or not all(
                    k in p_info
                    for k in (
                        "run_id",
                        "bundle_id",
                        "archive_manifest_sha256",
                        "release_id",
                    )
                )
                or not all(k in c_info for k in ("run_id", "bundle_id"))
            ):
                raise ArchiveValidationError(
                    "N1b receipt missing required Scenario A check pins"
                )

            with _fresh_reader(n1b_reader_config) as n1b_reader:
                anchor_p = _build_n1b_cross_session_anchor(
                    n1b_reader,
                    work_dir=work_path,
                    label="n1b-resume-v2",
                    projection_set="resume_v2",
                    include_score_exceptions=True,
                    expected_run_id=str(p_info["run_id"]),
                    expected_bundle_id=str(p_info["bundle_id"]),
                    expected_archive_manifest_sha256=str(
                        p_info["archive_manifest_sha256"]
                    ),
                )
                rep_p = restore_archive_bundle_to_disposable_pg(
                    n1b_reader,
                    environment="preview",
                    release_id=str(p_info["release_id"]),
                    anchor=anchor_p,
                    activate=True,
                    cluster=cluster,
                )
                checks["n1b_resume_v2_19file_binding_restore"] = {
                    "passed": True,
                    "bundle_id": rep_p.bundle_id,
                    "release_id": rep_p.release_id,
                    "projection_set": rep_p.projection_set,
                    "readback_sha256": rep_p.equivalence.readback_sha256,
                    "trust_status": rep_p.trust_status,
                    "manifest_representation_authenticated": rep_p.manifest_representation_authenticated,
                    "binding_verified": rep_p.binding_verified,
                }

                anchor_c = _build_n1b_cross_session_anchor(
                    n1b_reader,
                    work_dir=work_path,
                    label="n1b-core-v1",
                    projection_set="core_v1",
                    include_score_exceptions=False,
                    expected_run_id=str(c_info["run_id"]),
                    expected_bundle_id=str(c_info["bundle_id"]),
                    expected_archive_manifest_sha256=None,
                )
                rep_c = restore_archive_bundle_to_disposable_pg(
                    n1b_reader,
                    environment="preview",
                    season=anchor_c.season,
                    run_id=str(c_info["run_id"]),
                    anchor=anchor_c,
                    activate=True,
                    cluster=cluster,
                )
                checks["n1b_core_v1_18file_restore"] = {
                    "passed": True,
                    "bundle_id": rep_c.bundle_id,
                    "release_id": rep_c.release_id,
                    "projection_set": rep_c.projection_set,
                    "resolved_chart_set": rep_c.equivalence.resolved_chart_set,
                    "readback_sha256": rep_c.equivalence.readback_sha256,
                    "trust_status": rep_c.trust_status,
                }
                peak_reader_temp = max(
                    peak_reader_temp, n1b_reader.temp_tracker.peak_bytes
                )

        # ---------------- Scenario B: Full 8-shape multi-era synthetic N1c matrix ----------------
        if run_scenario_b:
            assert n1c_reader_config is not None and n1c_writer_config is not None
            with _fresh_reader(n1c_reader_config) as cold_reader:
                if not cold_reader.is_namespace_empty():
                    raise ArchiveConflictError(
                        f"N1c rehearsal prefix {n1c_reader_config.prefix!r} is non-empty; "
                        "rehearsal requires a clean cold-start prefix"
                    )
                checks["cold_start_prefix_empty"] = {
                    "passed": True,
                    "prefix": n1c_reader_config.prefix,
                }
                checks["readonly_positive_read_list"] = {
                    "passed": True,
                    "operation": "ListObjectsV2",
                    "prefix": n1c_reader_config.prefix,
                }

            era_specs: tuple[tuple[str, str, str, bool, bool], ...] = (
                ("era_core_v1_preview_restore", "n1c-core-v1", "core_v1", False, False),
                (
                    "era_charts_v1_preview_restore",
                    "n1c-charts-v1",
                    "charts_v1",
                    False,
                    False,
                ),
                (
                    "era_charts_v2_pre_0029_preview_restore",
                    "n1c-charts-v2-pre0029",
                    "charts_v2",
                    True,
                    False,
                ),
                (
                    "era_charts_v2_post_0029_preview_restore",
                    "n1c-charts-v2-post0029",
                    "charts_v2",
                    False,
                    False,
                ),
                (
                    "era_charts_v3_preview_restore",
                    "n1c-charts-v3",
                    "charts_v3",
                    False,
                    False,
                ),
                (
                    "era_resume_v1_pre_0029_preview_restore",
                    "n1c-resume-v1-pre0029",
                    "resume_v1",
                    True,
                    False,
                ),
                (
                    "era_resume_v1_post_0029_preview_restore",
                    "n1c-resume-v1-post0029",
                    "resume_v1",
                    False,
                    False,
                ),
                (
                    "era_resume_v2_19file_preview_activated_binding",
                    "n1c-resume-v2-19file",
                    "resume_v2",
                    False,
                    True,
                ),
            )
            published_meta: dict[str, tuple[str, TrustedArchiveAnchor, str | None]] = {}

            for check_name, label, pset, pre_0029, include_exc in era_specs:
                fix = write_synthetic_prepared_run(
                    work_path / f"prep_{label}",
                    label=label,
                    projection_set=pset,
                    pre_0029_team_game_stats=pre_0029,
                    include_score_exceptions=include_exc,
                )
                local_anchor = build_local_candidate_anchor(
                    fix.run_dir,
                    pinned_root=fix.pinned_root,
                    limits=eff_limits,
                )
                with _fresh_writer(n1c_writer_config) as writer:
                    pub = create_prepared_archive(
                        fix.run_dir, writer, pinned_root=fix.pinned_root
                    )
                    rel_binding_id: str | None = None
                    if pset == "resume_v2":
                        binding_prev = bind_release_to_bundle(
                            writer,
                            environment="preview",
                            bundle_id=pub.bundle_id,
                            anchor=local_anchor,
                        )
                        bind_release_to_bundle(
                            writer,
                            environment="production",
                            bundle_id=pub.bundle_id,
                            anchor=local_anchor,
                        )
                        rel_binding_id = binding_prev.release_id
                    peak_writer_temp = max(
                        peak_writer_temp, writer.temp_tracker.peak_bytes
                    )

                pinned_anchor = build_local_candidate_anchor(
                    fix.run_dir,
                    pinned_root=fix.pinned_root,
                    limits=eff_limits,
                    archive_manifest_sha256=pub.archive_manifest_sha256,
                )
                published_meta[label] = (pub.bundle_id, pinned_anchor, rel_binding_id)

                with _fresh_reader(n1c_reader_config) as indep_reader:
                    if pset == "resume_v2":
                        assert rel_binding_id is not None
                        rep_stage = restore_archive_bundle_to_disposable_pg(
                            indep_reader,
                            environment="preview",
                            bundle_id=pub.bundle_id,
                            anchor=pinned_anchor,
                            activate=False,
                            cluster=cluster,
                        )
                        checks["era_resume_v2_19file_preview_stage_only"] = {
                            "passed": True,
                            "bundle_id": rep_stage.bundle_id,
                            "release_id": rep_stage.release_id,
                            "status": rep_stage.equivalence.status,
                            "readback_sha256": rep_stage.equivalence.readback_sha256,
                        }
                        rep_act = restore_archive_bundle_to_disposable_pg(
                            indep_reader,
                            environment="preview",
                            release_id=rel_binding_id,
                            anchor=pinned_anchor,
                            activate=True,
                            cluster=cluster,
                        )
                        checks[check_name] = {
                            "passed": True,
                            "bundle_id": rep_act.bundle_id,
                            "release_id": rep_act.release_id,
                            "projection_set": rep_act.projection_set,
                            "resolved_chart_set": rep_act.equivalence.resolved_chart_set,
                            "readback_sha256": rep_act.equivalence.readback_sha256,
                            "binding_verified": rep_act.binding_verified,
                        }
                        prod_rel_id = compute_release_id("production", fix.run_id)
                        rep_prod = restore_archive_bundle_to_disposable_pg(
                            indep_reader,
                            environment="production",
                            release_id=prod_rel_id,
                            anchor=pinned_anchor,
                            activate=True,
                            cluster=cluster,
                        )
                        checks[
                            "era_resume_v2_19file_production_activated_with_preview_proof"
                        ] = {
                            "passed": True,
                            "bundle_id": rep_prod.bundle_id,
                            "release_id": rep_prod.release_id,
                            "preview_proof_verified": rep_prod.preview_proof_verified,
                            "binding_verified": rep_prod.binding_verified,
                            "readback_sha256": rep_prod.equivalence.readback_sha256,
                        }
                    else:
                        rep = restore_archive_bundle_to_disposable_pg(
                            indep_reader,
                            environment="preview",
                            bundle_id=pub.bundle_id,
                            anchor=pinned_anchor,
                            activate=True,
                            cluster=cluster,
                        )
                        checks[check_name] = {
                            "passed": True,
                            "bundle_id": rep.bundle_id,
                            "release_id": rep.release_id,
                            "projection_set": rep.projection_set,
                            "pre_0029": pre_0029,
                            "resolved_chart_set": rep.equivalence.resolved_chart_set,
                            "readback_sha256": rep.equivalence.readback_sha256,
                        }
                    peak_reader_temp = max(
                        peak_reader_temp, indep_reader.temp_tracker.peak_bytes
                    )

            # Multi-era upgrade + owner rollback round-trip: core_v1 -> pre-0029 resume_v1 -> resume_v2
            lifecycle_targets = [
                (published_meta["n1c-core-v1"][0], published_meta["n1c-core-v1"][1]),
                (
                    published_meta["n1c-resume-v1-pre0029"][0],
                    published_meta["n1c-resume-v1-pre0029"][1],
                ),
                (
                    published_meta["n1c-resume-v2-19file"][0],
                    published_meta["n1c-resume-v2-19file"][1],
                ),
            ]
            with _fresh_reader(n1c_reader_config) as indep_reader:
                lifecycle = verify_multi_release_lifecycle_in_disposable_pg(
                    indep_reader,
                    lifecycle_targets,
                    environment="preview",
                    cluster=cluster,
                )
                checks["multi_era_upgrade_and_owner_rollback_roundtrip"] = {
                    "passed": True,
                    "history_actions": list(lifecycle.history_actions),
                    "final_active_release_id": lifecycle.final_active_release_id,
                    "transitions_count": len(lifecycle.transitions),
                }
                orphan_report: ArchiveOrphanReport = audit_archive_orphans(indep_reader)
                orphan_report_dict = orphan_report.to_dict()
                peak_reader_temp = max(
                    peak_reader_temp, indep_reader.temp_tracker.peak_bytes
                )
    finally:
        cluster_cleaned_up = cluster.stop()

    checks["cluster_teardown_verified"] = {
        "passed": bool(cluster_cleaned_up),
        "cluster_cleaned_up": bool(cluster_cleaned_up),
    }

    expected_mandatory: list[str] = []
    if run_scenario_a:
        expected_mandatory.extend(MANDATORY_RESTORE_SCENARIO_A_CHECKS)
    if run_scenario_b:
        expected_mandatory.extend(
            name
            for name in MANDATORY_RESTORE_SCENARIO_B_CHECKS
            if name not in expected_mandatory
        )

    missing_mandatory = tuple(
        name
        for name in expected_mandatory
        if name not in checks or checks[name].get("passed") is not True
    )
    orphan_clean = True
    if run_scenario_b:
        orphan_clean = (
            orphan_report_dict is not None
            and orphan_report_dict.get("orphaned_blobs_count") == 0
            and not orphan_report_dict.get("uncommitted_manifests")
            and not orphan_report_dict.get("uncommitted_runs")
            and not orphan_report_dict.get("unparseable_keys")
        )
    all_passed = all(entry.get("passed") is True for entry in checks.values())
    mandatory_complete = len(missing_mandatory) == 0
    overall_passed = (
        mandatory_complete and all_passed and cluster_cleaned_up and orphan_clean
    )
    if not overall_passed:
        raise ArchiveIntegrityError(
            f"N1c restore rehearsal failed completeness check: missing_or_failed={missing_mandatory!r}, "
            f"cluster_cleaned_up={cluster_cleaned_up}, orphan_clean={orphan_clean}"
        )

    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    completed_at = datetime.now(timezone.utc).isoformat()
    bucket_name = (
        n1c_reader_config.bucket
        if n1c_reader_config is not None
        else n1b_reader_config.bucket  # type: ignore[union-attr]
    )

    return RestoreRehearsalReceipt(
        schema_version=RESTORE_REHEARSAL_RECEIPT_SCHEMA_VERSION,
        overall_passed=overall_passed,
        mandatory_checks_complete=mandatory_complete,
        missing_mandatory_checks=missing_mandatory,
        bucket=bucket_name,
        n1b_existing_prefix=n1b_reader_config.prefix if n1b_reader_config else None,
        n1c_rehearsal_prefix=n1c_reader_config.prefix if n1c_reader_config else None,
        started_at_utc=started_at,
        completed_at_utc=completed_at,
        checks=checks,
        reader_metrics=reader_metrics.snapshot(),
        writer_metrics=writer_metrics.snapshot()
        if writer_metrics is not None
        else None,
        orphan_report=orphan_report_dict,
        durations_ms={"total_ms": round(total_ms, 2)},
        peak_temp_staging_bytes={
            "reader": peak_reader_temp,
            "writer": peak_writer_temp,
        },
        capabilities_proven=tuple(c.value for c in N1C_CAPABILITIES),
        capabilities_not_proven=(
            "HISTORICAL_2026_CERTIFICATION (deferred to N1d)",
            "BUCKET_LOCK_409_LIVE_PROOF (deferred follow-up before N1d)",
            "NEON_PRUNING_ELIGIBILITY (deferred to N2 after N1d/N1e)",
        ),
    )
