"""Offline plan of the manifests that would append outcome events to the ledger.

Works on a downloaded copy of the ledger and stages a complete appended copy locally.
Nothing is ever written to R2.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

from cks_picks_cfb.season.archive.r2_store import GAME_HISTORY_ARCHIVE_PREFIX
from cks_picks_cfb.season.history.errors import (
    LedgerBudgetError,
    LedgerIntegrityError,
)
from cks_picks_cfb.season.history.events import (
    CORRECTION,
    GRADE_RECORDED,
    RESULT_RECORDED,
    HistoryEvent,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import COMMITTED, build_final_bytes
from cks_picks_cfb.season.history.increment import Increment
from cks_picks_cfb.season.history.ledger import (
    LedgerEntry,
    LedgerReader,
    LedgerReport,
)
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.projection import ordered_hash
from cks_picks_cfb.season.history.replay import LedgerState
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments

BUDGET: Final = 167_772_160
EXPECTED_HEAD: Final = (
    "7e4966543e25287c9f026724d2c36431dc1dac31de257284914a06ddcba29861"
)
EXPECTED_SEQ: Final = 6
_BATCH_ORDER: Final = (RESULT_RECORDED, GRADE_RECORDED, CORRECTION)


class _LocalStore:
    """Read-only, credential-free transport for a downloaded ledger."""

    config = SimpleNamespace(mode="game_history", prefix=GAME_HISTORY_ARCHIVE_PREFIX)

    def __init__(self, root: Path) -> None:
        self.root = root

    def list_objects_under_rel_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return sorted(
            (p.relative_to(self.root).as_posix(), p.stat().st_size)
            for p in (self.root / prefix).rglob("*")
            if p.is_file()
        )

    def read_raw_object(self, rel_path: str, *, max_bytes: int) -> bytes:
        path = self.root / rel_path
        if path.stat().st_size > max_bytes:
            raise LedgerIntegrityError(f"oversized local object {rel_path}")
        return path.read_bytes()


def _verify(root: Path) -> tuple[LedgerState, LedgerReport]:
    state = LedgerState()

    def consume(entry: LedgerEntry) -> None:
        state.apply_all(
            HistoryEvent.from_dict(
                {k: v for k, v in e.items() if k != "ledger_position"}
            )
            for e in entry.events
        )

    report = LedgerReader(_LocalStore(root)).load(consume=consume)
    if any(
        (
            report.uncommitted,
            report.abandoned,
            report.orphan_segments,
            report.stranded_finals,
            report.unexpected_keys,
        )
    ):
        raise LedgerIntegrityError("unexpected ledger state")
    return state, report


def plan_append(
    ledger_dir: Path,
    events: Sequence[HistoryEvent],
    staging_dir: Path,
    *,
    budget: int = BUDGET,
    expected_head: str = EXPECTED_HEAD,
    expected_seq: int = EXPECTED_SEQ,
    allowed_types: Sequence[str] = _BATCH_ORDER,
) -> dict[str, Any]:
    """Stage ``ledger_dir`` plus the new manifests into a new ``staging_dir``.

    One manifest per event type, in ``allowed_types`` order. The defaults are those of
    the completed outcome increment; new increments go through :func:`plan_increment`.
    """
    state, report = _verify(ledger_dir)
    if (report.head_seq, report.head_sha256) != (expected_seq, expected_head):
        raise LedgerIntegrityError("ledger head differs from the expected head")
    new = list({e.event_id: e for e in events if e.event_id not in state}.values())
    if other := {e.event_type for e in new} - set(allowed_types):
        raise LedgerIntegrityError(f"unplanned event types: {sorted(other)}")

    added: dict[str, bytes] = {}
    seq, head = report.head_seq, report.head_sha256
    for kind in allowed_types:
        batch = [e for e in new if e.event_type == kind]
        if not batch:
            continue
        state.apply_all(batch)
        seq += 1
        segments = split_segments(batch)
        for segment in segments:
            if segment.digest not in report.stored_segments:
                added[segment_rel_path(segment.digest)] = segment.data
        manifest = build_manifest_bytes(seq, head, segments)
        head = sha256_hex(manifest)
        added[manifest_rel_path(seq)] = manifest
        added[final_rel_path(seq)] = build_final_bytes(
            seq, COMMITTED, manifest_sha256=head
        )

    new_bytes = sum(map(len, added.values()))
    total = report.ledger_bytes + new_bytes
    if total > budget:
        raise LedgerBudgetError(
            f"appended ledger is {total} bytes, over the budget of {budget}"
        )

    source = _LocalStore(ledger_dir)
    staging_dir.mkdir(mode=0o700, exist_ok=False)
    existing = {
        key: source.read_raw_object(key, max_bytes=size)
        for key, size in source.list_objects_under_rel_prefix("ledger")
    }
    for key, data in (existing | added).items():
        path = staging_dir / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)

    staged_state, staged = _verify(staging_dir)
    if (staged.head_seq, staged.head_sha256, staged.ledger_bytes) != (
        seq,
        head,
        total,
    ) or staged_state.event_count != state.event_count:
        raise LedgerIntegrityError("staged ledger differs from the plan")
    return {
        "objects": [
            {"key": key, "bytes": len(data), "sha256": sha256_hex(data)}
            for key, data in added.items()
        ],
        "new_bytes": new_bytes,
        "total_bytes": total,
        "budget": budget,
        "headroom": budget - total,
        "new_head": head,
        "new_head_seq": seq,
        "events_by_type": dict(sorted(Counter(e.event_type for e in new).items())),
    }


def plan_increment(
    ledger_dir: Path,
    events: Sequence[HistoryEvent],
    staging_dir: Path,
    increment: Increment,
    *,
    budget: int = BUDGET,
) -> dict[str, Any]:
    """:func:`plan_append` with head, types and counts from ``increment``, plus the
    digests an unbuilt increment lacks. A built increment must be reproduced exactly.
    """
    state, report = _verify(ledger_dir)
    if (report.head_sha256, state.event_count) != (
        increment.base_head,
        increment.base_events,
    ):
        raise LedgerIntegrityError("ledger differs from the increment base")
    plan = plan_append(
        ledger_dir,
        events,
        staging_dir,
        budget=budget,
        expected_head=increment.base_head,
        expected_seq=increment.base_seq,
        allowed_types=increment.allowed_event_types,
    )
    if (
        plan["events_by_type"] != dict(increment.added_by_type)
        or plan["new_head_seq"] != increment.head_seq
    ):
        raise LedgerIntegrityError("planned counts differ from the increment")
    rows, counts = [], Counter()
    for entry in LedgerReader(_LocalStore(staging_dir)).read():
        for event in entry.events:
            rows.append((event["event_id"], *event["ledger_position"]))
            counts[event["event_type"]] += 1
    if len(rows) != increment.events or counts != increment.events_by_type:
        raise LedgerIntegrityError("appended totals differ from the increment")
    stream = b"".join(
        (staging_dir / o["key"]).read_bytes()
        for o in plan["objects"]
        if "/segments/" in o["key"]
    )
    built = {
        "head_sha256": plan["new_head"],
        "content_hash": ordered_hash(rows),
        "events_sha256": sha256_hex(stream),
        "total_bytes": plan["total_bytes"],
        "objects": [
            {"key": o["key"], "size": o["bytes"], "sha256": o["sha256"]}
            for o in plan["objects"]
        ],
    }
    if increment.built and (
        built["head_sha256"],
        built["content_hash"],
        built["events_sha256"],
        built["total_bytes"],
        tuple(built["objects"]),
    ) != (
        increment.head_sha256,
        increment.content_hash,
        increment.events_sha256,
        increment.total_bytes,
        increment.objects,
    ):
        raise LedgerIntegrityError("build differs from the increment digests")
    return plan | {"built": built}
