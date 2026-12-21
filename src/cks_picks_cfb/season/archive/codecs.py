"""Deterministic gzip encoding and bounded streaming decompression with runtime zlib metadata."""

from __future__ import annotations

import gzip
import hashlib
import platform
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from cks_picks_cfb.season.archive.contracts import (
    ArchiveResourceLimits,
    CodecMetadata,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveCodecError,
    ArchiveIntegrityError,
    ArchiveResourceLimitError,
    UnsupportedCodecError,
)

GZIP_ENCODING = "gzip"
DEFAULT_GZIP_COMPRESSLEVEL = 6


@dataclass(frozen=True, slots=True)
class EncodedStreamStats:
    """Digests, byte lengths, and codec metadata emitted by streaming compression."""

    raw_sha256: str
    raw_size_bytes: int
    stored_sha256: str
    stored_size_bytes: int
    codec: CodecMetadata


@dataclass(frozen=True, slots=True)
class DecodedStreamStats:
    """Digests and byte lengths observed during bounded streaming decompression."""

    raw_sha256: str
    raw_size_bytes: int
    stored_sha256: str
    stored_size_bytes: int


def build_gzip_codec_metadata(
    compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
) -> CodecMetadata:
    """Construct CodecMetadata recording deterministic gzip parameters and runtime zlib version."""
    if (
        not isinstance(compresslevel, int)
        or isinstance(compresslevel, bool)
        or not (1 <= compresslevel <= 9)
    ):
        raise UnsupportedCodecError(
            f"gzip compresslevel must be an integer in 1..9, got {compresslevel!r}"
        )
    zlib_ver = str(getattr(zlib, "ZLIB_VERSION", "unknown"))
    zlib_runtime_ver = str(getattr(zlib, "ZLIB_RUNTIME_VERSION", zlib_ver))
    return CodecMetadata(
        encoding=GZIP_ENCODING,
        codec_params={"compresslevel": compresslevel, "mtime": 0},
        codec_implementation={
            "python_version": platform.python_version(),
            "zlib_version": zlib_ver,
            "zlib_runtime_version": zlib_runtime_ver,
        },
    )


def validate_supported_codec(codec: CodecMetadata) -> None:
    """Fail closed on unsupported storage encodings or invalid codec parameters."""
    if codec.encoding != GZIP_ENCODING:
        raise UnsupportedCodecError(
            f"unsupported archive codec encoding: {codec.encoding!r}"
        )
    params = codec.codec_params
    if "compresslevel" in params:
        lvl = params["compresslevel"]
        if isinstance(lvl, bool) or not isinstance(lvl, int) or not (1 <= lvl <= 9):
            raise UnsupportedCodecError(
                f"invalid gzip compresslevel in codec_params: {lvl!r}"
            )
    if "mtime" in params:
        mtime = params["mtime"]
        if isinstance(mtime, bool) or not isinstance(mtime, int) or mtime < 0:
            raise UnsupportedCodecError(
                f"invalid gzip mtime in codec_params: {mtime!r}"
            )


class _HashingCompressedSink:
    """File-like write sink hashing compressed bytes and enforcing compressed-size budget."""

    def __init__(
        self,
        write_chunk: Callable[[bytes], None],
        *,
        max_compressed_bytes: int,
    ) -> None:
        self._write_chunk = write_chunk
        self._max_compressed_bytes = max_compressed_bytes
        self.hasher = hashlib.sha256()
        self.size_bytes = 0

    def write(self, data: bytes | bytearray | memoryview) -> int:
        raw = bytes(data)
        if not raw:
            return 0
        self.size_bytes += len(raw)
        if self.size_bytes > self._max_compressed_bytes:
            raise ArchiveResourceLimitError(
                f"compressed artifact size {self.size_bytes} exceeds "
                f"max_compressed_artifact_bytes={self._max_compressed_bytes}"
            )
        self.hasher.update(raw)
        self._write_chunk(raw)
        return len(raw)

    def flush(self) -> None:
        return None


def compress_gzip_stream(
    source_chunks: Iterable[bytes],
    write_compressed_chunk: Callable[[bytes], None],
    *,
    limits: ArchiveResourceLimits,
    compresslevel: int = DEFAULT_GZIP_COMPRESSLEVEL,
) -> EncodedStreamStats:
    """Deterministically gzip-compress a chunked stream in one pass with mtime=0."""
    codec_meta = build_gzip_codec_metadata(compresslevel=compresslevel)
    sink = _HashingCompressedSink(
        write_compressed_chunk,
        max_compressed_bytes=limits.max_compressed_artifact_bytes,
    )
    raw_hasher = hashlib.sha256()
    raw_size = 0
    with gzip.GzipFile(
        filename="",
        mode="wb",
        compresslevel=compresslevel,
        fileobj=sink,
        mtime=0,
    ) as gz:
        for chunk in source_chunks:
            if not chunk:
                continue
            raw_size += len(chunk)
            if raw_size > limits.max_single_artifact_raw_bytes:
                raise ArchiveResourceLimitError(
                    f"uncompressed artifact size {raw_size} exceeds "
                    f"max_single_artifact_raw_bytes={limits.max_single_artifact_raw_bytes}"
                )
            raw_hasher.update(chunk)
            gz.write(chunk)

    return EncodedStreamStats(
        raw_sha256=raw_hasher.hexdigest(),
        raw_size_bytes=raw_size,
        stored_sha256=sink.hasher.hexdigest(),
        stored_size_bytes=sink.size_bytes,
        codec=codec_meta,
    )


def decompress_stream(
    compressed_chunks: Iterable[bytes],
    on_decompressed_chunk: Callable[[bytes], None],
    *,
    codec: CodecMetadata,
    limits: ArchiveResourceLimits,
    max_raw_bytes: int | None = None,
    expected_stored_sha256: str | None = None,
    expected_stored_size_bytes: int | None = None,
    expected_raw_sha256: str | None = None,
    expected_raw_size_bytes: int | None = None,
    label: str = "artifact",
) -> DecodedStreamStats:
    """Bounded streaming decompression enforcing compressed, raw, ratio, framing, and hash rules."""
    it = iter(compressed_chunks)
    try:
        validate_supported_codec(codec)
        effective_max_raw = limits.max_single_artifact_raw_bytes
        if max_raw_bytes is not None:
            effective_max_raw = min(effective_max_raw, max_raw_bytes)

        stored_hasher = hashlib.sha256()
        raw_hasher = hashlib.sha256()
        stored_size = 0
        raw_size = 0
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        saw_input = False

        def _emit_decompressed(out: bytes) -> None:
            nonlocal raw_size
            if not out:
                return
            raw_size += len(out)
            if raw_size > effective_max_raw:
                raise ArchiveResourceLimitError(
                    f"{label}: decompressed output {raw_size} exceeds budget {effective_max_raw} bytes"
                )
            if (
                raw_size > limits.compression_ratio_floor_bytes
                and stored_size > 0
                and (raw_size / stored_size) > limits.max_compression_ratio
            ):
                raise ArchiveResourceLimitError(
                    f"{label}: decompression ratio {raw_size / stored_size:.2f} exceeds "
                    f"max_compression_ratio={limits.max_compression_ratio}"
                )
            raw_hasher.update(out)
            on_decompressed_chunk(out)

        for chunk in it:
            if not chunk:
                continue
            saw_input = True
            if decompressor.eof:
                raise ArchiveCodecError(
                    f"{label}: unexpected trailing bytes after gzip stream end"
                )
            stored_size += len(chunk)
            if stored_size > limits.max_compressed_artifact_bytes:
                raise ArchiveResourceLimitError(
                    f"{label}: compressed input {stored_size} exceeds "
                    f"max_compressed_artifact_bytes={limits.max_compressed_artifact_bytes}"
                )
            if (
                expected_stored_size_bytes is not None
                and stored_size > expected_stored_size_bytes
            ):
                raise ArchiveIntegrityError(
                    f"{label}: stored blob length exceeds declared {expected_stored_size_bytes} bytes"
                )
            stored_hasher.update(chunk)

            pending: bytes = chunk
            while pending:
                step_budget = min(
                    limits.chunk_size_bytes,
                    max(1, effective_max_raw - raw_size + 1),
                )
                try:
                    out = decompressor.decompress(pending, step_budget)
                except zlib.error as err:
                    raise ArchiveCodecError(
                        f"{label}: corrupted gzip stream ({err})"
                    ) from err
                if out:
                    _emit_decompressed(out)
                if decompressor.eof:
                    if decompressor.unused_data:
                        raise ArchiveCodecError(
                            f"{label}: unexpected trailing bytes after gzip trailer"
                        )
                    break
                pending = decompressor.unconsumed_tail

        if not saw_input or not decompressor.eof:
            raise ArchiveCodecError(
                f"{label}: truncated gzip stream (EOF reached before gzip trailer)"
            )
        try:
            flushed = decompressor.flush()
        except zlib.error as err:
            raise ArchiveCodecError(f"{label}: gzip flush failed ({err})") from err
        if flushed:
            _emit_decompressed(flushed)

        stored_sha = stored_hasher.hexdigest()
        raw_sha = raw_hasher.hexdigest()

        if (
            expected_stored_size_bytes is not None
            and stored_size != expected_stored_size_bytes
        ):
            raise ArchiveIntegrityError(
                f"{label}: stored size {stored_size} != expected {expected_stored_size_bytes}"
            )
        if expected_stored_sha256 is not None and stored_sha != expected_stored_sha256:
            raise ArchiveIntegrityError(
                f"{label}: stored sha256 {stored_sha} != expected {expected_stored_sha256}"
            )
        if expected_raw_size_bytes is not None and raw_size != expected_raw_size_bytes:
            raise ArchiveIntegrityError(
                f"{label}: decompressed size {raw_size} != expected {expected_raw_size_bytes}"
            )
        if expected_raw_sha256 is not None and raw_sha != expected_raw_sha256:
            raise ArchiveIntegrityError(
                f"{label}: decompressed sha256 {raw_sha} != expected {expected_raw_sha256}"
            )

        return DecodedStreamStats(
            raw_sha256=raw_sha,
            raw_size_bytes=raw_size,
            stored_sha256=stored_sha,
            stored_size_bytes=stored_size,
        )
    finally:
        close_fn = getattr(it, "close", None)
        if callable(close_fn):
            close_fn()
