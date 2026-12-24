"""Outcome-blind Stage 3 adapters of the game-history ledger.

Adapters READ allowlisted sources through :class:`HistoryReadPolicy` and RETURN events
built with the Stage 1 builders; they never write to R2, Neon or the ledger. Two
credential families exist and never share a process:

* ``archive-read`` (R2): ``legacy``, ``releases``, ``schedule``
* ``history-read`` (Neon ``DATABASE_URL`` only): ``markets``, ``catalog``

Intermediate results cross the process boundary as scratchpad files: a deterministic
JSONL event stream (:class:`EventStreamFile`) plus a receipts JSON (:func:`write_receipts`).
:func:`merge_streams` combines streams into one canonically ordered event list.

Wall-clock export and snapshot times never enter events; adapters return them in the
``receipts`` mapping of their :class:`AdapterResult`.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.history.errors import (
    HistoryValidationError,
    LedgerIntegrityError,
)
from cks_picks_cfb.season.history.events import (
    ACTIVATION_SNAPSHOT,
    CATALOG_SNAPSHOT,
    CONFLICT,
    CORRECTION,
    FORECAST_RECORDED,
    GRADE_RECORDED,
    MARKET_SNAPSHOT_RECORDED,
    RECONSTRUCTION_CERTIFICATION,
    RESULT_RECORDED,
    SCHEDULE_GAME,
    SOURCE_ATTESTATION,
    HistoryEvent,
    build_conflict,
)

#: Canonical order: identity first, forecasts before anything that names them.
_TYPE_RANK: Final = {
    t: i
    for i, t in enumerate(
        (
            SCHEDULE_GAME,
            FORECAST_RECORDED,
            CONFLICT,
            SOURCE_ATTESTATION,
            MARKET_SNAPSHOT_RECORDED,
            CATALOG_SNAPSHOT,
            ACTIVATION_SNAPSHOT,
            RECONSTRUCTION_CERTIFICATION,
            RESULT_RECORDED,
            GRADE_RECORDED,
            CORRECTION,
        )
    )
}
#: Types that may legitimately hold several event ids under one logical key.
MULTI_VALUED_TYPES: Final = frozenset(
    {FORECAST_RECORDED, CONFLICT, CORRECTION, RESULT_RECORDED, GRADE_RECORDED}
)


@dataclass(frozen=True, slots=True)
class AdapterResult:
    """Events an adapter produced and the receipts (counts, source times) around them."""

    events: tuple[HistoryEvent, ...]
    receipts: Mapping[str, Any] = field(default_factory=dict)


def canonical_sort_key(event: HistoryEvent) -> tuple[int, str, str]:
    return (_TYPE_RANK[event.event_type], event.logical_key, event.event_id)


def dedupe_events(events: Iterable[HistoryEvent]) -> list[HistoryEvent]:
    """Unique by ``event_id``, canonically ordered."""
    by_id = {e.event_id: e for e in events}
    return sorted(by_id.values(), key=canonical_sort_key)


def merge_streams(
    *streams: Iterable[HistoryEvent], emit_conflicts: bool = True
) -> list[HistoryEvent]:
    """Merge event streams into one canonically ordered list.

    * Events are deduplicated by ``event_id``.
    * A single-valued type (everything outside :data:`MULTI_VALUED_TYPES`) seen with one logical key and several event ids is an error: the
      change must be a correction, never a silent pick.
    * An attestation, certification or linked grade must name a forecast present in the merge.
    * With ``emit_conflicts`` a ``conflict`` event is added for every forecast key that
      holds several ``forecast_id`` values (all forecasts are kept).
    """
    events = dedupe_events(e for stream in streams for e in stream)
    seen: dict[tuple[str, str], str] = {}
    forecast_ids: dict[str, set[str]] = defaultdict(set)
    for e in events:
        if e.event_type == FORECAST_RECORDED:
            forecast_ids[e.payload["forecast_key"]].add(e.payload["forecast_id"])
        elif e.event_type not in MULTI_VALUED_TYPES:
            slot = (e.event_type, e.logical_key)
            if slot in seen:
                raise HistoryValidationError(
                    f"{e.event_type} has divergent events for logical key {e.logical_key!r}"
                )
            seen[slot] = e.event_id
    known = {fid for ids in forecast_ids.values() for fid in ids}
    for e in events:
        if (
            e.event_type
            in (SOURCE_ATTESTATION, RECONSTRUCTION_CERTIFICATION, GRADE_RECORDED)
            and e.payload["forecast_id"] is not None
            and e.payload["forecast_id"] not in known
        ):
            raise HistoryValidationError(
                f"{e.event_type} names a forecast absent from the merge"
            )
    if emit_conflicts:
        existing = {
            (e.payload["forecast_key"], tuple(e.payload["forecast_ids"]))
            for e in events
            if e.event_type == CONFLICT
        }
        events += [
            conflict
            for key, ids in sorted(forecast_ids.items())
            if len(ids) > 1 and (key, tuple(sorted(ids))) not in existing
            for conflict in (
                build_conflict(forecast_key=key, forecast_ids=sorted(ids)),
            )
        ]
        events = dedupe_events(events)
    return events


def forecast_index(
    events: Iterable[HistoryEvent],
) -> dict[tuple[str, str, str], tuple[str, ...]]:
    """``(run_ref, game_id, target) -> sorted forecast ids`` for lineage attestations."""
    index: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for e in events:
        if e.event_type == FORECAST_RECORDED:
            p = e.payload
            index[(p["run_ref"], p["game_id"], p["target"])].add(p["forecast_id"])
    return {k: tuple(sorted(v)) for k, v in sorted(index.items())}


class EventStreamFile:
    """A deterministic JSONL file of canonical events (one per line).

    ``write`` deduplicates and canonically sorts, so two runs over the same events are
    byte-identical. ``read`` re-verifies every ``event_id`` (tamper raises).
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def write(self, events: Iterable[HistoryEvent]) -> int:
        ordered = dedupe_events(events)
        data = b"".join(e.to_canonical_bytes() for e in ordered)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".stream-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return len(ordered)

    def read(self) -> list[HistoryEvent]:
        events: list[HistoryEvent] = []
        for number, line in enumerate(self.path.read_bytes().splitlines(), start=1):
            try:
                doc = json.loads(line)
            except ValueError as err:
                raise LedgerIntegrityError(
                    f"{self.path.name}: line {number} is not JSON"
                ) from err
            events.append(HistoryEvent.from_dict(doc))
        return events


def write_receipts(path: Path | str, receipts: Mapping[str, Any]) -> None:
    """Deterministic receipts JSON (counts and source times; never part of an event)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(receipts, sort_keys=True, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def read_receipts(path: Path | str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def count_by_type(events: Sequence[HistoryEvent]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for e in events:
        counts[e.event_type] += 1
    return dict(sorted(counts.items()))


__all__ = [
    "MULTI_VALUED_TYPES",
    "AdapterResult",
    "EventStreamFile",
    "canonical_sort_key",
    "count_by_type",
    "dedupe_events",
    "forecast_index",
    "merge_streams",
    "read_receipts",
    "write_receipts",
]
