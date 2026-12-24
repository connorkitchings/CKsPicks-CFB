"""Single-writer, append-only, content-addressed ledger on the ``game_history`` R2 mode.

Layout under ``archives/game-history/v1/ledger/``::

    segments/sha256/<digest>        content-addressed event segments
    manifests/<seq:08d>.json        one manifest per commit
    manifests/<seq:08d>.final.json  the single exclusive COMMITTED or ABANDONED decision

Write order is segments, then manifest, then the finalization record; ``commit`` returns
only once the COMMITTED record exists, so callers archive before they project. Nothing
is ever updated or deleted: every write is create-only.

Stage 2 consumer interface (stable)::

    for entry in LedgerReader(store).read(as_of_seq=None):
        entry.seq, entry.manifest_sha256, entry.events

``entry.events`` are dicts with ``event_id``, ``event_type``, ``event_version``,
``logical_key``, ``payload``, ``schema_version`` and ``ledger_position`` (a ``(seq,
index)`` tuple). Only the longest contiguous chain, re-verified from genesis, is yielded.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Generator, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

from cks_picks_cfb.season.archive.errors import (
    ArchiveIntegrityError,
    ArchiveNotFoundError,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    GAME_HISTORY_ARCHIVE_PREFIX,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.history.errors import (
    HistoryValidationError,
    LedgerBudgetError,
    LedgerForkError,
    LedgerIntegrityError,
    LedgerPrefixError,
)
from cks_picks_cfb.season.history.events import (
    FORECAST_RECORDED,
    HistoryEvent,
    build_conflict,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import (
    ABANDONED,
    COMMITTED,
    MAX_CONTROL_BYTES,
    build_final_bytes,
    finalize_once,
    parse_final,
    probe_conditional_create,
    verify_locked_preflight,
)
from cks_picks_cfb.season.history.manifest import (
    Manifest,
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
    parse_manifest,
)
from cks_picks_cfb.season.history.replay import LedgerState
from cks_picks_cfb.season.history.segments import (
    DEFAULT_MAX_SEGMENT_BYTES,
    parse_segment,
    segment_rel_path,
    split_segments,
)

_MANIFEST_KEY = re.compile(r"ledger/manifests/(\d{8})\.json")
_FINAL_KEY = re.compile(r"ledger/manifests/(\d{8})\.final\.json")
_SEGMENT_KEY = re.compile(r"ledger/segments/sha256/([0-9a-f]{64})")
_PROBE_PREFIX = "ledger/probe/"


@dataclass(frozen=True, slots=True)
class LedgerConfig:
    """``max_ledger_bytes`` (owner-set at G2) counts segments, manifests and finals."""

    max_ledger_bytes: int
    max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES

    def __post_init__(self) -> None:
        if self.max_ledger_bytes <= 0:
            raise HistoryValidationError("max_ledger_bytes must be positive")
        if not 0 < self.max_segment_bytes <= CANONICAL_MAX_SINGLE_PART_BLOB_BYTES:
            raise HistoryValidationError("max_segment_bytes is out of range")


class LedgerEntry(NamedTuple):
    seq: int
    manifest_sha256: str
    events: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class LedgerReport:
    """What a verified walk found. ``head_seq`` is 0 for an empty ledger."""

    head_seq: int
    head_sha256: str | None
    last_final_seq: int
    abandoned: tuple[int, ...]
    uncommitted: tuple[int, ...]  # manifests above the last finalized sequence
    stranded_finals: tuple[int, ...]  # finalizations above a gap: untrusted
    orphan_segments: tuple[str, ...]
    unexpected_keys: tuple[str, ...]
    ledger_bytes: int
    stored_segments: frozenset[str]


@dataclass(frozen=True, slots=True)
class CommittedManifest:
    seq: int
    manifest_sha256: str
    event_count: int
    segments_created: int
    segments_reused: int


def _assert_ledger_store(store: R2ArchiveStoreReader) -> None:
    config = store.config
    if config.mode != "game_history" or config.prefix != GAME_HISTORY_ARCHIVE_PREFIX:
        raise LedgerPrefixError(
            f"ledger requires mode 'game_history' and prefix {GAME_HISTORY_ARCHIVE_PREFIX!r}"
        )


class LedgerReader:
    """Verifying reader: every manifest and segment is re-checked from genesis."""

    def __init__(
        self,
        store: R2ArchiveStoreReader,
        *,
        max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES,
    ) -> None:
        _assert_ledger_store(store)
        self._store = store
        self._max_segment_bytes = max_segment_bytes

    def read(self, as_of_seq: int | None = None) -> Iterator[LedgerEntry]:
        """Committed manifests in order, up to and including ``as_of_seq``."""
        yield from self._walk(as_of_seq)

    def load(
        self,
        as_of_seq: int | None = None,
        consume: Callable[[LedgerEntry], None] | None = None,
    ) -> LedgerReport:
        """Walk the chain (optionally feeding each entry to ``consume``) and report."""
        walk = self._walk(as_of_seq)
        try:
            while True:
                entry = next(walk)
                if consume is not None:
                    consume(entry)
        except StopIteration as done:
            return done.value

    def report(self, as_of_seq: int | None = None) -> LedgerReport:
        return self.load(as_of_seq)

    def read_manifest(
        self, seq: int, prev: str | None, committed_sha256: str | None = None
    ) -> tuple[bytes, Manifest]:
        """Read manifest ``seq``: committed content, well-formed and linked to ``prev``."""
        raw = self._store.read_raw_object(
            manifest_rel_path(seq), max_bytes=MAX_CONTROL_BYTES
        )
        if committed_sha256 is not None and sha256_hex(raw) != committed_sha256:
            raise LedgerForkError(
                f"manifest {seq} differs from the content that was committed"
            )
        manifest = parse_manifest(raw)
        if manifest.seq != seq:
            raise LedgerIntegrityError(f"manifest at {seq} claims seq {manifest.seq}")
        if manifest.prev != prev:
            raise LedgerIntegrityError(f"broken chain at manifest {seq}: prev mismatch")
        return raw, manifest

    def read_segments(self, manifest: Manifest) -> list[HistoryEvent]:
        """Events of a manifest, with every segment digest, size and count verified."""
        events: list[HistoryEvent] = []
        for ref in manifest.segments:
            try:
                data = self._store.read_raw_object(
                    segment_rel_path(ref.digest), max_bytes=self._max_segment_bytes
                )
            except ArchiveNotFoundError as exc:
                raise LedgerIntegrityError(f"segment {ref.digest} is missing") from exc
            if sha256_hex(data) != ref.digest or len(data) != ref.size:
                raise LedgerIntegrityError(f"segment {ref.digest} failed verification")
            parsed = parse_segment(data)
            if len(parsed) != ref.events:
                raise LedgerIntegrityError(f"segment {ref.digest} event count differs")
            events.extend(parsed)
        counts: dict[str, int] = {}
        for event in events:
            counts[event.event_type] = counts.get(event.event_type, 0) + 1
        if tuple(sorted(counts.items())) != manifest.event_counts:
            raise LedgerIntegrityError(f"manifest {manifest.seq} event counts differ")
        return events

    def _survey(self) -> dict[str, dict[Any, int]]:
        found: dict[str, dict[Any, int]] = {
            "manifests": {},
            "finals": {},
            "segments": {},
            "unexpected": {},
        }
        for key, size in self._store.list_objects_under_rel_prefix("ledger"):
            if key.startswith(_PROBE_PREFIX):
                continue
            if m := _MANIFEST_KEY.fullmatch(key):
                found["manifests"][int(m[1])] = size
            elif m := _FINAL_KEY.fullmatch(key):
                found["finals"][int(m[1])] = size
            elif m := _SEGMENT_KEY.fullmatch(key):
                found["segments"][m[1]] = size
            else:
                found["unexpected"][key] = size
        return found

    def _walk(
        self, as_of_seq: int | None
    ) -> Generator[LedgerEntry, None, LedgerReport]:
        survey = self._survey()
        finals = survey["finals"]
        head_seq, head_sha, last_final = 0, None, 0
        abandoned: list[int] = []
        referenced: set[str] = set()
        seq = 0
        while (as_of_seq is None or seq < as_of_seq) and seq + 1 in finals:
            seq += 1
            last_final = seq
            final = parse_final(
                self._store.read_raw_object(
                    final_rel_path(seq), max_bytes=MAX_CONTROL_BYTES
                ),
                seq,
            )
            if final.decision == ABANDONED:
                abandoned.append(seq)  # no manifest content here is ever valid
                continue
            try:
                _, manifest = self.read_manifest(seq, head_sha, final.manifest_sha256)
            except ArchiveNotFoundError as exc:
                raise LedgerIntegrityError(
                    f"committed manifest {seq} is missing"
                ) from exc
            events = self.read_segments(manifest)
            referenced.update(ref.digest for ref in manifest.segments)
            head_seq, head_sha = seq, final.manifest_sha256
            yield LedgerEntry(
                seq,
                head_sha,
                tuple(
                    {**e.to_dict(), "ledger_position": (seq, i)}
                    for i, e in enumerate(events)
                ),
            )
        full = as_of_seq is None
        segments = survey["segments"]
        return LedgerReport(
            head_seq=head_seq,
            head_sha256=head_sha,
            last_final_seq=last_final,
            abandoned=tuple(abandoned),
            uncommitted=tuple(
                sorted(s for s in survey["manifests"] if s not in finals)
            ),
            stranded_finals=tuple(sorted(s for s in finals if s > last_final))
            if full
            else (),
            orphan_segments=tuple(sorted(set(segments) - referenced)),
            unexpected_keys=tuple(sorted(survey["unexpected"])),
            ledger_bytes=sum(
                sum(survey[k].values()) for k in ("manifests", "finals", "segments")
            ),
            stored_segments=frozenset(segments),
        )


def _plain(entry_event: dict[str, Any]) -> HistoryEvent:
    return HistoryEvent.from_dict(
        {k: v for k, v in entry_event.items() if k != "ledger_position"}
    )


class LedgerWriter:
    """The single writer. Create-only writes; no update or delete exists."""

    def __init__(
        self,
        store: R2ArchiveStoreWriter,
        config: LedgerConfig,
        *,
        reader: R2ArchiveStoreReader | None = None,
    ) -> None:
        _assert_ledger_store(store)
        self._store = store
        self._config = config
        self._reader = LedgerReader(
            reader if reader is not None else store,
            max_segment_bytes=config.max_segment_bytes,
        )
        self._raw_reader = reader if reader is not None else store
        self._probed = False

    def preflight_locked(
        self,
        rehearsal_writer: R2ArchiveStoreWriter,
        rehearsal_reader: R2ArchiveStoreReader,
    ) -> dict:
        if self._probed:
            raise HistoryValidationError("writer already preflighted")
        proof = verify_locked_preflight(
            self._store,
            self._raw_reader,
            rehearsal_writer=rehearsal_writer,
            rehearsal_reader=rehearsal_reader,
        )
        self._probed = True
        return proof

    def _ensure_probed(self) -> None:
        if not self._probed:
            probe_conditional_create(self._store, self._raw_reader)
            self._probed = True

    def report(self) -> LedgerReport:
        return self._reader.report()

    def commit(self, events: Iterable[HistoryEvent]) -> CommittedManifest:
        """Archive ``events`` as the next manifest; return once it is COMMITTED.

        Events already in the ledger are skipped (idempotent retry); a batch that adds
        nothing returns the current head. Raises :class:`FinalizationLostError` if a
        recoverer finalized this sequence first.
        """
        self._ensure_probed()
        state, report = self._load()
        if self._finalize_pending(report) is not None:
            state, report = self._load()
        pending = list(
            {e.event_id: e for e in events if e.event_id not in state}.values()
        )
        if not pending:
            if report.head_sha256 is None:
                raise HistoryValidationError("nothing to commit to an empty ledger")
            return CommittedManifest(report.head_seq, report.head_sha256, 0, 0, 0)
        touched = {
            e.payload["forecast_key"]
            for e in pending
            if e.event_type == FORECAST_RECORDED
        }
        state.apply_all(pending)
        for key in sorted(touched & set(state.conflicted_forecast_keys())):
            conflict = build_conflict(
                forecast_key=key, forecast_ids=state.forecast_ids_for(key)
            )
            if conflict.event_id not in state:
                state.apply(conflict)
                pending.append(conflict)
        return self._write(pending, report)

    def recover(self) -> str | None:
        """Finalize an unfinalized immediate successor of the head; None if none exists."""
        self._ensure_probed()
        return self._finalize_pending(self._reader.report())

    def _load(self) -> tuple[LedgerState, LedgerReport]:
        state = LedgerState()
        report = self._reader.load(
            consume=lambda entry: state.apply_all(_plain(e) for e in entry.events)
        )
        if report.stranded_finals:
            raise LedgerIntegrityError(
                f"finalization records exist above a gap: {report.stranded_finals}"
            )
        return state, report

    def _finalize_pending(self, report: LedgerReport) -> str | None:
        seq = report.last_final_seq + 1
        if seq not in report.uncommitted:
            return None
        if report.stranded_finals:
            raise LedgerIntegrityError("recovery refused: finalizations exist above")
        try:
            raw, manifest = self._reader.read_manifest(seq, report.head_sha256)
        except (ArchiveNotFoundError, LedgerIntegrityError):
            final = build_final_bytes(seq, ABANDONED, reason="manifest_invalid")
        else:
            try:
                self._reader.read_segments(manifest)
            except LedgerIntegrityError:
                final = build_final_bytes(
                    seq, ABANDONED, reason="segments_unverifiable"
                )
            else:
                final = build_final_bytes(
                    seq, COMMITTED, manifest_sha256=sha256_hex(raw)
                )
        if report.ledger_bytes + len(final) > self._config.max_ledger_bytes:
            raise LedgerBudgetError("recovery would exceed the ledger budget")
        finalize_once(self._store, self._raw_reader, seq, final)
        return parse_final(final, seq).decision

    def _write(
        self, events: list[HistoryEvent], report: LedgerReport
    ) -> CommittedManifest:
        seq = report.last_final_seq + 1
        segments = split_segments(events, self._config.max_segment_bytes)
        manifest = build_manifest_bytes(seq, report.head_sha256, segments)
        manifest_sha = sha256_hex(manifest)
        final = build_final_bytes(seq, COMMITTED, manifest_sha256=manifest_sha)
        added = (
            sum(s.size for s in segments if s.digest not in report.stored_segments)
            + len(manifest)
            + len(final)
        )
        if report.ledger_bytes + added > self._config.max_ledger_bytes:
            raise LedgerBudgetError(
                f"commit adds {added} bytes to {report.ledger_bytes}, over the budget "
                f"of {self._config.max_ledger_bytes}"
            )
        created = 0
        for segment in segments:
            outcome = self._store.put_raw_object_once(
                segment_rel_path(segment.digest),
                segment.data,
                segment.digest,
                "application/x-ndjson",
            )
            created += outcome == "created"
        try:
            self._store.put_raw_object_once(
                manifest_rel_path(seq), manifest, manifest_sha, "application/json"
            )
        except ArchiveIntegrityError as exc:
            raise LedgerForkError(
                f"different manifest content already exists at sequence {seq}"
            ) from exc
        finalize_once(self._store, self._raw_reader, seq, final)
        return CommittedManifest(
            seq, manifest_sha, len(events), created, len(segments) - created
        )
