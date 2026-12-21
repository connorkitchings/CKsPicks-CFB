"""Comprehensive offline N1b test suite for Cloudflare R2 archive transport & rehearsal.

Uses an in-memory strongly consistent thread-safe FakeR2Bucket/FakeR2Client with
programmable fault injection. Performs ZERO live network calls, ZERO R2 writes,
ZERO Neon access, and ZERO real 2026 dataset reads.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import botocore.exceptions
import pytest
from botocore.exceptions import ClientError

from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_BUCKET,
    CANONICAL_ARCHIVE_PREFIX,
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    MANDATORY_REHEARSAL_CHECKS,
    MIN_MULTIPART_PART_SIZE_BYTES,
    REHEARSAL_RECEIPT_SCHEMA_VERSION,
    ArchiveAmbiguousWriteError,
    ArchiveAuthError,
    ArchiveConflictError,
    ArchiveIntegrityError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveResourceLimits,
    ArchiveTransportError,
    ArchiveValidationError,
    IncompleteBundleRegistrationError,
    IncompleteRunPublicationError,
    LocalArchiveStore,
    ProvenanceVariantError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    R2RetryPolicy,
    R2TransportMetrics,
    ReleaseBundleConflictError,
    RunUriVariantError,
    ScientificPayloadDivergenceError,
    TrustStatus,
    audit_archive_orphans,
    bind_release_to_bundle,
    build_local_candidate_anchor,
    create_hermetic_r2_client,
    create_prepared_archive,
    extract_archive_bundle,
    inspect_archive_bundle,
    resolve_run_bundle,
    run_r2_archive_rehearsal,
    validate_reader_writer_pair,
    verify_archive_bundle,
    verify_archive_independently,
)
from cks_picks_cfb.season.archive.codecs import (
    build_gzip_codec_metadata,
    decompress_stream,
)
from cks_picks_cfb.season.archive.r2_store import _classify_client_error
from cks_picks_cfb.season.archive.rehearsal import (
    _probe_conditional_multipart_412,
    _probe_conditional_put_412,
    _probe_interrupted_multipart_abort,
    _probe_readonly_token_rejects_write,
    _run_locked_prefix_experiment,
)
from cks_picks_cfb.season.archive.store import (
    archive_manifest_rel_path,
    blob_rel_path,
    bundle_registration_rel_path,
    scientific_identity_rel_path,
)
from scripts.ops import rehearse_r2_archive as rehearsal_cli
from tests.season_archive_fixtures import write_synthetic_prepared_run
from tests.season_candidates import rename_venue

TEST_ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
TEST_READER_AK = "READER_ACCESS_KEY_SYNTHETIC_0001"
TEST_READER_SK = "READER_SECRET_KEY_SYNTHETIC_0001"
TEST_WRITER_AK = "WRITER_ACCESS_KEY_SYNTHETIC_0002"
TEST_WRITER_SK = "WRITER_SECRET_KEY_SYNTHETIC_0002"


def _fast_retry_policy(max_attempts: int = 3) -> R2RetryPolicy:
    return R2RetryPolicy(
        max_attempts=max_attempts,
        base_delay_s=0.0,
        max_delay_s=0.0,
        sleep_fn=lambda _s: None,
        rng_fn=lambda: 0.5,
    )


def _client_error(
    code: str,
    status_code: int,
    *,
    operation: str = "S3Op",
    message: str = "synthetic error",
) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": status_code},
        },
        operation,
    )


def _md5_b64(data: bytes) -> str:
    return base64.b64encode(hashlib.md5(data).digest()).decode("ascii")


class FakeStreamingBody:
    """Closeable streaming body supporting mid-stream truncation and error injection."""

    def __init__(
        self,
        data: bytes,
        *,
        fail_after_bytes: int | None = None,
        fail_exc: BaseException | None = None,
        truncate_at_bytes: int | None = None,
    ) -> None:
        self._data = data if truncate_at_bytes is None else data[:truncate_at_bytes]
        self._pos = 0
        self._fail_after_bytes = fail_after_bytes
        self._fail_exc = fail_exc
        self.closed = False

    def read(self, amt: int | None = None) -> bytes:
        if self.closed:
            raise ValueError("I/O operation on closed FakeStreamingBody")
        if self._fail_after_bytes is not None and self._pos >= self._fail_after_bytes:
            assert self._fail_exc is not None
            raise self._fail_exc
        if self._pos >= len(self._data):
            return b""
        if amt is None or amt < 0:
            end = len(self._data)
        else:
            end = min(len(self._data), self._pos + amt)
        if self._fail_after_bytes is not None and end > self._fail_after_bytes:
            end = self._fail_after_bytes
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def close(self) -> None:
        self.closed = True


@dataclass
class _MultipartState:
    key: str
    parts: dict[int, tuple[str, bytes]]


class FakeR2Bucket:
    """Thread-safe strongly consistent in-memory R2 bucket with Bucket Lock support."""

    def __init__(
        self,
        bucket: str = CANONICAL_ARCHIVE_BUCKET,
        *,
        locked_prefixes: tuple[str, ...] = (),
        block_locked_multipart_abort: bool = False,
        page_size: int = 1000,
    ) -> None:
        self.bucket = bucket
        self.locked_prefixes = locked_prefixes
        self.block_locked_multipart_abort = block_locked_multipart_abort
        self.page_size = page_size
        self._lock = threading.Lock()
        self.objects: dict[str, bytes] = {}
        self.multiparts: dict[str, _MultipartState] = {}
        self.aborted_uploads: list[tuple[str, str]] = []
        self.open_bodies: list[FakeStreamingBody] = []

    def is_locked(self, key: str) -> bool:
        return any(key.startswith(pfx) for pfx in self.locked_prefixes)


class FakeR2Client:
    """In-memory S3ArchiveClient with read-only enforcement and fault injection."""

    def __init__(
        self,
        store: FakeR2Bucket,
        *,
        read_only: bool = False,
        hook: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.store = store
        self.read_only = read_only
        self.hook = hook
        self.closed = False

    def _run_hook(self, op: str, kwargs: dict[str, Any]) -> Any:
        if self.hook is not None:
            return self.hook(op, kwargs)
        return None

    def _check_bucket(self, bucket: str, op: str) -> None:
        if bucket != self.store.bucket:
            raise _client_error("NoSuchBucket", 404, operation=op)

    def _check_write_allowed(self, op: str) -> None:
        if self.read_only:
            raise _client_error("AccessDenied", 403, operation=op)

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("HeadObject", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "HeadObject")
        key = kwargs["Key"]
        with self.store._lock:
            if key not in self.store.objects:
                raise _client_error("404", 404, operation="HeadObject")
            data = self.store.objects[key]
            etag = f'"{hashlib.md5(data).hexdigest()}"'
            return {"ContentLength": len(data), "ETag": etag}

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("GetObject", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "GetObject")
        key = kwargs["Key"]
        with self.store._lock:
            if key not in self.store.objects:
                raise _client_error("NoSuchKey", 404, operation="GetObject")
            data = self.store.objects[key]
            body = FakeStreamingBody(data)
            self.store.open_bodies.append(body)
            return {
                "Body": body,
                "ContentLength": len(data),
                "ETag": f'"{hashlib.md5(data).hexdigest()}"',
            }

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("ListObjectsV2", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "ListObjectsV2")
        prefix = kwargs.get("Prefix", "")
        delimiter = kwargs.get("Delimiter")
        max_keys = int(kwargs.get("MaxKeys", self.store.page_size))
        start_idx = int(kwargs.get("ContinuationToken", "0"))

        with self.store._lock:
            matching_keys = sorted(
                k for k in self.store.objects if k.startswith(prefix)
            )
            contents: list[dict[str, Any]] = []
            common_prefixes_set: set[str] = set()
            for key in matching_keys:
                rest = key[len(prefix) :]
                if delimiter and delimiter in rest:
                    sub = prefix + rest.split(delimiter, 1)[0] + delimiter
                    common_prefixes_set.add(sub)
                else:
                    contents.append({"Key": key, "Size": len(self.store.objects[key])})

        page = contents[start_idx : start_idx + max_keys]
        is_truncated = (start_idx + max_keys) < len(contents)
        resp: dict[str, Any] = {
            "Contents": page,
            "IsTruncated": is_truncated,
        }
        if common_prefixes_set and start_idx == 0:
            resp["CommonPrefixes"] = [
                {"Prefix": cp} for cp in sorted(common_prefixes_set)
            ]
        if is_truncated:
            resp["NextContinuationToken"] = str(start_idx + max_keys)
        return resp

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("PutObject", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "PutObject")
        self._check_write_allowed("PutObject")
        key = kwargs["Key"]
        body = kwargs["Body"]
        data = body if isinstance(body, bytes) else body.read()
        if "ContentMD5" in kwargs and kwargs["ContentMD5"] != _md5_b64(data):
            raise _client_error("BadDigest", 400, operation="PutObject")
        with self.store._lock:
            exists = key in self.store.objects
            # R2 Bucket Lock evaluates BEFORE If-None-Match!
            if exists and self.store.is_locked(key):
                raise _client_error(
                    "ObjectLockedByBucketPolicy", 409, operation="PutObject"
                )
            if kwargs.get("IfNoneMatch") == "*" and exists:
                raise _client_error("PreconditionFailed", 412, operation="PutObject")
            self.store.objects[key] = data
            return {"ETag": f'"{hashlib.md5(data).hexdigest()}"'}

    def create_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("CreateMultipartUpload", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "CreateMultipartUpload")
        self._check_write_allowed("CreateMultipartUpload")
        upload_id = f"mp-{uuid.uuid4().hex}"
        with self.store._lock:
            self.store.multiparts[upload_id] = _MultipartState(
                key=kwargs["Key"], parts={}
            )
        return {"UploadId": upload_id}

    def upload_part(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("UploadPart", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "UploadPart")
        self._check_write_allowed("UploadPart")
        upload_id = kwargs["UploadId"]
        part_num = int(kwargs["PartNumber"])
        data = (
            kwargs["Body"]
            if isinstance(kwargs["Body"], bytes)
            else kwargs["Body"].read()
        )
        if "ContentMD5" in kwargs and kwargs["ContentMD5"] != _md5_b64(data):
            raise _client_error("BadDigest", 400, operation="UploadPart")
        etag = f'"{hashlib.md5(data).hexdigest()}"'
        with self.store._lock:
            mp_state = self.store.multiparts.get(upload_id)
            if mp_state is None:
                raise _client_error("NoSuchUpload", 404, operation="UploadPart")
            mp_state.parts[part_num] = (etag, data)
        return {"ETag": etag}

    def complete_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("CompleteMultipartUpload", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "CompleteMultipartUpload")
        self._check_write_allowed("CompleteMultipartUpload")
        key = kwargs["Key"]
        upload_id = kwargs["UploadId"]
        req_parts = kwargs["MultipartUpload"]["Parts"]

        with self.store._lock:
            mp_state = self.store.multiparts.get(upload_id)
            if mp_state is None:
                raise _client_error(
                    "NoSuchUpload", 404, operation="CompleteMultipartUpload"
                )
            exists = key in self.store.objects
            # R2 Bucket Lock returns 409 and DOES NOT auto-abort multipart parts!
            if exists and self.store.is_locked(key):
                raise _client_error(
                    "ObjectLockedByBucketPolicy",
                    409,
                    operation="CompleteMultipartUpload",
                )
            # R2 IfNoneMatch="*" on existing key returns 412 and DOES auto-abort multipart parts!
            if kwargs.get("IfNoneMatch") == "*" and exists:
                self.store.multiparts.pop(upload_id, None)
                raise _client_error(
                    "PreconditionFailed", 412, operation="CompleteMultipartUpload"
                )
            assembled = bytearray()
            for entry in req_parts:
                pnum = int(entry["PartNumber"])
                stored = mp_state.parts.get(pnum)
                if stored is None or stored[0] != entry["ETag"]:
                    raise _client_error(
                        "InvalidPart", 400, operation="CompleteMultipartUpload"
                    )
                assembled.extend(stored[1])
            final_bytes = bytes(assembled)
            self.store.objects[key] = final_bytes
            self.store.multiparts.pop(upload_id, None)
            return {
                "ETag": f'"{hashlib.md5(final_bytes).hexdigest()}-{len(req_parts)}"'
            }

    def abort_multipart_upload(self, **kwargs: Any) -> dict[str, Any]:
        hook_res = self._run_hook("AbortMultipartUpload", kwargs)
        if hook_res is not None:
            return hook_res
        self._check_bucket(kwargs["Bucket"], "AbortMultipartUpload")
        self._check_write_allowed("AbortMultipartUpload")
        upload_id = kwargs["UploadId"]
        key = kwargs["Key"]
        with self.store._lock:
            if self.store.block_locked_multipart_abort and self.store.is_locked(key):
                raise _client_error(
                    "ObjectLockedByBucketPolicy",
                    409,
                    operation="AbortMultipartUpload",
                )
            if upload_id not in self.store.multiparts:
                raise _client_error(
                    "NoSuchUpload", 404, operation="AbortMultipartUpload"
                )
            self.store.multiparts.pop(upload_id, None)
            self.store.aborted_uploads.append((key, upload_id))
        return {}

    def close(self) -> None:
        self.closed = True


def _make_pair_configs(
    *,
    mode: str = "rehearsal",
    prefix: str = "rehearsal/n1b/test-run-01",
    part_size_bytes: int = MIN_MULTIPART_PART_SIZE_BYTES,
    allow_locked_rehearsal_prefix: bool = False,
    retry_policy: R2RetryPolicy | None = None,
) -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    rp = retry_policy or _fast_retry_policy()
    reader_cfg = R2ArchiveConfig(
        mode=mode,  # type: ignore[arg-type]
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_READER_AK,
        secret_access_key=TEST_READER_SK,
        prefix=prefix,
        part_size_bytes=part_size_bytes,
        retry_policy=rp,
        allow_locked_rehearsal_prefix=allow_locked_rehearsal_prefix,
    )
    writer_cfg = R2ArchiveConfig(
        mode=mode,  # type: ignore[arg-type]
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=prefix,
        part_size_bytes=part_size_bytes,
        retry_policy=rp,
        allow_locked_rehearsal_prefix=allow_locked_rehearsal_prefix,
    )
    validate_reader_writer_pair(reader_cfg, writer_cfg)
    return reader_cfg, writer_cfg


# ---------------------------------------------------------------------------
# 1. Credential, bucket, endpoint, prefix & hermetic client isolation
# ---------------------------------------------------------------------------


def test_r2_config_isolation_redaction_and_pair_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader_cfg, writer_cfg = _make_pair_configs(
        mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX
    )
    assert (
        reader_cfg.endpoint_url == f"https://{TEST_ACCOUNT_ID}.r2.cloudflarestorage.com"
    )

    # Secrets must NEVER appear in repr() or str()
    for text in (repr(reader_cfg), str(reader_cfg), repr(writer_cfg), str(writer_cfg)):
        assert TEST_READER_AK not in text
        assert TEST_READER_SK not in text
        assert TEST_WRITER_AK not in text
        assert TEST_WRITER_SK not in text

    # EU / FedRAMP jurisdiction endpoints allowed; HTTP, arbitrary host, path, \n, mismatched account rejected
    R2ArchiveConfig(
        mode="canonical",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_READER_AK,
        secret_access_key=TEST_READER_SK,
        prefix=CANONICAL_ARCHIVE_PREFIX,
        endpoint_url=f"https://{TEST_ACCOUNT_ID}.eu.r2.cloudflarestorage.com",
    )
    for bad_endpoint in [
        f"http://{TEST_ACCOUNT_ID}.r2.cloudflarestorage.com",
        f"https://{TEST_ACCOUNT_ID}.r2.cloudflarestorage.com/",
        f"https://{TEST_ACCOUNT_ID}.r2.cloudflarestorage.com\n",
        "https://ffffffffffffffffffffffffffffffff.r2.cloudflarestorage.com",
        "https://evil.example.com",
        "https://127.0.0.1:9000",
    ]:
        with pytest.raises(ArchiveValidationError):
            R2ArchiveConfig(
                mode="canonical",
                bucket=CANONICAL_ARCHIVE_BUCKET,
                account_id=TEST_ACCOUNT_ID,
                access_key_id=TEST_READER_AK,
                secret_access_key=TEST_READER_SK,
                prefix=CANONICAL_ARCHIVE_PREFIX,
                endpoint_url=bad_endpoint,
            )

    # Denylisted lake buckets and non-canonical bucket rejected
    for bad_bucket in [
        "cks-picks-cfb-preview",
        "cks-picks-cfb",
        "cks-picks-cfb-source",
        "some-other-bucket",
    ]:
        with pytest.raises(ArchiveValidationError):
            R2ArchiveConfig(
                mode="rehearsal",
                bucket=bad_bucket,
                account_id=TEST_ACCOUNT_ID,
                access_key_id=TEST_READER_AK,
                secret_access_key=TEST_READER_SK,
                prefix="rehearsal/n1b/test-001",
            )

    # Prefix guards: rehearsal cannot target canonical; canonical cannot target rehearsal; traversal/newline rejected
    for bad_rehearsal_prefix in [
        CANONICAL_ARCHIVE_PREFIX,
        "archives/season-releases/v1/sub",
        "rehearsal/n1b/a..b",
        "rehearsal/n1b/run-1\n",
        "/rehearsal/n1b/run-1",
        "rehearsal/n1b/run-1/",
        "rehearsal//n1b/run-1",
        "rehearsal-locked/n1b/run-1",  # rejected without allow_locked_rehearsal_prefix=True
    ]:
        with pytest.raises((ArchiveValidationError, ArchivePathSafetyError)):
            R2ArchiveConfig(
                mode="rehearsal",
                bucket=CANONICAL_ARCHIVE_BUCKET,
                account_id=TEST_ACCOUNT_ID,
                access_key_id=TEST_READER_AK,
                secret_access_key=TEST_READER_SK,
                prefix=bad_rehearsal_prefix,
            )

    with pytest.raises(ArchiveValidationError):
        R2ArchiveConfig(
            mode="canonical",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            access_key_id=TEST_READER_AK,
            secret_access_key=TEST_READER_SK,
            prefix="rehearsal/n1b/run-1",
        )

    # N1c rehearsal prefix is accepted in rehearsal mode (and rejected in canonical mode)
    n1c_reader, n1c_writer = _make_pair_configs(
        mode="rehearsal", prefix="rehearsal/n1c/restore-001"
    )
    assert n1c_reader.prefix == "rehearsal/n1c/restore-001"
    assert n1c_writer.prefix == "rehearsal/n1c/restore-001"

    with pytest.raises(ArchiveValidationError):
        R2ArchiveConfig(
            mode="canonical",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            access_key_id=TEST_READER_AK,
            secret_access_key=TEST_READER_SK,
            prefix="rehearsal/n1c/run-1",
        )

    # Pair validation rejects identical credentials or mismatched namespace
    with pytest.raises(ArchiveValidationError, match="distinct"):
        validate_reader_writer_pair(reader_cfg, reader_cfg)
    _, other_prefix_writer = _make_pair_configs(
        mode="rehearsal", prefix="rehearsal/n1b/other-02"
    )
    with pytest.raises(ArchiveValidationError, match="mismatch"):
        validate_reader_writer_pair(reader_cfg, other_prefix_writer)

    # Env loaders: zero fallback to CFB_R2_* / CFB_R2_PREVIEW_* / CFB_R2_SOURCE_*
    lake_only_env = {
        "CFB_R2_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ACCESS_KEY": "LAKE_AK",
        "CFB_R2_SECRET_KEY": "LAKE_SK",
        "CFB_R2_PREVIEW_BUCKET": "cks-picks-cfb-preview",
        "CFB_R2_PREVIEW_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_PREVIEW_ACCESS_KEY": "PREVIEW_AK",
        "CFB_R2_PREVIEW_SECRET_KEY": "PREVIEW_SK",
    }
    with pytest.raises(ArchiveValidationError, match="missing required"):
        R2ArchiveConfig.reader_from_env(env=lake_only_env)
    with pytest.raises(ArchiveValidationError, match="missing required"):
        R2ArchiveConfig.writer_from_env(env=lake_only_env)

    # Reject archive credentials that match active lake credentials
    reused_lake_cred_env = {
        "CFB_R2_PREVIEW_BUCKET": "cks-picks-cfb-preview",
        "CFB_R2_PREVIEW_ACCESS_KEY": "SHARED_AK",
        "CFB_R2_PREVIEW_SECRET_KEY": "SHARED_SK",
        "CFB_R2_ARCHIVE_READ_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ARCHIVE_READ_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ARCHIVE_READ_ACCESS_KEY": "SHARED_AK",
        "CFB_R2_ARCHIVE_READ_SECRET_KEY": TEST_READER_SK,
    }
    with pytest.raises(ArchiveValidationError, match="distinct from lake"):
        R2ArchiveConfig.reader_from_env(env=reused_lake_cred_env)

    # Hermetic botocore client works even with broken ambient AWS_PROFILE
    monkeypatch.setenv("AWS_PROFILE", "nonexistent-ambient-operator-profile-xyz")
    client = create_hermetic_r2_client(reader_cfg)
    try:
        cfg = client._client_config  # type: ignore[attr-defined]
        assert cfg.retries == {"total_max_attempts": 1, "mode": "standard"}
        assert cfg.request_checksum_calculation == "when_required"
        assert cfg.response_checksum_validation == "when_required"
        assert cfg.s3 == {"addressing_style": "path"}
    finally:
        client.close()


def test_rehearsal_cli_requires_confirmation_and_cannot_target_canonical(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = rehearsal_cli.main([])
    assert rc == 2
    assert "--confirm-rehearsal" in capsys.readouterr().err

    rc_bad_slug = rehearsal_cli.main(
        ["--confirm-rehearsal", "--rehearsal-id", "../archives/season-releases/v1"]
    )
    assert rc_bad_slug == 2
    assert "Invalid --rehearsal-id" in capsys.readouterr().err

    # Mandatory multipart checks cannot be bypassed via CLI flags
    with pytest.raises(SystemExit) as exc_skip:
        rehearsal_cli.main(["--confirm-rehearsal", "--skip-multipart"])
    assert exc_skip.value.code == 2


def test_readonly_permission_probe_strict_403_access_denied_and_rejects_broken_auth(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(prefix="rehearsal/n1b/ro-strict-01")

    # 1. Valid read-only token: ListObjectsV2 succeeds and PutObject returns 403 AccessDenied
    ro_client = FakeR2Client(bucket, read_only=True)
    res_ok = _probe_readonly_token_rejects_write(
        r_cfg, ro_client, positive_read_list_verified=True
    )
    assert res_ok["passed"] is True
    assert res_ok["observed_http_status"] == 403
    assert res_ok["observed_error_code"] == "AccessDenied"
    assert res_ok["positive_read_list_verified"] is True

    # 2. Missing prior positive read/list verification fails closed
    with pytest.raises(ArchiveAuthError, match="positive read/list"):
        _probe_readonly_token_rejects_write(
            r_cfg, ro_client, positive_read_list_verified=False
        )

    # 3. Expired, invalid, mis-signed, account-problem, or ambiguous auth errors MUST be rejected!
    for bad_code, bad_status in [
        ("ExpiredToken", 401),
        ("SignatureDoesNotMatch", 403),
        ("InvalidAccessKeyId", 403),
        ("AccountProblem", 403),
        ("403", 403),
        ("", 403),
        ("AccessDenied", 401),
    ]:
        bad_client = FakeR2Client(
            bucket,
            read_only=True,
            hook=lambda op, kw, _c=bad_code, _s=bad_status: (
                (_ for _ in ()).throw(_client_error(_c, _s, operation=op))
                if op == "PutObject"
                else None
            ),
        )
        with pytest.raises(ArchiveAuthError, match="non-authorization error"):
            _probe_readonly_token_rejects_write(
                r_cfg, bad_client, positive_read_list_verified=True
            )

    # 4. Write-enabled reader token (PutObject succeeds) is rejected with SECURITY VIOLATION
    rw_client = FakeR2Client(bucket, read_only=False)
    with pytest.raises(ArchiveAuthError, match="SECURITY VIOLATION"):
        _probe_readonly_token_rejects_write(
            r_cfg, rw_client, positive_read_list_verified=True
        )

    # 5. End-to-end rehearsal rejects 401 ExpiredToken and 403 SignatureDoesNotMatch even if ListObjectsV2 passed
    for bad_code, bad_status, slug in [
        ("ExpiredToken", 401, "ro-expired-e2e"),
        ("SignatureDoesNotMatch", 403, "ro-sig-e2e"),
    ]:
        fresh_bucket = FakeR2Bucket()
        rc, wc = _make_pair_configs(prefix=f"rehearsal/n1b/{slug}")
        with pytest.raises(ArchiveAuthError, match="non-authorization error"):
            run_r2_archive_rehearsal(
                reader_config=rc,
                writer_config=wc,
                work_dir=tmp_path / slug,
                reader_client_factory=lambda _c,
                _code=bad_code,
                _st=bad_status,
                _b=fresh_bucket: (
                    FakeR2Client(
                        _b,
                        read_only=True,
                        hook=lambda op, kw: (
                            (_ for _ in ()).throw(
                                _client_error(_code, _st, operation=op)
                            )
                            if op == "PutObject"
                            else None
                        ),
                    )
                ),
                writer_client_factory=lambda _c, _b=fresh_bucket: FakeR2Client(
                    _b, read_only=False
                ),
            )


def test_conditional_put_and_multipart_412_probes_and_failure_modes() -> None:
    mp_bytes = (5 * 1024 * 1024) + (64 * 1024)

    # 1. Positive path on unlocked FakeR2Bucket
    bucket_ok = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/cond-412-ok",
        part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
    )
    put_res = _probe_conditional_put_412(
        reader_factory=lambda: R2ArchiveStoreReader(
            r_cfg, client=FakeR2Client(bucket_ok, read_only=True)
        ),
        writer_factory=lambda: R2ArchiveStoreWriter(
            w_cfg, client=FakeR2Client(bucket_ok, read_only=False)
        ),
    )
    assert put_res["passed"] is True
    assert put_res["observed_http_status"] == 412
    assert put_res["observed_error_code"] == "PreconditionFailed"
    assert put_res["original_bytes_preserved"] is True

    mp_res = _probe_conditional_multipart_412(
        reader_factory=lambda: R2ArchiveStoreReader(
            r_cfg, client=FakeR2Client(bucket_ok, read_only=True)
        ),
        mp_writer_factory=lambda: R2ArchiveStoreWriter(
            w_cfg, client=FakeR2Client(bucket_ok, read_only=False)
        ),
        multipart_bytes=mp_bytes,
    )
    assert mp_res["passed"] is True
    assert mp_res["observed_http_status"] == 412
    assert mp_res["observed_error_code"] == "PreconditionFailed"
    assert mp_res["original_bytes_preserved"] is True
    assert bucket_ok.multiparts == {}

    # 2. Misbehaving provider ignoring IfNoneMatch="*" on PutObject fails loudly
    bucket_ow = FakeR2Bucket()
    put_count = {"n": 0}

    def _ignore_inm_put(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            put_count["n"] += 1
            if put_count["n"] == 2:
                # Silently overwrite ignoring IfNoneMatch="*"
                bucket_ow.objects[kwargs["Key"]] = kwargs["Body"]
                return {"ETag": '"overwritten"'}
        return None

    with pytest.raises(ArchiveIntegrityError, match="unexpectedly overwrote"):
        _probe_conditional_put_412(
            reader_factory=lambda: R2ArchiveStoreReader(
                r_cfg, client=FakeR2Client(bucket_ow, read_only=True)
            ),
            writer_factory=lambda: R2ArchiveStoreWriter(
                w_cfg, client=FakeR2Client(bucket_ow, hook=_ignore_inm_put)
            ),
        )

    # 3. Wrong error code (500 instead of 412) on PutObject fails loudly
    bucket_wrong = FakeR2Bucket()
    put_count2 = {"n": 0}

    def _wrong_err_put(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            put_count2["n"] += 1
            if put_count2["n"] == 2:
                raise _client_error("InternalError", 500, operation="PutObject")
        return None

    with pytest.raises(
        ArchiveIntegrityError, match="expected HTTP 412 PreconditionFailed"
    ):
        _probe_conditional_put_412(
            reader_factory=lambda: R2ArchiveStoreReader(
                r_cfg, client=FakeR2Client(bucket_wrong, read_only=True)
            ),
            writer_factory=lambda: R2ArchiveStoreWriter(
                w_cfg, client=FakeR2Client(bucket_wrong, hook=_wrong_err_put)
            ),
        )

    # 4. Misbehaving provider returning 409 instead of 412 on CompleteMultipartUpload fails loudly
    bucket_mp_bad = FakeR2Bucket()
    mp_comp_count = {"n": 0}

    def _wrong_err_mp(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "CompleteMultipartUpload":
            mp_comp_count["n"] += 1
            if mp_comp_count["n"] == 2:
                raise _client_error(
                    "Conflict", 409, operation="CompleteMultipartUpload"
                )
        return None

    with pytest.raises(
        ArchiveIntegrityError, match="expected HTTP 412 PreconditionFailed"
    ):
        _probe_conditional_multipart_412(
            reader_factory=lambda: R2ArchiveStoreReader(
                r_cfg, client=FakeR2Client(bucket_mp_bad, read_only=True)
            ),
            mp_writer_factory=lambda: R2ArchiveStoreWriter(
                w_cfg, client=FakeR2Client(bucket_mp_bad, hook=_wrong_err_mp)
            ),
            multipart_bytes=mp_bytes,
        )

    # 5. Misbehaving provider silently overwriting on CompleteMultipartUpload(IfNoneMatch="*") fails loudly
    bucket_mp_ow = FakeR2Bucket()
    mp_ow_count = {"n": 0}

    def _ignore_inm_mp(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "CompleteMultipartUpload":
            mp_ow_count["n"] += 1
            if mp_ow_count["n"] == 2:
                bucket_mp_ow.objects[kwargs["Key"]] = b"overwritten-mp"
                bucket_mp_ow.multiparts.pop(kwargs["UploadId"], None)
                return {"ETag": '"overwritten-mp-2"'}
        return None

    with pytest.raises(ArchiveIntegrityError, match="unexpectedly overwrote"):
        _probe_conditional_multipart_412(
            reader_factory=lambda: R2ArchiveStoreReader(
                r_cfg, client=FakeR2Client(bucket_mp_ow, read_only=True)
            ),
            mp_writer_factory=lambda: R2ArchiveStoreWriter(
                w_cfg, client=FakeR2Client(bucket_mp_ow, hook=_ignore_inm_mp)
            ),
            multipart_bytes=mp_bytes,
        )


def test_interrupted_multipart_abort_probe_confirmed_vs_unresolved() -> None:
    mp_bytes = (5 * 1024 * 1024) + (64 * 1024)
    limits = ArchiveResourceLimits()

    # 1. Confirmed AbortMultipartUpload cleanup + HeadObject 404 absence proof
    bucket_ok = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/abort-probe-ok",
        part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
    )
    res = _probe_interrupted_multipart_abort(
        mp_writer_cfg=w_cfg,
        writer_client_factory=lambda _c: FakeR2Client(bucket_ok, read_only=False),
        reader_factory=lambda: R2ArchiveStoreReader(
            r_cfg, client=FakeR2Client(bucket_ok, read_only=True), limits=limits
        ),
        multipart_bytes=mp_bytes,
        limits=limits,
    )
    assert res["passed"] is True
    assert res["part_1_uploaded"] is True
    assert res["primary_error_preserved"] is True
    assert res["abort_attempted"] == 1
    assert res["abort_succeeded"] == 1
    assert res["abort_unresolved"] == 0
    assert res["cleanup_status"] == "confirmed"
    assert res["object_absent_confirmed"] is True
    assert bucket_ok.multiparts == {}
    assert len(bucket_ok.aborted_uploads) == 1

    # 2. Unresolved AbortMultipartUpload failure MUST fail the probe loudly
    bucket_fail = FakeR2Bucket()

    def _fail_abort(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "AbortMultipartUpload":
            raise _client_error("InternalError", 500, operation="AbortMultipartUpload")
        return None

    with pytest.raises(ArchiveIntegrityError, match="cleanup_status.*unresolved"):
        _probe_interrupted_multipart_abort(
            mp_writer_cfg=w_cfg,
            writer_client_factory=lambda _c: FakeR2Client(
                bucket_fail, read_only=False, hook=_fail_abort
            ),
            reader_factory=lambda: R2ArchiveStoreReader(
                r_cfg, client=FakeR2Client(bucket_fail, read_only=True), limits=limits
            ),
            multipart_bytes=mp_bytes,
            limits=limits,
        )


# ---------------------------------------------------------------------------
# 2. Symbolic Error.Code-first classification (botocore 200->500 XML safety)
# ---------------------------------------------------------------------------


def test_symbolic_error_code_takes_precedence_over_botocore_500_rewrite() -> None:
    # botocore rewrites 200 OK + <Error> XML on CompleteMultipartUpload to HTTPStatusCode=500
    assert (
        _classify_client_error(_client_error("PreconditionFailed", 500)).kind
        == "precondition_failed"
    )
    assert (
        _classify_client_error(_client_error("ObjectLockedByBucketPolicy", 500)).kind
        == "locked_conflict"
    )
    assert (
        _classify_client_error(_client_error("ConditionalRequestConflict", 500)).kind
        == "conditional_conflict"
    )
    assert (
        _classify_client_error(_client_error("OperationAborted", 500)).kind
        == "conditional_conflict"
    )
    assert _classify_client_error(_client_error("AccessDenied", 500)).kind == "auth"
    assert _classify_client_error(_client_error("404", 404)).kind == "not_found"
    assert _classify_client_error(_client_error("403", 403)).kind == "auth"
    assert _classify_client_error(_client_error("503", 503)).kind == "retryable"


# ---------------------------------------------------------------------------
# 3. Conflict handling (412, 409 lock, 409 conditional in-flight) & multipart
# ---------------------------------------------------------------------------


def test_409_conditional_conflict_retries_to_convergence_and_409_lock_resolves() -> (
    None
):
    bucket = FakeR2Bucket(locked_prefixes=("rehearsal-locked/n1b/lock-1/",))
    r_cfg, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/conflict-01",
        retry_policy=_fast_retry_policy(max_attempts=3),
    )

    # 1. 409 ConditionalRequestConflict while peer write is in flight (HeadObject -> 404), then succeeds on Attempt 2
    put_calls = {"n": 0}

    def _in_flight_hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            put_calls["n"] += 1
            if put_calls["n"] == 1:
                raise _client_error(
                    "ConditionalRequestConflict", 409, operation="PutObject"
                )
        return None

    metrics = R2TransportMetrics()
    writer = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket, hook=_in_flight_hook), metrics=metrics
    )
    created = writer.publish_scientific_identity_once(
        2026, "season-2026-" + "a" * 24, b'{"ok":true}'
    )
    assert created is True
    assert put_calls["n"] == 2
    assert metrics.conflicts_409_conditional_count == 1
    assert metrics.retries_by_operation.get("PutObject") == 1

    # 2. 409 ObjectLockedByBucketPolicy on existing locked object resolves reuse (returns False)
    lr_cfg, lw_cfg = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-1",
        allow_locked_rehearsal_prefix=True,
    )
    lock_metrics = R2TransportMetrics()
    lock_writer = R2ArchiveStoreWriter(
        lw_cfg, client=FakeR2Client(bucket), metrics=lock_metrics
    )
    assert (
        lock_writer.publish_scientific_identity_once(
            2026, "season-2026-" + "b" * 24, b'{"locked":1}'
        )
        is True
    )
    assert (
        lock_writer.publish_scientific_identity_once(
            2026, "season-2026-" + "b" * 24, b'{"locked":1}'
        )
        is False
    )
    assert lock_metrics.conflicts_409_lock_count == 1

    # 3. 409 ObjectLockedByBucketPolicy with HeadObject -> 404 fails closed (non-retryable)
    def _phantom_lock_hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            raise _client_error(
                "ObjectLockedByBucketPolicy", 409, operation="PutObject"
            )
        return None

    bad_lock_writer = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket, hook=_phantom_lock_hook)
    )
    with pytest.raises(ArchiveTransportError) as exc_info:
        bad_lock_writer.publish_scientific_identity_once(
            2026, "season-2026-" + "c" * 24, b'{"x":1}'
        )
    assert exc_info.value.attempts == 1
    assert exc_info.value.error_code == "ObjectLockedByBucketPolicy"


def test_multipart_cleanup_on_409_lock_412_upload_failure_and_abort_error_preservation() -> (
    None
):
    # > 5 MiB incompressible payload so multipart upload triggers at MIN_MULTIPART_PART_SIZE_BYTES
    from cks_picks_cfb.season.archive.rehearsal import _generate_incompressible_bytes

    payload = _generate_incompressible_bytes((5 * 1024 * 1024) + (128 * 1024), seed=7)

    # 1. CompleteMultipartUpload hits 409 ObjectLockedByBucketPolicy -> MUST explicitly call AbortMultipartUpload!
    bucket_lock = FakeR2Bucket(locked_prefixes=("rehearsal-locked/n1b/mp-lock/",))
    _, lw_cfg = _make_pair_configs(
        prefix="rehearsal-locked/n1b/mp-lock",
        part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
        allow_locked_rehearsal_prefix=True,
    )
    m_lock = R2TransportMetrics()
    lw = R2ArchiveStoreWriter(lw_cfg, client=FakeR2Client(bucket_lock), metrics=m_lock)
    stats1, created1 = lw.store_gzip_blob_once((payload,))
    assert created1 is True
    assert m_lock.multipart_uploads_completed == 1
    assert bucket_lock.multiparts == {}

    # Force direct multipart upload against existing locked key
    with lw.open_scratch_file(prefix="mp-lock-test") as (tmp_fd, write_chunk):
        from cks_picks_cfb.season.archive.codecs import compress_gzip_stream

        st2 = compress_gzip_stream((payload,), write_chunk, limits=lw.limits)
        blob_key = lw._full_key(blob_rel_path(st2.stored_sha256))
        created2 = lw._upload_blob_multipart(key=blob_key, tmp_fd=tmp_fd, stats=st2)
    assert created2 is False
    assert m_lock.conflicts_409_lock_count == 1
    assert m_lock.multipart_aborts_succeeded == 1
    assert bucket_lock.multiparts == {}
    assert len(bucket_lock.aborted_uploads) == 1

    # 2. CompleteMultipartUpload hits 412 PreconditionFailed (R2 auto-aborts -> AbortMultipartUpload gets NoSuchUpload, clean!)
    bucket_412 = FakeR2Bucket()
    _, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/mp-412",
        part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
    )
    m_412 = R2TransportMetrics()
    w412 = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket_412), metrics=m_412)
    w412.store_gzip_blob_once((payload,))
    with w412.open_scratch_file(prefix="mp-412-test") as (tmp_fd, write_chunk):
        from cks_picks_cfb.season.archive.codecs import compress_gzip_stream

        st3 = compress_gzip_stream((payload,), write_chunk, limits=w412.limits)
        blob_key = w412._full_key(blob_rel_path(st3.stored_sha256))
        created3 = w412._upload_blob_multipart(key=blob_key, tmp_fd=tmp_fd, stats=st3)
    assert created3 is False
    assert m_412.conflicts_412_count == 1
    assert m_412.multipart_aborts_succeeded == 1
    assert m_412.multipart_aborts_unresolved == 0

    # 3. UploadPart terminal failure + failing AbortMultipartUpload: primary error is NOT obscured!
    bucket_err = FakeR2Bucket()

    def _fail_part_and_abort(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "UploadPart" and kwargs.get("PartNumber") == 2:
            raise _client_error("EntityTooLarge", 413, operation="UploadPart")
        if op == "AbortMultipartUpload":
            raise _client_error("InternalError", 500, operation="AbortMultipartUpload")
        return None

    m_err = R2TransportMetrics()
    w_err = R2ArchiveStoreWriter(
        w_cfg,
        client=FakeR2Client(bucket_err, hook=_fail_part_and_abort),
        metrics=m_err,
    )
    with pytest.raises(ArchiveTransportError) as exc_info:
        w_err.store_gzip_blob_once((payload,))
    assert exc_info.value.operation == "UploadPart"
    assert exc_info.value.error_code == "EntityTooLarge"
    assert m_err.multipart_aborts_attempted == 1
    assert m_err.multipart_aborts_unresolved == 1
    assert len(m_err.unresolved_abort_diagnostics) == 1

    # 4. UploadPart transient failure retries in-place via stateless os.pread and completes!
    bucket_retry = FakeR2Bucket()
    part2_calls = {"n": 0}

    def _transient_part2(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "UploadPart" and kwargs.get("PartNumber") == 2:
            part2_calls["n"] += 1
            if part2_calls["n"] == 1:
                raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m_retry = R2TransportMetrics()
    w_retry = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket_retry, hook=_transient_part2), metrics=m_retry
    )
    st_ok, created_ok = w_retry.store_gzip_blob_once((payload,))
    assert created_ok is True
    assert part2_calls["n"] == 2
    assert m_retry.retries_by_operation.get("UploadPart") == 1
    # Verify assembled remote bytes match exact compressed blob!
    reader_retry = R2ArchiveStoreReader(w_cfg, client=FakeR2Client(bucket_retry))
    decompress_stream(
        reader_retry.stream_blob(st_ok.stored_sha256),
        lambda _c: None,
        codec=st_ok.codec,
        limits=reader_retry.limits,
        expected_stored_sha256=st_ok.stored_sha256,
        expected_stored_size_bytes=st_ok.stored_size_bytes,
        expected_raw_sha256=st_ok.raw_sha256,
        expected_raw_size_bytes=st_ok.raw_size_bytes,
    )


# ---------------------------------------------------------------------------
# 4. Ambiguous publication outcomes (all 4 states + empty-ETag 200)
# ---------------------------------------------------------------------------


def test_ambiguous_writes_all_four_states_for_blobs_and_json() -> None:
    _, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/ambiguous-01",
        retry_policy=_fast_retry_policy(max_attempts=3),
    )

    # State 1 (Absent after timeout / empty-ETag 200): safe retry succeeds!
    bucket1 = FakeR2Bucket()
    calls1 = {"n": 0}

    def _timeout_no_commit(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            calls1["n"] += 1
            if calls1["n"] == 1:
                raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
            if calls1["n"] == 2:
                return {"ETag": ""}  # Empty ETag 200 without committing!
        return None

    m1 = R2TransportMetrics()
    w1 = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket1, hook=_timeout_no_commit), metrics=m1
    )
    st1, cr1 = w1.store_gzip_blob_once((b"state-1-payload",))
    assert cr1 is True
    assert calls1["n"] == 3
    assert m1.ambiguous_writes_probed == 2
    assert m1.ambiguous_writes_unresolved == 0

    # State 2 (Committed remotely BEFORE timeout): verified identical -> clean reuse!
    bucket2 = FakeR2Bucket()

    def _commit_then_timeout(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            bucket2.objects[kwargs["Key"]] = kwargs["Body"]
            raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m2 = R2TransportMetrics()
    w2 = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket2, hook=_commit_then_timeout), metrics=m2
    )
    st2, cr2 = w2.store_gzip_blob_once((b"state-2-blob",))
    assert cr2 is False
    assert m2.ambiguous_writes_probed == 1
    assert m2.ambiguous_writes_resolved_identical == 1

    # Same for control JSON
    cr_json = w2.publish_scientific_identity_once(
        2026, "season-2026-" + "1" * 24, b'{"identical":true}'
    )
    assert cr_json is False
    assert m2.ambiguous_writes_resolved_identical == 2

    # State 3 (Committed remotely with CONFLICTING bytes before timeout):
    # - Blob hash mismatch raises ArchiveIntegrityError!
    bucket3 = FakeR2Bucket()

    def _commit_corrupt_then_timeout(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            data = kwargs["Body"]
            bucket3.objects[kwargs["Key"]] = b"X" * len(data)
            raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m3 = R2TransportMetrics()
    w3 = R2ArchiveStoreWriter(
        w_cfg,
        client=FakeR2Client(bucket3, hook=_commit_corrupt_then_timeout),
        metrics=m3,
    )
    with pytest.raises(ArchiveIntegrityError):
        w3.store_gzip_blob_once((b"state-3-corrupt-blob",))
    assert m3.ambiguous_writes_resolved_conflict == 1

    # - Conflicting control JSON records ambiguous_writes_resolved_conflict and returns False for domain classifier
    bucket3_json = FakeR2Bucket()

    def _commit_other_json_then_timeout(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            bucket3_json.objects[kwargs["Key"]] = b'{"other":true}'
            raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m3j = R2TransportMetrics()
    w3j = R2ArchiveStoreWriter(
        w_cfg,
        client=FakeR2Client(bucket3_json, hook=_commit_other_json_then_timeout),
        metrics=m3j,
    )
    assert (
        w3j.publish_scientific_identity_once(
            2026, "season-2026-" + "2" * 24, b'{"mine":true}'
        )
        is False
    )
    assert m3j.ambiguous_writes_resolved_conflict == 1

    # State 4 (Unresolved: PutObject times out AND HeadObject probe fails): raises ArchiveAmbiguousWriteError!
    bucket4 = FakeR2Bucket()

    def _both_timeout(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        if op == "HeadObject" and kwargs["Key"].endswith("scientific-identity.json"):
            raise _client_error("ServiceUnavailable", 503, operation="HeadObject")
        return None

    m4 = R2TransportMetrics()
    w4 = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket4, hook=_both_timeout), metrics=m4
    )
    with pytest.raises(ArchiveAmbiguousWriteError) as exc_amb:
        w4.publish_scientific_identity_once(
            2026, "season-2026-" + "3" * 24, b'{"unresolved":true}'
        )
    assert exc_amb.value.ambiguous_write is True
    assert m4.ambiguous_writes_unresolved == 1

    # State 1 & State 2 specifically on CompleteMultipartUpload (> 5 MiB)
    from cks_picks_cfb.season.archive.rehearsal import _generate_incompressible_bytes

    mp_payload = _generate_incompressible_bytes(
        (5 * 1024 * 1024) + (64 * 1024), seed=19
    )
    _, mp_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/ambiguous-mp",
        part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,
        retry_policy=_fast_retry_policy(max_attempts=3),
    )

    # Multipart State 1: CompleteMultipartUpload times out without committing -> aborts & retries cleanly!
    bucket_mp1 = FakeR2Bucket()
    mp_comp_calls = {"n": 0}

    def _mp_timeout_absent(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "CompleteMultipartUpload":
            mp_comp_calls["n"] += 1
            if mp_comp_calls["n"] == 1:
                raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m_mp1 = R2TransportMetrics()
    w_mp1 = R2ArchiveStoreWriter(
        mp_cfg, client=FakeR2Client(bucket_mp1, hook=_mp_timeout_absent), metrics=m_mp1
    )
    _, mp_cr1 = w_mp1.store_gzip_blob_once((mp_payload,))
    assert mp_cr1 is True
    assert mp_comp_calls["n"] == 2
    assert m_mp1.ambiguous_writes_probed == 1
    assert m_mp1.multipart_aborts_succeeded == 1
    assert bucket_mp1.multiparts == {}

    # Multipart State 2: CompleteMultipartUpload commits remotely THEN response drops -> verified reuse!
    bucket_mp2 = FakeR2Bucket()
    raw_mp2_client = FakeR2Client(bucket_mp2)

    def _mp_commit_then_drop(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "CompleteMultipartUpload":
            # Execute the real completion first, then simulate dropped TCP response
            raw_mp2_client.complete_multipart_upload(**kwargs)
            raise botocore.exceptions.ReadTimeoutError(endpoint_url="https://r2")
        return None

    m_mp2 = R2TransportMetrics()
    w_mp2 = R2ArchiveStoreWriter(
        mp_cfg,
        client=FakeR2Client(bucket_mp2, hook=_mp_commit_then_drop),
        metrics=m_mp2,
    )
    _, mp_cr2 = w_mp2.store_gzip_blob_once((mp_payload,))
    assert mp_cr2 is False
    assert m_mp2.ambiguous_writes_probed == 1
    assert m_mp2.ambiguous_writes_resolved_identical == 1
    assert bucket_mp2.multiparts == {}


# ---------------------------------------------------------------------------
# 5. Streaming read safety, retry boundaries, SSLError, and never masking errors
# ---------------------------------------------------------------------------


def test_streaming_read_retries_truncation_ssl_and_error_non_masking() -> None:
    bucket = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(
        prefix="rehearsal/n1b/read-safety",
        retry_policy=_fast_retry_policy(max_attempts=3),
    )
    writer = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
    raw_json = b'{"hello":"world","n":42}'
    writer.publish_scientific_identity_once(2026, "season-2026-" + "4" * 24, raw_json)
    blob_stats, _ = writer.store_gzip_blob_once((b"stream-test-" * 500,))

    # 1. read_*_bytes restarts whole-object GetObject from byte 0 on IncompleteReadError
    get_calls = {"n": 0}

    def _truncate_first_get(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject":
            get_calls["n"] += 1
            if get_calls["n"] == 1:
                data = bucket.objects[kwargs["Key"]]
                body = FakeStreamingBody(data, truncate_at_bytes=5)
                bucket.open_bodies.append(body)
                return {"Body": body, "ContentLength": len(data)}
        return None

    m_read = R2TransportMetrics()
    reader = R2ArchiveStoreReader(
        r_cfg,
        client=FakeR2Client(bucket, read_only=True, hook=_truncate_first_get),
        metrics=m_read,
    )
    assert (
        reader.read_scientific_identity_bytes(2026, "season-2026-" + "4" * 24)
        == raw_json
    )
    assert get_calls["n"] == 2
    assert m_read.retries_by_operation.get("GetObject") == 1
    assert all(b.closed for b in bucket.open_bodies)

    # 2. stream_blob retries before first yield, NEVER splices after first yield, closes body!
    blob_key = reader._full_key(blob_rel_path(blob_stats.stored_sha256))
    blob_bytes = bucket.objects[blob_key]
    assert len(blob_bytes) > 20

    def _fail_after_first_chunk(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject" and kwargs["Key"] == blob_key:
            body = FakeStreamingBody(
                blob_bytes,
                fail_after_bytes=10,
                fail_exc=botocore.exceptions.ReadTimeoutError(
                    endpoint_url="https://r2"
                ),
            )
            bucket.open_bodies.append(body)
            return {"Body": body, "ContentLength": len(blob_bytes)}
        return None

    small_chunk_limits = ArchiveResourceLimits(chunk_size_bytes=10)
    r_mid = R2ArchiveStoreReader(
        r_cfg,
        client=FakeR2Client(bucket, read_only=True, hook=_fail_after_first_chunk),
        limits=small_chunk_limits,
    )
    gen = r_mid.stream_blob(blob_stats.stored_sha256)
    first = next(gen)
    assert len(first) == 10
    with pytest.raises(ArchiveTransportError) as mid_exc:
        next(gen)
    assert mid_exc.value.attempts == 1
    assert all(b.closed for b in bucket.open_bodies)

    # 3. SSLError is NEVER retried (0 retries, attempts == 1)
    ssl_calls = {"n": 0}

    def _ssl_fail(op: str, kwargs: dict[str, Any]) -> Any:
        ssl_calls["n"] += 1
        raise botocore.exceptions.SSLError(endpoint_url="https://r2", error="bad cert")

    r_ssl = R2ArchiveStoreReader(
        r_cfg, client=FakeR2Client(bucket, read_only=True, hook=_ssl_fail)
    )
    with pytest.raises(ArchiveTransportError) as ssl_exc:
        r_ssl.has_blob(blob_stats.stored_sha256)
    assert ssl_calls["n"] == 1
    assert ssl_exc.value.attempts == 1

    # 4. 403 / 500 on has_* NEVER returns False!
    r_403 = R2ArchiveStoreReader(
        r_cfg,
        client=FakeR2Client(
            bucket,
            read_only=True,
            hook=lambda op, kw: (_ for _ in ()).throw(
                _client_error("403", 403, operation=op)
            ),
        ),
    )
    with pytest.raises(ArchiveAuthError):
        r_403.has_scientific_identity(2026, "season-2026-" + "4" * 24)

    r_500 = R2ArchiveStoreReader(
        r_cfg,
        client=FakeR2Client(
            bucket,
            read_only=True,
            hook=lambda op, kw: (_ for _ in ()).throw(
                _client_error("500", 500, operation=op)
            ),
        ),
    )
    with pytest.raises(ArchiveTransportError):
        r_500.has_blob(blob_stats.stored_sha256)

    # 5. Oversized ContentLength raises ArchiveResourceLimitError; aborted decompress closes body!
    tight_limits = ArchiveResourceLimits(max_compressed_artifact_bytes=8)
    r_tight = R2ArchiveStoreReader(
        r_cfg, client=FakeR2Client(bucket, read_only=True), limits=tight_limits
    )
    with pytest.raises(ArchiveResourceLimitError):
        list(r_tight.stream_blob(blob_stats.stored_sha256))
    assert all(b.closed for b in bucket.open_bodies)

    # Decompress abort closes FakeStreamingBody deterministically
    tight_raw = ArchiveResourceLimits(max_single_artifact_raw_bytes=32)
    r_raw = R2ArchiveStoreReader(
        r_cfg, client=FakeR2Client(bucket, read_only=True), limits=tight_raw
    )
    with pytest.raises(ArchiveResourceLimitError):
        decompress_stream(
            r_raw.stream_blob(blob_stats.stored_sha256),
            lambda _c: None,
            codec=build_gzip_codec_metadata(),
            limits=tight_raw,
        )
    assert all(b.closed for b in bucket.open_bodies)


# ---------------------------------------------------------------------------
# 6. End-to-end R2 concurrency, interrupted recovery & orphan accounting
# ---------------------------------------------------------------------------


def test_r2_interrupted_publication_recovery_and_orphan_accounting(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(prefix="rehearsal/n1b/interrupt-01")
    fixture = write_synthetic_prepared_run(
        tmp_path / "prep", label="r2-interrupt", include_score_exceptions=True
    )

    # Interrupt right before Step 3 (archive-manifest.json) -> leaves blobs + scientific-identity.json only!
    def _fail_manifest(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject" and kwargs["Key"].endswith("archive-manifest.json"):
            raise _client_error("InternalError", 500, operation="PutObject")
        return None

    w_fail = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket, hook=_fail_manifest)
    )
    with pytest.raises(ArchiveTransportError):
        create_prepared_archive(
            fixture.run_dir, w_fail, pinned_root=fixture.pinned_root
        )

    reader = R2ArchiveStoreReader(r_cfg, client=FakeR2Client(bucket, read_only=True))
    with pytest.raises(IncompleteRunPublicationError):
        resolve_run_bundle(reader, fixture.season, fixture.run_id)

    # Orphan audit quantifies all 19 uncommitted blobs + 1 uncommitted run claim (zero deletion!)
    orphan_mid = audit_archive_orphans(reader)
    assert orphan_mid.committed_bundles_count == 0
    assert orphan_mid.orphaned_blobs_count == 19
    assert orphan_mid.orphaned_blobs_bytes > 0
    assert orphan_mid.uncommitted_run_ids == (f"{fixture.season}/{fixture.run_id}",)
    assert (
        len(bucket.objects) == 20
    )  # 19 blobs + scientific-identity.json, nothing deleted

    # Retry cleanly recovers and commits!
    w_ok = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
    res = create_prepared_archive(
        fixture.run_dir, w_ok, pinned_root=fixture.pinned_root
    )
    assert res.verification_report.registered is True
    orphan_done = audit_archive_orphans(reader)
    assert orphan_done.committed_bundles_count == 1
    assert orphan_done.orphaned_blobs_count == 0
    assert orphan_done.uncommitted_manifest_bundle_ids == ()
    assert orphan_done.uncommitted_run_ids == ()

    # Now inject an uncommitted manifest + orphan blob to prove orphan accounting detects both
    extra_blob_sha = "f" * 64
    extra_bundle_id = f"bundle-2026-{'e' * 32}"
    bucket.objects[f"{r_cfg.prefix}/{blob_rel_path(extra_blob_sha)}"] = b"orphan-bytes"
    bucket.objects[f"{r_cfg.prefix}/{archive_manifest_rel_path(extra_bundle_id)}"] = (
        b'{"partial":true}'
    )
    orphan_after = audit_archive_orphans(reader)
    assert orphan_after.orphaned_blobs_count == 1
    assert orphan_after.orphaned_blobs_bytes == len(b"orphan-bytes")
    assert orphan_after.uncommitted_manifest_bundle_ids == (extra_bundle_id,)

    # Interrupt Step 4 (registration) on a fresh run -> IncompleteBundleRegistrationError
    fix2 = write_synthetic_prepared_run(tmp_path / "prep2", label="r2-interrupt-step4")

    def _fail_reg(op: str, kwargs: dict[str, Any]) -> Any:
        if (
            op == "PutObject"
            and "/runs/" in kwargs["Key"]
            and "/bundles/bundle-" in kwargs["Key"]
        ):
            raise _client_error("InternalError", 500, operation="PutObject")
        return None

    w_fail4 = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket, hook=_fail_reg))
    with pytest.raises(ArchiveTransportError):
        create_prepared_archive(fix2.run_dir, w_fail4)

    anchor2 = build_local_candidate_anchor(fix2.run_dir)
    assert anchor2.bundle_id is not None
    with pytest.raises(IncompleteBundleRegistrationError):
        verify_archive_bundle(reader, anchor2.bundle_id, require_registered=True)

    # Recovery completes cleanly
    res2 = create_prepared_archive(fix2.run_dir, w_ok)
    assert res2.bundle_id == anchor2.bundle_id
    assert inspect_archive_bundle(reader, res2.bundle_id).registered is True


def test_r2_concurrent_cross_zlib_conflicting_writers_and_bindings(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket()
    r_cfg, w_cfg = _make_pair_configs(prefix="rehearsal/n1b/concurrency-01")
    fix_a = write_synthetic_prepared_run(tmp_path / "prep_a", label="r2-conc-cross")
    fix_sci = write_synthetic_prepared_run(
        tmp_path / "prep_sci", label="r2-conc-cross", mutate_payload=rename_venue
    )

    # 1. Simultaneous cross-gzip-level writers (level 6 vs level 1) converge on one manifest!
    barrier = threading.Barrier(2)
    results: list[tuple[str, Any]] = []
    lock = threading.Lock()

    def _cross_worker(level: int) -> None:
        try:
            w = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
            barrier.wait(timeout=10.0)
            res = create_prepared_archive(fix_a.run_dir, w, compresslevel=level)
            with lock:
                results.append(("ok", (res.bundle_id, res.archive_manifest_sha256)))
        except BaseException as exc:
            with lock:
                results.append(("err", exc))

    t1 = threading.Thread(target=_cross_worker, args=(6,))
    t2 = threading.Thread(target=_cross_worker, args=(1,))
    t1.start()
    t2.start()
    t1.join(timeout=30.0)
    t2.join(timeout=30.0)
    assert len(results) == 2
    assert all(k == "ok" for k, _ in results)
    assert results[0][1] == results[1][1]

    # 2. Non-racing Class A, Class B, and Class C conflicts leave ZERO new blobs in bucket
    blobs_before = sorted(k for k in bucket.objects if "/blobs/sha256/" in k)
    w_single = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
    fix_uri = write_synthetic_prepared_run(
        tmp_path / "prep_uri", label="r2-conc-cross", uri_prefix="/alt-host"
    )
    fix_prov = write_synthetic_prepared_run(
        tmp_path / "prep_prov",
        label="r2-conc-cross",
        previous_revision_sha256="d" * 64,
    )
    with pytest.raises(RunUriVariantError):
        create_prepared_archive(fix_uri.run_dir, w_single, allow_uri_variant=False)
    with pytest.raises(ProvenanceVariantError):
        create_prepared_archive(fix_prov.run_dir, w_single, allow_uri_variant=True)
    with pytest.raises(ScientificPayloadDivergenceError):
        create_prepared_archive(fix_sci.run_dir, w_single, allow_uri_variant=True)
    blobs_after = sorted(k for k in bucket.objects if "/blobs/sha256/" in k)
    assert blobs_after == blobs_before

    # 3. Concurrent conflicting release bindings on URI variants: exactly one succeeds, other gets ReleaseBundleConflictError
    res_uri = create_prepared_archive(fix_uri.run_dir, w_single, allow_uri_variant=True)
    bundle_1 = results[0][1][0]
    bundle_2 = res_uri.bundle_id
    assert bundle_1 != bundle_2

    bind_barrier = threading.Barrier(2)
    bind_outcomes: list[tuple[str, Any]] = []

    def _bind_worker(bid: str) -> None:
        try:
            w = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
            bind_barrier.wait(timeout=10.0)
            b = bind_release_to_bundle(w, environment="production", bundle_id=bid)
            with lock:
                bind_outcomes.append(("ok", b.bundle_id))
        except ReleaseBundleConflictError as exc:
            with lock:
                bind_outcomes.append(("conflict", str(exc)))

    tb1 = threading.Thread(target=_bind_worker, args=(bundle_1,))
    tb2 = threading.Thread(target=_bind_worker, args=(bundle_2,))
    tb1.start()
    tb2.start()
    tb1.join(timeout=30.0)
    tb2.join(timeout=30.0)
    assert sorted(k for k, _ in bind_outcomes) == ["conflict", "ok"]


# ---------------------------------------------------------------------------
# 7. Full synthetic rehearsal harness (standard + Bucket Lock 409 experiment)
# ---------------------------------------------------------------------------


def test_full_synthetic_r2_rehearsal_and_locked_409_experiment_offline(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket(
        locked_prefixes=("rehearsal-locked/n1b/lock-probe-01/",),
        page_size=2,  # Forces multi-page ListObjectsV2 pagination!
    )
    r_cfg, w_cfg = _make_pair_configs(prefix="rehearsal/n1b/full-offline-01")
    lr_cfg, lw_cfg = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-probe-01",
        allow_locked_rehearsal_prefix=True,
    )

    report = run_r2_archive_rehearsal(
        reader_config=r_cfg,
        writer_config=w_cfg,
        work_dir=tmp_path / "rehearsal_work",
        reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
        writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
        multipart_payload_bytes=(5 * 1024 * 1024) + (64 * 1024),
        locked_reader_config=lr_cfg,
        locked_writer_config=lw_cfg,
    )

    receipt = report.to_dict()
    assert receipt["schema_version"] == REHEARSAL_RECEIPT_SCHEMA_VERSION
    assert receipt["overall_passed"] is True
    assert receipt["mandatory_checks_complete"] is True
    assert receipt["missing_mandatory_checks"] == []
    assert receipt["bucket"] == CANONICAL_ARCHIVE_BUCKET
    assert receipt["rehearsal_prefix"] == "rehearsal/n1b/full-offline-01"
    assert receipt["locked_rehearsal_prefix"] == "rehearsal-locked/n1b/lock-probe-01"

    for check_name in (*MANDATORY_REHEARSAL_CHECKS, "bucket_lock_409_experiment"):
        assert receipt["checks"][check_name]["passed"] is True

    # Confirm explicit Task 5 probes recorded exact HTTP codes & confirmed cleanup
    assert (
        receipt["checks"]["readonly_negative_write_probe"]["observed_http_status"]
        == 403
    )
    assert (
        receipt["checks"]["readonly_negative_write_probe"]["observed_error_code"]
        == "AccessDenied"
    )
    assert receipt["checks"]["conditional_put_412_probe"]["observed_http_status"] == 412
    assert (
        receipt["checks"]["conditional_put_412_probe"]["observed_error_code"]
        == "PreconditionFailed"
    )
    assert (
        receipt["checks"]["conditional_put_412_probe"]["original_bytes_preserved"]
        is True
    )
    assert (
        receipt["checks"]["conditional_multipart_412_probe"]["observed_http_status"]
        == 412
    )
    assert (
        receipt["checks"]["conditional_multipart_412_probe"]["observed_error_code"]
        == "PreconditionFailed"
    )
    assert (
        receipt["checks"]["conditional_multipart_412_probe"]["original_bytes_preserved"]
        is True
    )
    assert (
        receipt["checks"]["interrupted_multipart_abort_probe"]["cleanup_status"]
        == "confirmed"
    )
    assert (
        receipt["checks"]["interrupted_multipart_abort_probe"][
            "object_absent_confirmed"
        ]
        is True
    )

    # Confirm Bucket Lock experiment observed both single-part and multipart 409 + abort + byte identity
    lock_check = receipt["checks"]["bucket_lock_409_experiment"]
    assert lock_check["single_part_409_observed"] is True
    assert lock_check["single_part_original_bytes_preserved"] is True
    assert lock_check["multipart_409_observed"] is True
    assert lock_check["multipart_original_bytes_preserved"] is True
    assert lock_check["multipart_abort_attempted"] is True
    assert lock_check["multipart_abort_succeeded"] is True
    assert lock_check["multipart_abort_blocked_by_policy_409"] is False
    assert lock_check["multipart_abort_outcome"] == "confirmed"
    assert lock_check["metrics"]["multipart_aborts_succeeded"] == 1
    assert lock_check["metrics"]["multipart_aborts_unresolved"] == 0
    assert bucket.multiparts == {}

    # Confirm multipart upload actually ran in writer metrics
    assert receipt["writer_metrics"]["multipart_uploads_started"] >= 1
    assert receipt["writer_metrics"]["multipart_uploads_completed"] >= 1
    assert receipt["writer_metrics"]["raw_bytes_total"] > 5 * 1024 * 1024
    assert receipt["writer_metrics"]["compressed_bytes_total"] > 5 * 1024 * 1024
    assert receipt["peak_temp_staging_bytes"]["writer"] > 0
    assert receipt["peak_temp_staging_bytes"]["reader"] > 0

    # Confirm receipt contains ZERO secrets!
    serialized = json.dumps(receipt)
    for secret in (TEST_READER_AK, TEST_READER_SK, TEST_WRITER_AK, TEST_WRITER_SK):
        assert secret not in serialized

    # Confirm rehearsal refuses shrinking multipart payload below MIN_MULTIPART_PART_SIZE_BYTES
    with pytest.raises(ArchiveValidationError, match="MIN_MULTIPART_PART_SIZE_BYTES"):
        run_r2_archive_rehearsal(
            reader_config=r_cfg,
            writer_config=w_cfg,
            work_dir=tmp_path / "rehearsal_too_small_mp",
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
            multipart_payload_bytes=1024,
        )

    # Confirm cold-start check rejects re-running against an already-populated prefix
    with pytest.raises(ArchiveConflictError, match="non-empty"):
        run_r2_archive_rehearsal(
            reader_config=r_cfg,
            writer_config=w_cfg,
            work_dir=tmp_path / "rehearsal_repeat",
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
        )

    # Confirm read-only negative probe fails loudly if reader token has write privileges!
    r_cfg_bad, w_cfg_bad = _make_pair_configs(prefix="rehearsal/n1b/bad-ro-token")
    with pytest.raises(ArchiveAuthError, match="SECURITY VIOLATION"):
        run_r2_archive_rehearsal(
            reader_config=r_cfg_bad,
            writer_config=w_cfg_bad,
            work_dir=tmp_path / "rehearsal_bad_ro",
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
            writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
        )


def test_verify_archive_independently_rejects_writer_instance(tmp_path: Path) -> None:
    bucket = FakeR2Bucket()
    _, w_cfg = _make_pair_configs(prefix="rehearsal/n1b/reject-writer")
    fix = write_synthetic_prepared_run(tmp_path / "prep", label="reject-writer-run")
    anchor = build_local_candidate_anchor(fix.run_dir)
    writer = R2ArchiveStoreWriter(w_cfg, client=FakeR2Client(bucket))
    create_prepared_archive(fix.run_dir, writer)

    with pytest.raises(ArchiveValidationError, match="read-only R2ArchiveStoreReader"):
        verify_archive_independently(
            writer,
            local_anchor=anchor,
            extract_dir=tmp_path / "extract_should_not_run",
            expected_original_bytes=fix.original_bytes,
        )


def test_list_registered_bundle_ids_fails_closed_on_common_prefixes_and_bad_names() -> (
    None
):
    bucket = FakeR2Bucket()
    r_cfg, _ = _make_pair_configs(prefix="rehearsal/n1b/list-strict")
    run_id = "season-2026-" + "7" * 24
    # Unexpected nested directory -> CommonPrefixes triggers ArchivePathSafetyError
    bucket.objects[f"{r_cfg.prefix}/runs/2026/{run_id}/bundles/nested/foo.json"] = b"{}"
    reader = R2ArchiveStoreReader(r_cfg, client=FakeR2Client(bucket, read_only=True))
    with pytest.raises(ArchivePathSafetyError, match="subdirectory prefix"):
        reader.list_registered_bundle_ids(2026, run_id)

    # Unexpected non-bundle filename raises ArchiveValidationError
    bucket2 = FakeR2Bucket()
    bucket2.objects[f"{r_cfg.prefix}/runs/2026/{run_id}/bundles/not-a-bundle.txt"] = (
        b"x"
    )
    reader2 = R2ArchiveStoreReader(r_cfg, client=FakeR2Client(bucket2, read_only=True))
    with pytest.raises(ArchiveValidationError, match="unexpected object"):
        reader2.list_registered_bundle_ids(2026, run_id)

    # Missing blob / missing manifest raise ArchiveNotFoundError
    with pytest.raises(ArchiveNotFoundError):
        list(reader2.stream_blob("a" * 64))
    with pytest.raises(ArchiveNotFoundError):
        reader2.read_archive_manifest_bytes("bundle-2026-" + "a" * 32)
    with pytest.raises(ArchiveNotFoundError):
        reader2.read_bundle_registration_bytes(2026, run_id, "bundle-2026-" + "a" * 32)
    with pytest.raises(ArchiveNotFoundError):
        reader2.read_release_binding_bytes("preview", f"preview-{run_id}")
    assert (
        reader2.has_bundle_registration(2026, run_id, "bundle-2026-" + "a" * 32)
        is False
    )
    assert reader2.has_release_binding("preview", f"preview-{run_id}") is False
    # Exercise bundle_registration_rel_path directly to ensure zero unused import warnings
    assert bundle_registration_rel_path(
        2026, run_id, "bundle-2026-" + "a" * 32
    ).endswith(".json")
    assert scientific_identity_rel_path(2026, run_id).endswith(
        "scientific-identity.json"
    )
    assert TrustStatus.AUTHENTICATED.value == "AUTHENTICATED"
    assert extract_archive_bundle is not None


# ---------------------------------------------------------------------------
# 8. Bucket Lock 409 rehearsal regression tests (Phase 2 amendment safeguards)
# ---------------------------------------------------------------------------


def test_locked_prefix_experiment_successful_and_policy_blocked_cleanup() -> None:
    mp_bytes = MIN_MULTIPART_PART_SIZE_BYTES + (64 * 1024)

    # Case 1: Provider permits AbortMultipartUpload cleanup -> "confirmed"
    bucket_ok = FakeR2Bucket(
        locked_prefixes=("rehearsal-locked/n1b/lock-ok-01/",),
        block_locked_multipart_abort=False,
    )
    lr_ok, lw_ok = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-ok-01",
        allow_locked_rehearsal_prefix=True,
    )
    res_ok = _run_locked_prefix_experiment(
        locked_reader_cfg=lr_ok,
        locked_writer_cfg=lw_ok,
        reader_factory=lambda _c: FakeR2Client(bucket_ok, read_only=True),
        writer_factory=lambda _c: FakeR2Client(bucket_ok, read_only=False),
        multipart_bytes=mp_bytes,
    )
    assert res_ok["passed"] is True
    assert res_ok["single_part_409_observed"] is True
    assert res_ok["single_part_original_bytes_preserved"] is True
    assert res_ok["multipart_409_observed"] is True
    assert res_ok["multipart_original_bytes_preserved"] is True
    assert res_ok["multipart_abort_attempted"] is True
    assert res_ok["multipart_abort_succeeded"] is True
    assert res_ok["multipart_abort_blocked_by_policy_409"] is False
    assert res_ok["multipart_abort_outcome"] == "confirmed"
    assert res_ok["metrics"]["multipart_aborts_attempted"] == 1
    assert res_ok["metrics"]["multipart_aborts_succeeded"] == 1
    assert res_ok["metrics"]["multipart_aborts_unresolved"] == 0
    assert res_ok["metrics"]["unresolved_abort_diagnostics"] == []

    # Case 2: Provider blocks AbortMultipartUpload with exact 409 ObjectLockedByBucketPolicy
    # (live Cloudflare R2 behavior) -> passes while preserving truthful unresolved metrics
    bucket_r2 = FakeR2Bucket(
        locked_prefixes=("rehearsal-locked/n1b/lock-r2-01/",),
        block_locked_multipart_abort=True,
    )
    lr_r2, lw_r2 = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-r2-01",
        allow_locked_rehearsal_prefix=True,
    )
    res_r2 = _run_locked_prefix_experiment(
        locked_reader_cfg=lr_r2,
        locked_writer_cfg=lw_r2,
        reader_factory=lambda _c: FakeR2Client(bucket_r2, read_only=True),
        writer_factory=lambda _c: FakeR2Client(bucket_r2, read_only=False),
        multipart_bytes=mp_bytes,
    )
    assert res_r2["passed"] is True
    assert res_r2["single_part_409_observed"] is True
    assert res_r2["single_part_original_bytes_preserved"] is True
    assert res_r2["multipart_409_observed"] is True
    assert res_r2["multipart_original_bytes_preserved"] is True
    assert res_r2["multipart_abort_attempted"] is True
    # Truthful metrics: unresolved abort MUST NEVER be recorded as successful cleanup!
    assert res_r2["multipart_abort_succeeded"] is False
    assert res_r2["multipart_abort_blocked_by_policy_409"] is True
    assert res_r2["multipart_abort_outcome"] == "blocked_by_bucket_lock_409"
    assert res_r2["metrics"]["multipart_aborts_attempted"] == 1
    assert res_r2["metrics"]["multipart_aborts_succeeded"] == 0
    assert res_r2["metrics"]["multipart_aborts_unresolved"] == 1
    assert len(res_r2["metrics"]["unresolved_abort_diagnostics"]) == 1
    assert (
        res_r2["metrics"]["unresolved_abort_diagnostics"][0]["error_type"]
        == "ObjectLockedByBucketPolicy"
    )


@pytest.mark.parametrize(
    ("abort_code", "abort_status"),
    [
        ("AccessDenied", 403),
        ("InternalError", 500),
        ("InvalidArgument", 400),
    ],
)
def test_locked_prefix_experiment_fails_on_unexpected_abort_error(
    abort_code: str, abort_status: int
) -> None:
    mp_bytes = MIN_MULTIPART_PART_SIZE_BYTES + (64 * 1024)
    bucket = FakeR2Bucket(locked_prefixes=("rehearsal-locked/n1b/lock-err-01/",))
    lr, lw = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-err-01",
        allow_locked_rehearsal_prefix=True,
    )

    def _fail_abort(op: str, _kwargs: dict[str, Any]) -> Any:
        if op == "AbortMultipartUpload":
            raise _client_error(
                abort_code, abort_status, operation="AbortMultipartUpload"
            )
        return None

    with pytest.raises(ArchiveIntegrityError, match="unexpected outcome"):
        _run_locked_prefix_experiment(
            locked_reader_cfg=lr,
            locked_writer_cfg=lw,
            reader_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_factory=lambda _c: FakeR2Client(
                bucket, read_only=False, hook=_fail_abort
            ),
            multipart_bytes=mp_bytes,
        )


def test_locked_prefix_experiment_fails_on_missing_abort_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mp_bytes = MIN_MULTIPART_PART_SIZE_BYTES + (64 * 1024)
    bucket = FakeR2Bucket(locked_prefixes=("rehearsal-locked/n1b/lock-noabort-01/",))
    lr, lw = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-noabort-01",
        allow_locked_rehearsal_prefix=True,
    )
    monkeypatch.setattr(
        R2ArchiveStoreWriter,
        "_abort_multipart_best_effort",
        lambda self, *, key, upload_id: None,
    )
    with pytest.raises(
        ArchiveIntegrityError, match="did not attempt explicit AbortMultipartUpload"
    ):
        _run_locked_prefix_experiment(
            locked_reader_cfg=lr,
            locked_writer_cfg=lw,
            reader_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_factory=lambda _c: FakeR2Client(bucket, read_only=False),
            multipart_bytes=mp_bytes,
        )


def test_locked_prefix_experiment_fails_on_byte_identity_mismatch() -> None:
    mp_bytes = MIN_MULTIPART_PART_SIZE_BYTES + (64 * 1024)

    # 1. Single-part sentinel byte tampering detected by independent reader
    bucket_s = FakeR2Bucket(locked_prefixes=("rehearsal-locked/n1b/lock-tamper-s/",))
    lr_s, lw_s = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-tamper-s",
        allow_locked_rehearsal_prefix=True,
    )

    def _tamper_sentinel_get(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject" and kwargs["Key"].endswith("/_lock_sentinel.json"):
            bad = b'{"probe":"tampered_sentinel"}'
            return {"Body": FakeStreamingBody(bad), "ContentLength": len(bad)}
        return None

    with pytest.raises(ArchiveIntegrityError, match="locked sentinel bytes changed"):
        _run_locked_prefix_experiment(
            locked_reader_cfg=lr_s,
            locked_writer_cfg=lw_s,
            reader_factory=lambda _c: FakeR2Client(
                bucket_s, read_only=True, hook=_tamper_sentinel_get
            ),
            writer_factory=lambda _c: FakeR2Client(bucket_s, read_only=False),
            multipart_bytes=mp_bytes,
        )

    # 2. Multipart locked blob substitution (valid gzip of different bytes) -> ArchiveIntegrityError
    import gzip as _gzip

    bucket_m = FakeR2Bucket(
        locked_prefixes=("rehearsal-locked/n1b/lock-tamper-m/",),
        block_locked_multipart_abort=True,
    )
    lr_m, lw_m = _make_pair_configs(
        prefix="rehearsal-locked/n1b/lock-tamper-m",
        allow_locked_rehearsal_prefix=True,
    )
    substituted_gz = _gzip.compress(
        b"substituted-payload-bytes", compresslevel=6, mtime=0
    )

    def _tamper_blob_get(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject" and "/blobs/sha256/" in kwargs["Key"]:
            return {
                "Body": FakeStreamingBody(substituted_gz),
                "ContentLength": len(substituted_gz),
            }
        return None

    with pytest.raises(ArchiveIntegrityError):
        _run_locked_prefix_experiment(
            locked_reader_cfg=lr_m,
            locked_writer_cfg=lw_m,
            reader_factory=lambda _c: FakeR2Client(
                bucket_m, read_only=True, hook=_tamper_blob_get
            ),
            writer_factory=lambda _c: FakeR2Client(bucket_m, read_only=False),
            multipart_bytes=mp_bytes,
        )


# ---------------------------------------------------------------------------
# 9. Canonical single-part-only policy & 64 MiB boundary regression tests
# ---------------------------------------------------------------------------


def test_canonical_single_part_config_prohibits_multipart_and_overrides() -> None:
    assert CANONICAL_MAX_SINGLE_PART_BLOB_BYTES == 64 * 1024 * 1024

    # Default canonical config enforces single-part-only (64 MiB max)
    r_can, w_can = _make_pair_configs(mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX)
    assert r_can.allow_multipart_uploads is False
    assert w_can.allow_multipart_uploads is False
    assert r_can.max_single_part_blob_bytes == CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    assert w_can.max_single_part_blob_bytes == CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    validate_reader_writer_pair(r_can, w_can)

    # Default rehearsal config preserves multipart capability
    r_reh, w_reh = _make_pair_configs(
        mode="rehearsal", prefix="rehearsal/n1b/mp-default"
    )
    assert r_reh.allow_multipart_uploads is True
    assert w_reh.allow_multipart_uploads is True
    validate_reader_writer_pair(r_reh, w_reh)

    # Contradictory configuration overrides in canonical mode MUST fail closed
    with pytest.raises(ArchiveValidationError, match="structurally prohibited"):
        R2ArchiveConfig(
            mode="canonical",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            access_key_id=TEST_WRITER_AK,
            secret_access_key=TEST_WRITER_SK,
            prefix=CANONICAL_ARCHIVE_PREFIX,
            allow_multipart_uploads=True,
        )

    env = {
        "CFB_R2_ARCHIVE_WRITE_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ARCHIVE_WRITE_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ARCHIVE_WRITE_ACCESS_KEY": TEST_WRITER_AK,
        "CFB_R2_ARCHIVE_WRITE_SECRET_KEY": TEST_WRITER_SK,
    }
    with pytest.raises(ArchiveValidationError, match="structurally prohibited"):
        R2ArchiveConfig.writer_from_env(
            mode="canonical",
            prefix=CANONICAL_ARCHIVE_PREFIX,
            env=env,
            allow_multipart_uploads=True,
        )

    with pytest.raises(ArchiveValidationError, match="cannot exceed"):
        R2ArchiveConfig(
            mode="canonical",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            access_key_id=TEST_WRITER_AK,
            secret_access_key=TEST_WRITER_SK,
            prefix=CANONICAL_ARCHIVE_PREFIX,
            max_single_part_blob_bytes=CANONICAL_MAX_SINGLE_PART_BLOB_BYTES + 1,
        )

    with pytest.raises(ArchiveValidationError, match="positive integer"):
        R2ArchiveConfig(
            mode="canonical",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            access_key_id=TEST_WRITER_AK,
            secret_access_key=TEST_WRITER_SK,
            prefix=CANONICAL_ARCHIVE_PREFIX,
            max_single_part_blob_bytes=0,
        )

    # Pair validation rejects mismatched single-part caps
    w_small = R2ArchiveConfig(
        mode="canonical",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=CANONICAL_ARCHIVE_PREFIX,
        max_single_part_blob_bytes=1024,
    )
    with pytest.raises(ArchiveValidationError, match="max_single_part_blob_bytes"):
        validate_reader_writer_pair(r_can, w_small)

    # Structural defense-in-depth: direct multipart calls on canonical writer fail with 0 API calls
    bucket = FakeR2Bucket()
    ops_called: list[str] = []

    def _record_op(op: str, _kwargs: dict[str, Any]) -> None:
        ops_called.append(op)

    writer = R2ArchiveStoreWriter(w_can, client=FakeR2Client(bucket, hook=_record_op))
    assert (
        writer.single_part_only_max_blob_bytes == CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    )
    with pytest.raises(ArchiveValidationError, match="structurally prohibited"):
        writer._create_multipart_with_retry(
            key=f"{CANONICAL_ARCHIVE_PREFIX}/blobs/sha256/aa/{'a' * 64}"
        )
    assert ops_called == []
    assert bucket.multiparts == {}


def test_canonical_single_part_exact_64mib_boundaries_and_zero_upload_on_oversize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise exact 64 MiB - 1, 64 MiB, and 64 MiB + 1 compressed boundaries via PutObject."""
    from cks_picks_cfb.season.archive import r2_store as r2_mod
    from cks_picks_cfb.season.archive.codecs import EncodedStreamStats

    cap = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    assert cap == 64 * 1024 * 1024

    def _run_boundary(
        stored_size: int,
    ) -> tuple[FakeR2Bucket, R2TransportMetrics, list[str]]:
        bucket = FakeR2Bucket()
        ops: list[str] = []
        _, w_cfg = _make_pair_configs(
            mode="canonical",
            prefix=CANONICAL_ARCHIVE_PREFIX,
            part_size_bytes=MIN_MULTIPART_PART_SIZE_BYTES,  # 5 MiB < 64 MiB proves canonical ignores multipart threshold!
        )

        def _fake_compress(
            source_chunks: Any,
            on_compressed_chunk: Any,
            *,
            limits: Any = None,
            compresslevel: int = 6,
        ) -> EncodedStreamStats:
            _ = list(source_chunks)
            chunk = b"\x00" * (1024 * 1024)
            remaining = stored_size
            hasher = hashlib.sha256()
            while remaining > 0:
                piece = chunk[:remaining]
                on_compressed_chunk(piece)
                hasher.update(piece)
                remaining -= len(piece)
            digest = hasher.hexdigest()
            return EncodedStreamStats(
                raw_sha256=digest,
                raw_size_bytes=stored_size,
                stored_sha256=digest,
                stored_size_bytes=stored_size,
                codec=build_gzip_codec_metadata(compresslevel),
            )

        monkeypatch.setattr(r2_mod, "compress_gzip_stream", _fake_compress)
        metrics = R2TransportMetrics()
        writer = R2ArchiveStoreWriter(
            w_cfg,
            client=FakeR2Client(bucket, hook=lambda op, _kw: ops.append(op)),
            metrics=metrics,
        )
        writer.store_gzip_blob_once((b"x",))
        return bucket, metrics, ops

    # 1. Below 64 MiB (64 MiB - 1): succeeds via single-part PutObject, ZERO multipart
    bucket_below, metrics_below, ops_below = _run_boundary(cap - 1)
    assert len(bucket_below.objects) == 1
    assert bucket_below.multiparts == {}
    assert metrics_below.multipart_uploads_started == 0
    assert "PutObject" in ops_below
    assert "CreateMultipartUpload" not in ops_below

    # 2. Exactly at 64 MiB (67,108,864 B): succeeds via single-part PutObject, ZERO multipart
    bucket_exact, metrics_exact, ops_exact = _run_boundary(cap)
    assert len(bucket_exact.objects) == 1
    assert bucket_exact.multiparts == {}
    assert metrics_exact.multipart_uploads_started == 0
    assert "PutObject" in ops_exact
    assert "CreateMultipartUpload" not in ops_exact

    # 3. Above 64 MiB (64 MiB + 1): fails closed with ZERO remote API calls or objects!
    bucket_over = FakeR2Bucket()
    ops_over: list[str] = []
    _, w_cfg_over = _make_pair_configs(
        mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX
    )

    def _fake_compress_over(
        source_chunks: Any,
        on_compressed_chunk: Any,
        *,
        limits: Any = None,
        compresslevel: int = 6,
    ) -> EncodedStreamStats:
        _ = list(source_chunks)
        chunk = b"\x00" * (1024 * 1024)
        remaining = cap + 1
        while remaining > 0:
            piece = chunk[:remaining]
            on_compressed_chunk(piece)
            remaining -= len(piece)
        digest = "b" * 64
        return EncodedStreamStats(
            raw_sha256=digest,
            raw_size_bytes=cap + 1,
            stored_sha256=digest,
            stored_size_bytes=cap + 1,
            codec=build_gzip_codec_metadata(compresslevel),
        )

    monkeypatch.setattr(r2_mod, "compress_gzip_stream", _fake_compress_over)
    writer_over = R2ArchiveStoreWriter(
        w_cfg_over,
        client=FakeR2Client(bucket_over, hook=lambda op, _kw: ops_over.append(op)),
    )
    with pytest.raises(ArchiveResourceLimitError, match="canonical single-part limit"):
        writer_over.store_gzip_blob_once((b"x",))
    assert ops_over == []
    assert bucket_over.objects == {}
    assert bucket_over.multiparts == {}


def test_canonical_whole_bundle_preflight_rejects_oversized_before_any_remote_write(
    tmp_path: Path,
) -> None:
    """Reject a canonical bundle before uploading ANY artifact if one blob exceeds the cap."""
    import gzip as _gzip

    fix = write_synthetic_prepared_run(
        tmp_path / "prep_oversize",
        label="canonical-preflight-test",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )
    proj_gz_size = len(
        _gzip.compress(
            fix.original_bytes["serving-projections.json"], compresslevel=6, mtime=0
        )
    )
    # Cap sits cleanly below serving-projections.json gzip size but above smaller artifacts
    tight_cap = proj_gz_size - 1
    assert tight_cap > 0

    bucket = FakeR2Bucket(locked_prefixes=(f"{CANONICAL_ARCHIVE_PREFIX}/",))
    write_ops: list[str] = []

    def _track_writes(op: str, _kwargs: dict[str, Any]) -> None:
        if op in {
            "PutObject",
            "CreateMultipartUpload",
            "UploadPart",
            "CompleteMultipartUpload",
        }:
            write_ops.append(op)

    w_cfg = R2ArchiveConfig(
        mode="canonical",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=CANONICAL_ARCHIVE_PREFIX,
        max_single_part_blob_bytes=tight_cap,
        retry_policy=_fast_retry_policy(),
    )
    writer = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket, hook=_track_writes)
    )

    with pytest.raises(
        ArchiveResourceLimitError, match="aborted before initiating any remote upload"
    ):
        create_prepared_archive(fix.run_dir, writer, pinned_root=fix.pinned_root)

    # Zero blobs, zero manifests, zero claims, zero multipart uploads created in R2!
    assert write_ops == []
    assert bucket.objects == {}
    assert bucket.multiparts == {}


def test_canonical_single_part_preserves_hashes_idempotency_conflicts_and_recovery(
    tmp_path: Path,
) -> None:
    """Verify canonical single-part mode preserves exact N1a hashes, idempotency, conflicts & recovery."""
    fix = write_synthetic_prepared_run(
        tmp_path / "prep_can",
        label="canonical-compat-run",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )
    fix_sci = write_synthetic_prepared_run(
        tmp_path / "prep_can_sci",
        label="canonical-compat-run",
        projection_set="resume_v2",
        include_score_exceptions=True,
        mutate_payload=rename_venue,
    )

    # Reference local archive bundle identity & manifest digest
    local_store = LocalArchiveStore(tmp_path / "local_archive")
    local_pub = create_prepared_archive(
        fix.run_dir, local_store, pinned_root=fix.pinned_root
    )

    # Canonical R2 bucket with active Bucket Lock (including 409 on AbortMultipartUpload)
    bucket = FakeR2Bucket(
        locked_prefixes=(f"{CANONICAL_ARCHIVE_PREFIX}/",),
        block_locked_multipart_abort=True,
    )
    r_cfg, w_cfg = _make_pair_configs(mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX)
    anchor = build_local_candidate_anchor(fix.run_dir, pinned_root=fix.pinned_root)

    w_metrics = R2TransportMetrics()
    writer = R2ArchiveStoreWriter(
        w_cfg, client=FakeR2Client(bucket, read_only=False), metrics=w_metrics
    )
    pub1 = create_prepared_archive(fix.run_dir, writer, pinned_root=fix.pinned_root)
    assert pub1.bundle_id == local_pub.bundle_id
    assert pub1.archive_manifest_sha256 == local_pub.archive_manifest_sha256
    assert w_metrics.multipart_uploads_started == 0

    binding = bind_release_to_bundle(
        writer, environment="production", bundle_id=pub1.bundle_id, anchor=anchor
    )
    assert binding.bundle_id == pub1.bundle_id

    # Idempotent re-publish reuses existing manifest cleanly under Bucket Lock
    pub2 = create_prepared_archive(fix.run_dir, writer, pinned_root=fix.pinned_root)
    assert pub2.reused_existing_manifest is True
    assert pub2.archive_manifest_sha256 == pub1.archive_manifest_sha256

    # Scientific conflict still fails closed without writing any new objects
    objs_before = set(bucket.objects)
    with pytest.raises(ScientificPayloadDivergenceError):
        create_prepared_archive(
            fix_sci.run_dir, writer, pinned_root=fix_sci.pinned_root
        )
    assert set(bucket.objects) == objs_before

    # Independent read-only reader verifies & extracts byte-identically
    reader = R2ArchiveStoreReader(r_cfg, client=FakeR2Client(bucket, read_only=True))
    indep = verify_archive_independently(
        reader,
        local_anchor=anchor,
        extract_dir=tmp_path / "extract_can",
        expected_original_bytes=fix.original_bytes,
        expected_release_binding=("production", binding.release_id),
    )
    assert indep.binding_verified is True
    assert indep.extracted_file_count == 19
    assert bucket.multiparts == {}
