"""Ledger manifests: ``ledger/manifests/<seq:08d>.json``.

A manifest lists the segments of one commit and links to the previous COMMITTED
manifest by SHA-256 of its exact bytes (``prev`` is null only for the genesis manifest, the first committed one).
Ledger order is manifest order, then segment order, then line order.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history.errors import LedgerIntegrityError
from cks_picks_cfb.season.history.events import _HEX64
from cks_picks_cfb.season.history.segments import Segment

MANIFEST_SCHEMA_VERSION: Final = 1


def manifest_rel_path(seq: int) -> str:
    return f"ledger/manifests/{seq:08d}.json"


def final_rel_path(seq: int) -> str:
    return f"ledger/manifests/{seq:08d}.final.json"


@dataclass(frozen=True, slots=True)
class SegmentRef:
    digest: str
    size: int
    events: int


@dataclass(frozen=True, slots=True)
class Manifest:
    seq: int
    prev: str | None
    segments: tuple[SegmentRef, ...]
    event_counts: tuple[tuple[str, int], ...]


def build_manifest_bytes(
    seq: int, prev: str | None, segments: Sequence[Segment]
) -> bytes:
    counts: Counter[str] = Counter()
    for segment in segments:
        counts.update(dict(segment.event_counts))
    return _canonical_json(
        {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "seq": seq,
            "prev": prev,
            "segments": [
                {"digest": s.digest, "size": s.size, "events": s.event_count}
                for s in segments
            ],
            "event_counts": dict(sorted(counts.items())),
        }
    )


def parse_manifest(raw: bytes) -> Manifest:
    """Strict parse; anything non-canonical or malformed is an integrity failure."""
    try:
        doc: Any = json.loads(raw)
        if _canonical_json(doc) != raw:
            raise ValueError("not canonical")
        if doc["schema_version"] != MANIFEST_SCHEMA_VERSION or set(doc) != {
            "schema_version",
            "seq",
            "prev",
            "segments",
            "event_counts",
        }:
            raise ValueError("unsupported schema")
        seq, prev = doc["seq"], doc["prev"]
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise ValueError("bad seq")
        if prev is not None and not _HEX64.fullmatch(prev):
            raise ValueError("bad prev")
        segments = tuple(
            SegmentRef(s["digest"], s["size"], s["events"]) for s in doc["segments"]
        )
        if not segments or not all(
            _HEX64.fullmatch(s.digest) and s.size > 0 and s.events > 0 for s in segments
        ):
            raise ValueError("bad segments")
        counts = tuple(sorted(doc["event_counts"].items()))
        if sum(n for _, n in counts) != sum(s.events for s in segments):
            raise ValueError("event_counts disagree with segments")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LedgerIntegrityError(f"malformed manifest: {exc}") from exc
    return Manifest(seq, prev, segments, counts)
