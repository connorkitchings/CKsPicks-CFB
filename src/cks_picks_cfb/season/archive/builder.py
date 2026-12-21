"""Prepared release archive builder, atomic concurrent run-identity claim, and release binding."""

from __future__ import annotations

import contextlib
import hashlib
import os
from collections.abc import Mapping
from pathlib import Path

from cks_picks_cfb.season.archive.codecs import (
    DEFAULT_GZIP_COMPRESSLEVEL,
    compress_gzip_stream,
    decompress_stream,
    validate_supported_codec,
)
from cks_picks_cfb.season.archive.contracts import (
    ARCHIVE_SCHEMA_VERSION,
    BUNDLE_REGISTRATION_SCHEMA_VERSION,
    INVENTORY_CONTRACT_VERSION,
    N1A_CAPABILITIES,
    RELEASE_BINDING_SCHEMA_VERSION,
    SCIENTIFIC_IDENTITY_SCHEMA_VERSION,
    SUPPORTED_ENVIRONMENTS,
    ArchiveManifest,
    ArchivePublishResult,
    ArchiveResourceLimits,
    ArtifactFormat,
    ArtifactRecord,
    ArtifactRole,
    BundleRegistrationRecord,
    ReleaseBindingRecord,
    ScientificIdentityClaim,
    TrustedArchiveAnchor,
    get_inventory_spec,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveIntegrityError,
    ArchiveInventoryError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveValidationError,
    ReleaseBundleConflictError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    assert_file_stat_unchanged,
    inspect_directory_entries,
    open_nofollow_dir,
    open_regular_file_nofollow,
    read_regular_file_bytes_nofollow,
    stream_regular_file_nofollow,
    traverse_dir_fd,
    validate_relative_posix_path,
)
from cks_picks_cfb.season.archive.identity import (
    CandidateIdentitySummary,
    RawArtifactDescriptor,
    canonical_json_bytes,
    compute_archive_manifest_sha256,
    compute_release_id,
    enforce_run_difference_policy,
    sha256_hex,
    strict_json_object_loads,
)
from cks_picks_cfb.season.archive.store import ArchiveStoreWriter
from cks_picks_cfb.season.archive.verifier import (
    load_scrubbed_control_docs_from_bundle,
    validate_candidate_documents,
    validate_parquet_fd,
    validate_score_exceptions_bytes,
    verify_archive_bundle,
)


def _assert_no_unexpected_files_in_pinned_tree(
    pinned_dir_fd: int,
    expected_segments: tuple[str, ...],
) -> None:
    """Verify an embedded prepared_dir/pinned subtree carries ONLY the single pinned path."""
    cur_fd = os.dup(pinned_dir_fd)
    try:
        for idx, seg in enumerate(expected_segments):
            files, subdirs = inspect_directory_entries(cur_fd)
            is_last = idx == len(expected_segments) - 1
            if is_last:
                if subdirs or files != {seg}:
                    raise ArchiveInventoryError(
                        f"unexpected entries inside prepared_dir/pinned: files={sorted(files)}, dirs={sorted(subdirs)}"
                    )
            else:
                if files or subdirs != {seg}:
                    raise ArchiveInventoryError(
                        f"unexpected entries inside prepared_dir/pinned: files={sorted(files)}, dirs={sorted(subdirs)}"
                    )
                next_fd = traverse_dir_fd(cur_fd, (seg,), create=False)
                os.close(cur_fd)
                cur_fd = next_fd
    finally:
        with contextlib.suppress(OSError):
            os.close(cur_fd)


def _hash_and_inspect_parquet_source(
    prep_fd: int,
    filename: str,
    *,
    expected_rows: int | None,
    limits: ArchiveResourceLimits,
) -> tuple[str, int, int]:
    """Stream-hash a Parquet file via O_NOFOLLOW and verify bounded footer + row count."""
    fd, snapshot = open_regular_file_nofollow(prep_fd, filename)
    try:
        if snapshot.size > limits.max_single_artifact_raw_bytes:
            raise ArchiveResourceLimitError(
                f"{filename} size {snapshot.size} exceeds "
                f"max_single_artifact_raw_bytes={limits.max_single_artifact_raw_bytes}"
            )
        hasher = hashlib.sha256()
        total_read = 0
        while True:
            chunk = os.read(fd, limits.chunk_size_bytes)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > limits.max_single_artifact_raw_bytes:
                raise ArchiveResourceLimitError(
                    f"{filename} exceeded max_single_artifact_raw_bytes={limits.max_single_artifact_raw_bytes}"
                )
            hasher.update(chunk)
        num_rows = validate_parquet_fd(
            fd,
            snapshot.size,
            expected_rows=expected_rows,
            limits=limits,
            label=filename,
        )
        assert_file_stat_unchanged(fd, snapshot, bytes_read=total_read, label=filename)
        return hasher.hexdigest(), total_read, num_rows
    finally:
        os.close(fd)


def _try_reuse_existing_bundle_manifest(
    store: ArchiveStoreWriter,
    summary: CandidateIdentitySummary,
    raw_descriptors: Mapping[str, RawArtifactDescriptor],
) -> tuple[ArchiveManifest, bytes, str] | None:
    """Pre-check for legitimate cross-zlib/cross-encoder reuse of an identical raw bundle_id.

    Verifies existing archive-manifest.json and decompresses every referenced stored blob
    to confirm raw_sha256 and raw_size_bytes match 100% before reusing.
    """
    if not store.has_archive_manifest(summary.bundle_id):
        return None
    limits = store.limits
    manifest_bytes = store.read_archive_manifest_bytes(summary.bundle_id)
    manifest_doc = strict_json_object_loads(
        manifest_bytes,
        max_bytes=limits.max_manifest_bytes,
        label=f"bundles/{summary.bundle_id}/archive-manifest.json",
    )
    existing = ArchiveManifest.from_dict(manifest_doc)
    if (
        existing.bundle_id != summary.bundle_id
        or existing.bundle_sha256 != summary.bundle_sha256
        or existing.season != summary.season
        or existing.run_id != summary.run_id
        or existing.projection_set != summary.projection_set
        or existing.run_manifest_sha256 != summary.run_manifest_sha256
        or existing.verification_sha256 != summary.verification_sha256
        or existing.correction_report_sha256 != summary.correction_report_sha256
        or existing.projection_payload_sha256 != summary.projection_payload_sha256
        or existing.projection_checks_sha256 != summary.projection_checks_sha256
        or existing.scientific_content_sha256 != summary.scientific_content_sha256
        or existing.control_allowlist_invariant_sha256
        != summary.control_allowlist_invariant_sha256
        or set(existing.artifacts) != set(raw_descriptors)
    ):
        raise ArchiveIntegrityError(
            f"existing archive-manifest.json for {summary.bundle_id} conflicts with raw bundle identity"
        )

    total_stored = 0
    for key, rec in sorted(existing.artifacts.items()):
        desc = raw_descriptors[key]
        if (
            rec.role != desc.role
            or rec.format != desc.format
            or rec.logical_uri != desc.logical_uri
            or rec.relative_restore_path != desc.relative_restore_path
            or rec.raw_sha256 != desc.raw_sha256
            or rec.raw_size_bytes != desc.raw_size_bytes
            or rec.rows != desc.rows
        ):
            raise ArchiveIntegrityError(
                f"existing archive-manifest artifact {key!r} raw metadata mismatch"
            )
        validate_supported_codec(rec.codec)
        total_stored += rec.stored_size_bytes
        if total_stored > limits.max_total_bundle_stored_bytes:
            raise ArchiveResourceLimitError("existing bundle exceeds stored byte limit")
        try:
            decompress_stream(
                store.stream_blob(rec.stored_sha256),
                lambda _chunk: None,
                codec=rec.codec,
                limits=limits,
                expected_stored_sha256=rec.stored_sha256,
                expected_stored_size_bytes=rec.stored_size_bytes,
                expected_raw_sha256=desc.raw_sha256,
                expected_raw_size_bytes=desc.raw_size_bytes,
                label=f"reuse:{summary.bundle_id}:{key}",
            )
        except ArchiveNotFoundError as err:
            raise ArchiveIntegrityError(
                f"existing archive-manifest {summary.bundle_id} references missing blob {rec.stored_sha256}"
            ) from err

    if total_stored != existing.total_stored_size_bytes:
        raise ArchiveIntegrityError(
            "existing archive-manifest total_stored_size_bytes mismatch"
        )
    return existing, manifest_bytes, compute_archive_manifest_sha256(manifest_bytes)


def _validate_against_existing_scientific_claim(
    store: ArchiveStoreWriter,
    summary: CandidateIdentitySummary,
    *,
    allow_uri_variant: bool,
) -> None:
    existing_claim_bytes = store.read_scientific_identity_bytes(
        summary.season, summary.run_id
    )
    existing_claim = ScientificIdentityClaim.from_dict(
        strict_json_object_loads(
            existing_claim_bytes,
            max_bytes=store.limits.max_manifest_bytes,
            label="scientific-identity.json",
        )
    )
    existing_scrubbed_docs = None
    if store.has_archive_manifest(existing_claim.initial_bundle_id):
        existing_scrubbed_docs = load_scrubbed_control_docs_from_bundle(
            store, existing_claim.initial_bundle_id
        )
    enforce_run_difference_policy(
        existing_claim,
        summary,
        allow_uri_variant=allow_uri_variant,
        existing_scrubbed_control_docs=existing_scrubbed_docs,
    )


def inspect_local_prepared_candidate(
    prepared_dir: Path,
    *,
    pinned_root: Path | None = None,
    inventory_contract_version: str = INVENTORY_CONTRACT_VERSION,
    limits: ArchiveResourceLimits | None = None,
) -> tuple[CandidateIdentitySummary, dict[str, RawArtifactDescriptor]]:
    """Validate a local prepared directory and return its CandidateIdentitySummary and raw descriptors.

    Uses the exact same race-resistant dir_fd/O_NOFOLLOW checks, Parquet footer validation,
    and inherited ``season_verification_v2`` validation as ``create_prepared_archive()``,
    without writing to any archive store.
    """
    spec = get_inventory_spec(inventory_contract_version)
    eff_limits = limits or ArchiveResourceLimits()
    prep_path = Path(prepared_dir)

    try:
        prep_fd = open_nofollow_dir(prep_path)
    except FileNotFoundError as err:
        raise ArchiveInventoryError(
            f"prepared directory does not exist: {prep_path}"
        ) from err

    pinned_dir_fd: int | None = None
    try:
        reg_files, subdirs = inspect_directory_entries(prep_fd)
        expected_files = spec.expected_prepared_dir_filenames
        missing_files = sorted(expected_files - reg_files)
        extra_files = sorted(reg_files - expected_files)
        if missing_files or extra_files:
            raise ArchiveInventoryError(
                f"prepared directory file inventory mismatch: "
                f"missing={missing_files}, unexpected={extra_files}"
            )

        json_raw: dict[str, bytes] = {}
        for item in (*spec.control_items, *spec.output_ref_items):
            if item.format == ArtifactFormat.JSON:
                budget = (
                    eff_limits.max_projection_json_bytes
                    if item.key == "serving_projections"
                    else eff_limits.max_control_json_bytes
                )
                json_raw[item.key] = read_regular_file_bytes_nofollow(
                    prep_fd,
                    item.filename,
                    max_bytes=budget,
                    chunk_size=eff_limits.chunk_size_bytes,
                )

        run_manifest_preview = strict_json_object_loads(
            json_raw["run_manifest"],
            max_bytes=eff_limits.max_control_json_bytes,
            label="run-manifest.json",
        )
        revision_preview = strict_json_object_loads(
            json_raw["revision_manifest"],
            max_bytes=eff_limits.max_control_json_bytes,
            label="revision-manifest.json",
        )

        has_pinned_exc = (
            spec.supports_pinned_score_exceptions
            and isinstance(revision_preview, Mapping)
            and "score_reconciliation_exceptions" in revision_preview
        )

        pinned_rel_path: str | None = None
        pinned_bytes: bytes | None = None
        pinned_rows: int | None = None

        if has_pinned_exc:
            exc_ref = revision_preview["score_reconciliation_exceptions"]
            if not isinstance(exc_ref, Mapping) or not isinstance(
                exc_ref.get("uri"), str
            ):
                raise ArchiveValidationError(
                    "malformed score_reconciliation_exceptions ref in revision-manifest.json"
                )
            exc_segments = validate_relative_posix_path(exc_ref["uri"])
            pinned_rel_path = "/".join(exc_segments)

            if pinned_root is not None:
                if subdirs:
                    raise ArchiveInventoryError(
                        f"unexpected subdirectories in prepared directory: {sorted(subdirs)}"
                    )
                try:
                    pinned_dir_fd = open_nofollow_dir(Path(pinned_root))
                except FileNotFoundError as err:
                    raise ArchiveInventoryError(
                        f"pinned_root does not exist: {pinned_root}"
                    ) from err
            else:
                if subdirs - {"pinned"}:
                    raise ArchiveInventoryError(
                        f"unexpected subdirectories in prepared directory: {sorted(subdirs - {'pinned'})}"
                    )
                if "pinned" not in subdirs:
                    raise ArchiveInventoryError(
                        "revision declares score_reconciliation_exceptions but neither "
                        "pinned_root nor prepared_dir/pinned was provided"
                    )
                pinned_dir_fd = traverse_dir_fd(prep_fd, ("pinned",), create=False)
                _assert_no_unexpected_files_in_pinned_tree(pinned_dir_fd, exc_segments)

            try:
                pinned_bytes = read_regular_file_bytes_nofollow(
                    pinned_dir_fd,
                    pinned_rel_path,
                    max_bytes=eff_limits.max_control_json_bytes,
                    chunk_size=eff_limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveInventoryError(
                    f"missing pinned score_reconciliation_exceptions at {pinned_rel_path!r}"
                ) from err
            pinned_rows = validate_score_exceptions_bytes(
                pinned_bytes, limits=eff_limits
            )
        else:
            if subdirs:
                raise ArchiveInventoryError(
                    f"unexpected subdirectories in prepared directory: {sorted(subdirs)}"
                )

        run_id_preview = str(run_manifest_preview.get("release_id", ""))
        output_refs_preview = run_manifest_preview.get("output_refs")
        if not isinstance(output_refs_preview, Mapping):
            raise ArchiveValidationError("run-manifest.json missing output_refs object")

        raw_descriptors: dict[str, RawArtifactDescriptor] = {}
        running_raw_bytes = 0

        for item in spec.control_items:
            raw = json_raw[item.key]
            running_raw_bytes += len(raw)
            if running_raw_bytes > eff_limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")
            logical_key = (
                "run_manifest_logical_uri"
                if item.key == "run_manifest"
                else "verification_logical_uri"
            )
            logical_uri = str(
                run_manifest_preview.get(
                    logical_key, f"season-run:{run_id_preview}/{item.filename}"
                )
            )
            raw_descriptors[item.key] = RawArtifactDescriptor(
                key=item.key,
                role=item.role.value,
                format=item.format.value,
                logical_uri=logical_uri,
                relative_restore_path=item.filename,
                raw_sha256=sha256_hex(raw),
                raw_size_bytes=len(raw),
                rows=None,
            )

        for item in spec.output_ref_items:
            ref_entry = output_refs_preview.get(item.key)
            if not isinstance(ref_entry, Mapping):
                raise ArchiveInventoryError(
                    f"run-manifest.json missing output_refs[{item.key!r}]"
                )
            declared_rows = ref_entry.get("rows")
            expected_rows_int = (
                declared_rows
                if isinstance(declared_rows, int)
                and not isinstance(declared_rows, bool)
                else None
            )
            logical_uri = str(
                ref_entry.get(
                    "logical_uri", f"season-run:{run_id_preview}/{item.filename}"
                )
            )

            if item.format == ArtifactFormat.PARQUET:
                raw_sha, raw_len, num_rows = _hash_and_inspect_parquet_source(
                    prep_fd,
                    item.filename,
                    expected_rows=expected_rows_int,
                    limits=eff_limits,
                )
            else:
                raw = json_raw[item.key]
                raw_sha = sha256_hex(raw)
                raw_len = len(raw)
                if item.key == "serving_projections":
                    proj_preview = strict_json_object_loads(
                        raw,
                        max_bytes=eff_limits.max_projection_json_bytes,
                        label="serving-projections.json",
                    )
                    if any(not isinstance(v, list) for v in proj_preview.values()):
                        raise ArchiveValidationError(
                            "serving-projections.json table values must be lists"
                        )
                    num_rows = sum(len(v) for v in proj_preview.values())
                else:
                    num_rows = 1

            running_raw_bytes += raw_len
            if running_raw_bytes > eff_limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")

            raw_descriptors[item.key] = RawArtifactDescriptor(
                key=item.key,
                role=item.role.value,
                format=item.format.value,
                logical_uri=logical_uri,
                relative_restore_path=item.filename,
                raw_sha256=raw_sha,
                raw_size_bytes=raw_len,
                rows=num_rows,
            )

        if has_pinned_exc:
            assert pinned_bytes is not None and pinned_rel_path is not None
            running_raw_bytes += len(pinned_bytes)
            if running_raw_bytes > eff_limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")
            raw_descriptors["score_reconciliation_exceptions"] = RawArtifactDescriptor(
                key="score_reconciliation_exceptions",
                role=ArtifactRole.PINNED_EXCEPTION_FILE.value,
                format=ArtifactFormat.JSON.value,
                logical_uri=f"season-pinned:{pinned_rel_path}",
                relative_restore_path=f"pinned/{pinned_rel_path}",
                raw_sha256=sha256_hex(pinned_bytes),
                raw_size_bytes=len(pinned_bytes),
                rows=pinned_rows,
            )

        summary = validate_candidate_documents(
            run_manifest_raw=json_raw["run_manifest"],
            verification_raw=json_raw["verification_report"],
            model_raw=json_raw["model_manifest"],
            revision_raw=json_raw["revision_manifest"],
            correction_raw=json_raw["correction_report"],
            projections_raw=json_raw["serving_projections"],
            raw_descriptors=raw_descriptors,
            spec=spec,
            limits=eff_limits,
        )
        return summary, raw_descriptors
    finally:
        if pinned_dir_fd is not None:
            with contextlib.suppress(OSError):
                os.close(pinned_dir_fd)
        with contextlib.suppress(OSError):
            os.close(prep_fd)


def create_prepared_archive(
    prepared_dir: Path,
    store: ArchiveStoreWriter,
    *,
    pinned_root: Path | None = None,
    allow_uri_variant: bool = False,
    inventory_contract_version: str = INVENTORY_CONTRACT_VERSION,
    compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
) -> ArchivePublishResult:
    """Validate a prepared season release directory and publish an immutable local archive.

    Manifest ``uri`` strings inside ``run-manifest.json`` and ``verification.json`` are
    preserved byte-for-byte as opaque metadata and are NEVER opened or followed.
    """
    spec = get_inventory_spec(inventory_contract_version)
    limits = store.limits
    prep_path = Path(prepared_dir)

    try:
        prep_fd = open_nofollow_dir(prep_path)
    except FileNotFoundError as err:
        raise ArchiveInventoryError(
            f"prepared directory does not exist: {prep_path}"
        ) from err

    pinned_dir_fd: int | None = None
    try:
        reg_files, subdirs = inspect_directory_entries(prep_fd)
        expected_files = spec.expected_prepared_dir_filenames
        missing_files = sorted(expected_files - reg_files)
        extra_files = sorted(reg_files - expected_files)
        if missing_files or extra_files:
            raise ArchiveInventoryError(
                f"prepared directory file inventory mismatch: "
                f"missing={missing_files}, unexpected={extra_files}"
            )

        json_raw: dict[str, bytes] = {}
        for item in (*spec.control_items, *spec.output_ref_items):
            if item.format == ArtifactFormat.JSON:
                budget = (
                    limits.max_projection_json_bytes
                    if item.key == "serving_projections"
                    else limits.max_control_json_bytes
                )
                json_raw[item.key] = read_regular_file_bytes_nofollow(
                    prep_fd,
                    item.filename,
                    max_bytes=budget,
                    chunk_size=limits.chunk_size_bytes,
                )

        run_manifest_preview = strict_json_object_loads(
            json_raw["run_manifest"],
            max_bytes=limits.max_control_json_bytes,
            label="run-manifest.json",
        )
        revision_preview = strict_json_object_loads(
            json_raw["revision_manifest"],
            max_bytes=limits.max_control_json_bytes,
            label="revision-manifest.json",
        )

        has_pinned_exc = (
            spec.supports_pinned_score_exceptions
            and isinstance(revision_preview, Mapping)
            and "score_reconciliation_exceptions" in revision_preview
        )

        pinned_rel_path: str | None = None
        pinned_bytes: bytes | None = None
        pinned_rows: int | None = None

        if has_pinned_exc:
            exc_ref = revision_preview["score_reconciliation_exceptions"]
            if not isinstance(exc_ref, Mapping) or not isinstance(
                exc_ref.get("uri"), str
            ):
                raise ArchiveValidationError(
                    "malformed score_reconciliation_exceptions ref in revision-manifest.json"
                )
            exc_segments = validate_relative_posix_path(exc_ref["uri"])
            pinned_rel_path = "/".join(exc_segments)

            if pinned_root is not None:
                if subdirs:
                    raise ArchiveInventoryError(
                        f"unexpected subdirectories in prepared directory: {sorted(subdirs)}"
                    )
                try:
                    pinned_dir_fd = open_nofollow_dir(Path(pinned_root))
                except FileNotFoundError as err:
                    raise ArchiveInventoryError(
                        f"pinned_root does not exist: {pinned_root}"
                    ) from err
            else:
                if subdirs - {"pinned"}:
                    raise ArchiveInventoryError(
                        f"unexpected subdirectories in prepared directory: {sorted(subdirs - {'pinned'})}"
                    )
                if "pinned" not in subdirs:
                    raise ArchiveInventoryError(
                        "revision declares score_reconciliation_exceptions but neither "
                        "pinned_root nor prepared_dir/pinned was provided"
                    )
                pinned_dir_fd = traverse_dir_fd(prep_fd, ("pinned",), create=False)
                _assert_no_unexpected_files_in_pinned_tree(pinned_dir_fd, exc_segments)

            try:
                pinned_bytes = read_regular_file_bytes_nofollow(
                    pinned_dir_fd,
                    pinned_rel_path,
                    max_bytes=limits.max_control_json_bytes,
                    chunk_size=limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveInventoryError(
                    f"missing pinned score_reconciliation_exceptions at {pinned_rel_path!r}"
                ) from err
            pinned_rows = validate_score_exceptions_bytes(pinned_bytes, limits=limits)
        else:
            if subdirs:
                raise ArchiveInventoryError(
                    f"unexpected subdirectories in prepared directory: {sorted(subdirs)}"
                )

        run_id_preview = str(run_manifest_preview.get("release_id", ""))
        output_refs_preview = run_manifest_preview.get("output_refs")
        if not isinstance(output_refs_preview, Mapping):
            raise ArchiveValidationError("run-manifest.json missing output_refs object")

        raw_descriptors: dict[str, RawArtifactDescriptor] = {}
        running_raw_bytes = 0

        for item in spec.control_items:
            raw = json_raw[item.key]
            running_raw_bytes += len(raw)
            if running_raw_bytes > limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")
            logical_key = (
                "run_manifest_logical_uri"
                if item.key == "run_manifest"
                else "verification_logical_uri"
            )
            logical_uri = str(
                run_manifest_preview.get(
                    logical_key, f"season-run:{run_id_preview}/{item.filename}"
                )
            )
            raw_descriptors[item.key] = RawArtifactDescriptor(
                key=item.key,
                role=item.role.value,
                format=item.format.value,
                logical_uri=logical_uri,
                relative_restore_path=item.filename,
                raw_sha256=sha256_hex(raw),
                raw_size_bytes=len(raw),
                rows=None,
            )

        for item in spec.output_ref_items:
            ref_entry = output_refs_preview.get(item.key)
            if not isinstance(ref_entry, Mapping):
                raise ArchiveInventoryError(
                    f"run-manifest.json missing output_refs[{item.key!r}]"
                )
            declared_rows = ref_entry.get("rows")
            expected_rows_int = (
                declared_rows
                if isinstance(declared_rows, int)
                and not isinstance(declared_rows, bool)
                else None
            )
            logical_uri = str(
                ref_entry.get(
                    "logical_uri", f"season-run:{run_id_preview}/{item.filename}"
                )
            )

            if item.format == ArtifactFormat.PARQUET:
                raw_sha, raw_len, num_rows = _hash_and_inspect_parquet_source(
                    prep_fd,
                    item.filename,
                    expected_rows=expected_rows_int,
                    limits=limits,
                )
            else:
                raw = json_raw[item.key]
                raw_sha = sha256_hex(raw)
                raw_len = len(raw)
                if item.key == "serving_projections":
                    proj_preview = strict_json_object_loads(
                        raw,
                        max_bytes=limits.max_projection_json_bytes,
                        label="serving-projections.json",
                    )
                    if any(not isinstance(v, list) for v in proj_preview.values()):
                        raise ArchiveValidationError(
                            "serving-projections.json table values must be lists"
                        )
                    num_rows = sum(len(v) for v in proj_preview.values())
                else:
                    num_rows = 1

            running_raw_bytes += raw_len
            if running_raw_bytes > limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")

            raw_descriptors[item.key] = RawArtifactDescriptor(
                key=item.key,
                role=item.role.value,
                format=item.format.value,
                logical_uri=logical_uri,
                relative_restore_path=item.filename,
                raw_sha256=raw_sha,
                raw_size_bytes=raw_len,
                rows=num_rows,
            )

        if has_pinned_exc:
            assert pinned_bytes is not None and pinned_rel_path is not None
            running_raw_bytes += len(pinned_bytes)
            if running_raw_bytes > limits.max_total_bundle_raw_bytes:
                raise ArchiveResourceLimitError("aggregate raw bundle budget exceeded")
            raw_descriptors["score_reconciliation_exceptions"] = RawArtifactDescriptor(
                key="score_reconciliation_exceptions",
                role=ArtifactRole.PINNED_EXCEPTION_FILE.value,
                format=ArtifactFormat.JSON.value,
                logical_uri=f"season-pinned:{pinned_rel_path}",
                relative_restore_path=f"pinned/{pinned_rel_path}",
                raw_sha256=sha256_hex(pinned_bytes),
                raw_size_bytes=len(pinned_bytes),
                rows=pinned_rows,
            )

        summary = validate_candidate_documents(
            run_manifest_raw=json_raw["run_manifest"],
            verification_raw=json_raw["verification_report"],
            model_raw=json_raw["model_manifest"],
            revision_raw=json_raw["revision_manifest"],
            correction_raw=json_raw["correction_report"],
            projections_raw=json_raw["serving_projections"],
            raw_descriptors=raw_descriptors,
            spec=spec,
            limits=limits,
        )

        # Pre-flight: reject non-racing Class A/B/C conflicts before uploading any blobs
        if store.has_scientific_identity(summary.season, summary.run_id):
            _validate_against_existing_scientific_claim(
                store, summary, allow_uri_variant=allow_uri_variant
            )

        # Pre-check: legitimate cross-zlib / identical bundle reuse
        reused = _try_reuse_existing_bundle_manifest(store, summary, raw_descriptors)
        reused_existing_manifest = reused is not None

        if reused is not None:
            manifest, manifest_bytes, archive_manifest_sha256 = reused
        else:
            # Whole-bundle pre-upload compressed-size validation for single-part-only stores
            # (rejects any oversized artifact before a single remote upload occurs).
            single_part_cap = getattr(store, "single_part_only_max_blob_bytes", None)
            if isinstance(single_part_cap, int) and not isinstance(
                single_part_cap, bool
            ):
                preflight_stored_bytes = 0
                for key, desc in sorted(raw_descriptors.items()):
                    if key in json_raw:
                        preflight_iter = (json_raw[key],)
                    elif key == "score_reconciliation_exceptions":
                        assert pinned_bytes is not None
                        preflight_iter = (pinned_bytes,)
                    else:
                        preflight_iter = stream_regular_file_nofollow(
                            prep_fd,
                            desc.relative_restore_path,
                            chunk_size=limits.chunk_size_bytes,
                            max_bytes=limits.max_single_artifact_raw_bytes,
                        )
                    pf_stats = compress_gzip_stream(
                        preflight_iter,
                        lambda _chunk: None,
                        limits=limits,
                        compresslevel=compresslevel,
                    )
                    if (
                        pf_stats.raw_sha256 != desc.raw_sha256
                        or pf_stats.raw_size_bytes != desc.raw_size_bytes
                    ):
                        raise ArchivePathSafetyError(
                            f"concurrent source file mutation detected during pre-upload check of {key!r}"
                        )
                    if pf_stats.stored_size_bytes > single_part_cap:
                        raise ArchiveResourceLimitError(
                            f"artifact {key!r} compressed size {pf_stats.stored_size_bytes} bytes "
                            f"exceeds single-part-only canonical limit {single_part_cap} bytes "
                            "(aborted before initiating any remote upload)"
                        )
                    preflight_stored_bytes += pf_stats.stored_size_bytes
                    if preflight_stored_bytes > limits.max_total_bundle_stored_bytes:
                        raise ArchiveResourceLimitError(
                            f"total stored bundle size {preflight_stored_bytes} exceeds "
                            f"max_total_bundle_stored_bytes={limits.max_total_bundle_stored_bytes} "
                            "(aborted before initiating any remote upload)"
                        )

            # Step 1: Write content-addressed blobs via single-pass streaming gzip + os.link
            artifact_records: dict[str, ArtifactRecord] = {}
            total_stored_bytes = 0

            for key, desc in sorted(raw_descriptors.items()):
                if key in json_raw:
                    source_iter = (json_raw[key],)
                elif key == "score_reconciliation_exceptions":
                    assert pinned_bytes is not None
                    source_iter = (pinned_bytes,)
                else:
                    source_iter = stream_regular_file_nofollow(
                        prep_fd,
                        desc.relative_restore_path,
                        chunk_size=limits.chunk_size_bytes,
                        max_bytes=limits.max_single_artifact_raw_bytes,
                    )

                stats, created = store.store_gzip_blob_once(
                    source_iter, compresslevel=compresslevel
                )
                if (
                    stats.raw_sha256 != desc.raw_sha256
                    or stats.raw_size_bytes != desc.raw_size_bytes
                ):
                    raise ArchivePathSafetyError(
                        f"concurrent source file mutation detected while compressing {key!r}"
                    )
                total_stored_bytes += stats.stored_size_bytes
                if total_stored_bytes > limits.max_total_bundle_stored_bytes:
                    raise ArchiveResourceLimitError(
                        f"total stored bundle size {total_stored_bytes} exceeds "
                        f"max_total_bundle_stored_bytes={limits.max_total_bundle_stored_bytes}"
                    )
                if not created:
                    decompress_stream(
                        store.stream_blob(stats.stored_sha256),
                        lambda _chunk: None,
                        codec=stats.codec,
                        limits=limits,
                        expected_stored_sha256=stats.stored_sha256,
                        expected_stored_size_bytes=stats.stored_size_bytes,
                        expected_raw_sha256=desc.raw_sha256,
                        expected_raw_size_bytes=desc.raw_size_bytes,
                        label=f"existing-blob:{key}",
                    )

                artifact_records[key] = ArtifactRecord(
                    key=key,
                    role=desc.role,
                    format=desc.format,
                    logical_uri=desc.logical_uri,
                    relative_restore_path=desc.relative_restore_path,
                    raw_sha256=desc.raw_sha256,
                    raw_size_bytes=desc.raw_size_bytes,
                    rows=desc.rows,
                    stored_sha256=stats.stored_sha256,
                    stored_size_bytes=stats.stored_size_bytes,
                    codec=stats.codec,
                )

            manifest = ArchiveManifest(
                schema_version=ARCHIVE_SCHEMA_VERSION,
                inventory_contract_version=spec.version,
                bundle_id=summary.bundle_id,
                bundle_sha256=summary.bundle_sha256,
                season=summary.season,
                run_id=summary.run_id,
                projection_set=summary.projection_set,
                capabilities=tuple(c.value for c in N1A_CAPABILITIES),
                identity=summary.identity,
                identities=summary.identities,
                run_manifest_sha256=summary.run_manifest_sha256,
                verification_sha256=summary.verification_sha256,
                model_manifest_sha256=raw_descriptors["model_manifest"].raw_sha256,
                revision_manifest_sha256=raw_descriptors[
                    "revision_manifest"
                ].raw_sha256,
                correction_report_sha256=summary.correction_report_sha256,
                projection_payload_sha256=summary.projection_payload_sha256,
                projection_checks_sha256=summary.projection_checks_sha256,
                scientific_content_sha256=summary.scientific_content_sha256,
                control_allowlist_invariant_sha256=summary.control_allowlist_invariant_sha256,
                total_raw_size_bytes=running_raw_bytes,
                total_stored_size_bytes=total_stored_bytes,
                artifacts=artifact_records,
            )
            manifest_bytes = canonical_json_bytes(manifest.to_dict())
            if len(manifest_bytes) > limits.max_manifest_bytes:
                raise ArchiveResourceLimitError(
                    f"archive-manifest.json size {len(manifest_bytes)} exceeds "
                    f"max_manifest_bytes={limits.max_manifest_bytes}"
                )
            archive_manifest_sha256 = compute_archive_manifest_sha256(manifest_bytes)

        # Step 2: Atomic write-once scientific-identity.json claim
        claim = ScientificIdentityClaim(
            schema_version=SCIENTIFIC_IDENTITY_SCHEMA_VERSION,
            season=summary.season,
            run_id=summary.run_id,
            projection_set=summary.projection_set,
            identity=summary.identity,
            identities=summary.identities,
            projection_payload_sha256=summary.projection_payload_sha256,
            projection_checks_sha256=summary.projection_checks_sha256,
            scientific_content_sha256=summary.scientific_content_sha256,
            scientific_artifacts=summary.scientific_artifacts,
            correction_report_sha256=summary.correction_report_sha256,
            control_allowlist_invariant_sha256=summary.control_allowlist_invariant_sha256,
            control_field_digests=summary.control_field_digests,
            initial_bundle_id=summary.bundle_id,
            initial_run_manifest_sha256=summary.run_manifest_sha256,
            initial_verification_sha256=summary.verification_sha256,
        )
        claim_bytes = canonical_json_bytes(claim.to_dict())
        if len(claim_bytes) > limits.max_manifest_bytes:
            raise ArchiveResourceLimitError(
                "scientific-identity.json exceeds max_manifest_bytes"
            )

        claimed = store.publish_scientific_identity_once(
            summary.season, summary.run_id, claim_bytes
        )
        if not claimed:
            _validate_against_existing_scientific_claim(
                store, summary, allow_uri_variant=allow_uri_variant
            )

        # Step 3: Atomic write-once archive-manifest.json publication
        if not reused_existing_manifest:
            manifest_created = store.publish_archive_manifest_once(
                summary.bundle_id, manifest_bytes
            )
            if not manifest_created:
                verified_reuse = _try_reuse_existing_bundle_manifest(
                    store, summary, raw_descriptors
                )
                if verified_reuse is None:
                    raise ArchiveIntegrityError(
                        f"concurrent archive-manifest publication missing for {summary.bundle_id}"
                    )
                manifest, manifest_bytes, archive_manifest_sha256 = verified_reuse
                reused_existing_manifest = True

        # Step 4: Atomic bundle registration (Publication Commit Point)
        registration = BundleRegistrationRecord(
            schema_version=BUNDLE_REGISTRATION_SCHEMA_VERSION,
            season=summary.season,
            run_id=summary.run_id,
            bundle_id=summary.bundle_id,
            archive_manifest_sha256=archive_manifest_sha256,
            run_manifest_sha256=summary.run_manifest_sha256,
            verification_sha256=summary.verification_sha256,
            projection_payload_sha256=summary.projection_payload_sha256,
            projection_checks_sha256=summary.projection_checks_sha256,
            scientific_content_sha256=summary.scientific_content_sha256,
        )
        reg_bytes = canonical_json_bytes(registration.to_dict())
        reg_created = store.publish_bundle_registration_once(
            summary.season, summary.run_id, summary.bundle_id, reg_bytes
        )
        if not reg_created:
            existing_reg_bytes = store.read_bundle_registration_bytes(
                summary.season, summary.run_id, summary.bundle_id
            )
            existing_reg = BundleRegistrationRecord.from_dict(
                strict_json_object_loads(
                    existing_reg_bytes,
                    max_bytes=limits.max_manifest_bytes,
                    label="bundle-registration.json",
                )
            )
            if existing_reg != registration:
                raise ArchiveIntegrityError(
                    f"conflicting bundle registration record for {summary.bundle_id}"
                )

        # Step 5: Mandatory post-publication full verification readback
        report = verify_archive_bundle(
            store, summary.bundle_id, require_registered=True
        )
        return ArchivePublishResult(
            bundle_id=summary.bundle_id,
            bundle_sha256=summary.bundle_sha256,
            archive_manifest_sha256=archive_manifest_sha256,
            season=summary.season,
            run_id=summary.run_id,
            projection_set=summary.projection_set,
            reused_existing_manifest=reused_existing_manifest,
            verification_report=report,
        )
    finally:
        if pinned_dir_fd is not None:
            with contextlib.suppress(OSError):
                os.close(pinned_dir_fd)
        with contextlib.suppress(OSError):
            os.close(prep_fd)


def bind_release_to_bundle(
    store: ArchiveStoreWriter,
    *,
    environment: str,
    bundle_id: str,
    anchor: TrustedArchiveAnchor | None = None,
) -> ReleaseBindingRecord:
    """Bind <environment>-<run_id> write-once to a verified registered archive bundle."""
    if environment not in SUPPORTED_ENVIRONMENTS:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")

    report = verify_archive_bundle(
        store,
        bundle_id,
        anchor=anchor,
        require_registered=True,
    )
    release_id = compute_release_id(environment, report.run_id)
    binding = ReleaseBindingRecord(
        schema_version=RELEASE_BINDING_SCHEMA_VERSION,
        environment=environment,
        season=report.season,
        release_id=release_id,
        run_id=report.run_id,
        bundle_id=report.bundle_id,
        archive_manifest_sha256=report.archive_manifest_sha256,
        run_manifest_sha256=report.run_manifest_sha256,
        verification_sha256=report.verification_sha256,
        projection_payload_sha256=report.projection_payload_sha256,
        projection_checks_sha256=report.projection_checks_sha256,
    )
    binding_bytes = canonical_json_bytes(binding.to_dict())
    store.publish_release_binding_once(environment, release_id, binding_bytes)
    readback_bytes = store.read_release_binding_bytes(environment, release_id)
    existing = ReleaseBindingRecord.from_dict(
        strict_json_object_loads(
            readback_bytes,
            max_bytes=store.limits.max_manifest_bytes,
            label="binding.json",
        )
    )
    if existing != binding:
        raise ReleaseBundleConflictError(
            f"release {release_id} is already bound to bundle {existing.bundle_id} "
            f"(archive_manifest_sha256={existing.archive_manifest_sha256}); "
            f"cannot rebind to {binding.bundle_id}"
        )
    if readback_bytes != binding_bytes:
        raise ArchiveIntegrityError(
            f"release binding readback bytes differ from canonical payload for {release_id}"
        )
    return existing
