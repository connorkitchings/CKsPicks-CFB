"""Content-addressed event segments.

A segment is newline-delimited canonical event JSON, stored at
``ledger/segments/sha256/<sha256 of the stored bytes>``. Segments are stored
uncompressed: gzip output is not guaranteed byte-identical across zlib builds, and an
identical retry must produce identical bytes (create-only writes verify existing
bytes). Compression is a Stage 1b measurement and would need a new schema version.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history.errors import (
    HistoryValidationError,
    LedgerIntegrityError,
)
from cks_picks_cfb.season.history.events import HistoryEvent, sha256_hex

SEGMENT_DIR = "ledger/segments/sha256"
DEFAULT_MAX_SEGMENT_BYTES = 4 * 1024 * 1024


def segment_rel_path(digest: str) -> str:
    return f"{SEGMENT_DIR}/{digest}"


@dataclass(frozen=True, slots=True)
class Segment:
    digest: str
    data: bytes
    event_counts: tuple[tuple[str, int], ...]

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def event_count(self) -> int:
        return sum(n for _, n in self.event_counts)


def _segment(events: Sequence[HistoryEvent]) -> Segment:
    data = b"".join(e.to_canonical_bytes() for e in events)
    counts = Counter(e.event_type for e in events)
    return Segment(sha256_hex(data), data, tuple(sorted(counts.items())))


def split_segments(
    events: Sequence[HistoryEvent], max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES
) -> tuple[Segment, ...]:
    """Pack events, in order, into segments of at most ``max_segment_bytes``."""
    groups: list[list[HistoryEvent]] = []
    used = max_segment_bytes + 1
    for event in events:
        size = len(event.to_canonical_bytes())
        if size > max_segment_bytes:
            raise HistoryValidationError(
                f"event {event.event_id} ({size} bytes) exceeds the segment cap"
            )
        if used + size > max_segment_bytes:
            groups.append([])
            used = 0
        groups[-1].append(event)
        used += size
    return tuple(_segment(group) for group in groups)


def parse_segment(data: bytes) -> list[HistoryEvent]:
    """Strictly parse a segment: canonical lines only, every event id re-verified."""
    if not data.endswith(b"\n"):
        raise LedgerIntegrityError("segment is empty or lacks a trailing newline")
    events = []
    for line in data.splitlines(keepends=True):
        try:
            doc = json.loads(line)
        except ValueError as exc:
            raise LedgerIntegrityError("segment line is not valid JSON") from exc
        if not isinstance(doc, dict) or _canonical_json(doc) != line:
            raise LedgerIntegrityError("segment line is not canonical event JSON")
        events.append(HistoryEvent.from_dict(doc))
    return events
