"""Freeze-record attestations from Production ``prospective_week_records``.

Credential scope: ``history-read`` (``DATABASE_URL`` only). Reads the registered row only
(``run_id week freeze_receipt_uri freeze_receipt_sha256 frozen_at first_kickoff_utc
decision_ref``, policy-projected). The receipt itself is never fetched and its digest is
never recomputed here, so a row alone is NOT receipt verification.

Each forecast of a registered run gets one ``reproducibility`` attestation recording the
evidence as it actually is: type ``neon_freeze_record_receipt_unfetched`` (a Neon record
that names a receipt), status ``NOT_VERIFIED``. The recorded digest is kept as the
attestation digest when it is a SHA-256 hex. Unverified receipt evidence is never
promoted; verification is a separate, later fetch-and-check step.

``details.blockers`` lists only what the row itself shows (closed set ``BLOCKERS``):

* ``receipt_digest_missing_or_malformed``: the digest is absent or not a SHA-256 hex
* ``receipt_uri_missing_or_malformed``: the URI is empty, has whitespace or credential-
  or path-shaped text
* ``freeze_not_before_kickoff``: ``frozen_at`` is not strictly before ``first_kickoff_utc``
  (or either is absent)
* ``legacy_attestation_not_receipt``: the URI carries the legacy attestation key mark

A registered run that maps to no forecast in ``forecast_ids`` cannot be attested; it is
listed in the receipts as ``run_not_mapped_to_forecasts`` (counted, never dropped).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import Final

from cks_picks_cfb.season.archive.coverage_sources import LEGACY_KEY_MARK
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.reads import ReadOnlyCursor, read_table
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_source_attestation,
    forbidden_text_reasons,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

TABLE: Final = "prospective_week_records"
EVIDENCE_TYPE: Final = "neon_freeze_record_receipt_unfetched"
STATUS: Final = "NOT_VERIFIED"
BLOCKERS: Final = frozenset(
    {
        "receipt_digest_missing_or_malformed",
        "receipt_uri_missing_or_malformed",
        "freeze_not_before_kickoff",
        "legacy_attestation_not_receipt",
        "run_not_mapped_to_forecasts",
    }
)
_COLUMNS: Final = (
    "run_id",
    "week",
    "freeze_receipt_uri",
    "freeze_receipt_sha256",
    "frozen_at",
    "first_kickoff_utc",
    "decision_ref",
)
_HEX64 = re.compile(r"[0-9a-f]{64}")
ForecastIds = Mapping[tuple[str, str, str], tuple[str, ...]]


def _row_blockers(row: Mapping[str, str | None]) -> tuple[set[str], str | None]:
    """Blockers the row itself shows and the URI safe to record (``None`` if withheld)."""
    blockers: set[str] = set()
    uri = row["freeze_receipt_uri"]
    if not uri or re.search(r"\s", uri) or forbidden_text_reasons(uri):
        blockers.add("receipt_uri_missing_or_malformed")
        uri = None
    elif LEGACY_KEY_MARK in uri:
        blockers.add("legacy_attestation_not_receipt")
    if not _HEX64.fullmatch(row["freeze_receipt_sha256"] or ""):
        blockers.add("receipt_digest_missing_or_malformed")
    frozen, kickoff = row["frozen_at"], row["first_kickoff_utc"]
    # Both are UTC, fixed-width text from the projection, so text order is time order.
    if not frozen or not kickoff or frozen >= kickoff:
        blockers.add("freeze_not_before_kickoff")
    return blockers, uri


def freeze_events(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    *,
    forecast_ids: ForecastIds,
) -> AdapterResult:
    """Freeze-record attestations for every forecast of each registered run."""
    rows = read_table(cursor, policy, TABLE, _COLUMNS)
    by_run: dict[str, set[str]] = defaultdict(set)
    for (run_ref, _game, _target), ids in forecast_ids.items():
        by_run[run_ref].update(ids)
    events: dict[str, HistoryEvent] = {}
    blocker_counts: Counter[str] = Counter()
    unmapped: list[str] = []
    for row in rows:
        run_id = row["run_id"] or ""
        blockers, uri = _row_blockers(row)
        forecasts = sorted(by_run.get(run_id, ()))
        if not forecasts:
            unmapped.append(run_id)
            blockers.add("run_not_mapped_to_forecasts")
        blocker_counts.update(blockers)
        digest = row["freeze_receipt_sha256"]
        for fid in forecasts:
            attestation = build_source_attestation(
                forecast_id=fid,
                axis="reproducibility",
                status=STATUS,
                locator=f"neon:production/{TABLE}/week={row['week']}/run={run_id}",
                digest=digest if _HEX64.fullmatch(digest or "") else None,
                details={
                    "evidence_type": EVIDENCE_TYPE,
                    "receipt_fetched": "false",
                    "digest_checked": "false",
                    "receipt_uri": uri,
                    "frozen_at": row["frozen_at"],
                    "first_kickoff_utc": row["first_kickoff_utc"],
                    "decision_ref": row["decision_ref"],
                    "blockers": ",".join(sorted(blockers)) or None,
                },
            )
            events[attestation.event_id] = attestation
    receipts = {
        "adapter": "freeze",
        "scope": "history-read",
        "rows": len(rows),
        "attestations": len(events),
        "attestations_by_status": {STATUS: len(events)},
        "evidence_type": EVIDENCE_TYPE,
        "rows_by_blocker": {c: blocker_counts[c] for c in sorted(BLOCKERS)},
        "rows_without_blocker": sum(
            1 for r in rows if _row_blockers(r)[0] == set() and r["run_id"] in by_run
        ),
        "run_not_mapped_to_forecasts": sorted(unmapped),
    }
    return AdapterResult(
        tuple(sorted(events.values(), key=lambda e: e.event_id)), receipts
    )
