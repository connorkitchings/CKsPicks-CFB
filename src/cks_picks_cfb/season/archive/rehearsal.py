"""Synthetic Cloudflare R2 immutable archive publication rehearsal and independent verification (N1b).

This module NEVER writes to the canonical ``archives/season-releases/v1`` namespace,
NEVER touches Neon or real 2026 datasets, and derives all TrustedArchiveAnchor values
strictly from original local synthetic candidates (never from the remote archive).
"""

from __future__ import annotations

import base64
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
from cks_picks_cfb.season.archive.codecs import (
    compress_gzip_stream,
    decompress_stream,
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
    ArchiveTransportError,
    ArchiveValidationError,
    ProvenanceVariantError,
    RunUriVariantError,
    ScientificPayloadDivergenceError,
)
from cks_picks_cfb.season.archive.identity import (
    compute_release_id,
    sha256_hex,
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
    _extract_client_error_details,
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

# Every mandatory Task 5 verification check that MUST exist and pass for overall_passed=True.
MANDATORY_REHEARSAL_CHECKS: tuple[str, ...] = (
    "cold_start_prefix_empty",
    "readonly_positive_read_list",
    "readonly_negative_write_probe",
    "conditional_put_412_probe",
    "conditional_multipart_412_probe",
    "interrupted_multipart_abort_probe",
    "primary_resume_v2_19file",
    "historical_core_v1_18file",
    "idempotent_and_cross_encoder_reuse",
    "three_way_conflict_classification",
    "concurrent_publish_race",
    "multipart_over_5mib_roundtrip",
    "independent_reader_strong_consistency",
)


def _md5_b64(data: bytes) -> str:
    return base64.b64encode(hashlib.md5(data).digest()).decode("ascii")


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
    overall_passed: bool
    mandatory_checks_complete: bool
    missing_mandatory_checks: tuple[str, ...]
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
            "overall_passed": self.overall_passed,
            "mandatory_checks_complete": self.mandatory_checks_complete,
            "missing_mandatory_checks": list(self.missing_mandatory_checks),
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
    *,
    positive_read_list_verified: bool,
) -> dict[str, Any]:
    """Verify the read-only token returns genuine HTTP 403 AccessDenied on PutObject.

    Cloudflare R2's S3 API returns HTTP 403 with symbolic XML ``<Code>AccessDenied</Code>``
    when a valid ``Object Read`` token attempts ``PutObject``. Credential/signing failures
    (``401 ExpiredToken``, ``403 SignatureDoesNotMatch``, ``403 InvalidAccessKeyId``,
    ``403 AccountProblem``, or ambiguous/missing error codes) are explicitly REJECTED so
    broken credentials can never masquerade as a passing read-only authorization check.
    """
    if not positive_read_list_verified:
        raise ArchiveAuthError(
            "read-only negative write probe requires prior positive read/list verification "
            "with the same reader credentials"
        )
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
        status_code, error_code = _extract_client_error_details(exc)
        if status_code == 403 and error_code == "AccessDenied":
            return {
                "passed": True,
                "probe_key": probe_key,
                "observed_http_status": status_code,
                "observed_error_code": error_code,
                "positive_read_list_verified": True,
            }
        raise ArchiveAuthError(
            f"read-only negative write probe rejected non-authorization error "
            f"(expected status=403 and code='AccessDenied', observed "
            f"status={status_code!r}, code={error_code!r}); refusing to treat "
            "expired, invalid, or mis-signed credentials as read-only proof"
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
        digest = hashlib.sha512(f"n1b-mp:{seed}:{counter}".encode()).digest()
        blocks.append(digest[:remaining])
        remaining -= len(digest)
        counter += 1
    return b"".join(blocks)


def _probe_conditional_put_412(
    *,
    reader_factory: Callable[[], R2ArchiveStoreReader],
    writer_factory: Callable[[], R2ArchiveStoreWriter],
) -> dict[str, Any]:
    """Deterministically prove live PutObject(IfNoneMatch='*') returns 412 PreconditionFailed."""
    rel_key = "_probes/conditional_put_sentinel.json"
    original_bytes = b'{"probe":"n1b_conditional_put_412_original","v":1}'
    conflicting_bytes = b'{"probe":"n1b_conditional_put_412_conflicting","v":2}'
    original_sha = sha256_hex(original_bytes)

    with writer_factory() as writer:
        full_key = writer._full_key(rel_key)
        created = writer._publish_json_once(rel_key, original_bytes)
        if not created:
            raise ArchiveConflictError(
                f"conditional PutObject probe sentinel {full_key!r} already existed"
            )

    with reader_factory() as reader:
        before_bytes = reader._read_bounded_object(
            full_key,
            max_bytes=reader.limits.max_manifest_bytes,
            not_found_message=f"missing conditional put sentinel: {full_key}",
        )
        if before_bytes != original_bytes:
            raise ArchiveIntegrityError(
                "conditional PutObject sentinel readback did not match original bytes"
            )

    # Raw conditional PutObject(IfNoneMatch="*") with conflicting bytes -> MUST return 412 PreconditionFailed!
    observed_status: int | None = None
    observed_code: str | None = None
    with writer_factory() as writer:
        writer.metrics.record_request("PutObject")
        try:
            writer._client.put_object(
                Bucket=writer.config.bucket,
                Key=full_key,
                Body=conflicting_bytes,
                ContentLength=len(conflicting_bytes),
                ContentMD5=_md5_b64(conflicting_bytes),
                ContentType="application/json",
                IfNoneMatch="*",
            )
        except ClientError as exc:
            observed_status, observed_code = _extract_client_error_details(exc)
        else:
            raise ArchiveIntegrityError(
                f"conditional PutObject(IfNoneMatch='*') unexpectedly overwrote {full_key!r}!"
            )

        if observed_status != 412 or observed_code != "PreconditionFailed":
            raise ArchiveIntegrityError(
                f"conditional PutObject(IfNoneMatch='*') expected HTTP 412 PreconditionFailed, "
                f"observed status={observed_status!r}, code={observed_code!r}"
            )

        # Also prove R2ArchiveStoreWriter._publish_json_once handles 412 cleanly and increments counter
        before_412 = writer.metrics.conflicts_412_count
        recreated = writer._publish_json_once(rel_key, conflicting_bytes)
        if recreated is not False or writer.metrics.conflicts_412_count <= before_412:
            raise ArchiveIntegrityError(
                "R2ArchiveStoreWriter._publish_json_once did not resolve 412 PreconditionFailed cleanly"
            )

    # Confirm original object remains 100% byte-identical via independent fresh reader
    with reader_factory() as reader:
        after_bytes = reader._read_bounded_object(
            full_key,
            max_bytes=reader.limits.max_manifest_bytes,
            not_found_message=f"conditional put sentinel vanished: {full_key}",
        )
        if after_bytes != original_bytes:
            raise ArchiveIntegrityError(
                "conditional PutObject sentinel bytes changed after rejected overwrite!"
            )

    return {
        "passed": True,
        "key": full_key,
        "observed_http_status": observed_status,
        "observed_error_code": observed_code,
        "writer_conflicts_412_incremented": True,
        "original_bytes_preserved": True,
        "original_sha256": original_sha,
    }


def _probe_conditional_multipart_412(
    *,
    reader_factory: Callable[[], R2ArchiveStoreReader],
    mp_writer_factory: Callable[[], R2ArchiveStoreWriter],
    multipart_bytes: int,
) -> dict[str, Any]:
    """Deterministically prove live CompleteMultipartUpload(IfNoneMatch='*') returns 412 PreconditionFailed."""
    rel_key = "_probes/conditional_multipart_sentinel.bin"
    original_bytes = _generate_incompressible_bytes(multipart_bytes, seed=301)
    conflicting_bytes = _generate_incompressible_bytes(multipart_bytes, seed=302)
    original_sha = sha256_hex(original_bytes)
    part_size = MIN_MULTIPART_PART_SIZE_BYTES
    assert len(original_bytes) > part_size

    def _upload_all_parts(
        writer: R2ArchiveStoreWriter, full_key: str, upload_id: str, data: bytes
    ) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        offset = 0
        part_num = 1
        while offset < len(data):
            chunk = data[offset : offset + part_size]
            writer.metrics.record_request("UploadPart")
            resp = writer._client.upload_part(
                Bucket=writer.config.bucket,
                Key=full_key,
                UploadId=upload_id,
                PartNumber=part_num,
                Body=chunk,
                ContentLength=len(chunk),
                ContentMD5=_md5_b64(chunk),
            )
            parts.append({"PartNumber": part_num, "ETag": resp["ETag"]})
            offset += len(chunk)
            part_num += 1
        return parts

    # 1. Create initial >5 MiB sentinel object via CompleteMultipartUpload(IfNoneMatch="*")
    with mp_writer_factory() as writer:
        full_key = writer._full_key(rel_key)
        upload_id_1 = writer._create_multipart_with_retry(key=full_key)
        completed_1 = False
        try:
            parts_1 = _upload_all_parts(writer, full_key, upload_id_1, original_bytes)
            writer.metrics.record_request("CompleteMultipartUpload")
            resp_1 = writer._client.complete_multipart_upload(
                Bucket=writer.config.bucket,
                Key=full_key,
                UploadId=upload_id_1,
                MultipartUpload={"Parts": parts_1},
                IfNoneMatch="*",
            )
            if not resp_1.get("ETag"):
                raise ArchiveIntegrityError(
                    "initial conditional multipart sentinel completion returned empty ETag"
                )
            completed_1 = True
            writer.metrics.record_multipart_completed()
        finally:
            if not completed_1:
                writer._abort_multipart_best_effort(key=full_key, upload_id=upload_id_1)

    # 2. Verify initial >5 MiB bytes via independent fresh reader
    with reader_factory() as reader:
        before_bytes = reader._read_bounded_object(
            full_key,
            max_bytes=reader.limits.max_compressed_artifact_bytes,
            not_found_message=f"missing conditional multipart sentinel: {full_key}",
        )
        if (
            len(before_bytes) != len(original_bytes)
            or sha256_hex(before_bytes) != original_sha
        ):
            raise ArchiveIntegrityError(
                "initial conditional multipart sentinel readback mismatch"
            )

    # 3. Attempt conflicting >5 MiB CompleteMultipartUpload(IfNoneMatch="*") -> MUST return 412 PreconditionFailed!
    observed_status: int | None = None
    observed_code: str | None = None
    with mp_writer_factory() as writer:
        upload_id_2 = writer._create_multipart_with_retry(key=full_key)
        completed_2 = False
        try:
            parts_2 = _upload_all_parts(
                writer, full_key, upload_id_2, conflicting_bytes
            )
            writer.metrics.record_request("CompleteMultipartUpload")
            try:
                writer._client.complete_multipart_upload(
                    Bucket=writer.config.bucket,
                    Key=full_key,
                    UploadId=upload_id_2,
                    MultipartUpload={"Parts": parts_2},
                    IfNoneMatch="*",
                )
                completed_2 = True
            except ClientError as exc:
                observed_status, observed_code = _extract_client_error_details(exc)
        finally:
            if not completed_2:
                writer._abort_multipart_best_effort(key=full_key, upload_id=upload_id_2)

        if completed_2:
            raise ArchiveIntegrityError(
                f"conditional CompleteMultipartUpload(IfNoneMatch='*') unexpectedly overwrote {full_key!r}!"
            )
        if observed_status != 412 or observed_code != "PreconditionFailed":
            raise ArchiveIntegrityError(
                f"conditional CompleteMultipartUpload(IfNoneMatch='*') expected HTTP 412 "
                f"PreconditionFailed, observed status={observed_status!r}, code={observed_code!r}"
            )
        writer.metrics.record_conflict_412()

    # 4. Confirm original >5 MiB object remains 100% byte-identical via independent fresh reader
    with reader_factory() as reader:
        after_bytes = reader._read_bounded_object(
            full_key,
            max_bytes=reader.limits.max_compressed_artifact_bytes,
            not_found_message=f"conditional multipart sentinel vanished: {full_key}",
        )
        if (
            len(after_bytes) != len(original_bytes)
            or sha256_hex(after_bytes) != original_sha
        ):
            raise ArchiveIntegrityError(
                "conditional multipart sentinel bytes changed after rejected overwrite!"
            )

    return {
        "passed": True,
        "key": full_key,
        "observed_http_status": observed_status,
        "observed_error_code": observed_code,
        "original_bytes_preserved": True,
        "original_sha256": original_sha,
        "original_size_bytes": len(original_bytes),
    }


class _InterruptOnPart2Client:
    """Thin client wrapper injecting a deterministic non-retryable fault on UploadPart #2."""

    def __init__(self, inner: S3ArchiveClient) -> None:
        self._inner = inner
        self.part_1_uploaded = False
        self.part_1_etag: str | None = None
        self.interrupted_part_2 = False

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.head_object(**kwargs)

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.get_object(**kwargs)

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.list_objects_v2(**kwargs)

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.put_object(**kwargs)

    def create_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.create_multipart_upload(**kwargs)

    def upload_part(self, **kwargs: Any) -> dict[str, Any]:
        part_num = int(kwargs["PartNumber"])
        if part_num == 2:
            self.interrupted_part_2 = True
            raise ClientError(
                {
                    "Error": {
                        "Code": "InvalidArgument",
                        "Message": "n1b synthetic rehearsal injected interruption at part 2",
                    },
                    "ResponseMetadata": {"HTTPStatusCode": 400},
                },
                "UploadPart",
            )
        resp = self._inner.upload_part(**kwargs)
        if part_num == 1 and resp.get("ETag"):
            self.part_1_uploaded = True
            self.part_1_etag = str(resp["ETag"])
        return resp

    def complete_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.complete_multipart_upload(**kwargs)

    def abort_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        return self._inner.abort_multipart_upload(**kwargs)

    def close(self) -> None:
        self._inner.close()


def _probe_interrupted_multipart_abort(
    *,
    mp_writer_cfg: R2ArchiveConfig,
    writer_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient],
    reader_factory: Callable[[], R2ArchiveStoreReader],
    multipart_bytes: int,
    limits: ArchiveResourceLimits,
) -> dict[str, Any]:
    """Deliberately interrupt a >5 MiB multipart upload after Part 1 and verify AbortMultipartUpload."""
    rel_key = "_probes/interrupted_multipart_target.bin"
    payload = _generate_incompressible_bytes(multipart_bytes, seed=404)
    probe_metrics = R2TransportMetrics()
    wrapped_client = _InterruptOnPart2Client(writer_client_factory(mp_writer_cfg))

    primary_error_preserved = False
    full_key = f"{mp_writer_cfg.prefix}/{rel_key}"
    with R2ArchiveStoreWriter(
        mp_writer_cfg,
        client=wrapped_client,
        limits=limits,
        metrics=probe_metrics,
    ) as mp_writer:
        with mp_writer.open_scratch_file(prefix="interrupted-mp-probe") as (
            tmp_fd,
            write_chunk,
        ):
            stats = compress_gzip_stream((payload,), write_chunk, limits=limits)
            os.fsync(tmp_fd)
            assert stats.stored_size_bytes > mp_writer_cfg.part_size_bytes
            try:
                mp_writer._upload_blob_multipart(
                    key=full_key, tmp_fd=tmp_fd, stats=stats
                )
            except ArchiveTransportError as exc:
                if (
                    exc.operation == "UploadPart"
                    and exc.error_code == "InvalidArgument"
                ):
                    primary_error_preserved = True
                else:
                    raise ArchiveIntegrityError(
                        f"unexpected error from interrupted multipart probe: {exc}"
                    ) from exc

    # Verify via fresh read-only reader that NO completed object was published
    with reader_factory() as reader:
        object_absent_confirmed = reader._head_object(full_key) is None

    abort_attempted = probe_metrics.multipart_aborts_attempted
    abort_succeeded = probe_metrics.multipart_aborts_succeeded
    abort_unresolved = probe_metrics.multipart_aborts_unresolved
    cleanup_status = (
        "confirmed"
        if (abort_attempted >= 1 and abort_succeeded >= 1 and abort_unresolved == 0)
        else "unresolved"
    )

    result = {
        "passed": bool(
            wrapped_client.part_1_uploaded
            and wrapped_client.interrupted_part_2
            and primary_error_preserved
            and cleanup_status == "confirmed"
            and object_absent_confirmed
        ),
        "key": full_key,
        "part_1_uploaded": wrapped_client.part_1_uploaded,
        "interrupted_at_part": 2,
        "primary_error_preserved": primary_error_preserved,
        "abort_attempted": abort_attempted,
        "abort_succeeded": abort_succeeded,
        "abort_unresolved": abort_unresolved,
        "cleanup_status": cleanup_status,
        "cleanup_verified_by": "AbortMultipartUpload_success_and_HeadObject_404",
        "object_absent_confirmed": object_absent_confirmed,
    }
    if not result["passed"]:
        raise ArchiveIntegrityError(
            f"interrupted multipart abort probe failed: {result!r}"
        )
    return result


def _run_locked_prefix_experiment(
    *,
    locked_reader_cfg: R2ArchiveConfig,
    locked_writer_cfg: R2ArchiveConfig,
    reader_factory: Callable[[R2ArchiveConfig], S3ArchiveClient],
    writer_factory: Callable[[R2ArchiveConfig], S3ArchiveClient],
    multipart_bytes: int,
) -> dict[str, Any]:
    """Verify 409 ObjectLockedByBucketPolicy overwrite protection, byte identity, and abort behavior.

    Preserves truthful cleanup metrics: when the provider rejects ``AbortMultipartUpload``
    under a Bucket Lock rule with exact ``409 ObjectLockedByBucketPolicy`` (observed live
    on Cloudflare R2), ``multipart_abort_succeeded`` remains ``False`` and
    ``multipart_aborts_unresolved`` remains incremented while ``multipart_abort_outcome``
    records ``"blocked_by_bucket_lock_409"``. Any missing abort attempt, unrelated abort
    error, or post-conflict byte-identity mismatch fails closed.
    """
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
    sentinel_bytes = b'{"probe":"n1b_bucket_lock_sentinel","v":1}'
    conflicting_sentinel_bytes = (
        b'{"probe":"n1b_bucket_lock_sentinel_conflicting","v":2}'
    )
    sentinel_sha256 = sha256_hex(sentinel_bytes)

    with R2ArchiveStoreWriter(
        locked_writer_cfg,
        client=writer_factory(locked_writer_cfg),
        metrics=locked_metrics,
    ) as l_writer:
        created = l_writer._publish_json_once("_lock_sentinel.json", sentinel_bytes)
        if not created:
            raise ArchiveConflictError(
                f"locked sentinel {sentinel_key!r} already existed unexpectedly"
            )
        before_409 = locked_metrics.conflicts_409_lock_count
        recreated = l_writer._publish_json_once(
            "_lock_sentinel.json", conflicting_sentinel_bytes
        )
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

        # Independently verify single-part sentinel bytes remained identical after rejected overwrite
        with R2ArchiveStoreReader(
            locked_reader_cfg, client=reader_factory(locked_reader_cfg)
        ) as indep_reader:
            after_sentinel = indep_reader._read_bounded_object(
                sentinel_key,
                max_bytes=indep_reader.limits.max_manifest_bytes,
                not_found_message=f"locked sentinel vanished after 409 probe: {sentinel_key}",
            )
        if after_sentinel != sentinel_bytes:
            raise ArchiveIntegrityError(
                "locked sentinel bytes changed after rejected 409 PutObject overwrite"
            )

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
            orig_stats, first_created = mp_writer.store_gzip_blob_once((payload,))
            if not first_created:
                raise ArchiveConflictError("multipart lock blob already existed")

            before_mp_409 = locked_metrics.conflicts_409_lock_count
            before_aborts_attempted = locked_metrics.multipart_aborts_attempted
            before_aborts_succeeded = locked_metrics.multipart_aborts_succeeded
            before_aborts_unresolved = locked_metrics.multipart_aborts_unresolved
            before_diag_len = len(locked_metrics.unresolved_abort_diagnostics)

            with mp_writer.open_scratch_file(prefix="lock-mp-probe") as (
                tmp_fd,
                write_chunk,
            ):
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
            if not multipart_409_observed:
                raise ArchiveIntegrityError(
                    "locked multipart probe did not observe 409 ObjectLockedByBucketPolicy"
                )

            abort_attempted_delta = (
                locked_metrics.multipart_aborts_attempted - before_aborts_attempted
            )
            abort_succeeded_delta = (
                locked_metrics.multipart_aborts_succeeded - before_aborts_succeeded
            )
            abort_unresolved_delta = (
                locked_metrics.multipart_aborts_unresolved - before_aborts_unresolved
            )
            new_abort_diags = locked_metrics.unresolved_abort_diagnostics[
                before_diag_len:
            ]

            if abort_attempted_delta < 1:
                raise ArchiveIntegrityError(
                    "locked multipart probe did not attempt explicit AbortMultipartUpload cleanup"
                )

            if (
                abort_succeeded_delta >= 1
                and abort_unresolved_delta == 0
                and not new_abort_diags
            ):
                multipart_abort_outcome = "confirmed"
                multipart_abort_succeeded = True
                multipart_abort_blocked_by_policy_409 = False
            elif (
                abort_succeeded_delta == 0
                and abort_unresolved_delta >= 1
                and len(new_abort_diags) == abort_unresolved_delta
                and all(
                    diag.get("key") == blob_key
                    and diag.get("error_type") == "ObjectLockedByBucketPolicy"
                    for diag in new_abort_diags
                )
            ):
                # Preserve truthful metrics: abort was attempted and explicitly blocked
                # by Cloudflare R2's Bucket Lock policy, NOT recorded as succeeded.
                multipart_abort_outcome = "blocked_by_bucket_lock_409"
                multipart_abort_succeeded = False
                multipart_abort_blocked_by_policy_409 = True
            else:
                raise ArchiveIntegrityError(
                    "locked multipart probe AbortMultipartUpload failed with unexpected outcome: "
                    f"attempted={abort_attempted_delta}, succeeded={abort_succeeded_delta}, "
                    f"unresolved={abort_unresolved_delta}, diagnostics={new_abort_diags!r}"
                )

            # Independently verify locked multipart blob bytes remained identical after rejected overwrite
            with R2ArchiveStoreReader(
                locked_reader_cfg, client=reader_factory(locked_reader_cfg)
            ) as indep_reader:
                decompress_stream(
                    indep_reader.stream_blob(orig_stats.stored_sha256),
                    lambda _chunk: None,
                    codec=orig_stats.codec,
                    limits=indep_reader.limits,
                    expected_stored_sha256=orig_stats.stored_sha256,
                    expected_stored_size_bytes=orig_stats.stored_size_bytes,
                    expected_raw_sha256=orig_stats.raw_sha256,
                    expected_raw_size_bytes=orig_stats.raw_size_bytes,
                    label="locked-multipart-byte-identity",
                )

    return {
        "passed": True,
        "prefix": locked_writer_cfg.prefix,
        "single_part_409_observed": single_part_409_observed,
        "single_part_original_bytes_preserved": True,
        "single_part_original_sha256": sentinel_sha256,
        "multipart_409_observed": multipart_409_observed,
        "multipart_original_bytes_preserved": True,
        "multipart_original_stored_sha256": orig_stats.stored_sha256,
        "multipart_original_raw_sha256": orig_stats.raw_sha256,
        "multipart_abort_attempted": True,
        "multipart_abort_succeeded": multipart_abort_succeeded,
        "multipart_abort_blocked_by_policy_409": multipart_abort_blocked_by_policy_409,
        "multipart_abort_outcome": multipart_abort_outcome,
        "metrics": locked_metrics.snapshot(),
    }


def run_r2_archive_rehearsal(
    *,
    reader_config: R2ArchiveConfig,
    writer_config: R2ArchiveConfig,
    work_dir: Path,
    reader_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    writer_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    multipart_payload_bytes: int = DEFAULT_MULTIPART_SYNTHETIC_BYTES,
    locked_reader_config: R2ArchiveConfig | None = None,
    locked_writer_config: R2ArchiveConfig | None = None,
    limits: ArchiveResourceLimits | None = None,
) -> RehearsalReport:
    """Execute the full mandatory synthetic R2 immutable archive rehearsal.

    Hard-refuses any ``mode != "rehearsal"`` configuration so canonical archive prefixes
    can never be targeted by this harness. Never reports overall success unless EVERY
    mandatory check in ``MANDATORY_REHEARSAL_CHECKS`` executes and passes.
    """
    if reader_config.mode != "rehearsal" or writer_config.mode != "rehearsal":
        raise ArchiveValidationError(
            "run_r2_archive_rehearsal refuses non-rehearsal R2ArchiveConfig modes"
        )
    if multipart_payload_bytes <= MIN_MULTIPART_PART_SIZE_BYTES:
        raise ArchiveValidationError(
            f"multipart_payload_bytes ({multipart_payload_bytes}) must exceed "
            f"MIN_MULTIPART_PART_SIZE_BYTES ({MIN_MULTIPART_PART_SIZE_BYTES}) "
            "so mandatory multipart probes are genuinely exercised"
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

    # 1. Cold-start non-empty prefix check (also proves positive read/list with reader token)
    #    + strict read-only negative write probe (requires HTTP 403 AccessDenied only)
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
        checks["readonly_positive_read_list"] = {
            "passed": True,
            "operation": "ListObjectsV2",
            "prefix": reader_config.prefix,
        }
        checks["readonly_negative_write_probe"] = _probe_readonly_token_rejects_write(
            reader_config,
            cold_reader._client,
            positive_read_list_verified=True,
        )

    # 2. Deterministic conditional-write 412 PreconditionFailed probes (PutObject & CompleteMultipartUpload)
    checks["conditional_put_412_probe"] = _probe_conditional_put_412(
        reader_factory=_fresh_reader,
        writer_factory=_fresh_writer,
    )
    checks["conditional_multipart_412_probe"] = _probe_conditional_multipart_412(
        reader_factory=_fresh_reader,
        mp_writer_factory=lambda: _fresh_writer(mp_writer_cfg),
        multipart_bytes=multipart_payload_bytes,
    )

    # 3. Deterministic interrupted multipart upload + AbortMultipartUpload cleanup probe
    checks["interrupted_multipart_abort_probe"] = _probe_interrupted_multipart_abort(
        mp_writer_cfg=mp_writer_cfg,
        writer_client_factory=w_factory,
        reader_factory=_fresh_reader,
        multipart_bytes=multipart_payload_bytes,
        limits=eff_limits,
    )

    # 4. Primary resume_v2 (19-file with pinned score exceptions) publish + binding + independent reader verify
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
    checks["independent_reader_strong_consistency"] = {
        "passed": True,
        "resolved_immediately_via_list_objects_v2": True,
        "bundle_id": indep_primary.bundle_id,
        "trust_status": indep_primary.report.trust_status.value,
        "binding_verified": indep_primary.binding_verified,
    }

    # 5. Historical-shape core_v1 (18-file) publish + independent reader verify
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

    # 6. Idempotent re-publish + cross-gzip-level reuse (no overwrites)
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

    # 7. Three-way conflict suite (Class A default refused, Class A allowed + anchor disambiguated, Class B refused, Class C refused)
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

    # 8. Concurrent multi-thread publish race on a fresh synthetic run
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

    # 9. > 5 MiB multipart blob round-trip via R2ArchiveStoreWriter + independent reader verify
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
    with _fresh_writer(mp_writer_cfg) as mp_writer:
        mp_stats2, mp_created2 = mp_writer.store_gzip_blob_once((mp_payload,))
    if mp_created2 or mp_stats2.stored_sha256 != mp_stats.stored_sha256:
        raise ArchiveIntegrityError(
            "multipart blob idempotent reuse did not return created=False"
        )
    with _fresh_reader() as indep_reader:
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
        peak_reader_temp = max(peak_reader_temp, indep_reader.temp_tracker.peak_bytes)
    checks["multipart_over_5mib_roundtrip"] = {
        "passed": True,
        "stored_sha256": mp_stats.stored_sha256,
        "raw_size_bytes": mp_stats.raw_size_bytes,
        "stored_size_bytes": mp_stats.stored_size_bytes,
    }

    # 10. Optional Bucket Lock 409 ObjectLockedByBucketPolicy experiment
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
            multipart_bytes=multipart_payload_bytes,
        )

    # 11. Read-only orphan accounting across rehearsal namespace (zero deletions)
    with _fresh_reader() as audit_reader:
        orphan_report: ArchiveOrphanReport = audit_archive_orphans(audit_reader)
        peak_reader_temp = max(peak_reader_temp, audit_reader.temp_tracker.peak_bytes)

    # 12. Fail-closed completeness assertion across all mandatory checks
    missing_mandatory = tuple(
        name
        for name in MANDATORY_REHEARSAL_CHECKS
        if name not in checks or checks[name].get("passed") is not True
    )
    all_executed_passed = all(entry.get("passed") is True for entry in checks.values())
    mandatory_complete = len(missing_mandatory) == 0
    overall_passed = mandatory_complete and all_executed_passed
    if not overall_passed:
        raise ArchiveIntegrityError(
            f"rehearsal failed mandatory completeness check: missing_or_failed={missing_mandatory!r}"
        )

    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    completed_at = datetime.now(timezone.utc).isoformat()

    return RehearsalReport(
        schema_version=REHEARSAL_RECEIPT_SCHEMA_VERSION,
        overall_passed=overall_passed,
        mandatory_checks_complete=mandatory_complete,
        missing_mandatory_checks=missing_mandatory,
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
