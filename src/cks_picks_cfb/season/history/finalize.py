"""Exclusive finalization records: ``ledger/manifests/<seq:08d>.final.json``.

COMMITTED (carrying the manifest SHA-256) and ABANDONED (carrying a closed reason code)
compete for the same key. The key is created only through ``put_raw_object_once``
(conditional create, ``If-None-Match: *``), so exactly one decision can exist per
sequence; the loser re-reads, sees the winner and aborts with
:class:`FinalizationLostError`. There is no single-writer fallback.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from cks_picks_cfb.season.archive.errors import ArchiveIntegrityError
from cks_picks_cfb.season.archive.r2_store import (
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history.errors import (
    ConditionalCreateUnavailableError,
    FinalizationLostError,
    LedgerIntegrityError,
)
from cks_picks_cfb.season.history.events import _HEX64, sha256_hex
from cks_picks_cfb.season.history.manifest import final_rel_path

FINAL_SCHEMA_VERSION: Final = 1
COMMITTED: Final = "COMMITTED"
ABANDONED: Final = "ABANDONED"
#: Closed reasons for abandoning a sequence during recovery.
ABANDON_REASONS: Final = frozenset({"segments_unverifiable", "manifest_invalid"})
MAX_CONTROL_BYTES: Final = 4 * 1024 * 1024
PROBE_REL_PATH: Final = "ledger/probe/conditional-create-v1.json"


@dataclass(frozen=True, slots=True)
class FinalRecord:
    seq: int
    decision: str
    manifest_sha256: str | None
    reason: str | None


def build_final_bytes(
    seq: int,
    decision: str,
    *,
    manifest_sha256: str | None = None,
    reason: str | None = None,
) -> bytes:
    final = FinalRecord(seq, decision, manifest_sha256, reason)
    _check_final(final)
    return _canonical_json(
        {
            "schema_version": FINAL_SCHEMA_VERSION,
            "seq": seq,
            "decision": decision,
            "manifest_sha256": manifest_sha256,
            "reason": reason,
        }
    )


def _check_final(final: FinalRecord) -> None:
    committed = (
        final.decision == COMMITTED
        and final.reason is None
        and final.manifest_sha256 is not None
        and bool(_HEX64.fullmatch(final.manifest_sha256))
    )
    abandoned = (
        final.decision == ABANDONED
        and final.manifest_sha256 is None
        and final.reason in ABANDON_REASONS
    )
    if not (committed or abandoned):
        raise LedgerIntegrityError(f"malformed finalization record: {final}")


def parse_final(raw: bytes, seq: int) -> FinalRecord:
    try:
        doc = json.loads(raw)
        if _canonical_json(doc) != raw or doc["schema_version"] != FINAL_SCHEMA_VERSION:
            raise ValueError("not canonical or unsupported")
        final = FinalRecord(
            doc["seq"], doc["decision"], doc["manifest_sha256"], doc["reason"]
        )
        if set(doc) != {
            "schema_version",
            "seq",
            "decision",
            "manifest_sha256",
            "reason",
        }:
            raise ValueError("unexpected keys")
    except (ValueError, KeyError, TypeError) as exc:
        raise LedgerIntegrityError(f"malformed finalization record: {exc}") from exc
    if final.seq != seq:
        raise LedgerIntegrityError(
            f"finalization record names seq {final.seq}, not {seq}"
        )
    _check_final(final)
    return final


def finalize_once(
    writer: R2ArchiveStoreWriter,
    reader: R2ArchiveStoreReader,
    seq: int,
    raw: bytes,
) -> None:
    """Create the finalization record, or abort because another decision already exists."""
    path = final_rel_path(seq)
    try:
        writer.put_raw_object_once(path, raw, sha256_hex(raw), "application/json")
    except ArchiveIntegrityError:
        stored = reader.read_raw_object(path, max_bytes=MAX_CONTROL_BYTES)
        winner = parse_final(stored, seq)
        raise FinalizationLostError(
            f"sequence {seq} was already finalized as {winner.decision}",
            seq=seq,
            winner=winner.decision,
        ) from None


def probe_conditional_create(
    writer: R2ArchiveStoreWriter, reader: R2ArchiveStoreReader
) -> None:
    """Prove create-only writes: a second, different write to one key must be refused.

    Writes one tiny scratch key (``ledger/probe/...``) outside the budgeted keys. Against
    real R2 this is a live write and belongs to the authorized preflight.
    """
    first = _canonical_json({"probe": "conditional-create", "n": 1})
    second = _canonical_json({"probe": "conditional-create", "n": 2})
    try:
        writer.put_raw_object_once(
            PROBE_REL_PATH, first, sha256_hex(first), "application/json"
        )
    except TypeError as exc:
        raise ConditionalCreateUnavailableError(
            "the client does not support conditional create"
        ) from exc
    try:
        writer.put_raw_object_once(
            PROBE_REL_PATH, second, sha256_hex(second), "application/json"
        )
    except ArchiveIntegrityError:
        stored = reader.read_raw_object(PROBE_REL_PATH, max_bytes=MAX_CONTROL_BYTES)
        if stored == first:
            return
    raise ConditionalCreateUnavailableError(
        "a conflicting write to an existing key was not refused"
    )
