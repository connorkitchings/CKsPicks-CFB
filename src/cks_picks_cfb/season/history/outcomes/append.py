"""Append of exactly the approved objects to the R2 game-history ledger.

:data:`APPROVED` is the completed owner-approved (G4b) append of seven objects. Later
appends bind a built and reviewed increment (:func:`binding_from_increment`).

``LedgerWriter.commit`` and ``recover`` are not used: they write probe objects. Every
PUT here targets one of the approved keys, either as a create-only write or as the
Bucket Lock confirmation of an object just verified to exist. The live ledger must
equal the original ledger plus an exact byte-identical prefix of the approved write
list; anything else stops. Nothing is ever abandoned.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cks_picks_cfb.season.archive.r2_store import (
    GAME_HISTORY_ARCHIVE_PREFIX,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.history.events import HistoryEvent, sha256_hex
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH, finalize_once
from cks_picks_cfb.season.history.increment import Increment, require_ready
from cks_picks_cfb.season.history.ledger import (
    LedgerEntry,
    LedgerReader,
    LedgerReport,
)
from cks_picks_cfb.season.history.replay import LedgerState
from cks_picks_cfb.season.history.segments import parse_segment


class AppendStoppedError(Exception):
    """A gate failed. The message holds keys, counts and digests only."""


@dataclass(frozen=True, slots=True)
class ApprovedObject:
    key: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Binding:
    """Exactly what the owner approved."""

    objects: tuple[ApprovedObject, ...]  # in write order
    original_seq: int
    original_head: str
    original_bytes: int
    original_objects: int
    new_seq: int
    new_head: str
    total_bytes: int
    events_by_type: tuple[tuple[str, int], ...]
    events_sha256: str
    total_events: int
    content_hash: str
    events_by_type_and_family: tuple[tuple[str, int], ...]
    grades_by_grading_version: tuple[tuple[str, int], ...]


def _segment(digest: str, size: int) -> ApprovedObject:
    return ApprovedObject(f"ledger/segments/sha256/{digest}", size, digest)


def _control(name: str, size: int, digest: str) -> ApprovedObject:
    return ApprovedObject(f"ledger/manifests/{name}", size, digest)


APPROVED = Binding(
    objects=(
        _segment(
            "a2cd33e4440939e508faedf4572392e2120f3d4db9fb7ed73c380dce9a217f22",
            1_982_917,
        ),
        _control(
            "00000007.json",
            263,
            "097080fa5643f9a5b674c66d84d8acf2313cced595f10e370720cecc0cd4f1a4",
        ),
        _control(
            "00000007.final.json",
            151,
            "c00360c5301f151ff18ac3677cf90bc2b2cec39d9bc5a64ef6763ddcc6794861",
        ),
        _segment(
            "7aa1aec81c1dc7be312e52c03adee9310ef0dc716ecd897580677aa0297d90d6",
            4_193_834,
        ),
        _segment(
            "6125e9a2018916e091c2ef5dbc4d332aa51e1331c39b4c9fdd742692bdc65ebf",
            4_120_336,
        ),
        _control(
            "00000008.json",
            369,
            "b2b88fd93081f84f440e5beac7fa773532313c076abab6c21013c7e21aa41dac",
        ),
        _control(
            "00000008.final.json",
            151,
            "e207b3045e70e158319748b7988d0c0505597b4b757a8f0ab89872ed8de453d4",
        ),
    ),
    original_seq=6,
    original_head="7e4966543e25287c9f026724d2c36431dc1dac31de257284914a06ddcba29861",
    original_bytes=64_504_174,
    original_objects=32,
    new_seq=8,
    new_head="b2b88fd93081f84f440e5beac7fa773532313c076abab6c21013c7e21aa41dac",
    total_bytes=74_802_195,
    events_by_type=(("grade_recorded", 8862), ("result_recorded", 2386)),
    events_sha256="a4a96ecb9cffb337cf1a25c8c78cc9ae2ab37476e58fe08632361680dd1737f7",
    total_events=102_815,
    content_hash="a2974a96cca7bc93fe721b405c076164fca4b51d48f3c0778fe475ef0e0bb47c",
    events_by_type_and_family=(
        ("grade_recorded/legacy", 6234),
        ("grade_recorded/release", 2628),
        ("result_recorded/lake", 934),
        ("result_recorded/legacy", 1123),
        ("result_recorded/release", 329),
    ),
    grades_by_grading_version=(
        ("frozen_line_v2", 2085),
        ("legacy_v1", 1328),
        ("model_side_best_quote_v1", 1189),
        ("model_side_best_quote_v2", 110),
        ("model_side_best_quote_v2:cfbd_retrospective", 24),
        ("model_side_best_quote_v2:retained_prekickoff", 2604),
        ("v1", 1522),
    ),
)


def binding_from_increment(increment: Increment) -> Binding:
    """The append binding of a built and reviewed increment; anything less refuses."""
    ready = require_ready(increment)

    def counts(name: str) -> tuple[tuple[str, int], ...]:
        return tuple(sorted(ready.distinctions[name].items()))

    return Binding(
        objects=tuple(
            ApprovedObject(o["key"], o["size"], o["sha256"]) for o in ready.objects
        ),
        original_seq=ready.base_seq,
        original_head=ready.base_head,
        original_bytes=ready.base_bytes,
        original_objects=len(ready.base_objects),
        new_seq=ready.head_seq,
        new_head=ready.head_sha256,
        total_bytes=ready.total_bytes,
        events_by_type=tuple(sorted(ready.added_by_type.items())),
        events_sha256=ready.events_sha256,
        total_events=ready.events,
        content_hash=ready.content_hash,
        events_by_type_and_family=counts("events_by_type_and_family"),
        grades_by_grading_version=counts("grades_by_grading_version"),
    )


class DictStore:
    """Read-only ledger transport over bytes already in memory."""

    config = SimpleNamespace(mode="game_history", prefix=GAME_HISTORY_ARCHIVE_PREFIX)

    def __init__(self, objects: Mapping[str, bytes]) -> None:
        self.objects = objects

    def list_objects_under_rel_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return sorted(
            (k, len(v)) for k, v in self.objects.items() if k.startswith(prefix + "/")
        )

    def read_raw_object(self, rel_path: str, *, max_bytes: int) -> bytes:
        data = self.objects[rel_path]
        if len(data) > max_bytes:
            raise AppendStoppedError(f"oversized object {rel_path}")
        return data


def load_dir(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` by relative key, without the pre-existing probe."""
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    return {k: p.read_bytes() for k, p in files.items() if k != PROBE_REL_PATH}


def verify_chain(objects: Mapping[str, bytes]) -> tuple[LedgerState, LedgerReport]:
    """Verify from genesis and replay; any leftover or unexplained object stops."""
    if stray := sorted(k for k in objects if not k.startswith("ledger/")):
        raise AppendStoppedError(f"files outside ledger/: {stray}")
    state = LedgerState()

    def consume(entry: LedgerEntry) -> None:
        state.apply_all(
            HistoryEvent.from_dict(
                {k: v for k, v in e.items() if k != "ledger_position"}
            )
            for e in entry.events
        )

    report = LedgerReader(DictStore(objects)).load(consume=consume)
    if any(
        (
            report.uncommitted,
            report.abandoned,
            report.orphan_segments,
            report.stranded_finals,
            report.unexpected_keys,
        )
    ) or report.ledger_bytes != sum(map(len, objects.values())):
        raise AppendStoppedError(
            "ledger holds unexpected, uncommitted or unreferenced objects"
        )
    return state, report


def verify_original(binding: Binding, original: Mapping[str, bytes]) -> None:
    _, report = verify_chain(original)
    if (
        report.head_seq,
        report.head_sha256,
        report.ledger_bytes,
        len(original),
    ) != (
        binding.original_seq,
        binding.original_head,
        binding.original_bytes,
        binding.original_objects,
    ):
        raise AppendStoppedError("original ledger head, size or object count differs")


def verify_append(
    binding: Binding, original: Mapping[str, bytes], bundle: Mapping[str, bytes]
) -> None:
    """``bundle`` is exactly the approved objects and extends ``original`` as approved."""
    if set(bundle) != {o.key for o in binding.objects}:
        raise AppendStoppedError("bundle keys differ from the approved keys")
    for obj in binding.objects:
        data = bundle[obj.key]
        if (len(data), sha256_hex(data)) != (obj.size, obj.sha256):
            raise AppendStoppedError(f"bundle object differs: {obj.key}")
    if set(original) & set(bundle):
        raise AppendStoppedError("original ledger already holds an approved key")
    verify_original(binding, original)
    state, report = verify_chain({**original, **bundle})
    if (
        report.head_seq,
        report.head_sha256,
        report.ledger_bytes,
        state.event_count,
    ) != (
        binding.new_seq,
        binding.new_head,
        binding.total_bytes,
        binding.total_events,
    ):
        raise AppendStoppedError("appended head, size or event total differs")
    stream = b"".join(bundle[o.key] for o in binding.objects if "/segments/" in o.key)
    counts = Counter(e.event_type for e in parse_segment(stream))
    if (
        sha256_hex(stream) != binding.events_sha256
        or tuple(sorted(counts.items())) != binding.events_by_type
    ):
        raise AppendStoppedError(
            "appended event stream differs from the approved stream"
        )


def _listing(reader: R2ArchiveStoreReader) -> dict[str, int]:
    """Live ledger keys and sizes, without the one pre-existing probe object."""
    return {
        key: size
        for key, size in reader.list_objects_under_rel_prefix("ledger")
        if key != PROBE_REL_PATH
    }


def _sizes(binding: Binding, original: Mapping[str, bytes], k: int) -> dict[str, int]:
    return {key: len(data) for key, data in original.items()} | {
        o.key: o.size for o in binding.objects[:k]
    }


def _require_listing(
    reader: R2ArchiveStoreReader,
    binding: Binding,
    original: Mapping[str, bytes],
    k: int,
) -> None:
    live, expected = _listing(reader), _sizes(binding, original, k)
    if live != expected:
        differing = sorted(
            key
            for key in live.keys() | expected.keys()
            if live.get(key) != expected.get(key)
        )
        raise AppendStoppedError(
            f"unexpected ledger state after {k} of {len(binding.objects)}: {differing}"
        )


def _read(reader: R2ArchiveStoreReader, key: str, data: bytes) -> bytes:
    live = reader.read_raw_object(key, max_bytes=len(data))
    if live != data:
        raise AppendStoppedError(f"divergent content at {key}")
    return live


class _RecordingWriter:
    """``finalize_once`` discards the put outcome; keep it."""

    def __init__(self, writer: R2ArchiveStoreWriter) -> None:
        self._writer = writer
        self.outcome: str | None = None

    def put_raw_object_once(self, *args: Any) -> str:
        self.outcome = self._writer.put_raw_object_once(*args)
        return self.outcome


def _create(
    writer: R2ArchiveStoreWriter,
    reader: R2ArchiveStoreReader,
    obj: ApprovedObject,
    data: bytes,
) -> str | None:
    if obj.key.endswith(".final.json"):
        recording = _RecordingWriter(writer)
        seq = int(obj.key.rsplit("/", 1)[1].split(".", 1)[0])
        finalize_once(recording, reader, seq, data)  # type: ignore[arg-type]
        return recording.outcome
    content_type = (
        "application/x-ndjson" if "/segments/" in obj.key else "application/json"
    )
    return writer.put_raw_object_once(obj.key, data, obj.sha256, content_type)


def append_approved(
    binding: Binding,
    reader: R2ArchiveStoreReader,
    writer: R2ArchiveStoreWriter,
    original: Mapping[str, bytes],
    bundle: Mapping[str, bytes],
    *,
    confirmed: Collection[int],
    record: Callable[[int, dict[str, Any]], None],
) -> dict[str, int]:
    """Create the missing suffix of the approved write list, or stop.

    ``confirmed`` are the 1-based positions already holding a lock receipt; ``record``
    stores one. An existing object without a receipt is lock-confirmed before any
    further write; a finished, fully receipted append sends no PUT at all.
    """
    verify_append(binding, original, bundle)

    listing = _listing(reader)
    present = [o for o in binding.objects if o.key in listing]
    k = len(present)
    if present != list(binding.objects[:k]):
        raise AppendStoppedError(
            f"approved objects out of order: {[o.key for o in present]}"
        )
    if gone := sorted(n for n in confirmed if n > k):
        # A receipted object vanished, or the receipts belong to another run.
        raise AppendStoppedError(f"lock receipts {gone} exceed the prefix of {k}")
    _require_listing(reader, binding, original, k)
    live = {key: _read(reader, key, data) for key, data in original.items()}
    verify_original(binding, live)  # genesis verification of the live bytes
    for obj in present:
        _read(reader, obj.key, bundle[obj.key])

    def confirm(position: int, obj: ApprovedObject, outcome: str) -> None:
        data = bundle[obj.key]
        if writer.probe_raw_object_lock(obj.key, data) != "locked":
            raise AppendStoppedError(f"lock not confirmed on {obj.key}")
        _read(reader, obj.key, data)
        record(
            position,
            {
                "k": position,
                "key": obj.key,
                "sha256": obj.sha256,
                "outcome": outcome,
                "lock": "locked",
            },
        )

    for position, obj in enumerate(present, 1):
        if position not in confirmed:
            confirm(position, obj, "existing")
    for position, obj in enumerate(binding.objects[k:], k + 1):
        _require_listing(reader, binding, original, position - 1)
        outcome = _create(writer, reader, obj, bundle[obj.key])
        if outcome != "created":
            # Absent a moment ago: another writer, or a lost response. A rerun
            # re-verifies the exact prefix before doing anything else.
            raise AppendStoppedError(
                f"put returned {outcome} for {obj.key}; rerun to verify"
            )
        _read(reader, obj.key, bundle[obj.key])
        _require_listing(reader, binding, original, position)
        confirm(position, obj, outcome)
    _require_listing(reader, binding, original, len(binding.objects))
    return {"created": len(binding.objects) - k, "resumed_from": k}


def download(
    binding: Binding, reader: R2ArchiveStoreReader, original: Mapping[str, bytes]
) -> dict[str, bytes]:
    """The complete live ledger, required to be the original plus all bound objects."""
    verify_original(binding, original)
    _require_listing(reader, binding, original, len(binding.objects))
    sizes = _sizes(binding, original, len(binding.objects))
    live = {
        key: reader.read_raw_object(key, max_bytes=size) for key, size in sizes.items()
    }
    if any(live[key] != data for key, data in original.items()):
        raise AppendStoppedError("an original object differs")
    verify_append(
        binding,
        {key: live[key] for key in original},
        {o.key: live[o.key] for o in binding.objects},
    )
    return live
