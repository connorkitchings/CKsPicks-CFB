"""Restricted ArchiveStoreReader / ArchiveStoreWriter protocols and local write-once store."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Protocol, runtime_checkable

from cks_picks_cfb.season.archive.codecs import (
    DEFAULT_GZIP_COMPRESSLEVEL,
    EncodedStreamStats,
    compress_gzip_stream,
)
from cks_picks_cfb.season.archive.contracts import (
    SUPPORTED_ENVIRONMENTS,
    ArchiveResourceLimits,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveValidationError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    TempStagingTracker,
    atomic_link_publish_bytes,
    ensure_root_dir_nofollow,
    fsync_dir_fd,
    inspect_directory_entries,
    open_nofollow_dir,
    path_exists_nofollow,
    read_regular_file_bytes_nofollow,
    stream_regular_file_nofollow,
    tracked_temp_file,
    traverse_dir_fd,
)
from cks_picks_cfb.season.archive.identity import (
    is_hex64,
    is_valid_bundle_id,
    is_valid_run_id,
)


def _validate_season(season: int) -> None:
    if (
        not isinstance(season, int)
        or isinstance(season, bool)
        or not (1900 <= season <= 9999)
    ):
        raise ArchiveValidationError(f"invalid season integer: {season!r}")


def _validate_run_scope(season: int, run_id: str) -> None:
    _validate_season(season)
    if not is_valid_run_id(run_id) or not run_id.startswith(f"season-{season}-"):
        raise ArchiveValidationError(f"invalid run_id {run_id!r} for season {season}")


def _validate_bundle_id(bundle_id: str) -> None:
    if not is_valid_bundle_id(bundle_id):
        raise ArchiveValidationError(f"invalid bundle_id: {bundle_id!r}")


def _validate_stored_sha(stored_sha256: str) -> None:
    if not is_hex64(stored_sha256):
        raise ArchiveValidationError(f"invalid blob sha256: {stored_sha256!r}")


def _validate_release_scope(environment: str, release_id: str) -> None:
    if environment not in SUPPORTED_ENVIRONMENTS:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")
    prefix = f"{environment}-"
    if not isinstance(release_id, str) or not release_id.startswith(prefix):
        raise ArchiveValidationError(
            f"release_id {release_id!r} does not match environment {environment!r}"
        )
    run_part = release_id[len(prefix) :]
    if not is_valid_run_id(run_part):
        raise ArchiveValidationError(
            f"release_id {release_id!r} does not embed a valid run_id"
        )


def blob_rel_path(stored_sha256: str) -> str:
    _validate_stored_sha(stored_sha256)
    return f"blobs/sha256/{stored_sha256[:2]}/{stored_sha256}"


def archive_manifest_rel_path(bundle_id: str) -> str:
    _validate_bundle_id(bundle_id)
    return f"bundles/{bundle_id}/archive-manifest.json"


def scientific_identity_rel_path(season: int, run_id: str) -> str:
    _validate_run_scope(season, run_id)
    return f"runs/{season}/{run_id}/scientific-identity.json"


def bundle_registration_rel_path(season: int, run_id: str, bundle_id: str) -> str:
    _validate_run_scope(season, run_id)
    _validate_bundle_id(bundle_id)
    return f"runs/{season}/{run_id}/bundles/{bundle_id}.json"


def release_binding_rel_path(environment: str, release_id: str) -> str:
    _validate_release_scope(environment, release_id)
    return f"releases/{environment}/{release_id}/binding.json"


@contextlib.contextmanager
def open_private_scratch_file(
    *,
    prefix: str,
    tracker: TempStagingTracker,
    scratch_dir: Path | None = None,
) -> Iterator[tuple[int, Callable[[bytes], None]]]:
    """Allocate a tracked temporary scratch file outside any archive store root.

    When ``scratch_dir`` is omitted, creates and removes a per-call private ``0o700``
    directory so read-only stores never mutate their store root and callers that do
    not invoke ``.close()`` never leak temporary directories.
    """
    ephemeral_dir: Path | None = None
    scratch_fd: int | None = None
    try:
        if scratch_dir is not None:
            scratch_fd = open_nofollow_dir(Path(scratch_dir))
        else:
            ephemeral_dir = Path(tempfile.mkdtemp(prefix="cfb-archive-scratch-"))
            scratch_fd = open_nofollow_dir(ephemeral_dir)
            st = os.fstat(scratch_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise ArchivePathSafetyError(
                    f"ephemeral scratch path is not a directory: {ephemeral_dir}"
                )
            if (st.st_mode & 0o777) != 0o700:
                raise ArchivePathSafetyError(
                    f"ephemeral scratch directory permissions not 0o700: {oct(st.st_mode & 0o777)}"
                )
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                raise ArchivePathSafetyError(
                    "ephemeral scratch directory owner does not match current user"
                )
        with tracked_temp_file(scratch_fd, prefix=prefix, tracker=tracker) as (
            tmp_fd,
            _tmp_name,
            write_chunk,
        ):
            yield tmp_fd, write_chunk
    finally:
        if scratch_fd is not None:
            with contextlib.suppress(OSError):
                os.close(scratch_fd)
        if ephemeral_dir is not None:
            with contextlib.suppress(OSError):
                os.rmdir(ephemeral_dir)


@runtime_checkable
class ArchiveStoreReader(Protocol):
    """Restricted read-only archive store interface for inspect, verify, lookup, and extract."""

    @property
    def limits(self) -> ArchiveResourceLimits: ...

    @property
    def temp_tracker(self) -> TempStagingTracker: ...

    def has_blob(self, stored_sha256: str) -> bool: ...

    def stream_blob(self, stored_sha256: str) -> Iterator[bytes]: ...

    def has_archive_manifest(self, bundle_id: str) -> bool: ...

    def read_archive_manifest_bytes(self, bundle_id: str) -> bytes: ...

    def has_scientific_identity(self, season: int, run_id: str) -> bool: ...

    def read_scientific_identity_bytes(self, season: int, run_id: str) -> bytes: ...

    def has_bundle_registration(
        self, season: int, run_id: str, bundle_id: str
    ) -> bool: ...

    def read_bundle_registration_bytes(
        self, season: int, run_id: str, bundle_id: str
    ) -> bytes: ...

    def list_registered_bundle_ids(
        self, season: int, run_id: str
    ) -> tuple[str, ...]: ...

    def has_release_binding(self, environment: str, release_id: str) -> bool: ...

    def read_release_binding_bytes(
        self, environment: str, release_id: str
    ) -> bytes: ...

    @contextlib.contextmanager
    def open_scratch_file(
        self, *, prefix: str
    ) -> Iterator[tuple[int, Callable[[bytes], None]]]: ...


@runtime_checkable
class ArchiveStoreWriter(ArchiveStoreReader, Protocol):
    """Write-once conditional-creation store interface for archive build and release binding."""

    def store_gzip_blob_once(
        self,
        source_chunks: Iterable[bytes],
        *,
        compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
    ) -> tuple[EncodedStreamStats, bool]: ...

    def publish_scientific_identity_once(
        self, season: int, run_id: str, raw_bytes: bytes
    ) -> bool: ...

    def publish_archive_manifest_once(
        self, bundle_id: str, raw_bytes: bytes
    ) -> bool: ...

    def publish_bundle_registration_once(
        self, season: int, run_id: str, bundle_id: str, raw_bytes: bytes
    ) -> bool: ...

    def publish_release_binding_once(
        self, environment: str, release_id: str, raw_bytes: bytes
    ) -> bool: ...


class LocalArchiveStore:
    """Local POSIX content-addressed archive store enforcing write-once os.link creation."""

    def __init__(
        self,
        root: Path,
        *,
        limits: ArchiveResourceLimits | None = None,
        create_if_missing: bool = True,
        scratch_dir: Path | None = None,
    ) -> None:
        self._root = Path(root)
        self._limits = limits or ArchiveResourceLimits()
        self._temp_tracker = TempStagingTracker(self._limits.max_temp_staging_bytes)
        self._scratch_dir = Path(scratch_dir) if scratch_dir is not None else None
        if create_if_missing:
            fd = ensure_root_dir_nofollow(self._root)
            os.close(fd)

    @property
    def root(self) -> Path:
        return self._root

    @property
    def limits(self) -> ArchiveResourceLimits:
        return self._limits

    @property
    def temp_tracker(self) -> TempStagingTracker:
        return self._temp_tracker

    @contextlib.contextmanager
    def _open_root_fd(self, *, create: bool = False) -> Iterator[int]:
        try:
            fd = (
                ensure_root_dir_nofollow(self._root)
                if create
                else open_nofollow_dir(self._root)
            )
        except FileNotFoundError as err:
            raise ArchiveNotFoundError(
                f"archive store root does not exist: {self._root}"
            ) from err
        try:
            yield fd
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    @contextlib.contextmanager
    def open_scratch_file(
        self, *, prefix: str
    ) -> Iterator[tuple[int, Callable[[bytes], None]]]:
        """Allocate a tracked temporary scratch file outside the archive store root."""
        with open_private_scratch_file(
            prefix=prefix,
            tracker=self._temp_tracker,
            scratch_dir=self._scratch_dir,
        ) as handle:
            yield handle

    def has_blob(self, stored_sha256: str) -> bool:
        rel = blob_rel_path(stored_sha256)
        if not self._root.exists():
            return False
        with self._open_root_fd() as root_fd:
            return path_exists_nofollow(root_fd, rel)

    def stream_blob(self, stored_sha256: str) -> Iterator[bytes]:
        rel = blob_rel_path(stored_sha256)
        with self._open_root_fd() as root_fd:
            try:
                yield from stream_regular_file_nofollow(
                    root_fd,
                    rel,
                    chunk_size=self._limits.chunk_size_bytes,
                    max_bytes=self._limits.max_compressed_artifact_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveNotFoundError(
                    f"missing stored blob: {stored_sha256}"
                ) from err

    def has_archive_manifest(self, bundle_id: str) -> bool:
        rel = archive_manifest_rel_path(bundle_id)
        if not self._root.exists():
            return False
        with self._open_root_fd() as root_fd:
            return path_exists_nofollow(root_fd, rel)

    def read_archive_manifest_bytes(self, bundle_id: str) -> bytes:
        rel = archive_manifest_rel_path(bundle_id)
        with self._open_root_fd() as root_fd:
            try:
                return read_regular_file_bytes_nofollow(
                    root_fd,
                    rel,
                    max_bytes=self._limits.max_manifest_bytes,
                    chunk_size=self._limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveNotFoundError(
                    f"archive manifest not found for bundle {bundle_id}"
                ) from err

    def has_scientific_identity(self, season: int, run_id: str) -> bool:
        rel = scientific_identity_rel_path(season, run_id)
        if not self._root.exists():
            return False
        with self._open_root_fd() as root_fd:
            return path_exists_nofollow(root_fd, rel)

    def read_scientific_identity_bytes(self, season: int, run_id: str) -> bytes:
        rel = scientific_identity_rel_path(season, run_id)
        with self._open_root_fd() as root_fd:
            try:
                return read_regular_file_bytes_nofollow(
                    root_fd,
                    rel,
                    max_bytes=self._limits.max_manifest_bytes,
                    chunk_size=self._limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveNotFoundError(
                    f"scientific-identity.json not found for {season}/{run_id}"
                ) from err

    def has_bundle_registration(self, season: int, run_id: str, bundle_id: str) -> bool:
        rel = bundle_registration_rel_path(season, run_id, bundle_id)
        if not self._root.exists():
            return False
        with self._open_root_fd() as root_fd:
            return path_exists_nofollow(root_fd, rel)

    def read_bundle_registration_bytes(
        self, season: int, run_id: str, bundle_id: str
    ) -> bytes:
        rel = bundle_registration_rel_path(season, run_id, bundle_id)
        with self._open_root_fd() as root_fd:
            try:
                return read_regular_file_bytes_nofollow(
                    root_fd,
                    rel,
                    max_bytes=self._limits.max_manifest_bytes,
                    chunk_size=self._limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveNotFoundError(
                    f"bundle registration not found for {season}/{run_id}/{bundle_id}"
                ) from err

    def list_registered_bundle_ids(self, season: int, run_id: str) -> tuple[str, ...]:
        _validate_run_scope(season, run_id)
        if not self._root.exists():
            return ()
        with self._open_root_fd() as root_fd:
            try:
                bundles_fd = traverse_dir_fd(
                    root_fd, ("runs", str(season), run_id, "bundles"), create=False
                )
            except FileNotFoundError:
                return ()
            try:
                reg_files, subdirs = inspect_directory_entries(bundles_fd)
            finally:
                os.close(bundles_fd)
        if subdirs:
            raise ArchivePathSafetyError(
                f"unexpected subdirectory in runs/{season}/{run_id}/bundles: {sorted(subdirs)}"
            )
        bundle_ids: list[str] = []
        for name in sorted(reg_files):
            if name.startswith(".tmp."):
                continue
            if not name.endswith(".json"):
                raise ArchiveValidationError(
                    f"unexpected file in runs/{season}/{run_id}/bundles: {name!r}"
                )
            bid = name[: -len(".json")]
            _validate_bundle_id(bid)
            bundle_ids.append(bid)
        return tuple(bundle_ids)

    def has_release_binding(self, environment: str, release_id: str) -> bool:
        rel = release_binding_rel_path(environment, release_id)
        if not self._root.exists():
            return False
        with self._open_root_fd() as root_fd:
            return path_exists_nofollow(root_fd, rel)

    def read_release_binding_bytes(self, environment: str, release_id: str) -> bytes:
        rel = release_binding_rel_path(environment, release_id)
        with self._open_root_fd() as root_fd:
            try:
                return read_regular_file_bytes_nofollow(
                    root_fd,
                    rel,
                    max_bytes=self._limits.max_manifest_bytes,
                    chunk_size=self._limits.chunk_size_bytes,
                )
            except FileNotFoundError as err:
                raise ArchiveNotFoundError(
                    f"release binding not found for {environment}/{release_id}"
                ) from err

    def store_gzip_blob_once(
        self,
        source_chunks: Iterable[bytes],
        *,
        compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
    ) -> tuple[EncodedStreamStats, bool]:
        """Single-pass gzip-compress into tracked temp file and publish via os.link."""
        with self._open_root_fd(create=True) as root_fd:
            staging_fd = traverse_dir_fd(root_fd, ("blobs", ".staging"), create=True)
            try:
                with tracked_temp_file(
                    staging_fd, prefix="blob", tracker=self._temp_tracker
                ) as (tmp_fd, tmp_name, write_chunk):
                    stats = compress_gzip_stream(
                        source_chunks,
                        write_chunk,
                        limits=self._limits,
                        compresslevel=compresslevel,
                    )
                    os.fsync(tmp_fd)
                    dst_dir_fd = traverse_dir_fd(
                        root_fd,
                        ("blobs", "sha256", stats.stored_sha256[:2]),
                        create=True,
                    )
                    try:
                        try:
                            os.link(
                                tmp_name,
                                stats.stored_sha256,
                                src_dir_fd=staging_fd,
                                dst_dir_fd=dst_dir_fd,
                            )
                            fsync_dir_fd(dst_dir_fd)
                            created = True
                        except FileExistsError:
                            st = os.stat(
                                stats.stored_sha256,
                                dir_fd=dst_dir_fd,
                                follow_symlinks=False,
                            )
                            if stat.S_ISLNK(st.st_mode):
                                raise ArchivePathSafetyError(
                                    f"symlink refused at blob {stats.stored_sha256}"
                                ) from None
                            created = False
                    finally:
                        os.close(dst_dir_fd)
            finally:
                os.close(staging_fd)
        return stats, created

    def publish_scientific_identity_once(
        self, season: int, run_id: str, raw_bytes: bytes
    ) -> bool:
        rel = scientific_identity_rel_path(season, run_id)
        with self._open_root_fd(create=True) as root_fd:
            return atomic_link_publish_bytes(
                root_fd, rel, raw_bytes, tracker=self._temp_tracker
            )

    def publish_archive_manifest_once(self, bundle_id: str, raw_bytes: bytes) -> bool:
        rel = archive_manifest_rel_path(bundle_id)
        with self._open_root_fd(create=True) as root_fd:
            return atomic_link_publish_bytes(
                root_fd, rel, raw_bytes, tracker=self._temp_tracker
            )

    def publish_bundle_registration_once(
        self, season: int, run_id: str, bundle_id: str, raw_bytes: bytes
    ) -> bool:
        rel = bundle_registration_rel_path(season, run_id, bundle_id)
        with self._open_root_fd(create=True) as root_fd:
            return atomic_link_publish_bytes(
                root_fd, rel, raw_bytes, tracker=self._temp_tracker
            )

    def publish_release_binding_once(
        self, environment: str, release_id: str, raw_bytes: bytes
    ) -> bool:
        rel = release_binding_rel_path(environment, release_id)
        with self._open_root_fd(create=True) as root_fd:
            return atomic_link_publish_bytes(
                root_fd, rel, raw_bytes, tracker=self._temp_tracker
            )


class ReadOnlyArchiveStore:
    """Strict read-only capability adapter exposing only ArchiveStoreReader methods."""

    def __init__(
        self,
        inner: ArchiveStoreReader,
        *,
        scratch_dir: Path | None = None,
    ) -> None:
        self._inner = inner
        self._scratch_dir = Path(scratch_dir) if scratch_dir is not None else None

    @property
    def limits(self) -> ArchiveResourceLimits:
        return self._inner.limits

    @property
    def temp_tracker(self) -> TempStagingTracker:
        return self._inner.temp_tracker

    def has_blob(self, stored_sha256: str) -> bool:
        return self._inner.has_blob(stored_sha256)

    def stream_blob(self, stored_sha256: str) -> Iterator[bytes]:
        return self._inner.stream_blob(stored_sha256)

    def has_archive_manifest(self, bundle_id: str) -> bool:
        return self._inner.has_archive_manifest(bundle_id)

    def read_archive_manifest_bytes(self, bundle_id: str) -> bytes:
        return self._inner.read_archive_manifest_bytes(bundle_id)

    def has_scientific_identity(self, season: int, run_id: str) -> bool:
        return self._inner.has_scientific_identity(season, run_id)

    def read_scientific_identity_bytes(self, season: int, run_id: str) -> bytes:
        return self._inner.read_scientific_identity_bytes(season, run_id)

    def has_bundle_registration(self, season: int, run_id: str, bundle_id: str) -> bool:
        return self._inner.has_bundle_registration(season, run_id, bundle_id)

    def read_bundle_registration_bytes(
        self, season: int, run_id: str, bundle_id: str
    ) -> bytes:
        return self._inner.read_bundle_registration_bytes(season, run_id, bundle_id)

    def list_registered_bundle_ids(self, season: int, run_id: str) -> tuple[str, ...]:
        return self._inner.list_registered_bundle_ids(season, run_id)

    def has_release_binding(self, environment: str, release_id: str) -> bool:
        return self._inner.has_release_binding(environment, release_id)

    def read_release_binding_bytes(self, environment: str, release_id: str) -> bytes:
        return self._inner.read_release_binding_bytes(environment, release_id)

    @contextlib.contextmanager
    def open_scratch_file(
        self, *, prefix: str
    ) -> Iterator[tuple[int, Callable[[bytes], None]]]:
        if self._scratch_dir is not None:
            with open_private_scratch_file(
                prefix=prefix,
                tracker=self._inner.temp_tracker,
                scratch_dir=self._scratch_dir,
            ) as handle:
                yield handle
            return
        with self._inner.open_scratch_file(prefix=prefix) as handle:
            yield handle
