"""Deterministic replay of ledger events: conflicts and linear correction chains.

Replay is a pure left fold over events in ledger order, so the result depends only on
the event sequence, never on how it was batched into manifests.

Rules enforced here:

* One ``forecast_recorded`` per ``forecast_id``. Several ids under one ``forecast_key``
  form a conflict: all are kept and none is current.
* Attestations and certifications must name an already recorded forecast.
* Several ``result_recorded`` / ``grade_recorded`` events may share a logical key.
  Different content under one key is a conflict: all are kept and none is current. The
  first one is the chain head; once the key is corrected no further record is accepted,
  and a conflicted key cannot be corrected. A linked grade names a recorded forecast.
* Every other logical key is single-valued; a change must be a ``correction``.
* A correction supersedes exactly the current chain head of its logical key and type,
  which is always at an earlier position. Forward references (cycles), a second
  supersession of the same target and unknown targets are refused.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import (
    CONFLICT,
    CORRECTION,
    FORECAST_RECORDED,
    GRADE_RECORDED,
    OUTCOME_VALUE_KEYS,
    RECONSTRUCTION_CERTIFICATION,
    SOURCE_ATTESTATION,
    HistoryEvent,
)


class LedgerState:
    """Replay state; ``apply`` raises on the first rule violation."""

    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._forecasts: dict[
            str, dict[str, str]
        ] = {}  # key -> {forecast_id: event_id}
        self._forecast_ids: set[str] = set()
        self._heads: dict[tuple[str, str], str] = {}  # (type, logical_key) -> head id
        self._outcomes: dict[tuple[str, str], set[str]] = {}  # slot -> content digests
        self._corrected: set[tuple[str, str]] = set()

    def __contains__(self, event_id: str) -> bool:
        return event_id in self._ids

    @property
    def event_count(self) -> int:
        return len(self._ids)

    def conflicted_forecast_keys(self) -> tuple[str, ...]:
        return tuple(sorted(k for k, v in self._forecasts.items() if len(v) > 1))

    def forecast_ids_for(self, forecast_key: str) -> tuple[str, ...]:
        return tuple(sorted(self._forecasts.get(forecast_key, {})))

    def conflicted_outcome_keys(self) -> tuple[str, ...]:
        """``type/logical_key`` of results and grades with divergent content."""
        return tuple(
            sorted(f"{t}/{k}" for (t, k), v in self._outcomes.items() if len(v) > 1)
        )

    def summary(self) -> dict[str, Any]:
        """Canonical view of the replay result, used to prove batching independence."""
        conflicted = set(self.conflicted_forecast_keys())
        outcomes = {f"{t}/{k}": sorted(v) for (t, k), v in self._outcomes.items()}
        disputed = set(self.conflicted_outcome_keys())
        return {
            "events": self.event_count,
            "current_forecasts": {
                k: next(iter(v))
                for k, v in self._forecasts.items()
                if k not in conflicted
            },
            "conflicts": {k: sorted(self._forecasts[k]) for k in conflicted},
            "outcome_conflicts": {k: outcomes[k] for k in disputed},
            "heads": {
                f"{t}/{k}": h
                for (t, k), h in self._heads.items()
                if f"{t}/{k}" not in disputed
            },
        }

    def apply(self, event: HistoryEvent) -> None:
        if event.event_id in self._ids:
            raise HistoryValidationError(f"duplicate event {event.event_id}")
        kind, payload = event.event_type, event.payload
        if kind == FORECAST_RECORDED:
            self._forecasts.setdefault(payload["forecast_key"], {})[
                payload["forecast_id"]
            ] = event.event_id
            self._forecast_ids.add(payload["forecast_id"])
        elif kind == CONFLICT:
            known = self._forecasts.get(payload["forecast_key"], {})
            if len(known) < 2 or not set(payload["forecast_ids"]) <= set(known):
                raise HistoryValidationError(
                    "conflict names forecasts that diverge nowhere"
                )
        elif kind == CORRECTION:
            self._apply_correction(event)
        elif kind in OUTCOME_VALUE_KEYS:
            self._apply_outcome(event)
        else:
            if kind in (SOURCE_ATTESTATION, RECONSTRUCTION_CERTIFICATION) and (
                payload["forecast_id"] not in self._forecast_ids
            ):
                raise HistoryValidationError(f"{kind} names an unrecorded forecast")
            slot = (kind, event.logical_key)
            if slot in self._heads:
                raise HistoryValidationError(
                    f"{kind} {event.logical_key!r} already exists; change it by correction"
                )
            self._heads[slot] = event.event_id
        self._ids.add(event.event_id)

    def _apply_outcome(self, event: HistoryEvent) -> None:
        payload = event.payload
        if (
            event.event_type == GRADE_RECORDED
            and payload["forecast_id"] is not None
            and payload["forecast_id"] not in self._forecast_ids
        ):
            raise HistoryValidationError("grade names an unrecorded forecast")
        slot = (event.event_type, event.logical_key)
        if slot in self._corrected:
            raise HistoryValidationError(
                f"{event.event_type} {event.logical_key!r} was corrected; "
                "change it by correction"
            )
        self._outcomes.setdefault(slot, set()).add(payload["content_digest"])
        self._heads.setdefault(slot, event.event_id)

    def _apply_correction(self, event: HistoryEvent) -> None:
        payload = event.payload
        slot = (payload["target_event_type"], event.logical_key)
        if len(self._outcomes.get(slot, ())) > 1:
            raise HistoryValidationError("a conflicted key cannot be corrected")
        head = self._heads.get(slot)
        target = payload["supersedes"]
        if head is None or target not in self._ids:
            raise HistoryValidationError(
                "correction target is unknown or at a later position"
            )
        if target != head:
            raise HistoryValidationError(
                "correction must supersede the current chain head (double supersession)"
            )
        self._heads[slot] = event.event_id
        self._corrected.add(slot)

    def apply_all(self, events: Iterable[HistoryEvent]) -> None:
        for event in events:
            self.apply(event)
