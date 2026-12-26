"""Rebuildable Neon ``history.*`` projection of the R2 game-history ledger.

R2 is authoritative; this module only copies committed manifests into PostgreSQL.

* **Archive before projection, by construction.** :meth:`HistoryProjector.load` accepts a
  :class:`LedgerReader` and nothing else, so only manifests that the reader verified from
  genesis (committed, chained, digest-checked) can ever be projected.
* **One transaction per manifest**, in ledger order, under a transaction-level advisory
  lock. Inside the transaction the recorded head is re-read and must equal the previous
  verified manifest; a loader that lost a race finds the manifest already present and
  skips it, any other head aborts and rolls back.
* **Ancestor rule.** The recorded Neon head must lie on the verified R2 chain; a head that
  is ahead of R2, or on another chain, is refused before anything is written.
* **Replay before insert.** The whole verified chain is replayed from genesis first; a
  replay-invalid ledger is refused before anything is written.
* **Reconcile reports and never repairs.**
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

import psycopg
from psycopg.types.json import Jsonb

from cks_picks_cfb.season.history.errors import HistoryError
from cks_picks_cfb.season.history.events import HistoryEvent
from cks_picks_cfb.season.history.ledger import LedgerEntry, LedgerReader
from cks_picks_cfb.season.history.replay import LedgerState

#: Fixed transaction-level advisory lock key (first 8 bytes of SHA-256 of a constant).
ADVISORY_LOCK_KEY: Final = int.from_bytes(
    hashlib.sha256(b"cks_picks_cfb.history.projection").digest()[:8],
    "big",
    signed=True,
)


class ProjectionError(HistoryError):
    """Base error of the history projection."""


class ProjectionAheadError(ProjectionError):
    """The recorded Neon head is ahead of, or not on the chain of, the R2 head."""


class ProjectionHeadMismatchError(ProjectionError):
    """The head re-read inside the loading transaction is not the expected one."""


Head = tuple[int, str]


@dataclass(frozen=True, slots=True)
class ProjectionResult:
    loaded: tuple[int, ...]  # manifests this call wrote
    skipped: tuple[int, ...]  # manifests a concurrent loader wrote first
    head: Head | None


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    """Neon versus R2 at the Neon head. ``pending`` manifests are normal lag, not drift."""

    neon_head: Head | None
    r2_head: Head | None
    neon_on_r2_chain: bool
    pending_seqs: tuple[int, ...]
    neon_counts: dict[str, int]
    r2_counts: dict[str, int]  # restricted to manifests the Neon head covers
    neon_hash: str
    r2_hash: str
    drift: tuple[str, ...] = field(default=())

    @property
    def in_sync(self) -> bool:
        return not self.drift


def _head(conn: psycopg.Connection) -> Head | None:
    row = conn.execute(
        "SELECT seq, manifest_sha256 FROM history.manifest_head ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    return (row[0], row[1]) if row else None


def replay_entries(entries: Iterable[LedgerEntry]) -> None:
    """Genesis replay; raises on the first event the ledger rules refuse."""
    state = LedgerState()
    for entry in entries:
        state.apply_all(
            HistoryEvent.from_dict(
                {k: v for k, v in e.items() if k != "ledger_position"}
            )
            for e in entry.events
        )


def ordered_hash(rows: Iterable[tuple[str, int, int]]) -> str:
    """SHA-256 over ``event_id``, manifest sequence and index, in ledger order."""
    digest = hashlib.sha256()
    for event_id, seq, index in rows:
        digest.update(f"{seq}:{index}:{event_id}\n".encode("ascii"))
    return digest.hexdigest()


def content_hash(conn: psycopg.Connection) -> str:
    """Deterministic hash of the loaded ``history.event`` table, comparable across rebuilds."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT event_id, manifest_seq, event_index FROM history.event"
            " ORDER BY manifest_seq, event_index"
        )
        return ordered_hash(cur)


def measure_history_size(conn: psycopg.Connection) -> dict[str, int]:
    """``pg_total_relation_size`` bytes per history table, plus each index by its own size.

    A table's figure already includes its indexes and TOAST; sum tables only for a total.
    """
    rows = conn.execute(
        "SELECT c.relname, CASE c.relkind WHEN 'r' THEN pg_total_relation_size(c.oid)"
        " ELSE pg_relation_size(c.oid) END"
        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'history' AND c.relkind IN ('r', 'i') ORDER BY c.relname"
    ).fetchall()
    return {name: int(size) for name, size in rows}


class HistoryProjector:
    """Loads committed ledger manifests into ``history.*`` over one connection."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def load(self, reader: LedgerReader) -> ProjectionResult:
        if not isinstance(reader, LedgerReader):
            raise TypeError("projection loads only from a verified LedgerReader")
        if self._conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise ProjectionError("projection needs a connection outside a transaction")
        neon = self._recorded_chain()
        neon_head_seq = max(neon, default=0)
        entries = list(reader.read())
        if any(entry.seq > neon_head_seq for entry in entries):
            replay_entries(entries)  # refuse a replay-invalid ledger before any insert
        matched = 0
        loaded: list[int] = []
        skipped: list[int] = []
        previous: Head | None = None
        for entry in entries:
            here: Head = (entry.seq, entry.manifest_sha256)
            if entry.seq <= neon_head_seq:
                if neon.get(entry.seq) != entry.manifest_sha256:
                    raise ProjectionAheadError(
                        f"Neon history is not on the R2 chain at manifest {entry.seq}"
                    )
                matched += 1
            elif matched != len(neon):
                raise ProjectionAheadError("Neon head is ahead of the R2 head")
            elif self._load_manifest(entry, previous):
                loaded.append(entry.seq)
            else:
                skipped.append(entry.seq)
            previous = here
        if matched != len(neon):
            raise ProjectionAheadError("Neon head is ahead of the R2 head")
        return ProjectionResult(tuple(loaded), tuple(skipped), previous)

    def _recorded_chain(self) -> dict[int, str]:
        rows = self._conn.execute(
            "SELECT seq, manifest_sha256 FROM history.manifest_head"
        ).fetchall()
        self._conn.rollback()
        return dict(rows)

    def _load_manifest(self, entry: LedgerEntry, previous: Head | None) -> bool:
        """Write one manifest; False when a concurrent loader already did."""
        with self._conn.transaction():
            self._conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_KEY,))
            existing = self._conn.execute(
                "SELECT manifest_sha256 FROM history.manifest_head WHERE seq = %s",
                (entry.seq,),
            ).fetchone()
            if existing and existing[0] == entry.manifest_sha256:
                return False
            recorded = _head(self._conn)
            if recorded != previous:
                raise ProjectionHeadMismatchError(
                    f"recorded head {recorded} is not the expected {previous}"
                    f" while loading manifest {entry.seq}"
                )
            self._conn.execute(
                "INSERT INTO history.manifest_head"
                " (seq, manifest_sha256, prev_sha256, event_count) VALUES (%s, %s, %s, %s)",
                (
                    entry.seq,
                    entry.manifest_sha256,
                    previous[1] if previous else None,
                    len(entry.events),
                ),
            )
            with self._conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO history.event (event_id, event_type, event_version,"
                    " logical_key, payload, manifest_seq, event_index, manifest_sha256)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            e["event_id"],
                            e["event_type"],
                            e["event_version"],
                            e["logical_key"],
                            Jsonb(e["payload"]),
                            e["ledger_position"][0],
                            e["ledger_position"][1],
                            entry.manifest_sha256,
                        )
                        for e in entry.events
                    ],
                )
        return True


def reconcile(conn: psycopg.Connection, reader: LedgerReader) -> ReconcileReport:
    """Compare the projection with the ledger at the Neon head. Never writes, never repairs."""
    with conn.transaction():
        conn.execute("SET LOCAL transaction_read_only = on")
        neon = dict(
            conn.execute(
                "SELECT seq, manifest_sha256 FROM history.manifest_head"
            ).fetchall()
        )
        neon_counts = Counter(
            dict(
                conn.execute(
                    "SELECT event_type, count(*) FROM history.event GROUP BY 1"
                ).fetchall()
            )
        )
        neon_hash = content_hash(conn)
        invalid_content = False
        with conn.cursor() as cur:
            cur.execute(
                "SELECT event_id, event_type, event_version, logical_key, payload,"
                " manifest_seq, manifest_sha256 FROM history.event"
            )
            for event_id, kind, version, key, payload, seq, digest in cur:
                try:
                    event = HistoryEvent(kind, key, payload, version)
                except (HistoryError, ValueError, TypeError, KeyError):
                    invalid_content = True
                    break
                if event.event_id != event_id or neon.get(seq) != digest:
                    invalid_content = True
                    break
        headers = conn.execute(
            "SELECT seq, prev_sha256, event_count FROM history.manifest_head ORDER BY seq"
        ).fetchall()
    neon_head_seq = max(neon, default=0)
    r2_counts: Counter[str] = Counter()
    r2_rows: list[tuple[str, int, int]] = []
    chain: dict[int, str] = {}
    expected_headers = []
    previous_hash = None
    for entry in reader.read():
        chain[entry.seq] = entry.manifest_sha256
        if entry.seq <= neon_head_seq:
            expected_headers.append((entry.seq, previous_hash, len(entry.events)))
            previous_hash = entry.manifest_sha256
            for e in entry.events:
                r2_counts[e["event_type"]] += 1
                r2_rows.append((e["event_id"], *e["ledger_position"]))
    r2_hash = ordered_hash(r2_rows)
    on_chain = all(chain.get(seq) == sha for seq, sha in neon.items())
    drift: list[str] = []
    if invalid_content:
        drift.append("persisted event content or manifest binding differs")
    if headers != expected_headers:
        drift.append("manifest headers differ")
    if not on_chain:
        drift.append("neon head is not on the R2 chain (ahead or divergent)")
    if neon_counts != r2_counts:
        drift.append("event counts by type differ")
    if neon_hash != r2_hash:
        drift.append("ordered event-id hash differs")
    return ReconcileReport(
        neon_head=(neon_head_seq, neon[neon_head_seq]) if neon else None,
        r2_head=(max(chain), chain[max(chain)]) if chain else None,
        neon_on_r2_chain=on_chain,
        pending_seqs=tuple(s for s in sorted(chain) if s > neon_head_seq),
        neon_counts=dict(neon_counts),
        r2_counts=dict(r2_counts),
        neon_hash=neon_hash,
        r2_hash=r2_hash,
        drift=tuple(drift),
    )
