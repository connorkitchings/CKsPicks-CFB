"""Race-resistant dir_fd/O_NOFOLLOW filesystem primitives and tracked temp staging."""

from __future__ import annotations

import contextlib
import errno
import os
import re
import stat
import threading
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from cks_picks_cfb.season.archive.errors import (
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
)

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SYMLINK_ERRNOS: frozenset[int] = frozenset(
    code
    for code in (
        errno.ELOOP,
        getattr(errno, "EMLINK", -1),
        getattr(errno, "EFTYPE", -1),
    )
    if code > 0
)


def validate_relative_posix_path(rel_path: str) -> tuple[str, ...]:
    """Validate a strict relative POSIX path and return its non-empty path segments.

    Rejects empty paths, NUL bytes, backslashes, leading or trailing slashes,
    Windows drive prefixes, empty segments, ``.``, and ``..``.
    """
    if not isinstance(rel_path, str) or not rel_path:
        raise ArchivePathSafetyError("relative path must be a non-empty string")
    if "\x00" in rel_path:
        raise ArchivePathSafetyError("relative path contains NUL byte")
    if "\\" in rel_path:
        raise ArchivePathSafetyError(f"relative path contains backslash: {rel_path!r}")
    if rel_path.startswith("/") or rel_path.endswith("/"):
        raise ArchivePathSafetyError(
            f"relative path must not start or end with '/': {rel_path!r}"
        )
    if _WINDOWS_DRIVE_RE.match(rel_path):
        raise ArchivePathSafetyError(
            f"relative path must not contain a drive prefix: {rel_path!r}"
        )
    segments = tuple(rel_path.split("/"))
    for segment in segments:
        if not segment:
            raise ArchivePathSafetyError(
                f"relative path contains empty segment: {rel_path!r}"
            )
        if segment in {".", ".."}:
            raise ArchivePathSafetyError(
                f"relative path contains forbidden traversal segment {segment!r}: {rel_path!r}"
            )
        if ":" in segment:
            raise ArchivePathSafetyError(
                f"relative path segment contains forbidden ':': {rel_path!r}"
            )
    return segments


class TempStagingTracker:
    """Thread-safe byte counter enforcing max_temp_staging_bytes across active temp files."""

    def __init__(self, max_bytes: int) -> None:
        if (
            not isinstance(max_bytes, int)
            or isinstance(max_bytes, bool)
            or max_bytes <= 0
        ):
            raise ArchiveResourceLimitError(
                "max_temp_staging_bytes must be a positive integer"
            )
        self._max_bytes = max_bytes
        self._active_bytes = 0
        self._peak_bytes = 0
        self._lock = threading.Lock()

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def active_bytes(self) -> int:
        with self._lock:
            return self._active_bytes

    @property
    def peak_bytes(self) -> int:
        with self._lock:
            return self._peak_bytes

    def reserve(self, num_bytes: int) -> None:
        if num_bytes < 0:
            raise ArchiveResourceLimitError("cannot reserve negative staging bytes")
        if num_bytes == 0:
            return
        with self._lock:
            candidate = self._active_bytes + num_bytes
            if candidate > self._max_bytes:
                raise ArchiveResourceLimitError(
                    f"temporary staging byte budget exceeded: "
                    f"{candidate} > max_temp_staging_bytes={self._max_bytes}"
                )
            self._active_bytes = candidate
            if candidate > self._peak_bytes:
                self._peak_bytes = candidate

    def release(self, num_bytes: int) -> None:
        if num_bytes <= 0:
            return
        with self._lock:
            self._active_bytes = max(0, self._active_bytes - num_bytes)


@dataclass(frozen=True, slots=True)
class FileStatSnapshot:
    """Immutable snapshot of open-file identity for concurrent-mutation detection."""

    dev: int
    ino: int
    size: int
    mtime_ns: int

    @classmethod
    def from_stat(cls, st: os.stat_result) -> FileStatSnapshot:
        return cls(
            dev=st.st_dev,
            ino=st.st_ino,
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
        )


def fsync_dir_fd(dir_fd: int) -> None:
    """Flush directory entry metadata to disk where supported by the OS/filesystem."""
    try:
        os.fsync(dir_fd)
    except OSError as err:
        if err.errno not in {errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EROFS}:
            raise


def _translate_open_error(err: OSError, label: str) -> Exception:
    if err.errno in _SYMLINK_ERRNOS:
        return ArchivePathSafetyError(f"symlink refused at {label}")
    if err.errno == errno.ENOTDIR:
        return ArchivePathSafetyError(f"expected directory at {label}")
    return err


def open_nofollow_dir(path: Path) -> int:
    """Open an existing directory without following a leaf symlink."""
    if not isinstance(path, Path):
        path = Path(path)
    raw = str(path)
    if "\x00" in raw:
        raise ArchivePathSafetyError("directory path contains NUL byte")
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(raw, flags)
    except FileNotFoundError:
        raise
    except OSError as err:
        with contextlib.suppress(OSError):
            lst = os.lstat(raw)
            if stat.S_ISLNK(lst.st_mode):
                raise ArchivePathSafetyError(f"symlink refused at {raw}") from err
            if not stat.S_ISDIR(lst.st_mode):
                raise ArchivePathSafetyError(f"not a directory: {raw}") from err
        translated = _translate_open_error(err, raw)
        if isinstance(translated, ArchivePathSafetyError):
            raise translated from err
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ArchivePathSafetyError(f"not a regular directory: {raw}")
        return fd
    except BaseException:
        os.close(fd)
        raise


def ensure_root_dir_nofollow(path: Path) -> int:
    """Ensure root directory exists without following a leaf symlink, returning its dir_fd."""
    if not isinstance(path, Path):
        path = Path(path)
    raw = str(path)
    if "\x00" in raw:
        raise ArchivePathSafetyError("directory path contains NUL byte")
    try:
        lst = os.lstat(raw)
        if stat.S_ISLNK(lst.st_mode):
            raise ArchivePathSafetyError(f"symlink refused at root directory {raw}")
        if not stat.S_ISDIR(lst.st_mode):
            raise ArchivePathSafetyError(
                f"root path exists and is not a directory: {raw}"
            )
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        parent_fd = open_nofollow_dir(path.parent)
        try:
            with contextlib.suppress(FileExistsError):
                os.mkdir(path.name, 0o755, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
    return open_nofollow_dir(path)


def traverse_dir_fd(
    root_fd: int,
    segments: Sequence[str],
    *,
    create: bool = False,
) -> int:
    """Walk intermediate directory segments step-by-step via dir_fd + O_NOFOLLOW.

    Always returns a newly allocated file descriptor owned by the caller (never root_fd).
    """
    current_fd = os.dup(root_fd)
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_DIRECTORY", 0)
    try:
        for segment in segments:
            validate_relative_posix_path(segment)
            if create:
                try:
                    os.mkdir(segment, 0o755, dir_fd=current_fd)
                except FileExistsError:
                    pass
            try:
                next_fd = os.open(segment, flags, dir_fd=current_fd)
            except FileNotFoundError:
                raise
            except OSError as err:
                with contextlib.suppress(OSError):
                    lst = os.stat(segment, dir_fd=current_fd, follow_symlinks=False)
                    if stat.S_ISLNK(lst.st_mode):
                        raise ArchivePathSafetyError(
                            f"symlink refused at intermediate directory {segment!r}"
                        ) from err
                    if not stat.S_ISDIR(lst.st_mode):
                        raise ArchivePathSafetyError(
                            f"intermediate path {segment!r} is not a directory"
                        ) from err
                translated = _translate_open_error(err, segment)
                if isinstance(translated, ArchivePathSafetyError):
                    raise translated from err
                raise
            try:
                st = os.fstat(next_fd)
                if not stat.S_ISDIR(st.st_mode):
                    os.close(next_fd)
                    raise ArchivePathSafetyError(
                        f"intermediate path {segment!r} is not a directory"
                    )
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(next_fd)
                raise
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(current_fd)
        raise


def inspect_directory_entries(dir_fd: int) -> tuple[set[str], set[str]]:
    """Return (regular_files, subdirectories) in dir_fd, refusing symlinks or special files."""
    dup_fd = os.dup(dir_fd)
    regular_files: set[str] = set()
    subdirectories: set[str] = set()
    try:
        with os.scandir(dup_fd) as it:
            for entry in it:
                st = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(st.st_mode):
                    raise ArchivePathSafetyError(
                        f"symlink refused in directory scan: {entry.name!r}"
                    )
                if stat.S_ISREG(st.st_mode):
                    regular_files.add(entry.name)
                elif stat.S_ISDIR(st.st_mode):
                    subdirectories.add(entry.name)
                else:
                    raise ArchivePathSafetyError(
                        f"non-regular special file refused in directory scan: {entry.name!r}"
                    )
    finally:
        with contextlib.suppress(OSError):
            os.close(dup_fd)
    return regular_files, subdirectories


def open_regular_file_nofollow(
    parent_dir_fd: int, filename: str
) -> tuple[int, FileStatSnapshot]:
    """Open a regular file inside parent_dir_fd with O_NOFOLLOW and snapshot fstat."""
    segs = validate_relative_posix_path(filename)
    if len(segs) != 1:
        raise ArchivePathSafetyError(f"expected single filename, got {filename!r}")
    try:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_dir_fd)
    except FileNotFoundError:
        raise
    except OSError as err:
        translated = _translate_open_error(err, filename)
        if isinstance(translated, ArchivePathSafetyError):
            raise translated from err
        try:
            lst = os.stat(filename, dir_fd=parent_dir_fd, follow_symlinks=False)
            if stat.S_ISLNK(lst.st_mode):
                raise ArchivePathSafetyError(
                    f"symlink refused at file {filename!r}"
                ) from err
        except OSError:
            pass
        raise
    try:
        st = os.fstat(fd)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise ArchivePathSafetyError(f"not a regular file: {filename!r}")
        return fd, FileStatSnapshot.from_stat(st)
    except BaseException:
        os.close(fd)
        raise


def assert_file_stat_unchanged(
    fd: int,
    before: FileStatSnapshot,
    *,
    bytes_read: int | None = None,
    label: str = "file",
) -> None:
    """Assert open file descriptor was not replaced, truncated, or mutated mid-stream."""
    after = FileStatSnapshot.from_stat(os.fstat(fd))
    if after != before:
        raise ArchivePathSafetyError(
            f"concurrent file modification detected while reading {label}"
        )
    if bytes_read is not None and bytes_read != before.size:
        raise ArchivePathSafetyError(
            f"short or inconsistent read on {label}: read {bytes_read} != size {before.size}"
        )


def stream_regular_file_nofollow(
    root_fd: int,
    rel_path: str,
    *,
    chunk_size: int,
    max_bytes: int,
) -> Iterator[bytes]:
    """Stream chunks of a regular file via dir_fd + O_NOFOLLOW with fstat stability checks."""
    segments = validate_relative_posix_path(rel_path)
    parent_fd = traverse_dir_fd(root_fd, segments[:-1], create=False)
    fd: int | None = None
    try:
        fd, snapshot = open_regular_file_nofollow(parent_fd, segments[-1])
        if snapshot.size > max_bytes:
            raise ArchiveResourceLimitError(
                f"{rel_path!r} size {snapshot.size} exceeds limit {max_bytes} bytes"
            )
        total_read = 0
        while True:
            chunk = os.read(fd, chunk_size)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                raise ArchiveResourceLimitError(
                    f"{rel_path!r} read exceeded limit {max_bytes} bytes"
                )
            yield chunk
        assert_file_stat_unchanged(fd, snapshot, bytes_read=total_read, label=rel_path)
    finally:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            os.close(parent_fd)


def read_regular_file_bytes_nofollow(
    root_fd: int,
    rel_path: str,
    *,
    max_bytes: int,
    chunk_size: int = 1_048_576,
) -> bytes:
    """Read bounded bytes of a regular file via dir_fd + O_NOFOLLOW."""
    chunks = list(
        stream_regular_file_nofollow(
            root_fd, rel_path, chunk_size=chunk_size, max_bytes=max_bytes
        )
    )
    return b"".join(chunks)


def path_exists_nofollow(root_fd: int, rel_path: str) -> bool:
    """Check whether a regular file exists at rel_path under root_fd without following symlinks."""
    segments = validate_relative_posix_path(rel_path)
    try:
        parent_fd = traverse_dir_fd(root_fd, segments[:-1], create=False)
    except FileNotFoundError:
        return False
    try:
        st = os.stat(segments[-1], dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISLNK(st.st_mode):
            raise ArchivePathSafetyError(f"symlink refused at {rel_path!r}")
        return stat.S_ISREG(st.st_mode)
    except FileNotFoundError:
        return False
    finally:
        os.close(parent_fd)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    offset = 0
    total = len(view)
    while offset < total:
        written = os.write(fd, view[offset:])
        if written <= 0:
            raise OSError(errno.EIO, "short write to temporary file")
        offset += written


def atomic_link_publish_stream(
    root_fd: int,
    rel_path: str,
    writer_fn: Callable[[Callable[[bytes], None]], None],
    *,
    tracker: TempStagingTracker,
) -> bool:
    """Write stream to a tracked temp file and publish write-once via os.link.

    Returns ``True`` if newly published, ``False`` if the destination already existed
    (``FileExistsError`` from ``os.link``). Never overwrites existing files and always
    unlinks the temp file and releases tracked staging budget in ``finally``.
    """
    segments = validate_relative_posix_path(rel_path)
    filename = segments[-1]
    parent_fd = traverse_dir_fd(root_fd, segments[:-1], create=True)
    tmp_name = f".tmp.{filename}.{os.getpid()}.{uuid.uuid4().hex}"
    tmp_fd: int | None = None
    reserved = 0
    tmp_created = False
    try:
        open_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        tmp_fd = os.open(tmp_name, open_flags, 0o644, dir_fd=parent_fd)
        tmp_created = True

        def write_chunk(chunk: bytes) -> None:
            nonlocal reserved
            if not chunk:
                return
            tracker.reserve(len(chunk))
            reserved += len(chunk)
            assert tmp_fd is not None
            _write_all(tmp_fd, chunk)

        writer_fn(write_chunk)
        os.fsync(tmp_fd)
        os.close(tmp_fd)
        tmp_fd = None

        try:
            os.link(
                tmp_name,
                filename,
                src_dir_fd=parent_fd,
                dst_dir_fd=parent_fd,
            )
        except FileExistsError:
            st = os.stat(filename, dir_fd=parent_fd, follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                raise ArchivePathSafetyError(
                    f"symlink refused at existing destination {rel_path!r}"
                ) from None
            return False

        os.unlink(tmp_name, dir_fd=parent_fd)
        tmp_created = False
        tracker.release(reserved)
        reserved = 0
        fsync_dir_fd(parent_fd)
        return True
    finally:
        if tmp_fd is not None:
            with contextlib.suppress(OSError):
                os.close(tmp_fd)
        if tmp_created:
            with contextlib.suppress(FileNotFoundError, OSError):
                os.unlink(tmp_name, dir_fd=parent_fd)
        if reserved > 0:
            tracker.release(reserved)
        with contextlib.suppress(OSError):
            os.close(parent_fd)


def atomic_link_publish_bytes(
    root_fd: int,
    rel_path: str,
    raw_bytes: bytes,
    *,
    tracker: TempStagingTracker,
) -> bool:
    """Publish fixed in-memory bytes write-once via os.link."""
    return atomic_link_publish_stream(
        root_fd,
        rel_path,
        lambda write_chunk: write_chunk(raw_bytes),
        tracker=tracker,
    )


@contextlib.contextmanager
def tracked_temp_file(
    dir_fd: int,
    *,
    prefix: str,
    tracker: TempStagingTracker,
) -> Iterator[tuple[int, str, Callable[[bytes], None]]]:
    """Context manager creating a dir_fd-scoped temporary file with tracked byte budget.

    Guarantees file descriptor closure, temp-file unlinking, and staging budget release.
    """
    tmp_name = f".tmp.{prefix}.{os.getpid()}.{uuid.uuid4().hex}"
    tmp_fd: int | None = None
    reserved = 0
    created = False
    try:
        tmp_fd = os.open(
            tmp_name,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=dir_fd,
        )
        created = True

        def write_chunk(chunk: bytes) -> None:
            nonlocal reserved
            if not chunk:
                return
            tracker.reserve(len(chunk))
            reserved += len(chunk)
            assert tmp_fd is not None
            _write_all(tmp_fd, chunk)

        yield tmp_fd, tmp_name, write_chunk
    finally:
        if tmp_fd is not None:
            with contextlib.suppress(OSError):
                os.close(tmp_fd)
        if created:
            with contextlib.suppress(FileNotFoundError, OSError):
                os.unlink(tmp_name, dir_fd=dir_fd)
        if reserved > 0:
            tracker.release(reserved)
