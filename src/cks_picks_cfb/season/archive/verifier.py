"""Streaming archive verification, candidate validation, two-tier trust anchor, and extraction."""

from __future__ import annotations

import contextlib
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from cks_picks_cfb.charts.reconciliation import ppa_problems
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.season import manifest as season_manifest
from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season import verification as season_verification
from cks_picks_cfb.season.archive.codecs import (
    decompress_stream,
    validate_supported_codec,
)
from cks_picks_cfb.season.archive.contracts import (
    N1A_CAPABILITIES,
    ArchiveCapability,
    ArchiveExtractionResult,
    ArchiveInspectionSummary,
    ArchiveInventorySpec,
    ArchiveManifest,
    ArchiveResourceLimits,
    ArchiveVerificationReport,
    ArtifactFormat,
    BundleRegistrationRecord,
    ReleaseBindingRecord,
    ScientificIdentityClaim,
    TrustedArchiveAnchor,
    TrustStatus,
    get_inventory_spec,
)
from cks_picks_cfb.season.archive.errors import (
    AmbiguousRunArchiveError,
    ArchiveIntegrityError,
    ArchiveInventoryError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveSchemaError,
    ArchiveValidationError,
    IncompleteBundleRegistrationError,
    IncompleteRunPublicationError,
    UntrustedArchiveError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    atomic_link_publish_stream,
    fsync_dir_fd,
    inspect_directory_entries,
    open_nofollow_dir,
    traverse_dir_fd,
    validate_relative_posix_path,
)
from cks_picks_cfb.season.archive.identity import (
    CandidateIdentitySummary,
    RawArtifactDescriptor,
    build_scientific_artifacts_map,
    compute_archive_manifest_sha256,
    compute_bundle_identity,
    compute_control_allowlist_digests,
    compute_projection_checks_sha256,
    compute_release_id,
    compute_scientific_content_sha256,
    derive_run_id,
    is_hex40,
    is_hex64,
    scrub_allowlisted_control_uris,
    strict_json_loads,
    strict_json_object_loads,
    validate_allowlisted_uri_invariants,
)
from cks_picks_cfb.season.archive.store import ArchiveStoreReader
from cks_picks_cfb.season.projection_common import (
    PROJECTION_SETS,
    epa_source,
    recognized_projection_set,
)

_REQUIRED_IDENTITY_KEYS: frozenset[str] = frozenset(
    {
        "model_manifest_sha256",
        "revision_manifest_sha256",
        "workflow_version",
        "grading_policy_sha256",
        "code_sha",
        "config_sha",
        "season",
        "through_week",
        "active_week",
        "as_of",
        "next_week_mode",
    }
)


def validate_parquet_fd(
    fd: int,
    file_size: int,
    *,
    expected_rows: int | None,
    limits: ArchiveResourceLimits,
    label: str,
) -> int:
    """Verify Parquet PAR1 framing, bounded footer length, row groups, and row count."""
    if file_size < 12:
        raise ArchiveInventoryError(
            f"{label}: invalid Parquet file smaller than 12-byte magic framing"
        )
    header = os.pread(fd, 4, 0)
    if header != b"PAR1":
        raise ArchiveInventoryError(f"{label}: invalid Parquet header magic")
    trailer = os.pread(fd, 8, file_size - 8)
    if len(trailer) != 8 or trailer[4:] != b"PAR1":
        raise ArchiveInventoryError(f"{label}: invalid Parquet trailer magic")
    footer_len = int.from_bytes(trailer[:4], "little", signed=False)
    if footer_len > limits.max_parquet_footer_bytes:
        raise ArchiveResourceLimitError(
            f"{label}: Parquet footer length {footer_len} exceeds "
            f"max_parquet_footer_bytes={limits.max_parquet_footer_bytes}"
        )
    if footer_len <= 0 or footer_len > (file_size - 12):
        raise ArchiveInventoryError(
            f"{label}: corrupt Parquet footer length {footer_len} for size {file_size}"
        )

    dup_fd = os.dup(fd)
    os.lseek(dup_fd, 0, os.SEEK_SET)
    try:
        with os.fdopen(dup_fd, "rb") as file_obj:
            dup_fd = -1
            try:
                pf = pq.ParquetFile(file_obj)
                meta = pf.metadata
            except (
                pa.ArrowInvalid,
                pa.ArrowException,
                OSError,
                ValueError,
                RuntimeError,
            ) as err:
                raise ArchiveInventoryError(
                    f"{label}: corrupt Parquet footer metadata ({err})"
                ) from err
    finally:
        if dup_fd >= 0:
            with contextlib.suppress(OSError):
                os.close(dup_fd)

    if meta is None:
        raise ArchiveInventoryError(f"{label}: Parquet metadata missing")
    if meta.num_row_groups > limits.max_parquet_row_groups:
        raise ArchiveResourceLimitError(
            f"{label}: Parquet row groups {meta.num_row_groups} exceed "
            f"max_parquet_row_groups={limits.max_parquet_row_groups}"
        )
    num_rows = int(meta.num_rows)
    if expected_rows is not None and num_rows != expected_rows:
        raise ArchiveInventoryError(
            f"{label}: Parquet num_rows={num_rows} != declared rows={expected_rows}"
        )
    return num_rows


def validate_score_exceptions_bytes(
    raw: bytes,
    *,
    limits: ArchiveResourceLimits,
) -> int:
    """Strictly parse and validate a pinned score_reconciliation_exceptions JSON array."""
    entries = strict_json_loads(
        raw,
        max_bytes=limits.max_control_json_bytes,
        label="score_reconciliation_exceptions",
    )
    if not isinstance(entries, list):
        raise ArchiveValidationError(
            "score_reconciliation_exceptions must be a JSON array"
        )
    seen: set[tuple[int, str]] = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"game_id", "team", "reason"}
            or not isinstance(entry["game_id"], int)
            or isinstance(entry["game_id"], bool)
            or not isinstance(entry["team"], str)
            or not entry["team"].strip()
            or not isinstance(entry["reason"], str)
            or not entry["reason"].strip()
        ):
            raise ArchiveValidationError(
                "score_reconciliation_exceptions entry requires int game_id and non-empty team, reason"
            )
        key = (entry["game_id"], canonical_team(entry["team"]))
        if key in seen:
            raise ArchiveValidationError(
                f"duplicate score_reconciliation_exceptions key: {key}"
            )
        seen.add(key)
    return len(entries)


def validate_candidate_documents(
    *,
    run_manifest_raw: bytes,
    verification_raw: bytes,
    model_raw: bytes,
    revision_raw: bytes,
    correction_raw: bytes,
    projections_raw: bytes,
    raw_descriptors: Mapping[str, RawArtifactDescriptor],
    spec: ArchiveInventorySpec,
    limits: ArchiveResourceLimits,
) -> CandidateIdentitySummary:
    """Run inherited season_verification_v2 and archive boundary checks across all artifacts."""
    if len(raw_descriptors) > limits.max_artifact_count:
        raise ArchiveResourceLimitError(
            f"artifact count {len(raw_descriptors)} exceeds max_artifact_count={limits.max_artifact_count}"
        )
    total_raw_bytes = sum(d.raw_size_bytes for d in raw_descriptors.values())
    if total_raw_bytes > limits.max_total_bundle_raw_bytes:
        raise ArchiveResourceLimitError(
            f"total raw bundle size {total_raw_bytes} exceeds "
            f"max_total_bundle_raw_bytes={limits.max_total_bundle_raw_bytes}"
        )

    run_manifest_doc = strict_json_object_loads(
        run_manifest_raw,
        max_bytes=limits.max_control_json_bytes,
        label="run-manifest.json",
    )
    verification_doc = strict_json_object_loads(
        verification_raw,
        max_bytes=limits.max_control_json_bytes,
        label="verification.json",
    )
    model_doc = strict_json_object_loads(
        model_raw,
        max_bytes=limits.max_control_json_bytes,
        label="model-manifest.json",
    )
    revision_doc = strict_json_object_loads(
        revision_raw,
        max_bytes=limits.max_control_json_bytes,
        label="revision-manifest.json",
    )
    correction_doc = strict_json_object_loads(
        correction_raw,
        max_bytes=limits.max_control_json_bytes,
        label="correction-report.json",
    )
    projections_doc = strict_json_object_loads(
        projections_raw,
        max_bytes=limits.max_projection_json_bytes,
        label="serving-projections.json",
    )

    try:
        season_manifest.validate_model(model_doc)
    except (KeyError, TypeError, ValueError) as err:
        raise ArchiveValidationError(f"invalid model-manifest.json: {err}") from err
    try:
        season_manifest.validate_revision(revision_doc)
    except (KeyError, TypeError, ValueError) as err:
        raise ArchiveValidationError(f"invalid revision-manifest.json: {err}") from err

    has_pinned_exceptions = (
        spec.supports_pinned_score_exceptions
        and "score_reconciliation_exceptions" in revision_doc
    )
    expected_keys = {
        item.key for item in (*spec.control_items, *spec.output_ref_items)
    } | ({"score_reconciliation_exceptions"} if has_pinned_exceptions else set())
    if set(raw_descriptors) != expected_keys:
        missing = sorted(expected_keys - set(raw_descriptors))
        extra = sorted(set(raw_descriptors) - expected_keys)
        raise ArchiveInventoryError(
            f"archive inventory mismatch: missing={missing}, unexpected={extra}"
        )

    logical_uris = [d.logical_uri for d in raw_descriptors.values()]
    if len(set(logical_uris)) != len(logical_uris):
        raise ArchiveInventoryError(
            "duplicate logical_uri detected in artifact inventory"
        )
    restore_paths = [d.relative_restore_path for d in raw_descriptors.values()]
    if len(set(restore_paths)) != len(restore_paths):
        raise ArchiveInventoryError(
            "duplicate relative_restore_path detected in artifact inventory"
        )
    for d in raw_descriptors.values():
        validate_relative_posix_path(d.relative_restore_path)
        if not is_hex64(d.raw_sha256):
            raise ArchiveValidationError(f"invalid raw_sha256 on {d.key!r}")

    if run_manifest_doc.get("schema_version") != "season_run_v1":
        raise ArchiveSchemaError(
            f"unsupported run-manifest schema_version: {run_manifest_doc.get('schema_version')!r}"
        )
    if run_manifest_doc.get("state") != "prepared":
        raise ArchiveValidationError(
            f"run-manifest state must be 'prepared', got {run_manifest_doc.get('state')!r}"
        )
    identity_raw = run_manifest_doc.get("identity")
    if (
        not isinstance(identity_raw, Mapping)
        or set(identity_raw) != _REQUIRED_IDENTITY_KEYS
    ):
        raise ArchiveSchemaError("run-manifest identity missing required fields")
    identity = dict(identity_raw)

    for int_field in ("season", "through_week", "active_week"):
        val = identity[int_field]
        if not isinstance(val, int) or isinstance(val, bool):
            raise ArchiveValidationError(f"identity.{int_field} must be an integer")
    if identity["season"] != revision_doc.get("season"):
        raise ArchiveValidationError(
            "identity.season differs from revision-manifest.json season"
        )
    if not is_hex40(identity["code_sha"]):
        raise ArchiveValidationError("identity.code_sha must be a 40-hex commit SHA")
    for sha_field in (
        "model_manifest_sha256",
        "revision_manifest_sha256",
        "grading_policy_sha256",
        "config_sha",
    ):
        if not is_hex64(identity[sha_field]):
            raise ArchiveValidationError(
                f"identity.{sha_field} must be a 64-hex SHA-256"
            )
    if identity["next_week_mode"] not in {"live", "reconstructed"}:
        raise ArchiveValidationError("invalid identity.next_week_mode")

    for k, v in identity.items():
        if k not in run_manifest_doc or run_manifest_doc[k] != v:
            raise ArchiveValidationError(
                f"top-level run-manifest field {k!r} differs from nested identity[{k!r}]"
            )

    run_id = derive_run_id(identity)
    if run_manifest_doc.get("release_id") != run_id:
        raise ArchiveValidationError(
            f"run-manifest release_id {run_manifest_doc.get('release_id')!r} != derived {run_id!r}"
        )

    expected_run_logical = f"season-run:{run_id}/run-manifest.json"
    expected_ver_logical = f"season-run:{run_id}/verification.json"
    if (
        run_manifest_doc.get("run_manifest_logical_uri") != expected_run_logical
        or raw_descriptors["run_manifest"].logical_uri != expected_run_logical
    ):
        raise ArchiveValidationError("invalid run_manifest_logical_uri")
    if (
        run_manifest_doc.get("verification_logical_uri") != expected_ver_logical
        or raw_descriptors["verification_report"].logical_uri != expected_ver_logical
    ):
        raise ArchiveValidationError("invalid verification_logical_uri")

    validate_allowlisted_uri_invariants(
        run_manifest_doc,
        verification_doc,
        verification_raw_sha256=raw_descriptors["verification_report"].raw_sha256,
        spec=spec,
    )

    output_refs = run_manifest_doc["output_refs"]
    for item in spec.output_ref_items:
        ref = output_refs[item.key]
        if set(ref) != {"uri", "logical_uri", "sha256", "rows"}:
            raise ArchiveSchemaError(
                f"output_refs[{item.key!r}] has missing or extra keys"
            )
        expected_logical = f"season-run:{run_id}/{item.filename}"
        if (
            ref["logical_uri"] != expected_logical
            or raw_descriptors[item.key].logical_uri != expected_logical
        ):
            raise ArchiveInventoryError(
                f"output_refs[{item.key!r}] logical_uri != {expected_logical!r}"
            )
        if ref["sha256"] != raw_descriptors[item.key].raw_sha256:
            raise ArchiveIntegrityError(
                f"output_refs[{item.key!r}] sha256 != artifact raw_sha256"
            )
        rows_val = ref["rows"]
        if not isinstance(rows_val, int) or isinstance(rows_val, bool) or rows_val < 0:
            raise ArchiveInventoryError(
                f"output_refs[{item.key!r}] rows must be a non-negative integer"
            )
        if rows_val != raw_descriptors[item.key].rows:
            raise ArchiveInventoryError(
                f"output_refs[{item.key!r}] rows {rows_val} != observed {raw_descriptors[item.key].rows}"
            )

    for single_doc_key in ("model_manifest", "revision_manifest", "correction_report"):
        if raw_descriptors[single_doc_key].rows != 1:
            raise ArchiveInventoryError(f"{single_doc_key} rows must equal 1")

    if (
        identity["model_manifest_sha256"]
        != raw_descriptors["model_manifest"].raw_sha256
    ):
        raise ArchiveIntegrityError(
            "identity.model_manifest_sha256 differs from model-manifest.json bytes"
        )
    if (
        identity["revision_manifest_sha256"]
        != raw_descriptors["revision_manifest"].raw_sha256
    ):
        raise ArchiveIntegrityError(
            "identity.revision_manifest_sha256 differs from revision-manifest.json bytes"
        )

    derived_identities = season_verification.lineage_identities(identity, output_refs)
    if run_manifest_doc.get("identities") != derived_identities:
        raise ArchiveValidationError(
            "run-manifest identities differ from recomputed rating/measurement lineage identities"
        )

    if has_pinned_exceptions:
        exc_ref = revision_doc["score_reconciliation_exceptions"]
        exc_segments = validate_relative_posix_path(exc_ref["uri"])
        exc_clean = "/".join(exc_segments)
        exc_desc = raw_descriptors["score_reconciliation_exceptions"]
        if exc_desc.raw_sha256 != exc_ref["sha256"]:
            raise ArchiveIntegrityError(
                "score_reconciliation_exceptions sha256 differs from revision manifest pin"
            )
        if exc_desc.logical_uri != f"season-pinned:{exc_clean}":
            raise ArchiveInventoryError(
                "score_reconciliation_exceptions logical_uri mismatch"
            )
        if exc_desc.relative_restore_path != f"pinned/{exc_clean}":
            raise ArchiveInventoryError(
                "score_reconciliation_exceptions relative_restore_path mismatch"
            )

    if correction_doc.get("schema_version") != "season_correction_report_v1":
        raise ArchiveSchemaError("unsupported correction-report.json schema_version")
    if (
        correction_doc.get("revision_manifest_sha256")
        != identity["revision_manifest_sha256"]
    ):
        raise ArchiveValidationError(
            "correction-report.json revision_manifest_sha256 mismatch"
        )

    if "prediction_runs" not in projections_doc or any(
        not isinstance(rows, list) for rows in projections_doc.values()
    ):
        raise ArchiveValidationError(
            "serving-projections.json must map prediction_runs and projection tables to row lists"
        )
    observed_proj_rows = sum(len(rows) for rows in projections_doc.values())
    if raw_descriptors["serving_projections"].rows != observed_proj_rows:
        raise ArchiveInventoryError(
            f"serving_projections rows {raw_descriptors['serving_projections'].rows} "
            f"!= actual row sum {observed_proj_rows}"
        )

    try:
        projection_set = recognized_projection_set(
            set(projections_doc) - {"prediction_runs"}
        )
    except ValueError as err:
        raise ArchiveValidationError(f"unrecognized projection_set: {err}") from err

    try:
        season_verification.validate_report(
            verification_doc,
            projections=projections_doc,
            manifest=run_manifest_doc,
        )
    except (season_verification.VerificationError, ValueError) as err:
        raise ArchiveValidationError(
            f"season_verification_v2 report validation failed: {err}"
        ) from err

    recomputed_proj_checks = {
        table: season_release.projection_check(projections_doc[table])
        for table in PROJECTION_SETS[projection_set]
    }
    if verification_doc.get("projection_checks") != recomputed_proj_checks:
        raise ArchiveValidationError(
            "verification.json projection_checks differ from recomputed table digests"
        )

    _, required_prepare_checks = season_verification.REQUIRED_CHECK_SETS[projection_set]
    if "chart_yardage_recomputed" in required_prepare_checks:
        byplay = revision_doc.get("inputs", {}).get("byplay", {})
        observed = (
            verification_doc.get("checks", {})
            .get("chart_yardage_recomputed", {})
            .get("observed", {})
        )
        yardage_digest = recomputed_proj_checks["team_game_yardage"]
        if (observed.get("projection_sha256"), observed.get("rows")) != (
            yardage_digest["sha256"],
            yardage_digest["rows"],
        ):
            raise ArchiveValidationError(
                "chart_yardage_recomputed evidence does not match team_game_yardage digest"
            )
        if (observed.get("byplay_uri"), observed.get("byplay_sha256")) != (
            byplay.get("uri"),
            byplay.get("sha256"),
        ):
            raise ArchiveValidationError(
                "chart_yardage_recomputed evidence does not match revision byplay pin"
            )

    active_week = int(identity["active_week"])
    if epa_source(projection_set) == "cfbfastr":
        ppa_errs = ppa_problems(projections_doc)
        if ppa_errs:
            raise ArchiveValidationError(
                f"cfbfastR projection_set {projection_set} carries forbidden PPA values: {ppa_errs}"
            )
        if active_week > 0 and (
            not projections_doc["team_game_epa"]
            or not projections_doc["team_epa_snapshots"]
        ):
            raise ArchiveValidationError(
                f"{projection_set} EPA tables must be non-empty when active_week > 0"
            )
    if projection_set != "core_v1":
        if not projections_doc["team_season_roster"]:
            raise ArchiveValidationError("team_season_roster must be non-empty")
        if active_week > 0:
            if not projections_doc["team_game_stats"]:
                raise ArchiveValidationError(
                    "team_game_stats must be non-empty when active_week > 0"
                )
            if (
                "team_game_yardage" in PROJECTION_SETS[projection_set]
                and not projections_doc["team_game_yardage"]
            ):
                raise ArchiveValidationError(
                    "team_game_yardage must be non-empty when active_week > 0"
                )
    if (
        "team_resume" in PROJECTION_SETS[projection_set]
        and not projections_doc["team_resume"]
    ):
        raise ArchiveValidationError("team_resume must be non-empty")

    season = int(identity["season"])
    bundle_id, bundle_sha256 = compute_bundle_identity(
        inventory_contract_version=spec.version,
        season=season,
        run_id=run_id,
        projection_set=projection_set,
        artifacts=raw_descriptors,
    )
    projection_payload_sha256 = raw_descriptors["serving_projections"].raw_sha256
    projection_checks_sha256 = compute_projection_checks_sha256(recomputed_proj_checks)
    scientific_artifacts = build_scientific_artifacts_map(raw_descriptors, spec=spec)
    scientific_content_sha256 = compute_scientific_content_sha256(
        identity=identity,
        identities=derived_identities,
        projection_set=projection_set,
        projection_payload_sha256=projection_payload_sha256,
        projection_checks=recomputed_proj_checks,
        scientific_artifacts=scientific_artifacts,
    )
    control_invariant_sha, control_field_digests = compute_control_allowlist_digests(
        run_manifest_doc,
        verification_doc,
        verification_raw_sha256=raw_descriptors["verification_report"].raw_sha256,
        spec=spec,
    )
    scrubbed_run, scrubbed_ver = scrub_allowlisted_control_uris(
        run_manifest_doc,
        verification_doc,
        verification_raw_sha256=raw_descriptors["verification_report"].raw_sha256,
        spec=spec,
    )

    return CandidateIdentitySummary(
        season=season,
        run_id=run_id,
        bundle_id=bundle_id,
        bundle_sha256=bundle_sha256,
        projection_set=projection_set,
        identity=identity,
        identities=derived_identities,
        run_manifest_sha256=raw_descriptors["run_manifest"].raw_sha256,
        verification_sha256=raw_descriptors["verification_report"].raw_sha256,
        correction_report_sha256=raw_descriptors["correction_report"].raw_sha256,
        projection_payload_sha256=projection_payload_sha256,
        projection_checks_sha256=projection_checks_sha256,
        scientific_content_sha256=scientific_content_sha256,
        scientific_artifacts=scientific_artifacts,
        control_allowlist_invariant_sha256=control_invariant_sha,
        control_field_digests=control_field_digests,
        scrubbed_control_docs={
            "run_manifest": scrubbed_run,
            "verification": scrubbed_ver,
        },
    )


def _load_and_parse_archive_manifest(
    store: ArchiveStoreReader,
    bundle_id: str,
) -> tuple[ArchiveManifest, bytes, str]:
    manifest_bytes = store.read_archive_manifest_bytes(bundle_id)
    manifest_doc = strict_json_object_loads(
        manifest_bytes,
        max_bytes=store.limits.max_manifest_bytes,
        label=f"bundles/{bundle_id}/archive-manifest.json",
    )
    manifest = ArchiveManifest.from_dict(manifest_doc)
    if manifest.bundle_id != bundle_id:
        raise ArchiveIntegrityError(
            f"archive-manifest bundle_id {manifest.bundle_id!r} != path {bundle_id!r}"
        )
    manifest_sha256 = compute_archive_manifest_sha256(manifest_bytes)
    return manifest, manifest_bytes, manifest_sha256


def inspect_archive_bundle(
    store: ArchiveStoreReader,
    bundle_id: str,
) -> ArchiveInspectionSummary:
    """Inspect archive-manifest.json metadata and registration state without decompressing blobs."""
    manifest, _manifest_bytes, manifest_sha256 = _load_and_parse_archive_manifest(
        store, bundle_id
    )
    registered = store.has_scientific_identity(
        manifest.season, manifest.run_id
    ) and store.has_bundle_registration(
        manifest.season, manifest.run_id, manifest.bundle_id
    )
    return ArchiveInspectionSummary(
        bundle_id=manifest.bundle_id,
        bundle_sha256=manifest.bundle_sha256,
        archive_manifest_sha256=manifest_sha256,
        season=manifest.season,
        run_id=manifest.run_id,
        projection_set=manifest.projection_set,
        capabilities=tuple(ArchiveCapability(c) for c in manifest.capabilities),
        registered=registered,
        artifact_keys=tuple(sorted(manifest.artifacts)),
        total_raw_size_bytes=manifest.total_raw_size_bytes,
        total_stored_size_bytes=manifest.total_stored_size_bytes,
        manifest=manifest,
    )


def load_scrubbed_control_docs_from_bundle(
    store: ArchiveStoreReader,
    bundle_id: str,
) -> dict[str, Any]:
    """Decompress run-manifest.json and verification.json of an existing bundle for Class A/B diffing."""
    manifest, _, _ = _load_and_parse_archive_manifest(store, bundle_id)
    spec = get_inventory_spec(manifest.inventory_contract_version)
    limits = store.limits
    control_bytes: dict[str, bytes] = {}
    for key in ("run_manifest", "verification_report"):
        rec = manifest.artifacts[key]
        if rec.raw_size_bytes > limits.max_control_json_bytes:
            raise ArchiveResourceLimitError(
                f"{key} raw_size_bytes exceeds max_control_json_bytes"
            )
        chunks: list[bytes] = []
        decompress_stream(
            store.stream_blob(rec.stored_sha256),
            chunks.append,
            codec=rec.codec,
            limits=limits,
            max_raw_bytes=limits.max_control_json_bytes,
            expected_stored_sha256=rec.stored_sha256,
            expected_stored_size_bytes=rec.stored_size_bytes,
            expected_raw_sha256=rec.raw_sha256,
            expected_raw_size_bytes=rec.raw_size_bytes,
            label=f"{bundle_id}:{key}",
        )
        control_bytes[key] = b"".join(chunks)

    run_doc = strict_json_object_loads(
        control_bytes["run_manifest"],
        max_bytes=limits.max_control_json_bytes,
        label="run-manifest.json",
    )
    ver_doc = strict_json_object_loads(
        control_bytes["verification_report"],
        max_bytes=limits.max_control_json_bytes,
        label="verification.json",
    )
    scrubbed_run, scrubbed_ver = scrub_allowlisted_control_uris(
        run_doc,
        ver_doc,
        verification_raw_sha256=manifest.artifacts["verification_report"].raw_sha256,
        spec=spec,
    )
    return {"run_manifest": scrubbed_run, "verification": scrubbed_ver}


def _authenticate_against_anchor(
    anchor: TrustedArchiveAnchor,
    *,
    summary: CandidateIdentitySummary,
    manifest: ArchiveManifest,
    archive_manifest_sha256: str,
) -> tuple[TrustStatus, bool, bool]:
    anchor.validate_well_formed()
    checks: list[tuple[str, Any, Any]] = [
        ("run_id", summary.run_id, anchor.run_id),
        ("season", summary.season, anchor.season),
        (
            "run_manifest_sha256",
            summary.run_manifest_sha256,
            anchor.run_manifest_sha256,
        ),
        (
            "verification_sha256",
            summary.verification_sha256,
            anchor.verification_sha256,
        ),
    ]
    if anchor.projection_payload_sha256 is not None:
        checks.append(
            (
                "projection_payload_sha256",
                summary.projection_payload_sha256,
                anchor.projection_payload_sha256,
            )
        )
    if anchor.expected_readback_sha256 is not None:
        checks.append(
            (
                "expected_readback_sha256",
                summary.projection_checks_sha256,
                anchor.expected_readback_sha256,
            )
        )
    if anchor.bundle_id is not None:
        checks.append(("bundle_id", summary.bundle_id, anchor.bundle_id))
    if anchor.model_manifest_sha256 is not None:
        checks.append(
            (
                "model_manifest_sha256",
                manifest.model_manifest_sha256,
                anchor.model_manifest_sha256,
            )
        )
    if anchor.revision_manifest_sha256 is not None:
        checks.append(
            (
                "revision_manifest_sha256",
                manifest.revision_manifest_sha256,
                anchor.revision_manifest_sha256,
            )
        )
    if anchor.scientific_content_sha256 is not None:
        checks.append(
            (
                "scientific_content_sha256",
                summary.scientific_content_sha256,
                anchor.scientific_content_sha256,
            )
        )
    if anchor.archive_manifest_sha256 is not None:
        checks.append(
            (
                "archive_manifest_sha256",
                archive_manifest_sha256,
                anchor.archive_manifest_sha256,
            )
        )
    for field_name, actual, expected in checks:
        if actual != expected:
            raise UntrustedArchiveError(
                f"TrustedArchiveAnchor mismatch on {field_name}: "
                f"archive has {actual!r}, anchor expects {expected!r}"
            )
    manifest_rep_auth = anchor.archive_manifest_sha256 is not None
    return TrustStatus.AUTHENTICATED, True, manifest_rep_auth


def verify_archive_bundle(
    store: ArchiveStoreReader,
    bundle_id: str,
    *,
    anchor: TrustedArchiveAnchor | None = None,
    require_registered: bool = True,
) -> ArchiveVerificationReport:
    """Recompute every digest, row count, identity, capability, and season_verification_v2 check."""
    if anchor is not None:
        anchor.validate_well_formed()

    limits = store.limits
    manifest, _manifest_bytes, archive_manifest_sha256 = (
        _load_and_parse_archive_manifest(store, bundle_id)
    )
    spec = get_inventory_spec(manifest.inventory_contract_version)

    if len(manifest.artifacts) > limits.max_artifact_count:
        raise ArchiveResourceLimitError(
            f"manifest artifact count {len(manifest.artifacts)} exceeds {limits.max_artifact_count}"
        )
    if manifest.total_raw_size_bytes > limits.max_total_bundle_raw_bytes:
        raise ArchiveResourceLimitError(
            f"manifest total_raw_size_bytes {manifest.total_raw_size_bytes} exceeds "
            f"{limits.max_total_bundle_raw_bytes}"
        )
    if manifest.total_stored_size_bytes > limits.max_total_bundle_stored_bytes:
        raise ArchiveResourceLimitError(
            f"manifest total_stored_size_bytes {manifest.total_stored_size_bytes} exceeds "
            f"{limits.max_total_bundle_stored_bytes}"
        )

    has_claim = store.has_scientific_identity(manifest.season, manifest.run_id)
    has_reg = store.has_bundle_registration(
        manifest.season, manifest.run_id, manifest.bundle_id
    )
    registered = has_claim and has_reg
    if require_registered and not registered:
        raise IncompleteBundleRegistrationError(
            f"bundle {bundle_id} is uncommitted (has_claim={has_claim}, has_registration={has_reg})"
        )

    running_raw = 0
    running_stored = 0
    recomputed_descriptors: dict[str, RawArtifactDescriptor] = {}
    json_blobs: dict[str, bytes] = {}

    for key, rec in sorted(manifest.artifacts.items()):
        validate_supported_codec(rec.codec)
        validate_relative_posix_path(rec.relative_restore_path)
        if not is_hex64(rec.raw_sha256) or not is_hex64(rec.stored_sha256):
            raise ArchiveSchemaError(f"artifact {key!r} carries non-hex64 sha256")
        if rec.raw_size_bytes > limits.max_single_artifact_raw_bytes:
            raise ArchiveResourceLimitError(
                f"artifact {key!r} raw_size_bytes {rec.raw_size_bytes} exceeds "
                f"{limits.max_single_artifact_raw_bytes}"
            )
        if rec.stored_size_bytes > limits.max_compressed_artifact_bytes:
            raise ArchiveResourceLimitError(
                f"artifact {key!r} stored_size_bytes {rec.stored_size_bytes} exceeds "
                f"{limits.max_compressed_artifact_bytes}"
            )
        running_raw += rec.raw_size_bytes
        running_stored += rec.stored_size_bytes
        if running_raw > limits.max_total_bundle_raw_bytes:
            raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")
        if running_stored > limits.max_total_bundle_stored_bytes:
            raise ArchiveResourceLimitError("aggregate stored bundle budget exceeded")

        if rec.format == ArtifactFormat.PARQUET.value:
            with store.open_scratch_file(prefix=f"verify-{key}") as (
                scratch_fd,
                write_scratch,
            ):
                stats = decompress_stream(
                    store.stream_blob(rec.stored_sha256),
                    write_scratch,
                    codec=rec.codec,
                    limits=limits,
                    expected_stored_sha256=rec.stored_sha256,
                    expected_stored_size_bytes=rec.stored_size_bytes,
                    expected_raw_sha256=rec.raw_sha256,
                    expected_raw_size_bytes=rec.raw_size_bytes,
                    label=f"{bundle_id}:{key}",
                )
                observed_rows = validate_parquet_fd(
                    scratch_fd,
                    stats.raw_size_bytes,
                    expected_rows=rec.rows,
                    limits=limits,
                    label=f"{bundle_id}:{key}",
                )
        elif rec.format == ArtifactFormat.JSON.value:
            json_budget = (
                limits.max_projection_json_bytes
                if key == "serving_projections"
                else limits.max_control_json_bytes
            )
            if rec.raw_size_bytes > json_budget:
                raise ArchiveResourceLimitError(
                    f"{key}: raw_size_bytes {rec.raw_size_bytes} exceeds JSON budget {json_budget}"
                )
            buf: list[bytes] = []
            stats = decompress_stream(
                store.stream_blob(rec.stored_sha256),
                buf.append,
                codec=rec.codec,
                limits=limits,
                max_raw_bytes=json_budget,
                expected_stored_sha256=rec.stored_sha256,
                expected_stored_size_bytes=rec.stored_size_bytes,
                expected_raw_sha256=rec.raw_sha256,
                expected_raw_size_bytes=rec.raw_size_bytes,
                label=f"{bundle_id}:{key}",
            )
            raw_json = b"".join(buf)
            json_blobs[key] = raw_json
            if key == "score_reconciliation_exceptions":
                observed_rows = validate_score_exceptions_bytes(raw_json, limits=limits)
                if rec.rows != observed_rows:
                    raise ArchiveInventoryError(
                        f"score_reconciliation_exceptions rows {rec.rows} != {observed_rows}"
                    )
            else:
                observed_rows = rec.rows
        else:
            raise ArchiveSchemaError(f"unsupported artifact format {rec.format!r}")

        recomputed_descriptors[key] = RawArtifactDescriptor(
            key=key,
            role=rec.role,
            format=rec.format,
            logical_uri=rec.logical_uri,
            relative_restore_path=rec.relative_restore_path,
            raw_sha256=stats.raw_sha256,
            raw_size_bytes=stats.raw_size_bytes,
            rows=observed_rows,
        )

    if running_raw != manifest.total_raw_size_bytes:
        raise ArchiveIntegrityError(
            f"manifest total_raw_size_bytes {manifest.total_raw_size_bytes} != {running_raw}"
        )
    if running_stored != manifest.total_stored_size_bytes:
        raise ArchiveIntegrityError(
            f"manifest total_stored_size_bytes {manifest.total_stored_size_bytes} != {running_stored}"
        )

    for required_json in (
        "run_manifest",
        "verification_report",
        "model_manifest",
        "revision_manifest",
        "correction_report",
        "serving_projections",
    ):
        if required_json not in json_blobs:
            raise ArchiveInventoryError(
                f"missing required JSON artifact {required_json!r}"
            )

    summary = validate_candidate_documents(
        run_manifest_raw=json_blobs["run_manifest"],
        verification_raw=json_blobs["verification_report"],
        model_raw=json_blobs["model_manifest"],
        revision_raw=json_blobs["revision_manifest"],
        correction_raw=json_blobs["correction_report"],
        projections_raw=json_blobs["serving_projections"],
        raw_descriptors=recomputed_descriptors,
        spec=spec,
        limits=limits,
    )

    manifest_assertions: tuple[tuple[str, Any, Any], ...] = (
        ("bundle_id", manifest.bundle_id, summary.bundle_id),
        ("bundle_sha256", manifest.bundle_sha256, summary.bundle_sha256),
        ("season", manifest.season, summary.season),
        ("run_id", manifest.run_id, summary.run_id),
        ("projection_set", manifest.projection_set, summary.projection_set),
        ("identity", manifest.identity, summary.identity),
        ("identities", manifest.identities, summary.identities),
        (
            "run_manifest_sha256",
            manifest.run_manifest_sha256,
            summary.run_manifest_sha256,
        ),
        (
            "verification_sha256",
            manifest.verification_sha256,
            summary.verification_sha256,
        ),
        (
            "model_manifest_sha256",
            manifest.model_manifest_sha256,
            recomputed_descriptors["model_manifest"].raw_sha256,
        ),
        (
            "revision_manifest_sha256",
            manifest.revision_manifest_sha256,
            recomputed_descriptors["revision_manifest"].raw_sha256,
        ),
        (
            "correction_report_sha256",
            manifest.correction_report_sha256,
            summary.correction_report_sha256,
        ),
        (
            "projection_payload_sha256",
            manifest.projection_payload_sha256,
            summary.projection_payload_sha256,
        ),
        (
            "projection_checks_sha256",
            manifest.projection_checks_sha256,
            summary.projection_checks_sha256,
        ),
        (
            "scientific_content_sha256",
            manifest.scientific_content_sha256,
            summary.scientific_content_sha256,
        ),
        (
            "control_allowlist_invariant_sha256",
            manifest.control_allowlist_invariant_sha256,
            summary.control_allowlist_invariant_sha256,
        ),
    )
    for field_name, recorded_val, recomputed_val in manifest_assertions:
        if recorded_val != recomputed_val:
            raise ArchiveIntegrityError(
                f"archive-manifest {field_name} mismatch: "
                f"recorded {recorded_val!r} != recomputed {recomputed_val!r}"
            )

    if registered:
        claim_doc = strict_json_object_loads(
            store.read_scientific_identity_bytes(summary.season, summary.run_id),
            max_bytes=limits.max_manifest_bytes,
            label="scientific-identity.json",
        )
        claim = ScientificIdentityClaim.from_dict(claim_doc)
        if (
            claim.run_id != summary.run_id
            or claim.season != summary.season
            or claim.scientific_content_sha256 != summary.scientific_content_sha256
            or claim.correction_report_sha256 != summary.correction_report_sha256
            or claim.control_allowlist_invariant_sha256
            != summary.control_allowlist_invariant_sha256
        ):
            raise ArchiveIntegrityError(
                "registered bundle disagrees with run scientific-identity.json claim"
            )
        reg_doc = strict_json_object_loads(
            store.read_bundle_registration_bytes(
                summary.season, summary.run_id, summary.bundle_id
            ),
            max_bytes=limits.max_manifest_bytes,
            label="bundle-registration.json",
        )
        reg = BundleRegistrationRecord.from_dict(reg_doc)
        if (
            reg.bundle_id != summary.bundle_id
            or reg.run_id != summary.run_id
            or reg.season != summary.season
            or reg.archive_manifest_sha256 != archive_manifest_sha256
            or reg.run_manifest_sha256 != summary.run_manifest_sha256
            or reg.verification_sha256 != summary.verification_sha256
            or reg.projection_payload_sha256 != summary.projection_payload_sha256
            or reg.projection_checks_sha256 != summary.projection_checks_sha256
            or reg.scientific_content_sha256 != summary.scientific_content_sha256
        ):
            raise ArchiveIntegrityError(
                "bundle registration record disagrees with verified archive-manifest.json"
            )

    if anchor is None:
        trust_status = TrustStatus.SELF_CONSISTENT_UNANCHORED
        content_auth = False
        manifest_rep_auth = False
    else:
        trust_status, content_auth, manifest_rep_auth = _authenticate_against_anchor(
            anchor,
            summary=summary,
            manifest=manifest,
            archive_manifest_sha256=archive_manifest_sha256,
        )

    return ArchiveVerificationReport(
        bundle_id=summary.bundle_id,
        bundle_sha256=summary.bundle_sha256,
        archive_manifest_sha256=archive_manifest_sha256,
        season=summary.season,
        run_id=summary.run_id,
        projection_set=summary.projection_set,
        capabilities=N1A_CAPABILITIES,
        trust_status=trust_status,
        content_authenticated=content_auth,
        manifest_representation_authenticated=manifest_rep_auth,
        registered=registered,
        artifact_count=len(recomputed_descriptors),
        total_raw_size_bytes=running_raw,
        total_stored_size_bytes=running_stored,
        run_manifest_sha256=summary.run_manifest_sha256,
        verification_sha256=summary.verification_sha256,
        projection_payload_sha256=summary.projection_payload_sha256,
        projection_checks_sha256=summary.projection_checks_sha256,
        scientific_content_sha256=summary.scientific_content_sha256,
    )


def resolve_run_bundle(
    store: ArchiveStoreReader,
    season: int,
    run_id: str,
    *,
    bundle_id: str | None = None,
    anchor: TrustedArchiveAnchor | None = None,
) -> str:
    """Resolve committed bundle_id for (season, run_id), failing closed on incomplete/ambiguous state."""
    has_claim = store.has_scientific_identity(season, run_id)
    registered_ids = store.list_registered_bundle_ids(season, run_id)

    if not has_claim and not registered_ids:
        raise ArchiveNotFoundError(f"no archive records found for {season}/{run_id}")
    if has_claim and not registered_ids:
        raise IncompleteRunPublicationError(
            f"run {season}/{run_id} has an uncommitted scientific-identity.json claim "
            "with zero registered bundles"
        )
    if not has_claim and registered_ids:
        raise ArchiveIntegrityError(
            f"run {season}/{run_id} has bundle registrations without scientific-identity.json"
        )

    claim_doc = strict_json_object_loads(
        store.read_scientific_identity_bytes(season, run_id),
        max_bytes=store.limits.max_manifest_bytes,
        label="scientific-identity.json",
    )
    claim = ScientificIdentityClaim.from_dict(claim_doc)
    if claim.season != season or claim.run_id != run_id:
        raise ArchiveIntegrityError(
            f"scientific-identity.json scope ({claim.season}/{claim.run_id}) "
            f"does not match lookup ({season}/{run_id})"
        )

    if bundle_id is not None:
        if bundle_id not in registered_ids:
            raise IncompleteBundleRegistrationError(
                f"bundle {bundle_id} is not registered under {season}/{run_id}"
            )
        if anchor is not None:
            verify_archive_bundle(
                store, bundle_id, anchor=anchor, require_registered=True
            )
        return bundle_id

    if anchor is not None:
        anchor.validate_well_formed()
        if anchor.run_id != run_id or anchor.season != season:
            raise UntrustedArchiveError(
                f"anchor ({anchor.season}/{anchor.run_id}) does not match lookup ({season}/{run_id})"
            )
        candidates: list[str] = []
        for bid in registered_ids:
            reg_doc = strict_json_object_loads(
                store.read_bundle_registration_bytes(season, run_id, bid),
                max_bytes=store.limits.max_manifest_bytes,
                label="bundle-registration.json",
            )
            reg = BundleRegistrationRecord.from_dict(reg_doc)
            if (
                reg.run_manifest_sha256 == anchor.run_manifest_sha256
                and reg.verification_sha256 == anchor.verification_sha256
                and (anchor.bundle_id is None or reg.bundle_id == anchor.bundle_id)
                and (
                    anchor.archive_manifest_sha256 is None
                    or reg.archive_manifest_sha256 == anchor.archive_manifest_sha256
                )
            ):
                candidates.append(bid)
        if not candidates:
            raise UntrustedArchiveError(
                f"no registered bundle under {season}/{run_id} matches TrustedArchiveAnchor"
            )
        if len(candidates) > 1:
            raise AmbiguousRunArchiveError(
                f"multiple bundles under {season}/{run_id} match anchor: {candidates}"
            )
        matched = candidates[0]
        verify_archive_bundle(store, matched, anchor=anchor, require_registered=True)
        return matched

    if len(registered_ids) > 1:
        raise AmbiguousRunArchiveError(
            f"run {season}/{run_id} has {len(registered_ids)} registered URI-variant bundles "
            f"{registered_ids}; supply explicit bundle_id or TrustedArchiveAnchor"
        )
    sole_bundle_id = registered_ids[0]
    sole_reg_doc = strict_json_object_loads(
        store.read_bundle_registration_bytes(season, run_id, sole_bundle_id),
        max_bytes=store.limits.max_manifest_bytes,
        label="bundle-registration.json",
    )
    sole_reg = BundleRegistrationRecord.from_dict(sole_reg_doc)
    if (
        sole_reg.season != season
        or sole_reg.run_id != run_id
        or sole_reg.bundle_id != sole_bundle_id
    ):
        raise ArchiveIntegrityError(
            f"bundle registration for {season}/{run_id}/{sole_bundle_id} has mismatched scope"
        )
    return sole_bundle_id


def resolve_release_binding(
    store: ArchiveStoreReader,
    environment: str,
    release_id: str,
    *,
    anchor: TrustedArchiveAnchor | None = None,
) -> ReleaseBindingRecord:
    """Resolve and cross-validate a release binding against run registration and optional anchor."""
    if anchor is not None:
        anchor.validate_well_formed()

    raw_binding = store.read_release_binding_bytes(environment, release_id)
    binding_doc = strict_json_object_loads(
        raw_binding,
        max_bytes=store.limits.max_manifest_bytes,
        label=f"releases/{environment}/{release_id}/binding.json",
    )
    binding = ReleaseBindingRecord.from_dict(binding_doc)

    if binding.environment != environment or binding.release_id != release_id:
        raise ArchiveIntegrityError(
            f"release binding ({binding.environment}/{binding.release_id}) does not match "
            f"requested ({environment}/{release_id})"
        )
    expected_rel_id = compute_release_id(environment, binding.run_id)
    if binding.release_id != expected_rel_id:
        raise ArchiveIntegrityError(
            f"release binding release_id {binding.release_id!r} != {expected_rel_id!r}"
        )

    has_claim = store.has_scientific_identity(binding.season, binding.run_id)
    has_reg = store.has_bundle_registration(
        binding.season, binding.run_id, binding.bundle_id
    )
    if not has_claim or not has_reg:
        raise IncompleteBundleRegistrationError(
            f"release binding {environment}/{release_id} references uncommitted bundle "
            f"{binding.bundle_id} (has_claim={has_claim}, has_registration={has_reg})"
        )

    claim_doc = strict_json_object_loads(
        store.read_scientific_identity_bytes(binding.season, binding.run_id),
        max_bytes=store.limits.max_manifest_bytes,
        label="scientific-identity.json",
    )
    claim = ScientificIdentityClaim.from_dict(claim_doc)
    if (
        claim.season != binding.season
        or claim.run_id != binding.run_id
        or claim.projection_payload_sha256 != binding.projection_payload_sha256
        or claim.projection_checks_sha256 != binding.projection_checks_sha256
    ):
        raise ArchiveIntegrityError(
            "release binding disagrees with scientific-identity.json"
        )

    reg_doc = strict_json_object_loads(
        store.read_bundle_registration_bytes(
            binding.season, binding.run_id, binding.bundle_id
        ),
        max_bytes=store.limits.max_manifest_bytes,
        label="bundle-registration.json",
    )
    reg = BundleRegistrationRecord.from_dict(reg_doc)
    if (
        reg.season != binding.season
        or reg.run_id != binding.run_id
        or reg.bundle_id != binding.bundle_id
        or reg.archive_manifest_sha256 != binding.archive_manifest_sha256
        or reg.run_manifest_sha256 != binding.run_manifest_sha256
        or reg.verification_sha256 != binding.verification_sha256
        or reg.projection_payload_sha256 != binding.projection_payload_sha256
        or reg.projection_checks_sha256 != binding.projection_checks_sha256
        or reg.scientific_content_sha256 != claim.scientific_content_sha256
    ):
        raise ArchiveIntegrityError(
            f"release binding {environment}/{release_id} disagrees with bundle registration record"
        )

    if anchor is not None:
        anchor_checks: list[tuple[str, Any, Any]] = [
            ("season", binding.season, anchor.season),
            ("run_id", binding.run_id, anchor.run_id),
            (
                "run_manifest_sha256",
                binding.run_manifest_sha256,
                anchor.run_manifest_sha256,
            ),
            (
                "verification_sha256",
                binding.verification_sha256,
                anchor.verification_sha256,
            ),
        ]
        if anchor.bundle_id is not None:
            anchor_checks.append(("bundle_id", binding.bundle_id, anchor.bundle_id))
        if anchor.archive_manifest_sha256 is not None:
            anchor_checks.append(
                (
                    "archive_manifest_sha256",
                    binding.archive_manifest_sha256,
                    anchor.archive_manifest_sha256,
                )
            )
        if anchor.projection_payload_sha256 is not None:
            anchor_checks.append(
                (
                    "projection_payload_sha256",
                    binding.projection_payload_sha256,
                    anchor.projection_payload_sha256,
                )
            )
        if anchor.expected_readback_sha256 is not None:
            anchor_checks.append(
                (
                    "expected_readback_sha256",
                    binding.projection_checks_sha256,
                    anchor.expected_readback_sha256,
                )
            )
        if anchor.scientific_content_sha256 is not None:
            anchor_checks.append(
                (
                    "scientific_content_sha256",
                    claim.scientific_content_sha256,
                    anchor.scientific_content_sha256,
                )
            )
        if anchor.model_manifest_sha256 is not None:
            anchor_checks.append(
                (
                    "model_manifest_sha256",
                    claim.identity.get("model_manifest_sha256"),
                    anchor.model_manifest_sha256,
                )
            )
        if anchor.revision_manifest_sha256 is not None:
            anchor_checks.append(
                (
                    "revision_manifest_sha256",
                    claim.identity.get("revision_manifest_sha256"),
                    anchor.revision_manifest_sha256,
                )
            )
        for field_name, actual, expected in anchor_checks:
            if actual != expected:
                raise UntrustedArchiveError(
                    f"release binding {environment}/{release_id} failed TrustedArchiveAnchor "
                    f"check on {field_name}: binding has {actual!r}, anchor expects {expected!r}"
                )

    return binding


def _rollback_extracted_files(
    target_fd: int,
    extracted_rel_paths: list[str],
    created_rel_dirs: list[tuple[str, ...]],
) -> None:
    for rel_path in reversed(extracted_rel_paths):
        segments = validate_relative_posix_path(rel_path)
        with contextlib.suppress(OSError):
            parent_fd = traverse_dir_fd(target_fd, segments[:-1], create=False)
            try:
                os.unlink(segments[-1], dir_fd=parent_fd)
            finally:
                os.close(parent_fd)
    for dir_segments in sorted(created_rel_dirs, key=len, reverse=True):
        if not dir_segments:
            continue
        with contextlib.suppress(OSError):
            parent_fd = traverse_dir_fd(target_fd, dir_segments[:-1], create=False)
            try:
                os.rmdir(dir_segments[-1], dir_fd=parent_fd)
            finally:
                os.close(parent_fd)


def extract_archive_bundle(
    store: ArchiveStoreReader,
    bundle_id: str,
    target_dir: Path,
    *,
    anchor: TrustedArchiveAnchor | None = None,
    require_registered: bool = True,
) -> ArchiveExtractionResult:
    """Verify archive bundle and transactionally extract all original bytes into target_dir."""
    target_path = Path(target_dir)
    raw_target = str(target_path)
    if "\x00" in raw_target:
        raise ArchivePathSafetyError("target_dir contains NUL byte")

    created_target_dir = False
    try:
        lst = os.lstat(raw_target)
        if stat.S_ISLNK(lst.st_mode):
            raise ArchivePathSafetyError(
                f"symlink refused at extraction target_dir: {target_path}"
            )
        if not stat.S_ISDIR(lst.st_mode):
            raise ArchivePathSafetyError(
                f"extraction target_dir exists and is not a directory: {target_path}"
            )
    except FileNotFoundError:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        parent_fd = open_nofollow_dir(target_path.parent)
        try:
            os.mkdir(target_path.name, 0o755, dir_fd=parent_fd)
            fsync_dir_fd(parent_fd)
            created_target_dir = True
        finally:
            os.close(parent_fd)

    target_fd = open_nofollow_dir(target_path)
    extracted_rel_paths: list[str] = []
    created_rel_dirs: list[tuple[str, ...]] = []
    try:
        existing_files, existing_subdirs = inspect_directory_entries(target_fd)
        if existing_files or existing_subdirs:
            raise ArchivePathSafetyError(
                f"extraction target_dir must be empty: {target_path}"
            )

        report = verify_archive_bundle(
            store,
            bundle_id,
            anchor=anchor,
            require_registered=require_registered,
        )
        manifest, _, extract_manifest_sha256 = _load_and_parse_archive_manifest(
            store, bundle_id
        )
        if extract_manifest_sha256 != report.archive_manifest_sha256:
            raise ArchiveIntegrityError(
                f"TOCTOU archive-manifest.json change detected during extract of {bundle_id}: "
                f"verified={report.archive_manifest_sha256}, extracted={extract_manifest_sha256}"
            )

        known_dirs: set[tuple[str, ...]] = set()
        for key, rec in sorted(manifest.artifacts.items()):
            segments = validate_relative_posix_path(rec.relative_restore_path)
            for depth in range(1, len(segments)):
                prefix_segs = segments[:depth]
                if prefix_segs not in known_dirs:
                    known_dirs.add(prefix_segs)
                    created_rel_dirs.append(prefix_segs)

            published = atomic_link_publish_stream(
                target_fd,
                rec.relative_restore_path,
                lambda write_chunk, _rec=rec, _key=key: decompress_stream(
                    store.stream_blob(_rec.stored_sha256),
                    write_chunk,
                    codec=_rec.codec,
                    limits=store.limits,
                    expected_stored_sha256=_rec.stored_sha256,
                    expected_stored_size_bytes=_rec.stored_size_bytes,
                    expected_raw_sha256=_rec.raw_sha256,
                    expected_raw_size_bytes=_rec.raw_size_bytes,
                    label=f"extract:{bundle_id}:{_key}",
                ),
                tracker=store.temp_tracker,
            )
            if not published:
                raise ArchivePathSafetyError(
                    f"unexpected destination collision while extracting {rec.relative_restore_path!r}"
                )
            extracted_rel_paths.append(rec.relative_restore_path)

        fsync_dir_fd(target_fd)
        extracted_paths = tuple(target_path / rel for rel in extracted_rel_paths)
        return ArchiveExtractionResult(
            bundle_id=bundle_id,
            target_dir=target_path,
            extracted_paths=extracted_paths,
            verification_report=report,
        )
    except BaseException:
        _rollback_extracted_files(target_fd, extracted_rel_paths, created_rel_dirs)
        os.close(target_fd)
        target_fd = -1
        if created_target_dir:
            with contextlib.suppress(OSError):
                os.rmdir(target_path)
        raise
    finally:
        if target_fd >= 0:
            with contextlib.suppress(OSError):
                os.close(target_fd)
