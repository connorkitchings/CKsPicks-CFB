"""Synthetic Cloudflare R2 immutable archive publication rehearsal and independent verification (N1b).

This module NEVER writes to the canonical ``archives/season-releases/v1`` namespace,
NEVER touches Neon or real 2026 datasets, and derives all TrustedArchiveAnchor values
strictly from original local synthetic candidates (never from the remote archive).
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError

from cks_picks_cfb.season.archive.builder import (
    bind_release_to_bundle,
    create_prepared_archive,
    inspect_local_prepared_candidate,
)
from cks_picks_cfb.season.archive.contracts import (
    INVENTORY_CONTRACT_VERSION,
    N1A_CAPABILITIES,
    ArchiveResourceLimits,
    ArchiveVerificationReport,
    ReleaseBindingRecord,
    TrustedArchiveAnchor,
    TrustStatus,
)
from cks_picks_cfb.season.archive.errors import (
    AmbiguousRunArchiveError,
    ArchiveAuthError,
    ArchiveConflictError,
    ArchiveIntegrityError,
    ArchiveValidationError,
    ProvenanceVariantError,
    RunUriVariantError,
    ScientificPayloadDivergenceError,
)
from cks_picks_cfb.season.archive.identity import (
    compute_release_id,
    strict_json_object_loads,
)
from cks_picks_cfb.season.archive.r2_store import (
    MIN_MULTIPART_PART_SIZE_BYTES,
    ArchiveOrphanReport,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    R2TransportMetrics,
    S3ArchiveClient,
    _classify_client_error,
    audit_archive_orphans,
    create_hermetic_r2_client,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.verifier import (
    extract_archive_bundle,
    resolve_run_bundle,
    verify_archive_bundle,
)

REHEARSAL_RECEIPT_SCHEMA_VERSION = "r2_archive_rehearsal_receipt_v1"

# Default synthetic multipart payload target (> 5 MiB compressed so multipart UploadPart
# and CompleteMultipartUpload(IfNoneMatch="*") are genuinely exercised).
DEFAULT_MULTIPART_SYNTHETIC_BYTES = (5 * 1024 * 1024) + (256 * 1024)


@dataclass(frozen=True, slots=True)
class IndependentVerificationResult:
    """Outcome of independent anchored readback and byte-exact extraction via a fresh reader."""

    bundle_id: str
    report: ArchiveVerificationReport
    extracted_file_count: int
    verify_duration_ms: float
    extract_duration_ms: float
    binding_verified: bool


@dataclass(frozen=True, slots=True)
class RehearsalReport:
    """Sanitized operational receipt of a synthetic R2 archive rehearsal (zero secrets)."""

    schema_version: str
    bucket: str
    rehearsal_prefix: str
    locked_rehearsal_prefix: str | None
    started_at_utc: str
    completed_at_utc: str
    checks: dict[str, dict[str, Any]]
    writer_metrics: dict[str, Any]
    reader_metrics: dict[str, Any]
    durations_ms: dict[str, float]
    peak_temp_staging_bytes: dict[str, int]
    orphan_report: dict[str, Any]
    capabilities_proven: tuple[str, ...]
    capabilities_not_proven: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "bucket": self.bucket,
            "rehearsal_prefix": self.rehearsal_prefix,
            "locked_rehearsal_prefix": self.locked_rehearsal_prefix,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "checks": self.checks,
            "writer_metrics": self.writer_metrics,
            "reader_metrics": self.reader_metrics,
            "durations_ms": self.durations_ms,
            "peak_temp_staging_bytes": self.peak_temp_staging_bytes,
            "orphan_report": self.orphan_report,
            "capabilities_proven": list(self.capabilities_proven),
            "capabilities_not_proven": list(self.capabilities_not_proven),
        }


def build_local_candidate_anchor(
    prepared_dir: Path,
    *,
    pinned_root: Path | None = None,
    inventory_contract_version: str = INVENTORY_CONTRACT_VERSION,
    limits: ArchiveResourceLimits | None = None,
    archive_manifest_sha256: str | None = None,
) -> TrustedArchiveAnchor:
    """Derive a TrustedArchiveAnchor strictly from a local prepared candidate on disk.

    Never reads remote archive metadata; supports both 18-file and 19-file
    (``score_reconciliation_exceptions``) prepared directories.
    """
    summary, raw_descriptors = inspect_local_prepared_candidate(
        prepared_dir,
        pinned_root=pinned_root,
        inventory_contract_version=inventory_contract_version,
        limits=limits,
    )
    anchor = TrustedArchiveAnchor(
        run_id=summary.run_id,
        season=summary.season,
        run_manifest_sha256=summary.run_manifest_sha256,
        verification_sha256=summary.verification_sha256,
        projection_payload_sha256=summary.projection_payload_sha256,
        expected_readback_sha256=summary.projection_checks_sha256,
        bundle_id=summary.bundle_id,
        archive_manifest_sha256=archive_manifest_sha256,
        model_manifest_sha256=raw_descriptors["model_manifest"].raw_sha256,
        revision_manifest_sha256=raw_descriptors["revision_manifest"].raw_sha256,
        scientific_content_sha256=summary.scientific_content_sha256,
    )
    anchor.validate_well_formed()
    return anchor


def verify_archive_independently(
    reader: R2ArchiveStoreReader,
    *,
    local_anchor: TrustedArchiveAnchor,
    extract_dir: Path,
    expected_original_bytes: Mapping[str, bytes],
    expected_release_binding: tuple[str, str] | None = None,
) -> IndependentVerificationResult:
    """Independently resolve, verify, and byte-exact extract an archive via a read-only reader.

    Refuses any ``R2ArchiveStoreWriter`` instance to enforce strict reader/writer separation.
    """
    if isinstance(reader, R2ArchiveStoreWriter):
        raise ArchiveValidationError(
            "independent verification requires a read-only R2ArchiveStoreReader, "
            "not an R2ArchiveStoreWriter"
        )
    local_anchor.validate_well_formed()

    t_verify_start = time.perf_counter()
    resolved_bundle_id = resolve_run_bundle(
        reader,
        local_anchor.season,
        local_anchor.run_id,
        anchor=local_anchor,
    )
    report = verify_archive_bundle(
        reader,
        resolved_bundle_id,
        anchor=local_anchor,
        require_registered=True,
    )
    if (
        report.trust_status != TrustStatus.AUTHENTICATED
        or not report.content_authenticated
    ):
        raise ArchiveIntegrityError(
            f"independent verification did not authenticate bundle {resolved_bundle_id}"
        )

    binding_verified = False
    if expected_release_binding is not None:
        env_name, release_id = expected_release_binding
        raw_binding = reader.read_release_binding_bytes(env_name, release_id)
        binding = ReleaseBindingRecord.from_dict(
            strict_json_object_loads(
                raw_binding,
                max_bytes=reader.limits.max_manifest_bytes,
                label=f"releases/{env_name}/{release_id}/binding.json",
            )
        )
        if (
            binding.environment != env_name
            or binding.release_id != release_id
            or binding.run_id != local_anchor.run_id
            or binding.bundle_id != resolved_bundle_id
            or binding.archive_manifest_sha256 != report.archive_manifest_sha256
            or binding.run_manifest_sha256 != local_anchor.run_manifest_sha256
            or binding.verification_sha256 != local_anchor.verification_sha256
            or (
                local_anchor.projection_payload_sha256 is not None
                and binding.projection_payload_sha256
                != local_anchor.projection_payload_sha256
            )
            or (
                local_anchor.expected_readback_sha256 is not None
                and binding.projection_checks_sha256
                != local_anchor.expected_readback_sha256
            )
        ):
            raise ArchiveIntegrityError(
                f"independent release binding verification mismatch for {env_name}/{release_id}"
            )
        binding_verified = True
    verify_duration_ms = (time.perf_counter() - t_verify_start) * 1000.0

    t_extract_start = time.perf_counter()
    extract_archive_bundle(
        reader,
        resolved_bundle_id,
        extract_dir,
        anchor=local_anchor,
        require_registered=True,
    )
    actual_rel_files = sorted(
        str(p.relative_to(extract_dir)).replace("\\", "/")
        for p in extract_dir.rglob("*")
        if p.is_file()
    )
    expected_rel_files = sorted(expected_original_bytes)
    if actual_rel_files != expected_rel_files:
        raise ArchiveIntegrityError(
            f"extracted file inventory mismatch: actual={actual_rel_files} != expected={expected_rel_files}"
        )
    for rel_path, expected_bytes in expected_original_bytes.items():
        actual_bytes = (extract_dir / rel_path).read_bytes()
        if actual_bytes != expected_bytes:
            raise ArchiveIntegrityError(
                f"extracted byte mismatch on {rel_path!r} for bundle {resolved_bundle_id}"
            )
    extract_duration_ms = (time.perf_counter() - t_extract_start) * 1000.0

    return IndependentVerificationResult(
        bundle_id=resolved_bundle_id,
        report=report,
        extracted_file_count=len(actual_rel_files),
        verify_duration_ms=verify_duration_ms,
        extract_duration_ms=extract_duration_ms,
        binding_verified=binding_verified,
    )


def _probe_readonly_token_rejects_write(
    reader_config: R2ArchiveConfig,
    reader_client: S3ArchiveClient,
) -> dict[str, Any]:
    """Verify the read-only token is rejected with 403/AccessDenied on a PutObject attempt."""
    probe_key = f"{reader_config.prefix}/_auth_readonly_probe"
    try:
        reader_client.put_object(
            Bucket=reader_config.bucket,
            Key=probe_key,
            Body=b"readonly-negative-probe",
            ContentLength=23,
            IfNoneMatch="*",
        )
    except ClientError as exc:
        disp = _classify_client_error(exc)
        if disp.kind == "auth":
            return {
                "passed": True,
                "status_code": disp.status_code,
                "error_code": disp.error_code,
            }
        raise ArchiveValidationError(
            f"read-only negative write probe failed with unexpected error "
            f"(kind={disp.kind}, code={disp.error_code}, status={disp.status_code})"
        ) from exc
    raise ArchiveAuthError(
        "SECURITY VIOLATION: read-only R2 archive token unexpectedly succeeded on PutObject! "
        "Provision an Object Read (read-only) token for CFB_R2_ARCHIVE_READ_*"
    )


def _generate_incompressible_bytes(target_bytes: int, *, seed: int = 20261220) -> bytes:
    """Deterministic pseudo-random bytes that do not compress below target_bytes."""
    blocks: list[bytes] = []
    remaining = target_bytes
    counter = 0
    while remaining > 0:
        # 64-byte SHA-512 stream -> fast, deterministic, high-entropy
        digest = hashlib.sha512(f"n1b-mp:{seed}:{counter}".encode()).digest()
        blocks.append(digest[:remaining])
        remaining -= len(digest)
        counter += 1
    return b"".join(blocks)


def _run_locked_prefix_experiment(
    *,
    locked_reader_cfg: R2ArchiveConfig,
    locked_writer_cfg: R2ArchiveConfig,
    reader_factory: Callable[[R2ArchiveConfig], S3ArchiveClient],
    writer_factory: Callable[[R2ArchiveConfig], S3ArchiveClient],
    include_multipart_probe: bool,
    multipart_bytes: int,
) -> dict[str, Any]:
    """Verify 409 ObjectLockedByBucketPolicy + explicit AbortMultipartUpload on a locked prefix."""
    if (
        locked_reader_cfg.mode != "rehearsal"
        or locked_writer_cfg.mode != "rehearsal"
        or not locked_writer_cfg.allow_locked_rehearsal_prefix
        or not locked_writer_cfg.prefix.startswith("rehearsal-locked/n1b/")
    ):
        raise ArchiveValidationError(
            "locked-prefix experiment requires mode='rehearsal', "
            "allow_locked_rehearsal_prefix=True, and prefix 'rehearsal-locked/n1b/<id>'"
        )
    validate_reader_writer_pair(locked_reader_cfg, locked_writer_cfg)

    locked_metrics = R2TransportMetrics()
    with R2ArchiveStoreReader(
        locked_reader_cfg, client=reader_factory(locked_reader_cfg)
    ) as l_reader:
        if not l_reader.is_namespace_empty():
            raise ArchiveConflictError(
                f"locked rehearsal prefix {locked_reader_cfg.prefix!r} must be empty at cold start"
            )

    sentinel_key = f"{locked_writer_cfg.prefix}/_lock_sentinel.json"
    sentinel_bytes = b'{"probe":"n1b_bucket_lock_sentinel"}'
    with R2ArchiveStoreWriter(
        locked_writer_cfg,
        client=writer_factory(locked_writer_cfg),
        metrics=locked_metrics,
    ) as l_writer:
        # 1. Create sentinel once
        created = l_writer._publish_json_once("_lock_sentinel.json", sentinel_bytes)
        if not created:
            raise ArchiveConflictError(
                f"locked sentinel {sentinel_key!r} already existed unexpectedly"
            )
        # 2. Attempt unconditional overwrite (or conditional write) against locked key
        #    On an R2 Bucket-Locked prefix, R2 evaluates lock BEFORE If-None-Match and returns 409 ObjectLockedByBucketPolicy.
        before_409 = locked_metrics.conflicts_409_lock_count
        recreated = l_writer._publish_json_once("_lock_sentinel.json", sentinel_bytes)
        if recreated:
            raise ArchiveIntegrityError(
                "locked sentinel write unexpectedly reported created=True"
            )
        single_part_409_observed = locked_metrics.conflicts_409_lock_count > before_409
        if not single_part_409_observed:
            raise ArchiveIntegrityError(
                "expected 409 ObjectLockedByBucketPolicy on locked rehearsal prefix "
                "(got 412 PreconditionFailed instead — confirm Bucket Lock rule covers this prefix)"
            )

        multipart_409_observed = False
        multipart_abort_succeeded = False
        if include_multipart_probe:
            mp_cfg = R2ArchiveConfig(
                mode="rehearsal",
                bucket=locked_writer_cfg.bucket,
                account_id=locked_writer_cfg.account_id,
                access_key_id=locked_writer_cfg.access_key_id,
                secret_access_key=locked_writer_cfg.secret_access_key,
                prefix=locked_writer_cfg.prefix,
                endpoint_url=locked_writer_cfg.endpoint_url,
                part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
                connect_timeout_s=locked_writer_cfg.connect_timeout_s,
                read_timeout_s=locked_writer_cfg.read_timeout_s,
                retry_policy=locked_writer_cfg.retry_policy,
                allow_locked_rehearsal_prefix=True,
                allow_noncanonical_bucket=locked_writer_cfg.allow_noncanonical_bucket,
            )
            with R2ArchiveStoreWriter(
                mp_cfg,
                client=writer_factory(mp_cfg),
                metrics=locked_metrics,
            ) as mp_writer:
                payload = _generate_incompressible_bytes(multipart_bytes, seed=99)
                stats, first_created = mp_writer.store_gzip_blob_once((payload,))
                if not first_created:
                    raise ArchiveConflictError("multipart lock blob already existed")
                # Force direct multipart upload path against the locked blob key to prove
                # 409 ObjectLockedByBucketPolicy + explicit AbortMultipartUpload cleanup!
                before_mp_409 = locked_metrics.conflicts_409_lock_count
                before_aborts = locked_metrics.multipart_aborts_succeeded
                with mp_writer.open_scratch_file(prefix="lock-mp-probe") as (
                    tmp_fd,
                    write_chunk,
                ):
                    from cks_picks_cfb.season.archive.codecs import compress_gzip_stream

                    stats2 = compress_gzip_stream(
                        (payload,), write_chunk, limits=mp_writer.limits
                    )
                    os.fsync(tmp_fd)
                    blob_key = mp_writer._full_key(
                        f"blobs/sha256/{stats2.stored_sha256[:2]}/{stats2.stored_sha256}"
                    )
                    mp_created = mp_writer._upload_blob_multipart(
                        key=blob_key, tmp_fd=tmp_fd, stats=stats2
                    )
                    if mp_created:
                        raise ArchiveIntegrityError(
                            "locked multipart probe unexpectedly reported created=True"
                        )
                multipart_409_observed = (
                    locked_metrics.conflicts_409_lock_count > before_mp_409
                )
                multipart_abort_succeeded = (
                    locked_metrics.multipart_aborts_succeeded > before_aborts
                )
                if not (multipart_409_observed and multipart_abort_succeeded):
                    raise ArchiveIntegrityError(
                        "locked multipart probe did not confirm both 409 ObjectLockedByBucketPolicy "
                        "and explicit AbortMultipartUpload cleanup"
                    )

    return {
        "passed": True,
        "prefix": locked_writer_cfg.prefix,
        "single_part_409_observed": single_part_409_observed,
        "multipart_409_observed": multipart_409_observed,
        "multipart_abort_succeeded": multipart_abort_succeeded,
        "metrics": locked_metrics.snapshot(),
    }


def run_r2_archive_rehearsal(
    *,
    reader_config: R2ArchiveConfig,
    writer_config: R2ArchiveConfig,
    work_dir: Path,
    reader_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    writer_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    include_multipart_case: bool = True,
    multipart_payload_bytes: int = DEFAULT_MULTIPART_SYNTHETIC_BYTES,
    locked_reader_config: R2ArchiveConfig | None = None,
    locked_writer_config: R2ArchiveConfig | None = None,
    limits: ArchiveResourceLimits | None = None,
) -> RehearsalReport:
    """Execute the full synthetic R2 immutable archive publication & recovery rehearsal.

    Hard-refuses any ``mode != "rehearsal"`` configuration so canonical archive prefixes
    can never be targeted by this harness.
    """
    if reader_config.mode != "rehearsal" or writer_config.mode != "rehearsal":
        raise ArchiveValidationError(
            "run_r2_archive_rehearsal refuses non-rehearsal R2ArchiveConfig modes"
        )
    validate_reader_writer_pair(reader_config, writer_config)

    try:
        from tests.season_archive_fixtures import write_synthetic_prepared_run
        from tests.season_candidates import rename_venue
    except ImportError as err:
        raise ArchiveValidationError(
            "synthetic rehearsal requires repository root on PYTHONPATH so "
            "tests.season_archive_fixtures is importable"
        ) from err

    r_factory = reader_client_factory or create_hermetic_r2_client
    w_factory = writer_client_factory or create_hermetic_r2_client
    eff_limits = limits or ArchiveResourceLimits()

    started_at = datetime.now(timezone.utc).isoformat()
    t_total_start = time.perf_counter()

    work_path = Path(work_dir)
    work_path.mkdir(parents=True, exist_ok=True)

    writer_metrics = R2TransportMetrics()
    reader_metrics = R2TransportMetrics()
    checks: dict[str, dict[str, Any]] = {}
    publish_ms_total = 0.0
    verify_ms_total = 0.0
    extract_ms_total = 0.0
    peak_writer_temp = 0
    peak_reader_temp = 0

    def _fresh_reader(cfg: R2ArchiveConfig = reader_config) -> R2ArchiveStoreReader:
        return R2ArchiveStoreReader(
            cfg,
            client=r_factory(cfg),
            limits=eff_limits,
            metrics=reader_metrics,
        )

    def _fresh_writer(cfg: R2ArchiveConfig = writer_config) -> R2ArchiveStoreWriter:
        return R2ArchiveStoreWriter(
            cfg,
            client=w_factory(cfg),
            limits=eff_limits,
            metrics=writer_metrics,
        )

    # 1. Cold-start non-empty prefix check + live read-only negative write 403 probe
    with _fresh_reader() as cold_reader:
        if not cold_reader.is_namespace_empty():
            raise ArchiveConflictError(
                f"rehearsal prefix {reader_config.prefix!r} is non-empty; "
                "rehearsal requires a clean cold-start prefix"
            )
        checks["cold_start_prefix_empty"] = {
            "passed": True,
            "prefix": reader_config.prefix,
        }
        checks["readonly_negative_write_probe"] = _probe_readonly_token_rejects_write(
            reader_config, cold_reader._client
        )

    # 2. Primary resume_v2 (19-file with pinned score exceptions) publish + binding + independent reader verify
    fix_primary = write_synthetic_prepared_run(
        work_path / "prep_resume_v2",
        label="n1b-resume-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )
    anchor_primary = build_local_candidate_anchor(
        fix_primary.run_dir, pinned_root=fix_primary.pinned_root, limits=eff_limits
    )
    with _fresh_writer() as writer:
        t0 = time.perf_counter()
        pub_primary = create_prepared_archive(
            fix_primary.run_dir, writer, pinned_root=fix_primary.pinned_root
        )
        binding_primary = bind_release_to_bundle(
            writer,
            environment="preview",
            bundle_id=pub_primary.bundle_id,
            anchor=anchor_primary,
        )
        publish_ms_total += (time.perf_counter() - t0) * 1000.0
        peak_writer_temp = max(peak_writer_temp, writer.temp_tracker.peak_bytes)

    with _fresh_reader() as indep_reader:
        indep_primary = verify_archive_independently(
            indep_reader,
            local_anchor=anchor_primary,
            extract_dir=work_path / "extract_resume_v2",
            expected_original_bytes=fix_primary.original_bytes,
            expected_release_binding=(
                "preview",
                compute_release_id("preview", fix_primary.run_id),
            ),
        )
        verify_ms_total += indep_primary.verify_duration_ms
        extract_ms_total += indep_primary.extract_duration_ms
        peak_reader_temp = max(peak_reader_temp, indep_reader.temp_tracker.peak_bytes)

    checks["primary_resume_v2_19file"] = {
        "passed": True,
        "run_id": fix_primary.run_id,
        "bundle_id": pub_primary.bundle_id,
        "archive_manifest_sha256": pub_primary.archive_manifest_sha256,
        "release_id": binding_primary.release_id,
        "extracted_files": indep_primary.extracted_file_count,
        "binding_verified": indep_primary.binding_verified,
    }

    # 3. Historical-shape core_v1 (18-file) publish + independent reader verify
    fix_core = write_synthetic_prepared_run(
        work_path / "prep_core_v1",
        label="n1b-core-v1",
        projection_set="core_v1",
        include_score_exceptions=False,
    )
    anchor_core = build_local_candidate_anchor(fix_core.run_dir, limits=eff_limits)
    with _fresh_writer() as writer:
        t0 = time.perf_counter()
        pub_core = create_prepared_archive(fix_core.run_dir, writer)
        publish_ms_total += (time.perf_counter() - t0) * 1000.0
        peak_writer_temp = max(peak_writer_temp, writer.temp_tracker.peak_bytes)

    with _fresh_reader() as indep_reader:
        indep_core = verify_archive_independently(
            indep_reader,
            local_anchor=anchor_core,
            extract_dir=work_path / "extract_core_v1",
            expected_original_bytes=fix_core.original_bytes,
        )
        verify_ms_total += indep_core.verify_duration_ms
        extract_ms_total += indep_core.extract_duration_ms
        peak_reader_temp = max(peak_reader_temp, indep_reader.temp_tracker.peak_bytes)

    checks["historical_core_v1_18file"] = {
        "passed": True,
        "run_id": fix_core.run_id,
        "bundle_id": pub_core.bundle_id,
        "extracted_files": indep_core.extracted_file_count,
    }

    # 4. Idempotent re-publish + cross-gzip-level reuse (no overwrites)
    with _fresh_writer() as writer:
        pub_idem = create_prepared_archive(
            fix_primary.run_dir, writer, pinned_root=fix_primary.pinned_root
        )
        pub_cross = create_prepared_archive(
            fix_primary.run_dir,
            writer,
            pinned_root=fix_primary.pinned_root,
            compresslevel=1,
        )
        peak_writer_temp = max(peak_writer_temp, writer.temp_tracker.peak_bytes)
    if (
        not pub_idem.reused_existing_manifest
        or not pub_cross.reused_existing_manifest
        or pub_idem.archive_manifest_sha256 != pub_primary.archive_manifest_sha256
        or pub_cross.archive_manifest_sha256 != pub_primary.archive_manifest_sha256
    ):
        raise ArchiveIntegrityError("idempotent or cross-encoder reuse check failed")
    checks["idempotent_and_cross_encoder_reuse"] = {
        "passed": True,
        "bundle_id": pub_primary.bundle_id,
    }

    # 5. Three-way conflict suite (Class A default refused, Class A allowed + anchor disambiguated, Class B refused, Class C refused)
    fix_uri = write_synthetic_prepared_run(
        work_path / "prep_uri_var",
        label="n1b-resume-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
        uri_prefix="/alt-rehearsal-host",
    )
    anchor_uri = build_local_candidate_anchor(
        fix_uri.run_dir, pinned_root=fix_uri.pinned_root, limits=eff_limits
    )
    fix_prov = write_synthetic_prepared_run(
        work_path / "prep_prov_var",
        label="n1b-resume-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
        previous_revision_sha256="c" * 64,
    )
    fix_sci = write_synthetic_prepared_run(
        work_path / "prep_sci_var",
        label="n1b-resume-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
        mutate_payload=rename_venue,
    )
    with _fresh_writer() as writer:
        try:
            create_prepared_archive(
                fix_uri.run_dir,
                writer,
                pinned_root=fix_uri.pinned_root,
                allow_uri_variant=False,
            )
            raise ArchiveIntegrityError(
                "Class A URI variant was not refused by default"
            )
        except RunUriVariantError:
            pass
        try:
            create_prepared_archive(
                fix_prov.run_dir,
                writer,
                pinned_root=fix_prov.pinned_root,
                allow_uri_variant=True,
            )
            raise ArchiveIntegrityError("Class B provenance variant was not refused")
        except ProvenanceVariantError:
            pass
        try:
            create_prepared_archive(
                fix_sci.run_dir,
                writer,
                pinned_root=fix_sci.pinned_root,
                allow_uri_variant=True,
            )
            raise ArchiveIntegrityError("Class C scientific divergence was not refused")
        except ScientificPayloadDivergenceError:
            pass

        pub_uri = create_prepared_archive(
            fix_uri.run_dir,
            writer,
            pinned_root=fix_uri.pinned_root,
            allow_uri_variant=True,
        )
        peak_writer_temp = max(peak_writer_temp, writer.temp_tracker.peak_bytes)

    with _fresh_reader() as indep_reader:
        try:
            resolve_run_bundle(indep_reader, fix_primary.season, fix_primary.run_id)
            raise ArchiveIntegrityError(
                "unanchored lookup of multi-variant run did not raise AmbiguousRunArchiveError"
            )
        except AmbiguousRunArchiveError:
            pass
        disambiguated = resolve_run_bundle(
            indep_reader, fix_uri.season, fix_uri.run_id, anchor=anchor_uri
        )
        if disambiguated != pub_uri.bundle_id:
            raise ArchiveIntegrityError(
                "anchor disambiguation returned wrong bundle_id"
            )
        peak_reader_temp = max(peak_reader_temp, indep_reader.temp_tracker.peak_bytes)

    checks["three_way_conflict_classification"] = {
        "passed": True,
        "uri_variant_bundle_id": pub_uri.bundle_id,
    }

    # 6. Concurrent multi-thread publish race on a fresh synthetic run
    fix_race = write_synthetic_prepared_run(
        work_path / "prep_race",
        label="n1b-concurrent-race",
        projection_set="resume_v2",
        include_score_exceptions=False,
    )
    anchor_race = build_local_candidate_anchor(fix_race.run_dir, limits=eff_limits)
    barrier = threading.Barrier(2)
    race_outcomes: list[tuple[str, Any]] = []
    race_lock = threading.Lock()

    def _race_worker() -> None:
        nonlocal peak_writer_temp
        try:
            with _fresh_writer() as w:
                barrier.wait(timeout=15.0)
                res = create_prepared_archive(fix_race.run_dir, w)
                with race_lock:
                    peak_writer_temp = max(peak_writer_temp, w.temp_tracker.peak_bytes)
                    race_outcomes.append(
                        ("ok", (res.bundle_id, res.archive_manifest_sha256))
                    )
        except BaseException as exc:
            with race_lock:
                race_outcomes.append(("err", exc))

    t1 = threading.Thread(target=_race_worker)
    t2 = threading.Thread(target=_race_worker)
    t1.start()
    t2.start()
    t1.join(timeout=60.0)
    t2.join(timeout=60.0)
    if len(race_outcomes) != 2 or any(kind != "ok" for kind, _ in race_outcomes):
        raise ArchiveIntegrityError(f"concurrent race failed: {race_outcomes!r}")
    if race_outcomes[0][1] != race_outcomes[1][1]:
        raise ArchiveIntegrityError(f"concurrent race diverged: {race_outcomes!r}")

    with _fresh_reader() as indep_reader:
        indep_race = verify_archive_independently(
            indep_reader,
            local_anchor=anchor_race,
            extract_dir=work_path / "extract_race",
            expected_original_bytes=fix_race.original_bytes,
        )
        verify_ms_total += indep_race.verify_duration_ms
        extract_ms_total += indep_race.extract_duration_ms
        peak_reader_temp = max(peak_reader_temp, indep_reader.temp_tracker.peak_bytes)

    checks["concurrent_publish_race"] = {
        "passed": True,
        "run_id": fix_race.run_id,
        "bundle_id": race_outcomes[0][1][0],
    }

    # 7. > 5 MiB multipart blob case (exercises CreateMultipartUpload + UploadPart + CompleteMultipartUpload(IfNoneMatch="*"))
    if include_multipart_case:
        mp_writer_cfg = R2ArchiveConfig(
            mode="rehearsal",
            bucket=writer_config.bucket,
            account_id=writer_config.account_id,
            access_key_id=writer_config.access_key_id,
            secret_access_key=writer_config.secret_access_key,
            prefix=writer_config.prefix,
            endpoint_url=writer_config.endpoint_url,
            part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
            connect_timeout_s=writer_config.connect_timeout_s,
            read_timeout_s=writer_config.read_timeout_s,
            retry_policy=writer_config.retry_policy,
            allow_locked_rehearsal_prefix=writer_config.allow_locked_rehearsal_prefix,
            allow_noncanonical_bucket=writer_config.allow_noncanonical_bucket,
        )
        mp_before = writer_metrics.multipart_uploads_completed
        mp_payload = _generate_incompressible_bytes(multipart_payload_bytes, seed=2026)
        with _fresh_writer(mp_writer_cfg) as mp_writer:
            t0 = time.perf_counter()
            mp_stats, mp_created = mp_writer.store_gzip_blob_once((mp_payload,))
            publish_ms_total += (time.perf_counter() - t0) * 1000.0
            peak_writer_temp = max(peak_writer_temp, mp_writer.temp_tracker.peak_bytes)
        if not mp_created or writer_metrics.multipart_uploads_completed <= mp_before:
            raise ArchiveIntegrityError(
                "multipart rehearsal case did not execute CompleteMultipartUpload"
            )
        # Re-submit identical >5 MiB blob to confirm HeadObject pre-check reuse
        with _fresh_writer(mp_writer_cfg) as mp_writer:
            mp_stats2, mp_created2 = mp_writer.store_gzip_blob_once((mp_payload,))
        if mp_created2 or mp_stats2.stored_sha256 != mp_stats.stored_sha256:
            raise ArchiveIntegrityError(
                "multipart blob idempotent reuse did not return created=False"
            )
        # Independent reader full-stream readback + SHA-256 verification
        with _fresh_reader() as indep_reader:
            from cks_picks_cfb.season.archive.codecs import decompress_stream

            t0 = time.perf_counter()
            decompress_stream(
                indep_reader.stream_blob(mp_stats.stored_sha256),
                lambda _chunk: None,
                codec=mp_stats.codec,
                limits=eff_limits,
                expected_stored_sha256=mp_stats.stored_sha256,
                expected_stored_size_bytes=mp_stats.stored_size_bytes,
                expected_raw_sha256=mp_stats.raw_sha256,
                expected_raw_size_bytes=mp_stats.raw_size_bytes,
                label="rehearsal-multipart-blob",
            )
            verify_ms_total += (time.perf_counter() - t0) * 1000.0
            peak_reader_temp = max(
                peak_reader_temp, indep_reader.temp_tracker.peak_bytes
            )
        checks["multipart_over_5mib_roundtrip"] = {
            "passed": True,
            "stored_sha256": mp_stats.stored_sha256,
            "raw_size_bytes": mp_stats.raw_size_bytes,
            "stored_size_bytes": mp_stats.stored_size_bytes,
        }

    # 8. Optional Bucket Lock 409 ObjectLockedByBucketPolicy experiment
    locked_prefix_used: str | None = None
    if locked_reader_config is not None or locked_writer_config is not None:
        if locked_reader_config is None or locked_writer_config is None:
            raise ArchiveValidationError(
                "both locked_reader_config and locked_writer_config are required for the Bucket Lock probe"
            )
        locked_prefix_used = locked_writer_config.prefix
        checks["bucket_lock_409_experiment"] = _run_locked_prefix_experiment(
            locked_reader_cfg=locked_reader_config,
            locked_writer_cfg=locked_writer_config,
            reader_factory=r_factory,
            writer_factory=w_factory,
            include_multipart_probe=include_multipart_case,
            multipart_bytes=multipart_payload_bytes,
        )

    # 9. Read-only orphan accounting across rehearsal namespace (zero deletions)
    with _fresh_reader() as audit_reader:
        orphan_report: ArchiveOrphanReport = audit_archive_orphans(audit_reader)
        peak_reader_temp = max(peak_reader_temp, audit_reader.temp_tracker.peak_bytes)

    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    completed_at = datetime.now(timezone.utc).isoformat()

    return RehearsalReport(
        schema_version=REHEARSAL_RECEIPT_SCHEMA_VERSION,
        bucket=reader_config.bucket,
        rehearsal_prefix=reader_config.prefix,
        locked_rehearsal_prefix=locked_prefix_used,
        started_at_utc=started_at,
        completed_at_utc=completed_at,
        checks=checks,
        writer_metrics=writer_metrics.snapshot(),
        reader_metrics=reader_metrics.snapshot(),
        durations_ms={
            "publish_ms": round(publish_ms_total, 2),
            "independent_verify_ms": round(verify_ms_total, 2),
            "extract_ms": round(extract_ms_total, 2),
            "total_ms": round(total_ms, 2),
        },
        peak_temp_staging_bytes={
            "writer": peak_writer_temp,
            "reader": peak_reader_temp,
        },
        orphan_report=orphan_report.to_dict(),
        capabilities_proven=tuple(c.value for c in N1A_CAPABILITIES),
        capabilities_not_proven=(
            "POSTGRESQL_RESTORATION (deferred to N1c)",
            "SERVING_STATE_EQUIVALENCE (deferred to N1c)",
            "NEON_PRUNING_ELIGIBILITY (deferred to N2 after N1c/N1d)",
            "HISTORICAL_2026_CERTIFICATION (deferred to N1d)",
        ),
    )
