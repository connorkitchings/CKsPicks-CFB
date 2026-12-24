"""Dedicated, zero-cache, write-once Cloudflare R2 transport for season release archives (N1b).

Design invariants
-----------------
1. Never imports, subclasses, or wraps ``cks_picks_cfb.data.storage.r2.R2Storage``.
2. Zero local disk or in-memory read caching: every readback hits the remote endpoint directly.
3. Zero ``delete_object`` / ``delete_objects`` methods anywhere on the protocol or store classes.
4. Conditional create-once via ``IfNoneMatch="*"`` on ``PutObject`` and ``CompleteMultipartUpload``.
5. Explicit ``botocore`` configuration: hermetic session isolated from ambient ``AWS_*`` profiles,
   path-style addressing, ``total_max_attempts=1`` (application-owned ``R2RetryPolicy``), and
   ``request_checksum_calculation="when_required"`` / ``response_checksum_validation="when_required"``.
6. Symbolic ``Error.Code``-first classification (protecting against ``botocore``'s
   ``CompleteMultipartUpload`` 200-rewritten-to-500 XML error behavior) and explicit ``ETag``
   presence verification on ``200 OK`` writes.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import random
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import botocore
import botocore.exceptions
import botocore.session
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from cks_picks_cfb.season.archive.codecs import (
    DEFAULT_GZIP_COMPRESSLEVEL,
    EncodedStreamStats,
    compress_gzip_stream,
    decompress_stream,
)
from cks_picks_cfb.season.archive.contracts import (
    ArchiveManifest,
    ArchiveResourceLimits,
    BundleRegistrationRecord,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveAmbiguousWriteError,
    ArchiveAuthError,
    ArchiveCodecError,
    ArchiveIntegrityError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveTransportError,
    ArchiveValidationError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    TempStagingTracker,
    validate_relative_posix_path,
)
from cks_picks_cfb.season.archive.identity import (
    is_valid_bundle_id,
    is_valid_run_id,
    strict_json_object_loads,
)
from cks_picks_cfb.season.archive.store import (
    archive_manifest_rel_path,
    blob_rel_path,
    bundle_registration_rel_path,
    open_private_scratch_file,
    release_binding_rel_path,
    scientific_identity_rel_path,
)

CANONICAL_ARCHIVE_BUCKET = "cks-picks-cfb-archive"
CANONICAL_ARCHIVE_PREFIX = "archives/season-releases/v1"
SERVING_EXPORTS_ARCHIVE_PREFIX = "archives/serving-row-exports/v1"
ACTIONS_ARTIFACTS_ARCHIVE_PREFIX = "archives/actions-artifacts/v1"
GAME_HISTORY_ARCHIVE_PREFIX = "archives/game-history/v1"

ArchiveMode = Literal[
    "canonical", "rehearsal", "serving_exports", "actions_artifacts", "game_history"
]
_ARCHIVE_MODES = frozenset(
    {"canonical", "rehearsal", "serving_exports", "actions_artifacts", "game_history"}
)
# Modes holding raw single-part objects (no release bundles) under their own locked prefix.
_RAW_OBJECT_MODES = frozenset({"serving_exports", "actions_artifacts", "game_history"})

DEFAULT_MULTIPART_PART_SIZE_BYTES = 16 * 1024 * 1024  # 16 MiB
MIN_MULTIPART_PART_SIZE_BYTES = 5 * 1024 * 1024  # 5 MiB (S3/R2 minimum non-final part)
MAX_MULTIPART_PART_SIZE_BYTES = 64 * 1024 * 1024  # 64 MiB
# Canonical archives are strictly single-part-only because Cloudflare R2 Bucket Locks
# reject AbortMultipartUpload with 409 ObjectLockedByBucketPolicy across locked prefixes.
CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 * 1024 * 1024  # 64 MiB


def _single_part_only_mode(mode: str) -> bool:
    """Modes under an R2 Bucket Lock, where multipart (and its abort) is structurally forbidden."""
    return mode == "canonical" or mode in _RAW_OBJECT_MODES


_DEFAULT_PREFIX_BY_MODE = {
    "canonical": CANONICAL_ARCHIVE_PREFIX,
    "serving_exports": SERVING_EXPORTS_ARCHIVE_PREFIX,
    "actions_artifacts": ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    "game_history": GAME_HISTORY_ARCHIVE_PREFIX,
}

LAKE_BUCKET_DENYLIST: frozenset[str] = frozenset(
    {
        "cks-picks-cfb-preview",
        "cks-picks-cfb",
        "cks-picks-cfb-prod",
        "cks-picks-cfb-production",
        "cks-picks-cfb-source",
    }
)

R2_READER_ENV_PREFIX = "CFB_R2_ARCHIVE_READ"
R2_WRITER_ENV_PREFIX = "CFB_R2_ARCHIVE_WRITE"
LAKE_ENV_PREFIXES: tuple[str, ...] = ("CFB_R2", "CFB_R2_PREVIEW", "CFB_R2_SOURCE")

_ACCOUNT_ID_RE = re.compile(r"[0-9a-f]{32}")
_BUCKET_NAME_RE = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_REHEARSAL_PREFIX_RE = re.compile(r"rehearsal/n1[bc]/[a-z0-9][a-z0-9._-]{2,63}")
_LOCKED_REHEARSAL_PREFIX_RE = re.compile(
    r"rehearsal-locked/n1[bc]/[a-z0-9][a-z0-9._-]{2,63}"
)

_AUTH_ERROR_CODES: frozenset[str] = frozenset(
    {
        "AccessDenied",
        "InvalidAccessKeyId",
        "SignatureDoesNotMatch",
        "ExpiredToken",
        "AccountProblem",
        "401",
        "403",
    }
)
_NOT_FOUND_ERROR_CODES: frozenset[str] = frozenset({"NoSuchKey", "NotFound", "404"})
_TERMINAL_CLIENT_ERROR_CODES: frozenset[str] = frozenset(
    {
        "NoSuchBucket",
        "InvalidArgument",
        "EntityTooLarge",
        "BadDigest",
        "InvalidDigest",
        "InvalidPart",
        "InvalidPartOrder",
        "NotImplemented",
        "400",
        "405",
        "411",
        "413",
        "501",
    }
)
_RETRYABLE_CLIENT_ERROR_CODES: frozenset[str] = frozenset(
    {
        "RequestTimeout",
        "SlowDown",
        "InternalError",
        "ServiceUnavailable",
        "429",
        "500",
        "502",
        "503",
        "504",
    }
)
_CONDITIONAL_CONFLICT_CODES: frozenset[str] = frozenset(
    {"ConditionalRequestConflict", "OperationAborted"}
)
_RETRYABLE_BOTOCORE_ERRORS: tuple[type[BaseException], ...] = (
    botocore.exceptions.EndpointConnectionError,
    botocore.exceptions.ConnectTimeoutError,
    botocore.exceptions.ReadTimeoutError,
    botocore.exceptions.ConnectionClosedError,
    botocore.exceptions.ResponseStreamingError,
    botocore.exceptions.IncompleteReadError,
)


def _check_botocore_min_version() -> None:
    parts = botocore.__version__.split(".")
    try:
        major, minor = int(parts[0]), int(parts[1])
    except (IndexError, ValueError) as err:
        raise ArchiveValidationError(
            f"cannot parse botocore version {botocore.__version__!r}"
        ) from err
    if (major, minor) < (1, 36):
        raise ArchiveValidationError(
            f"R2 archive transport requires botocore >= 1.36.0 for checksum config, "
            f"found {botocore.__version__}"
        )


def _md5_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.md5(data).digest()).decode("ascii")


def _pread_exact(fd: int, length: int, offset: int) -> bytes:
    """Stateless exact-length positional read from an open local file descriptor."""
    if length == 0:
        return b""
    chunks: list[bytes] = []
    remaining = length
    pos = offset
    while remaining > 0:
        chunk = os.pread(fd, remaining, pos)
        if not chunk:
            raise ArchiveIntegrityError(
                f"unexpected EOF reading local staging file at offset {pos}"
            )
        chunks.append(chunk)
        pos += len(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _compute_file_md5_base64(fd: int, total_size: int, chunk_size: int) -> str:
    hasher = hashlib.md5()
    offset = 0
    while offset < total_size:
        to_read = min(chunk_size, total_size - offset)
        chunk = _pread_exact(fd, to_read, offset)
        hasher.update(chunk)
        offset += len(chunk)
    return base64.b64encode(hasher.digest()).decode("ascii")


@dataclass(frozen=True, slots=True)
class R2RetryPolicy:
    """Application-owned deterministic retry policy (botocore total_max_attempts=1)."""

    max_attempts: int = 3
    base_delay_s: float = 0.25
    max_delay_s: float = 2.0
    sleep_fn: Callable[[float], None] = time.sleep
    rng_fn: Callable[[], float] = random.random

    def __post_init__(self) -> None:
        if (
            not isinstance(self.max_attempts, int)
            or isinstance(self.max_attempts, bool)
            or self.max_attempts < 1
        ):
            raise ArchiveValidationError("max_attempts must be an integer >= 1")
        if (
            isinstance(self.base_delay_s, bool)
            or not isinstance(self.base_delay_s, (int, float))
            or self.base_delay_s < 0
        ):
            raise ArchiveValidationError("base_delay_s must be >= 0")
        if (
            isinstance(self.max_delay_s, bool)
            or not isinstance(self.max_delay_s, (int, float))
            or self.max_delay_s < self.base_delay_s
        ):
            raise ArchiveValidationError("max_delay_s must be >= base_delay_s")

    def compute_delay(self, attempt: int) -> float:
        """Full-jitter exponential backoff for 1-indexed failed attempt number."""
        cap = min(self.max_delay_s, self.base_delay_s * (2 ** max(0, attempt - 1)))
        jitter = max(0.0, min(1.0, float(self.rng_fn())))
        return jitter * cap


class R2TransportMetrics:
    """Thread-safe sanitized operational telemetry collector for R2 archive operations."""

    _MAX_UNRESOLVED_DIAGNOSTICS = 50

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.raw_bytes_total: int = 0
        self.compressed_bytes_total: int = 0
        self.objects_uploaded_new: dict[str, int] = {"blobs": 0, "metadata": 0}
        self.objects_reused_existing: dict[str, int] = {"blobs": 0, "metadata": 0}
        self.requests_by_operation: dict[str, int] = {}
        self.retries_by_operation: dict[str, int] = {}
        self.conflicts_412_count: int = 0
        self.conflicts_409_lock_count: int = 0
        self.conflicts_409_conditional_count: int = 0
        self.ambiguous_writes_probed: int = 0
        self.ambiguous_writes_resolved_identical: int = 0
        self.ambiguous_writes_resolved_conflict: int = 0
        self.ambiguous_writes_unresolved: int = 0
        self.multipart_uploads_started: int = 0
        self.multipart_uploads_completed: int = 0
        self.multipart_aborts_attempted: int = 0
        self.multipart_aborts_succeeded: int = 0
        self.multipart_aborts_unresolved: int = 0
        self.unresolved_abort_diagnostics: list[dict[str, str]] = []

    def record_request(self, operation: str) -> None:
        with self._lock:
            self.requests_by_operation[operation] = (
                self.requests_by_operation.get(operation, 0) + 1
            )

    def record_retry(self, operation: str) -> None:
        with self._lock:
            self.retries_by_operation[operation] = (
                self.retries_by_operation.get(operation, 0) + 1
            )

    def record_blob_bytes(self, raw_bytes: int, compressed_bytes: int) -> None:
        with self._lock:
            self.raw_bytes_total += raw_bytes
            self.compressed_bytes_total += compressed_bytes

    def record_uploaded(self, category: Literal["blobs", "metadata"]) -> None:
        with self._lock:
            self.objects_uploaded_new[category] += 1

    def record_reused(self, category: Literal["blobs", "metadata"]) -> None:
        with self._lock:
            self.objects_reused_existing[category] += 1

    def record_conflict_412(self) -> None:
        with self._lock:
            self.conflicts_412_count += 1

    def record_conflict_409_lock(self) -> None:
        with self._lock:
            self.conflicts_409_lock_count += 1

    def record_conflict_409_conditional(self) -> None:
        with self._lock:
            self.conflicts_409_conditional_count += 1

    def record_ambiguous_probe(self) -> None:
        with self._lock:
            self.ambiguous_writes_probed += 1

    def record_ambiguous_resolved_identical(self) -> None:
        with self._lock:
            self.ambiguous_writes_resolved_identical += 1

    def record_ambiguous_resolved_conflict(self) -> None:
        with self._lock:
            self.ambiguous_writes_resolved_conflict += 1

    def record_ambiguous_unresolved(self) -> None:
        with self._lock:
            self.ambiguous_writes_unresolved += 1

    def record_multipart_started(self) -> None:
        with self._lock:
            self.multipart_uploads_started += 1

    def record_multipart_completed(self) -> None:
        with self._lock:
            self.multipart_uploads_completed += 1

    def record_multipart_abort_attempt(self) -> None:
        with self._lock:
            self.multipart_aborts_attempted += 1

    def record_multipart_abort_success(self) -> None:
        with self._lock:
            self.multipart_aborts_succeeded += 1

    def record_multipart_abort_unresolved(self, *, key: str, error_type: str) -> None:
        with self._lock:
            self.multipart_aborts_unresolved += 1
            if (
                len(self.unresolved_abort_diagnostics)
                < self._MAX_UNRESOLVED_DIAGNOSTICS
            ):
                self.unresolved_abort_diagnostics.append(
                    {"key": key, "error_type": error_type}
                )

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable, secret-free snapshot of all counters."""
        with self._lock:
            return {
                "raw_bytes_total": self.raw_bytes_total,
                "compressed_bytes_total": self.compressed_bytes_total,
                "objects_uploaded_new": dict(self.objects_uploaded_new),
                "objects_reused_existing": dict(self.objects_reused_existing),
                "requests_by_operation": dict(
                    sorted(self.requests_by_operation.items())
                ),
                "retries_by_operation": dict(sorted(self.retries_by_operation.items())),
                "conflicts_412_count": self.conflicts_412_count,
                "conflicts_409_lock_count": self.conflicts_409_lock_count,
                "conflicts_409_conditional_count": self.conflicts_409_conditional_count,
                "ambiguous_writes_probed": self.ambiguous_writes_probed,
                "ambiguous_writes_resolved_identical": self.ambiguous_writes_resolved_identical,
                "ambiguous_writes_resolved_conflict": self.ambiguous_writes_resolved_conflict,
                "ambiguous_writes_unresolved": self.ambiguous_writes_unresolved,
                "multipart_uploads_started": self.multipart_uploads_started,
                "multipart_uploads_completed": self.multipart_uploads_completed,
                "multipart_aborts_attempted": self.multipart_aborts_attempted,
                "multipart_aborts_succeeded": self.multipart_aborts_succeeded,
                "multipart_aborts_unresolved": self.multipart_aborts_unresolved,
                "unresolved_abort_diagnostics": list(self.unresolved_abort_diagnostics),
            }


def _env_lake_buckets(env: Mapping[str, str]) -> set[str]:
    buckets: set[str] = set()
    for pfx in LAKE_ENV_PREFIXES:
        val = env.get(f"{pfx}_BUCKET", "").strip()
        if val:
            buckets.add(val)
    return buckets


def _env_lake_secrets(env: Mapping[str, str]) -> tuple[set[str], set[str]]:
    access_keys: set[str] = set()
    secret_keys: set[str] = set()
    for pfx in LAKE_ENV_PREFIXES:
        ak = env.get(f"{pfx}_ACCESS_KEY", "").strip()
        sk = env.get(f"{pfx}_SECRET_KEY", "").strip()
        if ak:
            access_keys.add(ak)
        if sk:
            secret_keys.add(sk)
    return access_keys, secret_keys


@dataclass(frozen=True, slots=True)
class R2ArchiveConfig:
    """Validated Cloudflare R2 archive configuration with strict namespace and credential guards."""

    mode: ArchiveMode
    bucket: str
    account_id: str
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)
    prefix: str = CANONICAL_ARCHIVE_PREFIX
    endpoint_url: str | None = None
    part_size_bytes: int = DEFAULT_MULTIPART_PART_SIZE_BYTES
    allow_multipart_uploads: bool | None = None
    max_single_part_blob_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    connect_timeout_s: int = 10
    read_timeout_s: int = 60
    retry_policy: R2RetryPolicy = field(default_factory=R2RetryPolicy)
    allow_locked_rehearsal_prefix: bool = False
    allow_noncanonical_bucket: bool = False

    def __post_init__(self) -> None:
        if self.mode not in _ARCHIVE_MODES:
            raise ArchiveValidationError(
                "R2ArchiveConfig mode must be 'canonical', 'rehearsal', "
                "'serving_exports', 'actions_artifacts' or 'game_history', "
                f"got {self.mode!r}"
            )
        if not isinstance(self.account_id, str) or not _ACCOUNT_ID_RE.fullmatch(
            self.account_id
        ):
            raise ArchiveValidationError(
                "account_id must be a 32-character lowercase hexadecimal Cloudflare account ID"
            )
        resolved_endpoint = (
            self.endpoint_url
            if self.endpoint_url is not None
            else f"https://{self.account_id}.r2.cloudflarestorage.com"
        )
        endpoint_pattern = re.compile(
            rf"https://{re.escape(self.account_id)}(\.(eu|fedramp))?\.r2\.cloudflarestorage\.com"
        )
        if not isinstance(resolved_endpoint, str) or not endpoint_pattern.fullmatch(
            resolved_endpoint
        ):
            raise ArchiveValidationError(
                f"invalid or mismatched R2 endpoint_url: {resolved_endpoint!r}"
            )
        object.__setattr__(self, "endpoint_url", resolved_endpoint)

        for cred_name in ("access_key_id", "secret_access_key"):
            val = getattr(self, cred_name)
            if (
                not isinstance(val, str)
                or not val
                or any(ch.isspace() or ch == "\x00" for ch in val)
            ):
                raise ArchiveValidationError(
                    f"R2ArchiveConfig {cred_name} must be a non-empty string without whitespace"
                )

        if not isinstance(self.bucket, str) or not _BUCKET_NAME_RE.fullmatch(
            self.bucket
        ):
            raise ArchiveValidationError(f"invalid R2 bucket name: {self.bucket!r}")
        if self.bucket in LAKE_BUCKET_DENYLIST or self.bucket in _env_lake_buckets(
            os.environ
        ):
            raise ArchiveValidationError(
                f"bucket {self.bucket!r} is a denylisted lake/source bucket and cannot be used for release archives"
            )
        if (
            not self.allow_noncanonical_bucket
            and self.bucket != CANONICAL_ARCHIVE_BUCKET
        ):
            raise ArchiveValidationError(
                f"archive bucket must be {CANONICAL_ARCHIVE_BUCKET!r}, got {self.bucket!r}"
            )

        if not isinstance(self.prefix, str) or not self.prefix:
            raise ArchiveValidationError("R2ArchiveConfig prefix must be non-empty")
        if ".." in self.prefix:
            raise ArchivePathSafetyError(
                f"archive prefix contains forbidden '..': {self.prefix!r}"
            )
        validate_relative_posix_path(self.prefix)
        if self.mode == "canonical":
            if self.prefix != CANONICAL_ARCHIVE_PREFIX:
                raise ArchiveValidationError(
                    f"canonical mode requires exact prefix {CANONICAL_ARCHIVE_PREFIX!r}, "
                    f"got {self.prefix!r}"
                )
        elif self.mode == "serving_exports":
            if self.prefix != SERVING_EXPORTS_ARCHIVE_PREFIX:
                raise ArchiveValidationError(
                    f"serving_exports mode requires exact prefix "
                    f"{SERVING_EXPORTS_ARCHIVE_PREFIX!r}, got {self.prefix!r}"
                )
        elif self.mode == "actions_artifacts":
            if self.prefix != ACTIONS_ARTIFACTS_ARCHIVE_PREFIX:
                raise ArchiveValidationError(
                    f"actions_artifacts mode requires exact prefix "
                    f"{ACTIONS_ARTIFACTS_ARCHIVE_PREFIX!r}, got {self.prefix!r}"
                )
        elif self.mode == "game_history":
            if self.prefix != GAME_HISTORY_ARCHIVE_PREFIX:
                raise ArchiveValidationError(
                    f"game_history mode requires exact prefix "
                    f"{GAME_HISTORY_ARCHIVE_PREFIX!r}, got {self.prefix!r}"
                )
        else:
            if self.prefix.startswith("archives/") or self.prefix == "archives":
                raise ArchiveValidationError(
                    f"rehearsal mode is forbidden from targeting canonical namespace: {self.prefix!r}"
                )
            valid_rehearsal = bool(_REHEARSAL_PREFIX_RE.fullmatch(self.prefix))
            valid_locked = self.allow_locked_rehearsal_prefix and bool(
                _LOCKED_REHEARSAL_PREFIX_RE.fullmatch(self.prefix)
            )
            if not (valid_rehearsal or valid_locked):
                raise ArchiveValidationError(
                    f"rehearsal prefix {self.prefix!r} does not match allowed rehearsal namespace pattern"
                )

        if _single_part_only_mode(self.mode):
            if self.allow_multipart_uploads is True:
                raise ArchiveValidationError(
                    f"multipart uploads are structurally prohibited in mode={self.mode!r} "
                    "(Cloudflare R2 Bucket Lock blocks AbortMultipartUpload with 409 ObjectLockedByBucketPolicy)"
                )
            if self.allow_multipart_uploads not in {None, False}:
                raise ArchiveValidationError(
                    f"allow_multipart_uploads must be a bool or None, got {self.allow_multipart_uploads!r}"
                )
            object.__setattr__(self, "allow_multipart_uploads", False)
        else:
            if self.allow_multipart_uploads is None:
                object.__setattr__(self, "allow_multipart_uploads", True)
            elif not isinstance(self.allow_multipart_uploads, bool):
                raise ArchiveValidationError(
                    f"allow_multipart_uploads must be a bool or None, got {self.allow_multipart_uploads!r}"
                )

        if (
            not isinstance(self.max_single_part_blob_bytes, int)
            or isinstance(self.max_single_part_blob_bytes, bool)
            or self.max_single_part_blob_bytes <= 0
        ):
            raise ArchiveValidationError(
                f"max_single_part_blob_bytes must be a positive integer, got {self.max_single_part_blob_bytes!r}"
            )
        if (
            _single_part_only_mode(self.mode)
            and self.max_single_part_blob_bytes > CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
        ):
            raise ArchiveValidationError(
                f"{self.mode} max_single_part_blob_bytes ({self.max_single_part_blob_bytes}) "
                f"cannot exceed CANONICAL_MAX_SINGLE_PART_BLOB_BYTES ({CANONICAL_MAX_SINGLE_PART_BLOB_BYTES})"
            )

        if (
            not isinstance(self.part_size_bytes, int)
            or isinstance(self.part_size_bytes, bool)
            or not (
                MIN_MULTIPART_PART_SIZE_BYTES
                <= self.part_size_bytes
                <= MAX_MULTIPART_PART_SIZE_BYTES
            )
        ):
            raise ArchiveValidationError(
                f"part_size_bytes must be in [{MIN_MULTIPART_PART_SIZE_BYTES}, "
                f"{MAX_MULTIPART_PART_SIZE_BYTES}], got {self.part_size_bytes!r}"
            )
        for timeout_field in ("connect_timeout_s", "read_timeout_s"):
            val = getattr(self, timeout_field)
            if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
                raise ArchiveValidationError(
                    f"{timeout_field} must be a positive integer"
                )

    @classmethod
    def _from_env_prefix(
        cls,
        env_prefix: str,
        *,
        mode: ArchiveMode,
        prefix: str | None = None,
        env: Mapping[str, str] | None = None,
        part_size_bytes: int = DEFAULT_MULTIPART_PART_SIZE_BYTES,
        allow_multipart_uploads: bool | None = None,
        max_single_part_blob_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
        retry_policy: R2RetryPolicy | None = None,
        allow_locked_rehearsal_prefix: bool = False,
    ) -> R2ArchiveConfig:
        source = os.environ if env is None else env
        required = {
            "BUCKET": source.get(f"{env_prefix}_BUCKET", "").strip(),
            "ACCOUNT_ID": source.get(f"{env_prefix}_ACCOUNT_ID", "").strip(),
            "ACCESS_KEY": source.get(f"{env_prefix}_ACCESS_KEY", "").strip(),
            "SECRET_KEY": source.get(f"{env_prefix}_SECRET_KEY", "").strip(),
        }
        missing = [f"{env_prefix}_{k}" for k, v in required.items() if not v]
        if missing:
            raise ArchiveValidationError(
                f"missing required R2 archive environment variable(s): {', '.join(missing)} "
                "(fallback to lake/preview/source R2 credentials is forbidden)"
            )
        if required["BUCKET"] in _env_lake_buckets(source):
            raise ArchiveValidationError(
                f"{env_prefix}_BUCKET matches a lake/source bucket configured in the environment"
            )
        lake_ak, lake_sk = _env_lake_secrets(source)
        if required["ACCESS_KEY"] in lake_ak or required["SECRET_KEY"] in lake_sk:
            raise ArchiveValidationError(
                f"{env_prefix} credentials must be distinct from lake/preview/source R2 credentials"
            )
        endpoint_raw = source.get(f"{env_prefix}_ENDPOINT", "").strip()
        endpoint = endpoint_raw or None
        resolved_prefix = (
            prefix
            if prefix is not None
            else (
                source.get(f"{env_prefix}_PREFIX", "").strip()
                or _DEFAULT_PREFIX_BY_MODE.get(mode, "")
            )
        )
        return cls(
            mode=mode,
            bucket=required["BUCKET"],
            account_id=required["ACCOUNT_ID"],
            access_key_id=required["ACCESS_KEY"],
            secret_access_key=required["SECRET_KEY"],
            prefix=resolved_prefix,
            endpoint_url=endpoint,
            part_size_bytes=part_size_bytes,
            allow_multipart_uploads=allow_multipart_uploads,
            max_single_part_blob_bytes=max_single_part_blob_bytes,
            retry_policy=retry_policy or R2RetryPolicy(),
            allow_locked_rehearsal_prefix=allow_locked_rehearsal_prefix,
        )

    @classmethod
    def reader_from_env(
        cls,
        *,
        mode: ArchiveMode = "canonical",
        prefix: str | None = None,
        env: Mapping[str, str] | None = None,
        part_size_bytes: int = DEFAULT_MULTIPART_PART_SIZE_BYTES,
        allow_multipart_uploads: bool | None = None,
        max_single_part_blob_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
        retry_policy: R2RetryPolicy | None = None,
        allow_locked_rehearsal_prefix: bool = False,
    ) -> R2ArchiveConfig:
        """Load strictly isolated reader config from ``CFB_R2_ARCHIVE_READ_*``."""
        return cls._from_env_prefix(
            R2_READER_ENV_PREFIX,
            mode=mode,
            prefix=prefix,
            env=env,
            part_size_bytes=part_size_bytes,
            allow_multipart_uploads=allow_multipart_uploads,
            max_single_part_blob_bytes=max_single_part_blob_bytes,
            retry_policy=retry_policy,
            allow_locked_rehearsal_prefix=allow_locked_rehearsal_prefix,
        )

    @classmethod
    def writer_from_env(
        cls,
        *,
        mode: ArchiveMode = "canonical",
        prefix: str | None = None,
        env: Mapping[str, str] | None = None,
        part_size_bytes: int = DEFAULT_MULTIPART_PART_SIZE_BYTES,
        allow_multipart_uploads: bool | None = None,
        max_single_part_blob_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
        retry_policy: R2RetryPolicy | None = None,
        allow_locked_rehearsal_prefix: bool = False,
    ) -> R2ArchiveConfig:
        """Load strictly isolated writer config from ``CFB_R2_ARCHIVE_WRITE_*``."""
        return cls._from_env_prefix(
            R2_WRITER_ENV_PREFIX,
            mode=mode,
            prefix=prefix,
            env=env,
            part_size_bytes=part_size_bytes,
            allow_multipart_uploads=allow_multipart_uploads,
            max_single_part_blob_bytes=max_single_part_blob_bytes,
            retry_policy=retry_policy,
            allow_locked_rehearsal_prefix=allow_locked_rehearsal_prefix,
        )


def validate_reader_writer_pair(
    reader_cfg: R2ArchiveConfig,
    writer_cfg: R2ArchiveConfig,
) -> None:
    """Assert reader and writer target the identical bucket/namespace with distinct credentials."""
    for field_name in (
        "mode",
        "account_id",
        "endpoint_url",
        "bucket",
        "prefix",
        "allow_multipart_uploads",
        "max_single_part_blob_bytes",
    ):
        r_val = getattr(reader_cfg, field_name)
        w_val = getattr(writer_cfg, field_name)
        if r_val != w_val:
            raise ArchiveValidationError(
                f"reader/writer {field_name} mismatch: reader={r_val!r} != writer={w_val!r}"
            )
    if (
        reader_cfg.access_key_id == writer_cfg.access_key_id
        or reader_cfg.secret_access_key == writer_cfg.secret_access_key
    ):
        raise ArchiveValidationError(
            "reader and writer configurations must use strictly distinct R2 API credentials"
        )


@runtime_checkable
class S3ArchiveClient(Protocol):
    """Narrow S3/R2 client contract for archive transport (zero DeleteObject methods)."""

    def head_object(self, **kwargs: Any) -> dict[str, Any]: ...

    def get_object(self, **kwargs: Any) -> dict[str, Any]: ...

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]: ...

    def put_object(self, **kwargs: Any) -> dict[str, Any]: ...

    def create_multipart_upload(self, **kwargs: Any) -> dict[str, Any]: ...

    def upload_part(self, **kwargs: Any) -> dict[str, Any]: ...

    def complete_multipart_upload(self, **kwargs: Any) -> dict[str, Any]: ...

    def abort_multipart_upload(self, **kwargs: Any) -> dict[str, Any]: ...

    def close(self) -> None: ...


def create_hermetic_r2_client(config: R2ArchiveConfig) -> S3ArchiveClient:
    """Construct a boto3/botocore S3 client isolated from ambient AWS_* env/config."""
    _check_botocore_min_version()
    session = botocore.session.Session(
        session_vars={
            "profile": (None, None, None, None),
            "config_file": (None, None, "/dev/null", None),
            "credentials_file": (None, None, "/dev/null", None),
        }
    )
    botocore_cfg = Config(
        region_name="auto",
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        connect_timeout=config.connect_timeout_s,
        read_timeout=config.read_timeout_s,
        retries={"total_max_attempts": 1, "mode": "standard"},
    )
    client: Any = session.create_client(
        "s3",
        endpoint_url=config.endpoint_url,
        aws_access_key_id=config.access_key_id,
        aws_secret_access_key=config.secret_access_key,
        aws_session_token=None,
        verify=True,
        config=botocore_cfg,
    )
    return client


@dataclass(frozen=True, slots=True)
class _ErrorDisposition:
    kind: Literal[
        "precondition_failed",
        "locked_conflict",
        "conditional_conflict",
        "auth",
        "not_found",
        "no_such_upload",
        "retryable",
        "terminal",
    ]
    status_code: int | None
    error_code: str | None


def _extract_client_error_details(exc: ClientError) -> tuple[int | None, str | None]:
    resp = exc.response if isinstance(exc.response, Mapping) else {}
    err = resp.get("Error") if isinstance(resp.get("Error"), Mapping) else {}
    meta = (
        resp.get("ResponseMetadata")
        if isinstance(resp.get("ResponseMetadata"), Mapping)
        else {}
    )
    code_raw = err.get("Code")
    error_code = str(code_raw) if code_raw is not None and str(code_raw) else None
    status_raw = meta.get("HTTPStatusCode")
    status_code = (
        int(status_raw)
        if isinstance(status_raw, int) and not isinstance(status_raw, bool)
        else None
    )
    return status_code, error_code


def _classify_client_error(exc: ClientError) -> _ErrorDisposition:
    """Symbolic Error.Code-first classifier (immune to botocore 200-to-500 XML rewrites)."""
    status_code, error_code = _extract_client_error_details(exc)

    if error_code == "PreconditionFailed":
        return _ErrorDisposition("precondition_failed", status_code, error_code)
    if error_code == "ObjectLockedByBucketPolicy":
        return _ErrorDisposition("locked_conflict", status_code, error_code)
    if error_code in _CONDITIONAL_CONFLICT_CODES:
        return _ErrorDisposition("conditional_conflict", status_code, error_code)
    if error_code in _AUTH_ERROR_CODES:
        return _ErrorDisposition("auth", status_code, error_code)
    if error_code in _NOT_FOUND_ERROR_CODES:
        return _ErrorDisposition("not_found", status_code, error_code)
    if error_code == "NoSuchUpload":
        return _ErrorDisposition("no_such_upload", status_code, error_code)
    if error_code in _TERMINAL_CLIENT_ERROR_CODES:
        return _ErrorDisposition("terminal", status_code, error_code)
    if error_code in _RETRYABLE_CLIENT_ERROR_CODES:
        return _ErrorDisposition("retryable", status_code, error_code)

    # HTTP status fallback when Error.Code is numeric or absent/unrecognized
    if status_code in {401, 403}:
        return _ErrorDisposition("auth", status_code, error_code)
    if status_code == 404:
        return _ErrorDisposition("not_found", status_code, error_code)
    if status_code == 412:
        return _ErrorDisposition("precondition_failed", status_code, error_code)
    if status_code in {429, 500, 502, 503, 504}:
        return _ErrorDisposition("retryable", status_code, error_code)
    return _ErrorDisposition("terminal", status_code, error_code)


def _classify_botocore_error(exc: BotoCoreError) -> _ErrorDisposition:
    """Classify low-level botocore transport errors (SSLError is never retried)."""
    name = type(exc).__name__
    if isinstance(exc, botocore.exceptions.SSLError):
        return _ErrorDisposition("terminal", None, name)
    if isinstance(exc, _RETRYABLE_BOTOCORE_ERRORS):
        return _ErrorDisposition("retryable", None, name)
    return _ErrorDisposition("terminal", None, name)


def _classify_exception(exc: BaseException) -> _ErrorDisposition | None:
    if isinstance(exc, ClientError):
        return _classify_client_error(exc)
    if isinstance(exc, BotoCoreError):
        return _classify_botocore_error(exc)
    return None


def _raise_classified_error(
    disp: _ErrorDisposition,
    exc: BaseException,
    *,
    operation: str,
    key: str | None,
    attempts: int,
    ambiguous_write: bool = False,
) -> None:
    if disp.kind == "auth":
        raise ArchiveAuthError(
            f"R2 {operation} authorization refused on {key!r} "
            f"(code={disp.error_code!r}, status={disp.status_code})"
        ) from exc
    if ambiguous_write:
        raise ArchiveAmbiguousWriteError(
            f"R2 {operation} outcome unresolved on {key!r} after {attempts} attempt(s) "
            f"(code={disp.error_code!r}, status={disp.status_code})",
            operation=operation,
            key=key,
            attempts=attempts,
            status_code=disp.status_code,
            error_code=disp.error_code,
        ) from exc
    raise ArchiveTransportError(
        f"R2 {operation} failed on {key!r} after {attempts} attempt(s) "
        f"(code={disp.error_code!r}, status={disp.status_code})",
        operation=operation,
        key=key,
        attempts=attempts,
        status_code=disp.status_code,
        error_code=disp.error_code,
        ambiguous_write=False,
    ) from exc


class R2ArchiveStoreReader:
    """Strict read-only Cloudflare R2 archive store implementing ArchiveStoreReader."""

    def __init__(
        self,
        config: R2ArchiveConfig,
        *,
        client: S3ArchiveClient | None = None,
        limits: ArchiveResourceLimits | None = None,
        scratch_dir: Path | None = None,
        metrics: R2TransportMetrics | None = None,
    ) -> None:
        self._config = config
        self._client: S3ArchiveClient = (
            client if client is not None else create_hermetic_r2_client(config)
        )
        self._limits = limits or ArchiveResourceLimits()
        self._temp_tracker = TempStagingTracker(self._limits.max_temp_staging_bytes)
        self._scratch_dir = Path(scratch_dir) if scratch_dir is not None else None
        self._metrics = metrics if metrics is not None else R2TransportMetrics()

    @property
    def config(self) -> R2ArchiveConfig:
        return self._config

    @property
    def limits(self) -> ArchiveResourceLimits:
        return self._limits

    @property
    def temp_tracker(self) -> TempStagingTracker:
        return self._temp_tracker

    @property
    def metrics(self) -> R2TransportMetrics:
        return self._metrics

    def close(self) -> None:
        close_fn = getattr(self._client, "close", None)
        if callable(close_fn):
            close_fn()

    def __enter__(self) -> R2ArchiveStoreReader:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _full_key(self, rel_path: str) -> str:
        validate_relative_posix_path(rel_path)
        return f"{self._config.prefix}/{rel_path}"

    def _assert_release_bundle_mode(self) -> None:
        if self._config.mode in _RAW_OBJECT_MODES:
            raise ArchiveValidationError(
                f"release-bundle operations are refused in mode={self._config.mode!r}"
            )

    def _assert_raw_object_mode(self) -> None:
        if self._config.mode not in _RAW_OBJECT_MODES:
            raise ArchiveValidationError(
                "raw-object operations require mode 'serving_exports', "
                f"'actions_artifacts' or 'game_history', got {self._config.mode!r}"
            )

    def _retry_sleep(self, operation: str, attempt: int) -> None:
        self._metrics.record_retry(operation)
        delay = self._config.retry_policy.compute_delay(attempt)
        if delay > 0:
            self._config.retry_policy.sleep_fn(delay)

    def _head_object(self, key: str) -> dict[str, Any] | None:
        """Issue HeadObject with retry policy; returns metadata dict or None ONLY on 404."""
        max_attempts = self._config.retry_policy.max_attempts
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("HeadObject")
            try:
                return self._client.head_object(Bucket=self._config.bucket, Key=key)
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "not_found":
                    return None
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("HeadObject", attempt)
                    continue
                _raise_classified_error(
                    disp, exc, operation="HeadObject", key=key, attempts=attempt
                )
        raise AssertionError("unreachable")

    def _read_bounded_object(
        self,
        key: str,
        *,
        max_bytes: int,
        not_found_message: str,
    ) -> bytes:
        """Read a small object into memory with ContentLength enforcement and whole-object retry."""
        max_attempts = self._config.retry_policy.max_attempts
        chunk_size = self._limits.chunk_size_bytes

        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("GetObject")
            body = None
            try:
                resp = self._client.get_object(Bucket=self._config.bucket, Key=key)
                body = resp.get("Body")
                content_length = resp.get("ContentLength")
                if (
                    not isinstance(content_length, int)
                    or isinstance(content_length, bool)
                    or content_length < 0
                ):
                    raise ArchiveTransportError(
                        f"R2 GetObject returned missing/invalid ContentLength for {key!r}",
                        operation="GetObject",
                        key=key,
                        attempts=attempt,
                    )
                if content_length > max_bytes:
                    raise ArchiveResourceLimitError(
                        f"{key!r} ContentLength {content_length} exceeds limit {max_bytes} bytes"
                    )
                if body is None:
                    raise ArchiveTransportError(
                        f"R2 GetObject missing Body stream for {key!r}",
                        operation="GetObject",
                        key=key,
                        attempts=attempt,
                    )
                chunks: list[bytes] = []
                total_read = 0
                while True:
                    chunk = body.read(chunk_size)
                    if not chunk:
                        break
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        raise ArchiveResourceLimitError(
                            f"{key!r} read exceeded limit {max_bytes} bytes"
                        )
                    chunks.append(chunk)
                if total_read != content_length:
                    raise botocore.exceptions.IncompleteReadError(
                        actual_bytes=total_read, expected_bytes=content_length
                    )
                return b"".join(chunks)
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "not_found":
                    raise ArchiveNotFoundError(not_found_message) from exc
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("GetObject", attempt)
                    continue
                _raise_classified_error(
                    disp, exc, operation="GetObject", key=key, attempts=attempt
                )
            finally:
                if body is not None:
                    with contextlib.suppress(Exception):
                        body.close()
        raise AssertionError("unreachable")

    def _list_objects_page(
        self, *, prefix: str, delimiter: str | None, continuation_token: str | None
    ) -> dict[str, Any]:
        max_attempts = self._config.retry_policy.max_attempts
        kwargs: dict[str, Any] = {"Bucket": self._config.bucket, "Prefix": prefix}
        if delimiter is not None:
            kwargs["Delimiter"] = delimiter
        if continuation_token is not None:
            kwargs["ContinuationToken"] = continuation_token
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("ListObjectsV2")
            try:
                return self._client.list_objects_v2(**kwargs)
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("ListObjectsV2", attempt)
                    continue
                _raise_classified_error(
                    disp, exc, operation="ListObjectsV2", key=prefix, attempts=attempt
                )
        raise AssertionError("unreachable")

    def list_objects_under_rel_prefix(self, rel_prefix: str) -> list[tuple[str, int]]:
        """List all (relative_key, size_bytes) objects under <store_prefix>/<rel_prefix>."""
        if rel_prefix:
            validate_relative_posix_path(rel_prefix.rstrip("/"))
            full_prefix = f"{self._config.prefix}/{rel_prefix.rstrip('/')}/"
        else:
            full_prefix = f"{self._config.prefix}/"
        base_strip = f"{self._config.prefix}/"
        results: list[tuple[str, int]] = []
        token: str | None = None
        while True:
            resp = self._list_objects_page(
                prefix=full_prefix, delimiter=None, continuation_token=token
            )
            for item in resp.get("Contents", []):
                key = str(item["Key"])
                size = int(item.get("Size", 0))
                if not key.startswith(base_strip):
                    raise ArchiveTransportError(
                        f"ListObjectsV2 returned out-of-prefix key {key!r}",
                        operation="ListObjectsV2",
                        key=key,
                    )
                results.append((key[len(base_strip) :], size))
            if resp.get("IsTruncated"):
                token = str(resp.get("NextContinuationToken") or "")
                if not token:
                    raise ArchiveTransportError(
                        "ListObjectsV2 truncated without NextContinuationToken",
                        operation="ListObjectsV2",
                        key=full_prefix,
                    )
            else:
                break
        return results

    def list_object_metadata_under_rel_prefix(
        self, rel_prefix: str
    ) -> list[dict[str, Any]]:
        """Read-only listing of full object keys with size, etag and last-modified.

        Lists ``<store_prefix>/<rel_prefix>/`` (the whole store prefix for an empty
        ``rel_prefix``). Each entry is ``{key, size, etag, last_modified}`` where ``key`` is
        the full bucket key; ``etag``/``last_modified`` are ``None`` when the listing omits
        them. Sorted by key. Raises on out-of-prefix keys or a broken pagination token.
        """
        if rel_prefix:
            validate_relative_posix_path(rel_prefix.rstrip("/"))
            full_prefix = f"{self._config.prefix}/{rel_prefix.rstrip('/')}/"
        else:
            full_prefix = f"{self._config.prefix}/"
        results: list[dict[str, Any]] = []
        token: str | None = None
        while True:
            resp = self._list_objects_page(
                prefix=full_prefix, delimiter=None, continuation_token=token
            )
            for item in resp.get("Contents", []):
                key = str(item["Key"])
                if not key.startswith(full_prefix):
                    raise ArchiveTransportError(
                        f"ListObjectsV2 returned out-of-prefix key {key!r}",
                        operation="ListObjectsV2",
                        key=key,
                    )
                etag, modified = item.get("ETag"), item.get("LastModified")
                results.append(
                    {
                        "key": key,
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
                raise ArchiveTransportError(
                    "ListObjectsV2 truncated without NextContinuationToken",
                    operation="ListObjectsV2",
                    key=full_prefix,
                )
        return sorted(results, key=lambda r: r["key"])

    def is_namespace_empty(self) -> bool:
        """True iff zero objects exist under <config.prefix>/."""
        full_prefix = f"{self._config.prefix}/"
        max_attempts = self._config.retry_policy.max_attempts
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("ListObjectsV2")
            try:
                resp = self._client.list_objects_v2(
                    Bucket=self._config.bucket, Prefix=full_prefix, MaxKeys=1
                )
                return not bool(resp.get("Contents"))
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("ListObjectsV2", attempt)
                    continue
                _raise_classified_error(
                    disp,
                    exc,
                    operation="ListObjectsV2",
                    key=full_prefix,
                    attempts=attempt,
                )
        raise AssertionError("unreachable")

    @contextlib.contextmanager
    def open_scratch_file(
        self, *, prefix: str
    ) -> Iterator[tuple[int, Callable[[bytes], None]]]:
        """Allocate a private local scratch file bounded by TempStagingTracker."""
        with open_private_scratch_file(
            prefix=prefix,
            tracker=self._temp_tracker,
            scratch_dir=self._scratch_dir,
        ) as handle:
            yield handle

    def read_raw_object(self, rel_path: str, *, max_bytes: int) -> bytes:
        """Read one raw serving-export object (bounded); raises ArchiveNotFoundError if absent."""
        self._assert_raw_object_mode()
        key = self._full_key(rel_path)
        return self._read_bounded_object(
            key,
            max_bytes=max_bytes,
            not_found_message=f"serving export object not found: {rel_path}",
        )

    def list_raw_object_keys(self, export_id: str = "") -> tuple[str, ...]:
        """Sorted prefix-relative keys under the serving-export prefix (or one export_id)."""
        self._assert_raw_object_mode()
        return tuple(
            sorted(k for k, _ in self.list_objects_under_rel_prefix(export_id))
        )

    # Backward-compatible names from when only serving_exports mode used raw objects.
    read_serving_export_object = read_raw_object
    list_serving_export_keys = list_raw_object_keys

    def has_blob(self, stored_sha256: str) -> bool:
        self._assert_release_bundle_mode()
        key = self._full_key(blob_rel_path(stored_sha256))
        return self._head_object(key) is not None

    def stream_blob(self, stored_sha256: str) -> Iterator[bytes]:
        """Stream a compressed blob from R2 with pre-first-yield retry only (zero splicing)."""
        self._assert_release_bundle_mode()
        key = self._full_key(blob_rel_path(stored_sha256))
        max_bytes = self._limits.max_compressed_artifact_bytes
        chunk_size = self._limits.chunk_size_bytes
        max_attempts = self._config.retry_policy.max_attempts

        body = None
        content_length: int = 0
        first_chunk: bytes = b""

        # Phase 1: open GetObject and read first chunk (retryable before any yield)
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("GetObject")
            body = None
            try:
                resp = self._client.get_object(Bucket=self._config.bucket, Key=key)
                body = resp.get("Body")
                cl_raw = resp.get("ContentLength")
                if (
                    not isinstance(cl_raw, int)
                    or isinstance(cl_raw, bool)
                    or cl_raw < 0
                ):
                    raise ArchiveTransportError(
                        f"R2 GetObject returned missing/invalid ContentLength for {key!r}",
                        operation="GetObject",
                        key=key,
                        attempts=attempt,
                    )
                if cl_raw > max_bytes:
                    raise ArchiveResourceLimitError(
                        f"{key!r} ContentLength {cl_raw} exceeds max_compressed_artifact_bytes={max_bytes}"
                    )
                if body is None:
                    raise ArchiveTransportError(
                        f"R2 GetObject missing Body stream for {key!r}",
                        operation="GetObject",
                        key=key,
                        attempts=attempt,
                    )
                content_length = cl_raw
                first_chunk = body.read(chunk_size)
                if len(first_chunk) > max_bytes:
                    raise ArchiveResourceLimitError(
                        f"{key!r} read exceeded max_compressed_artifact_bytes={max_bytes}"
                    )
                if not first_chunk and content_length > 0:
                    raise botocore.exceptions.IncompleteReadError(
                        actual_bytes=0, expected_bytes=content_length
                    )
                break
            except (ClientError, BotoCoreError) as exc:
                if body is not None:
                    with contextlib.suppress(Exception):
                        body.close()
                    body = None
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "not_found":
                    raise ArchiveNotFoundError(
                        f"missing stored blob: {stored_sha256}"
                    ) from exc
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("GetObject", attempt)
                    continue
                _raise_classified_error(
                    disp, exc, operation="GetObject", key=key, attempts=attempt
                )
            except BaseException:
                if body is not None:
                    with contextlib.suppress(Exception):
                        body.close()
                raise

        # Phase 2: yield first_chunk and stream remainder (NO retry after first yield!)
        assert body is not None
        total_read = 0
        try:
            if first_chunk:
                total_read += len(first_chunk)
                yield first_chunk
                while True:
                    try:
                        chunk = body.read(chunk_size)
                    except (ClientError, BotoCoreError) as exc:
                        disp = _classify_exception(exc)
                        assert disp is not None
                        _raise_classified_error(
                            disp,
                            exc,
                            operation="GetObject",
                            key=key,
                            attempts=1,
                            ambiguous_write=False,
                        )
                    if not chunk:
                        break
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        raise ArchiveResourceLimitError(
                            f"{key!r} read exceeded max_compressed_artifact_bytes={max_bytes}"
                        )
                    yield chunk
            if total_read != content_length:
                raise ArchiveTransportError(
                    f"R2 GetObject stream truncated on {key!r}: read {total_read} != ContentLength {content_length}",
                    operation="GetObject",
                    key=key,
                    attempts=1,
                    error_code="IncompleteReadError",
                    ambiguous_write=False,
                )
        finally:
            with contextlib.suppress(Exception):
                body.close()

    def has_archive_manifest(self, bundle_id: str) -> bool:
        self._assert_release_bundle_mode()
        key = self._full_key(archive_manifest_rel_path(bundle_id))
        return self._head_object(key) is not None

    def read_archive_manifest_bytes(self, bundle_id: str) -> bytes:
        self._assert_release_bundle_mode()
        key = self._full_key(archive_manifest_rel_path(bundle_id))
        return self._read_bounded_object(
            key,
            max_bytes=self._limits.max_manifest_bytes,
            not_found_message=f"archive manifest not found for bundle {bundle_id}",
        )

    def has_scientific_identity(self, season: int, run_id: str) -> bool:
        self._assert_release_bundle_mode()
        key = self._full_key(scientific_identity_rel_path(season, run_id))
        return self._head_object(key) is not None

    def read_scientific_identity_bytes(self, season: int, run_id: str) -> bytes:
        self._assert_release_bundle_mode()
        key = self._full_key(scientific_identity_rel_path(season, run_id))
        return self._read_bounded_object(
            key,
            max_bytes=self._limits.max_manifest_bytes,
            not_found_message=f"scientific-identity.json not found for {season}/{run_id}",
        )

    def has_bundle_registration(self, season: int, run_id: str, bundle_id: str) -> bool:
        self._assert_release_bundle_mode()
        key = self._full_key(bundle_registration_rel_path(season, run_id, bundle_id))
        return self._head_object(key) is not None

    def read_bundle_registration_bytes(
        self, season: int, run_id: str, bundle_id: str
    ) -> bytes:
        self._assert_release_bundle_mode()
        key = self._full_key(bundle_registration_rel_path(season, run_id, bundle_id))
        return self._read_bounded_object(
            key,
            max_bytes=self._limits.max_manifest_bytes,
            not_found_message=f"bundle registration not found for {season}/{run_id}/{bundle_id}",
        )

    def list_registered_bundle_ids(self, season: int, run_id: str) -> tuple[str, ...]:
        self._assert_release_bundle_mode()
        # Reuse path validation via scientific_identity_rel_path
        scientific_identity_rel_path(season, run_id)
        dir_prefix = f"{self._config.prefix}/runs/{season}/{run_id}/bundles/"
        bundle_ids: list[str] = []
        token: str | None = None
        while True:
            resp = self._list_objects_page(
                prefix=dir_prefix, delimiter="/", continuation_token=token
            )
            common_prefixes = resp.get("CommonPrefixes", [])
            if common_prefixes:
                unexpected_dirs = [str(cp.get("Prefix", "")) for cp in common_prefixes]
                raise ArchivePathSafetyError(
                    f"unexpected subdirectory prefix in {dir_prefix!r}: {unexpected_dirs}"
                )
            for item in resp.get("Contents", []):
                key = str(item["Key"])
                if not key.startswith(dir_prefix):
                    raise ArchiveTransportError(
                        f"ListObjectsV2 returned out-of-prefix key {key!r}",
                        operation="ListObjectsV2",
                        key=key,
                    )
                name = key[len(dir_prefix) :]
                if "/" in name or not name.endswith(".json"):
                    raise ArchiveValidationError(
                        f"unexpected object in {dir_prefix!r}: {name!r}"
                    )
                bid = name[: -len(".json")]
                if not is_valid_bundle_id(bid):
                    raise ArchiveValidationError(
                        f"invalid bundle_id in registration key: {bid!r}"
                    )
                bundle_ids.append(bid)
            if resp.get("IsTruncated"):
                token = str(resp.get("NextContinuationToken") or "")
                if not token:
                    raise ArchiveTransportError(
                        "ListObjectsV2 truncated without NextContinuationToken",
                        operation="ListObjectsV2",
                        key=dir_prefix,
                    )
            else:
                break
        return tuple(sorted(bundle_ids))

    def has_release_binding(self, environment: str, release_id: str) -> bool:
        self._assert_release_bundle_mode()
        key = self._full_key(release_binding_rel_path(environment, release_id))
        return self._head_object(key) is not None

    def read_release_binding_bytes(self, environment: str, release_id: str) -> bytes:
        self._assert_release_bundle_mode()
        key = self._full_key(release_binding_rel_path(environment, release_id))
        return self._read_bounded_object(
            key,
            max_bytes=self._limits.max_manifest_bytes,
            not_found_message=f"release binding not found for {environment}/{release_id}",
        )


class R2ArchiveStoreWriter(R2ArchiveStoreReader):
    """Write-once conditional Cloudflare R2 archive store implementing ArchiveStoreWriter."""

    @property
    def single_part_only_max_blob_bytes(self) -> int | None:
        """Maximum compressed blob size when multipart uploads are disabled, else None."""
        if (
            _single_part_only_mode(self._config.mode)
            or not self._config.allow_multipart_uploads
        ):
            return self._config.max_single_part_blob_bytes
        return None

    def _assert_multipart_allowed(self) -> None:
        if (
            _single_part_only_mode(self._config.mode)
            or not self._config.allow_multipart_uploads
        ):
            raise ArchiveValidationError(
                "multipart uploads are structurally prohibited in canonical/single-part-only mode "
                "(Cloudflare R2 Bucket Lock blocks AbortMultipartUpload with 409 ObjectLockedByBucketPolicy)"
            )

    def _abort_multipart_best_effort(self, *, key: str, upload_id: str) -> None:
        """Best-effort AbortMultipartUpload cleanup that NEVER masks the primary exception."""
        max_attempts = self._config.retry_policy.max_attempts
        self._metrics.record_multipart_abort_attempt()
        last_error_type = "UnknownError"
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("AbortMultipartUpload")
            try:
                self._client.abort_multipart_upload(
                    Bucket=self._config.bucket,
                    Key=key,
                    UploadId=upload_id,
                )
                self._metrics.record_multipart_abort_success()
                return
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind in {"no_such_upload", "not_found"}:
                    self._metrics.record_multipart_abort_success()
                    return
                last_error_type = disp.error_code or type(exc).__name__
                if disp.kind == "retryable" and attempt < max_attempts:
                    with contextlib.suppress(Exception):
                        self._retry_sleep("AbortMultipartUpload", attempt)
                    continue
                break
            except Exception as exc:
                last_error_type = type(exc).__name__
                break
        self._metrics.record_multipart_abort_unresolved(
            key=key, error_type=last_error_type
        )

    def _assert_head_size_matches(
        self, head: Mapping[str, Any], expected_size: int, *, key: str
    ) -> None:
        cl = head.get("ContentLength")
        if not isinstance(cl, int) or isinstance(cl, bool) or cl != expected_size:
            raise ArchiveIntegrityError(
                f"remote blob {key!r} ContentLength {cl!r} != expected {expected_size}"
            )

    def _verify_ambiguous_blob_commit(
        self,
        *,
        key: str,
        stats: EncodedStreamStats,
    ) -> Literal["absent", "identical"]:
        """Resolve an ambiguous blob write via HeadObject + full streaming decompression check."""
        self._metrics.record_ambiguous_probe()
        try:
            head = self._head_object(key)
        except (ArchiveTransportError, ArchiveAuthError) as probe_err:
            self._metrics.record_ambiguous_unresolved()
            raise ArchiveAmbiguousWriteError(
                f"unable to probe remote blob state for {key!r} after ambiguous write",
                operation="HeadObject",
                key=key,
                attempts=getattr(probe_err, "attempts", 1),
                status_code=getattr(probe_err, "status_code", None),
                error_code=getattr(probe_err, "error_code", None),
            ) from probe_err
        if head is None:
            return "absent"
        self._assert_head_size_matches(head, stats.stored_size_bytes, key=key)
        try:
            decompress_stream(
                self.stream_blob(stats.stored_sha256),
                lambda _chunk: None,
                codec=stats.codec,
                limits=self._limits,
                expected_stored_sha256=stats.stored_sha256,
                expected_stored_size_bytes=stats.stored_size_bytes,
                expected_raw_sha256=stats.raw_sha256,
                expected_raw_size_bytes=stats.raw_size_bytes,
                label=f"ambiguous-blob:{stats.stored_sha256}",
            )
        except (ArchiveIntegrityError, ArchiveCodecError) as conflict_err:
            self._metrics.record_ambiguous_resolved_conflict()
            raise ArchiveIntegrityError(
                f"remote blob {key!r} failed integrity verification after ambiguous write: {conflict_err}"
            ) from conflict_err
        except (ArchiveTransportError, ArchiveAuthError) as read_err:
            self._metrics.record_ambiguous_unresolved()
            raise ArchiveAmbiguousWriteError(
                f"unable to verify remote blob bytes for {key!r} after ambiguous write",
                operation="GetObject",
                key=key,
                attempts=getattr(read_err, "attempts", 1),
                status_code=getattr(read_err, "status_code", None),
                error_code=getattr(read_err, "error_code", None),
            ) from read_err
        self._metrics.record_ambiguous_resolved_identical()
        return "identical"

    def _upload_blob_single_part(
        self,
        *,
        key: str,
        tmp_fd: int,
        stats: EncodedStreamStats,
    ) -> bool:
        max_attempts = self._config.retry_policy.max_attempts
        content_md5 = _compute_file_md5_base64(
            tmp_fd, stats.stored_size_bytes, self._limits.chunk_size_bytes
        )
        for attempt in range(1, max_attempts + 1):
            payload = _pread_exact(tmp_fd, stats.stored_size_bytes, 0)
            self._metrics.record_request("PutObject")
            try:
                resp = self._client.put_object(
                    Bucket=self._config.bucket,
                    Key=key,
                    Body=payload,
                    ContentLength=stats.stored_size_bytes,
                    ContentMD5=content_md5,
                    ContentType="application/gzip",
                    IfNoneMatch="*",
                )
                etag = resp.get("ETag") if isinstance(resp, Mapping) else None
                if isinstance(etag, str) and etag.strip():
                    self._metrics.record_uploaded("blobs")
                    return True
                # Empty/missing ETag on 200 OK -> ambiguous write!
                resolution = self._verify_ambiguous_blob_commit(key=key, stats=stats)
                if resolution == "identical":
                    self._metrics.record_reused("blobs")
                    return False
                if attempt < max_attempts:
                    self._retry_sleep("PutObject", attempt)
                    continue
                self._metrics.record_ambiguous_unresolved()
                raise ArchiveAmbiguousWriteError(
                    f"PutObject returned empty ETag and remote blob {key!r} remained absent after {attempt} attempt(s)",
                    operation="PutObject",
                    key=key,
                    attempts=attempt,
                )
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "precondition_failed":
                    self._metrics.record_conflict_412()
                    self._metrics.record_reused("blobs")
                    return False
                if disp.kind == "locked_conflict":
                    self._metrics.record_conflict_409_lock()
                    head = self._head_object(key)
                    if head is not None:
                        self._assert_head_size_matches(
                            head, stats.stored_size_bytes, key=key
                        )
                        self._metrics.record_reused("blobs")
                        return False
                    _raise_classified_error(
                        disp, exc, operation="PutObject", key=key, attempts=attempt
                    )
                if disp.kind == "conditional_conflict":
                    self._metrics.record_conflict_409_conditional()
                    head = self._head_object(key)
                    if head is not None:
                        self._assert_head_size_matches(
                            head, stats.stored_size_bytes, key=key
                        )
                        self._metrics.record_reused("blobs")
                        return False
                    if attempt < max_attempts:
                        self._retry_sleep("PutObject", attempt)
                        continue
                    _raise_classified_error(
                        disp, exc, operation="PutObject", key=key, attempts=attempt
                    )
                if disp.kind == "retryable":
                    resolution = self._verify_ambiguous_blob_commit(
                        key=key, stats=stats
                    )
                    if resolution == "identical":
                        self._metrics.record_reused("blobs")
                        return False
                    if attempt < max_attempts:
                        self._retry_sleep("PutObject", attempt)
                        continue
                    _raise_classified_error(
                        disp,
                        exc,
                        operation="PutObject",
                        key=key,
                        attempts=attempt,
                        ambiguous_write=False,
                    )
                _raise_classified_error(
                    disp, exc, operation="PutObject", key=key, attempts=attempt
                )
        raise AssertionError("unreachable")

    def _create_multipart_with_retry(self, *, key: str) -> str:
        self._assert_multipart_allowed()
        max_attempts = self._config.retry_policy.max_attempts
        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("CreateMultipartUpload")
            try:
                resp = self._client.create_multipart_upload(
                    Bucket=self._config.bucket,
                    Key=key,
                    ContentType="application/gzip",
                )
                upload_id = resp.get("UploadId") if isinstance(resp, Mapping) else None
                if not isinstance(upload_id, str) or not upload_id:
                    raise ArchiveTransportError(
                        f"CreateMultipartUpload missing UploadId for {key!r}",
                        operation="CreateMultipartUpload",
                        key=key,
                        attempts=attempt,
                    )
                self._metrics.record_multipart_started()
                return upload_id
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("CreateMultipartUpload", attempt)
                    continue
                _raise_classified_error(
                    disp,
                    exc,
                    operation="CreateMultipartUpload",
                    key=key,
                    attempts=attempt,
                )
        raise AssertionError("unreachable")

    def _upload_part_with_retry(
        self,
        *,
        key: str,
        upload_id: str,
        part_number: int,
        tmp_fd: int,
        offset: int,
        part_len: int,
    ) -> dict[str, Any]:
        max_attempts = self._config.retry_policy.max_attempts
        for attempt in range(1, max_attempts + 1):
            part_bytes = _pread_exact(tmp_fd, part_len, offset)
            part_md5 = _md5_base64(part_bytes)
            self._metrics.record_request("UploadPart")
            try:
                resp = self._client.upload_part(
                    Bucket=self._config.bucket,
                    Key=key,
                    UploadId=upload_id,
                    PartNumber=part_number,
                    Body=part_bytes,
                    ContentLength=part_len,
                    ContentMD5=part_md5,
                )
                etag = resp.get("ETag") if isinstance(resp, Mapping) else None
                if not isinstance(etag, str) or not etag.strip():
                    if attempt < max_attempts:
                        self._retry_sleep("UploadPart", attempt)
                        continue
                    raise ArchiveTransportError(
                        f"UploadPart missing ETag for {key!r} part {part_number}",
                        operation="UploadPart",
                        key=key,
                        attempts=attempt,
                    )
                return {"PartNumber": part_number, "ETag": etag}
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "retryable" and attempt < max_attempts:
                    self._retry_sleep("UploadPart", attempt)
                    continue
                _raise_classified_error(
                    disp, exc, operation="UploadPart", key=key, attempts=attempt
                )
        raise AssertionError("unreachable")

    def _upload_blob_multipart(
        self,
        *,
        key: str,
        tmp_fd: int,
        stats: EncodedStreamStats,
    ) -> bool:
        self._assert_multipart_allowed()
        max_attempts = self._config.retry_policy.max_attempts
        part_size = self._config.part_size_bytes

        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                head = self._head_object(key)
                if head is not None:
                    self._assert_head_size_matches(
                        head, stats.stored_size_bytes, key=key
                    )
                    self._metrics.record_reused("blobs")
                    return False

            upload_id = self._create_multipart_with_retry(key=key)
            completed = False
            retry_next_attempt = False
            try:
                parts: list[dict[str, Any]] = []
                offset = 0
                part_number = 1
                while offset < stats.stored_size_bytes:
                    part_len = min(part_size, stats.stored_size_bytes - offset)
                    part_entry = self._upload_part_with_retry(
                        key=key,
                        upload_id=upload_id,
                        part_number=part_number,
                        tmp_fd=tmp_fd,
                        offset=offset,
                        part_len=part_len,
                    )
                    parts.append(part_entry)
                    offset += part_len
                    part_number += 1

                self._metrics.record_request("CompleteMultipartUpload")
                try:
                    resp = self._client.complete_multipart_upload(
                        Bucket=self._config.bucket,
                        Key=key,
                        UploadId=upload_id,
                        MultipartUpload={"Parts": parts},
                        IfNoneMatch="*",
                    )
                    etag = resp.get("ETag") if isinstance(resp, Mapping) else None
                    if isinstance(etag, str) and etag.strip():
                        completed = True
                        self._metrics.record_multipart_completed()
                        self._metrics.record_uploaded("blobs")
                        return True
                    # Empty/missing ETag on 200 OK -> ambiguous completion!
                    resolution = self._verify_ambiguous_blob_commit(
                        key=key, stats=stats
                    )
                    if resolution == "identical":
                        completed = True
                        self._metrics.record_reused("blobs")
                        return False
                    if attempt < max_attempts:
                        retry_next_attempt = True
                    else:
                        self._metrics.record_ambiguous_unresolved()
                        raise ArchiveAmbiguousWriteError(
                            f"CompleteMultipartUpload returned empty ETag and remote blob {key!r} remained absent after {attempt} attempt(s)",
                            operation="CompleteMultipartUpload",
                            key=key,
                            attempts=attempt,
                        )
                except (ClientError, BotoCoreError) as exc:
                    disp = _classify_exception(exc)
                    assert disp is not None
                    if disp.kind == "precondition_failed":
                        self._metrics.record_conflict_412()
                        self._metrics.record_reused("blobs")
                        return False
                    if disp.kind == "locked_conflict":
                        self._metrics.record_conflict_409_lock()
                        head = self._head_object(key)
                        if head is not None:
                            self._assert_head_size_matches(
                                head, stats.stored_size_bytes, key=key
                            )
                            self._metrics.record_reused("blobs")
                            return False
                        _raise_classified_error(
                            disp,
                            exc,
                            operation="CompleteMultipartUpload",
                            key=key,
                            attempts=attempt,
                        )
                    if disp.kind == "conditional_conflict":
                        self._metrics.record_conflict_409_conditional()
                        head = self._head_object(key)
                        if head is not None:
                            self._assert_head_size_matches(
                                head, stats.stored_size_bytes, key=key
                            )
                            self._metrics.record_reused("blobs")
                            return False
                        if attempt < max_attempts:
                            retry_next_attempt = True
                        else:
                            _raise_classified_error(
                                disp,
                                exc,
                                operation="CompleteMultipartUpload",
                                key=key,
                                attempts=attempt,
                            )
                    elif disp.kind == "retryable":
                        resolution = self._verify_ambiguous_blob_commit(
                            key=key, stats=stats
                        )
                        if resolution == "identical":
                            completed = True
                            self._metrics.record_reused("blobs")
                            return False
                        if attempt < max_attempts:
                            retry_next_attempt = True
                        else:
                            _raise_classified_error(
                                disp,
                                exc,
                                operation="CompleteMultipartUpload",
                                key=key,
                                attempts=attempt,
                                ambiguous_write=False,
                            )
                    else:
                        _raise_classified_error(
                            disp,
                            exc,
                            operation="CompleteMultipartUpload",
                            key=key,
                            attempts=attempt,
                        )
            finally:
                if not completed:
                    self._abort_multipart_best_effort(key=key, upload_id=upload_id)

            if retry_next_attempt:
                self._retry_sleep("CompleteMultipartUpload", attempt)
                continue
        raise AssertionError("unreachable")

    def store_gzip_blob_once(
        self,
        source_chunks: Iterable[bytes],
        *,
        compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
    ) -> tuple[EncodedStreamStats, bool]:
        """Compress to local scratch, enforce single-part canonical policy, and upload to R2."""
        self._assert_release_bundle_mode()
        single_part_cap = self.single_part_only_max_blob_bytes
        with self.open_scratch_file(prefix="r2-blob") as (tmp_fd, write_chunk):
            stats = compress_gzip_stream(
                source_chunks,
                write_chunk,
                limits=self._limits,
                compresslevel=compresslevel,
            )
            os.fsync(tmp_fd)
            if (
                single_part_cap is not None
                and stats.stored_size_bytes > single_part_cap
            ):
                raise ArchiveResourceLimitError(
                    f"compressed blob size {stats.stored_size_bytes} bytes exceeds "
                    f"canonical single-part limit {single_part_cap} bytes "
                    f"(multipart uploads are structurally prohibited in mode={self._config.mode!r})"
                )
            self._metrics.record_blob_bytes(
                stats.raw_size_bytes, stats.stored_size_bytes
            )
            key = self._full_key(blob_rel_path(stats.stored_sha256))
            existing_head = self._head_object(key)
            if existing_head is not None:
                self._assert_head_size_matches(
                    existing_head, stats.stored_size_bytes, key=key
                )
                self._metrics.record_reused("blobs")
                return stats, False

            if (
                single_part_cap is not None
                or stats.stored_size_bytes <= self._config.part_size_bytes
            ):
                created = self._upload_blob_single_part(
                    key=key, tmp_fd=tmp_fd, stats=stats
                )
            else:
                created = self._upload_blob_multipart(
                    key=key, tmp_fd=tmp_fd, stats=stats
                )
            return stats, created

    def _resolve_ambiguous_json_write(
        self, *, key: str, expected_bytes: bytes
    ) -> Literal["absent", "present"]:
        """Probe and read back small metadata JSON after ambiguous PutObject."""
        self._metrics.record_ambiguous_probe()
        try:
            head = self._head_object(key)
        except (ArchiveTransportError, ArchiveAuthError) as probe_err:
            self._metrics.record_ambiguous_unresolved()
            raise ArchiveAmbiguousWriteError(
                f"unable to probe metadata key {key!r} after ambiguous write",
                operation="HeadObject",
                key=key,
                attempts=getattr(probe_err, "attempts", 1),
                status_code=getattr(probe_err, "status_code", None),
                error_code=getattr(probe_err, "error_code", None),
            ) from probe_err
        if head is None:
            return "absent"
        try:
            remote_bytes = self._read_bounded_object(
                key,
                max_bytes=self._limits.max_manifest_bytes,
                not_found_message=f"metadata object vanished during readback: {key!r}",
            )
        except (ArchiveTransportError, ArchiveAuthError, ArchiveNotFoundError) as err:
            self._metrics.record_ambiguous_unresolved()
            raise ArchiveAmbiguousWriteError(
                f"unable to read back metadata key {key!r} after ambiguous write",
                operation="GetObject",
                key=key,
                attempts=getattr(err, "attempts", 1),
                status_code=getattr(err, "status_code", None),
                error_code=getattr(err, "error_code", None),
            ) from err
        if remote_bytes == expected_bytes:
            self._metrics.record_ambiguous_resolved_identical()
        else:
            self._metrics.record_ambiguous_resolved_conflict()
        return "present"

    def _publish_json_once(self, rel_path: str, raw_bytes: bytes) -> bool:
        self._assert_release_bundle_mode()
        if len(raw_bytes) > self._limits.max_manifest_bytes:
            raise ArchiveResourceLimitError(
                f"{rel_path!r} size {len(raw_bytes)} exceeds max_manifest_bytes={self._limits.max_manifest_bytes}"
            )
        key = self._full_key(rel_path)
        content_md5 = _md5_base64(raw_bytes)
        max_attempts = self._config.retry_policy.max_attempts

        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("PutObject")
            try:
                resp = self._client.put_object(
                    Bucket=self._config.bucket,
                    Key=key,
                    Body=raw_bytes,
                    ContentLength=len(raw_bytes),
                    ContentMD5=content_md5,
                    ContentType="application/json",
                    IfNoneMatch="*",
                )
                etag = resp.get("ETag") if isinstance(resp, Mapping) else None
                if isinstance(etag, str) and etag.strip():
                    self._metrics.record_uploaded("metadata")
                    return True
                # Empty/missing ETag on 200 OK -> ambiguous write!
                resolution = self._resolve_ambiguous_json_write(
                    key=key, expected_bytes=raw_bytes
                )
                if resolution == "present":
                    self._metrics.record_reused("metadata")
                    return False
                if attempt < max_attempts:
                    self._retry_sleep("PutObject", attempt)
                    continue
                self._metrics.record_ambiguous_unresolved()
                raise ArchiveAmbiguousWriteError(
                    f"PutObject returned empty ETag and metadata key {key!r} remained absent after {attempt} attempt(s)",
                    operation="PutObject",
                    key=key,
                    attempts=attempt,
                )
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                if disp.kind == "precondition_failed":
                    self._metrics.record_conflict_412()
                    self._metrics.record_reused("metadata")
                    return False
                if disp.kind == "locked_conflict":
                    self._metrics.record_conflict_409_lock()
                    if self._head_object(key) is not None:
                        self._metrics.record_reused("metadata")
                        return False
                    _raise_classified_error(
                        disp, exc, operation="PutObject", key=key, attempts=attempt
                    )
                if disp.kind == "conditional_conflict":
                    self._metrics.record_conflict_409_conditional()
                    if self._head_object(key) is not None:
                        self._metrics.record_reused("metadata")
                        return False
                    if attempt < max_attempts:
                        self._retry_sleep("PutObject", attempt)
                        continue
                    _raise_classified_error(
                        disp, exc, operation="PutObject", key=key, attempts=attempt
                    )
                if disp.kind == "retryable":
                    resolution = self._resolve_ambiguous_json_write(
                        key=key, expected_bytes=raw_bytes
                    )
                    if resolution == "present":
                        self._metrics.record_reused("metadata")
                        return False
                    if attempt < max_attempts:
                        self._retry_sleep("PutObject", attempt)
                        continue
                    _raise_classified_error(
                        disp,
                        exc,
                        operation="PutObject",
                        key=key,
                        attempts=attempt,
                        ambiguous_write=False,
                    )
                _raise_classified_error(
                    disp, exc, operation="PutObject", key=key, attempts=attempt
                )
        raise AssertionError("unreachable")

    def _verify_existing_export_object(
        self, key: str, raw_bytes: bytes
    ) -> Literal["absent", "identical"]:
        """Byte-compare the remote object to raw_bytes; differing bytes are an integrity error."""
        self._metrics.record_ambiguous_probe()
        try:
            remote = self._read_bounded_object(
                key,
                max_bytes=max(len(raw_bytes), 1),
                not_found_message=f"serving export object absent: {key!r}",
            )
        except ArchiveNotFoundError:
            return "absent"
        except ArchiveResourceLimitError as err:
            self._metrics.record_ambiguous_resolved_conflict()
            raise ArchiveIntegrityError(
                f"existing serving export object {key!r} is larger than the expected bytes"
            ) from err
        if remote != raw_bytes:
            self._metrics.record_ambiguous_resolved_conflict()
            raise ArchiveIntegrityError(
                f"existing serving export object {key!r} differs from the expected bytes"
            )
        self._metrics.record_ambiguous_resolved_identical()
        return "identical"

    def put_raw_object_once(
        self,
        rel_path: str,
        raw_bytes: bytes,
        expected_sha256: str,
        content_type: str,
    ) -> Literal["created", "verified_existing"]:
        """Create-only single-part PutObject; any pre-existing object is byte-verified."""
        self._assert_raw_object_mode()
        if hashlib.sha256(raw_bytes).hexdigest() != expected_sha256:
            raise ArchiveIntegrityError(
                f"{rel_path!r} bytes do not match expected SHA-256 before upload"
            )
        cap = min(
            self._config.max_single_part_blob_bytes,
            CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
        )
        if len(raw_bytes) > cap:
            raise ArchiveResourceLimitError(
                f"{rel_path!r} size {len(raw_bytes)} exceeds single-part limit {cap} bytes"
            )
        key = self._full_key(rel_path)
        content_md5 = _md5_base64(raw_bytes)
        max_attempts = self._config.retry_policy.max_attempts

        for attempt in range(1, max_attempts + 1):
            self._metrics.record_request("PutObject")
            disp: _ErrorDisposition | None = None
            cause: BaseException | None = None
            try:
                resp = self._client.put_object(
                    Bucket=self._config.bucket,
                    Key=key,
                    Body=raw_bytes,
                    ContentLength=len(raw_bytes),
                    ContentMD5=content_md5,
                    ContentType=content_type,
                    IfNoneMatch="*",
                )
                etag = resp.get("ETag") if isinstance(resp, Mapping) else None
                if isinstance(etag, str) and etag.strip():
                    self._metrics.record_uploaded("blobs")
                    return "created"
                # Empty ETag on success is ambiguous: resolve by readback below.
            except (ClientError, BotoCoreError) as exc:
                disp = _classify_exception(exc)
                assert disp is not None
                cause = exc
                if disp.kind == "precondition_failed":
                    self._metrics.record_conflict_412()
                elif disp.kind == "locked_conflict":
                    self._metrics.record_conflict_409_lock()
                elif disp.kind == "conditional_conflict":
                    self._metrics.record_conflict_409_conditional()
                elif disp.kind != "retryable":
                    _raise_classified_error(
                        disp, exc, operation="PutObject", key=key, attempts=attempt
                    )
            if self._verify_existing_export_object(key, raw_bytes) == "identical":
                self._metrics.record_reused("blobs")
                return "verified_existing"
            if attempt < max_attempts:
                self._retry_sleep("PutObject", attempt)
                continue
            self._metrics.record_ambiguous_unresolved()
            if disp is not None and cause is not None:
                _raise_classified_error(
                    disp,
                    cause,
                    operation="PutObject",
                    key=key,
                    attempts=attempt,
                    ambiguous_write=True,
                )
            raise ArchiveAmbiguousWriteError(
                f"PutObject returned empty ETag and {key!r} remained absent "
                f"after {attempt} attempt(s)",
                operation="PutObject",
                key=key,
                attempts=attempt,
            )
        raise AssertionError("unreachable")

    def probe_raw_object_lock(
        self, rel_path: str, sentinel_bytes: bytes
    ) -> Literal["locked", "unlocked"]:
        """Re-put the existing sentinel create-only: 409 lock => locked, 412 => unlocked."""
        self._assert_raw_object_mode()
        key = self._full_key(rel_path)
        self._metrics.record_request("PutObject")
        try:
            self._client.put_object(
                Bucket=self._config.bucket,
                Key=key,
                Body=sentinel_bytes,
                ContentLength=len(sentinel_bytes),
                ContentMD5=_md5_base64(sentinel_bytes),
                ContentType="application/json",
                IfNoneMatch="*",
            )
        except (ClientError, BotoCoreError) as exc:
            disp = _classify_exception(exc)
            assert disp is not None
            if disp.kind == "locked_conflict" and disp.status_code == 409:
                self._metrics.record_conflict_409_lock()
                return "locked"
            if disp.kind == "precondition_failed":
                self._metrics.record_conflict_412()
                return "unlocked"
            _raise_classified_error(
                disp, exc, operation="PutObject", key=key, attempts=1
            )
        raise ArchiveIntegrityError(
            f"lock probe created {key!r}: the sentinel was expected to exist already"
        )

    put_serving_export_object_once = put_raw_object_once
    probe_serving_export_lock = probe_raw_object_lock

    def publish_scientific_identity_once(
        self, season: int, run_id: str, raw_bytes: bytes
    ) -> bool:
        return self._publish_json_once(
            scientific_identity_rel_path(season, run_id), raw_bytes
        )

    def publish_archive_manifest_once(self, bundle_id: str, raw_bytes: bytes) -> bool:
        return self._publish_json_once(archive_manifest_rel_path(bundle_id), raw_bytes)

    def publish_bundle_registration_once(
        self, season: int, run_id: str, bundle_id: str, raw_bytes: bytes
    ) -> bool:
        return self._publish_json_once(
            bundle_registration_rel_path(season, run_id, bundle_id), raw_bytes
        )

    def publish_release_binding_once(
        self, environment: str, release_id: str, raw_bytes: bytes
    ) -> bool:
        return self._publish_json_once(
            release_binding_rel_path(environment, release_id), raw_bytes
        )


@dataclass(frozen=True, slots=True)
class ArchiveOrphanReport:
    """Read-only diagnostic accounting of unreferenced blobs and uncommitted state (no GC)."""

    prefix: str
    total_blobs_count: int
    total_blobs_bytes: int
    committed_bundles_count: int
    referenced_blobs_count: int
    referenced_blobs_bytes: int
    orphaned_blobs_count: int
    orphaned_blobs_bytes: int
    orphaned_blob_keys: tuple[str, ...]
    uncommitted_manifest_bundle_ids: tuple[str, ...]
    uncommitted_run_ids: tuple[str, ...]
    unparseable_manifest_keys: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "prefix": self.prefix,
            "total_blobs_count": self.total_blobs_count,
            "total_blobs_bytes": self.total_blobs_bytes,
            "committed_bundles_count": self.committed_bundles_count,
            "referenced_blobs_count": self.referenced_blobs_count,
            "referenced_blobs_bytes": self.referenced_blobs_bytes,
            "orphaned_blobs_count": self.orphaned_blobs_count,
            "orphaned_blobs_bytes": self.orphaned_blobs_bytes,
            "orphaned_blob_keys": list(self.orphaned_blob_keys),
            "uncommitted_manifest_bundle_ids": list(
                self.uncommitted_manifest_bundle_ids
            ),
            "uncommitted_run_ids": list(self.uncommitted_run_ids),
            "unparseable_manifest_keys": list(self.unparseable_manifest_keys),
        }


def audit_archive_orphans(
    reader: R2ArchiveStoreReader,
    *,
    max_reported_keys: int = 200,
) -> ArchiveOrphanReport:
    """Quantify unreferenced blobs and uncommitted state via read-only ListObjectsV2 + GetObject.

    Performs zero deletions and never calls ``ListMultipartUploads`` (which R2
    ``Object Read`` tokens reject with 403).
    """
    blob_entries = reader.list_objects_under_rel_prefix("blobs/sha256")
    blobs_by_rel_key: dict[str, int] = {rel: size for rel, size in blob_entries}

    run_entries = reader.list_objects_under_rel_prefix("runs")
    claimed_runs: set[tuple[int, str]] = set()
    registered_by_run: dict[tuple[int, str], set[str]] = {}
    committed_bundle_ids: set[str] = set()
    unparseable_keys: list[str] = []

    for rel, _size in run_entries:
        parts = rel.split("/")
        # runs/<season>/<run_id>/scientific-identity.json
        if (
            len(parts) == 4
            and parts[0] == "runs"
            and parts[1].isdigit()
            and is_valid_run_id(parts[2])
            and parts[3] == "scientific-identity.json"
        ):
            claimed_runs.add((int(parts[1]), parts[2]))
        # runs/<season>/<run_id>/bundles/<bundle_id>.json
        elif (
            len(parts) == 5
            and parts[0] == "runs"
            and parts[1].isdigit()
            and is_valid_run_id(parts[2])
            and parts[3] == "bundles"
            and parts[4].endswith(".json")
        ):
            bid = parts[4][: -len(".json")]
            if is_valid_bundle_id(bid):
                season_int = int(parts[1])
                run_id = parts[2]
                try:
                    raw = reader.read_bundle_registration_bytes(season_int, run_id, bid)
                    reg = BundleRegistrationRecord.from_dict(
                        strict_json_object_loads(
                            raw,
                            max_bytes=reader.limits.max_manifest_bytes,
                            label=rel,
                        )
                    )
                    if (
                        reg.season == season_int
                        and reg.run_id == run_id
                        and reg.bundle_id == bid
                    ):
                        registered_by_run.setdefault((season_int, run_id), set()).add(
                            bid
                        )
                        committed_bundle_ids.add(bid)
                    else:
                        unparseable_keys.append(rel)
                except Exception:
                    unparseable_keys.append(rel)

    uncommitted_runs = sorted(
        f"{season}/{run_id}"
        for season, run_id in claimed_runs
        if not registered_by_run.get((season, run_id))
    )

    bundle_entries = reader.list_objects_under_rel_prefix("bundles")
    all_manifest_bundle_ids: set[str] = set()
    referenced_blob_keys: set[str] = set()

    for rel, _size in bundle_entries:
        parts = rel.split("/")
        if (
            len(parts) == 3
            and parts[0] == "bundles"
            and is_valid_bundle_id(parts[1])
            and parts[2] == "archive-manifest.json"
        ):
            bid = parts[1]
            all_manifest_bundle_ids.add(bid)
            if bid in committed_bundle_ids:
                try:
                    raw = reader.read_archive_manifest_bytes(bid)
                    manifest = ArchiveManifest.from_dict(
                        strict_json_object_loads(
                            raw,
                            max_bytes=reader.limits.max_manifest_bytes,
                            label=rel,
                        )
                    )
                    for rec in manifest.artifacts.values():
                        referenced_blob_keys.add(blob_rel_path(rec.stored_sha256))
                except Exception:
                    unparseable_keys.append(rel)

    uncommitted_manifests = sorted(all_manifest_bundle_ids - committed_bundle_ids)

    referenced_existing = sorted(
        k for k in referenced_blob_keys if k in blobs_by_rel_key
    )
    orphaned_keys = sorted(k for k in blobs_by_rel_key if k not in referenced_blob_keys)

    return ArchiveOrphanReport(
        prefix=reader.config.prefix,
        total_blobs_count=len(blobs_by_rel_key),
        total_blobs_bytes=sum(blobs_by_rel_key.values()),
        committed_bundles_count=len(committed_bundle_ids),
        referenced_blobs_count=len(referenced_existing),
        referenced_blobs_bytes=sum(blobs_by_rel_key[k] for k in referenced_existing),
        orphaned_blobs_count=len(orphaned_keys),
        orphaned_blobs_bytes=sum(blobs_by_rel_key[k] for k in orphaned_keys),
        orphaned_blob_keys=tuple(orphaned_keys[:max_reported_keys]),
        uncommitted_manifest_bundle_ids=tuple(uncommitted_manifests),
        uncommitted_run_ids=tuple(uncommitted_runs),
        unparseable_manifest_keys=tuple(sorted(unparseable_keys)),
    )
