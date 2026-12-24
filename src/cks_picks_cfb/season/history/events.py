"""Versioned, deterministic events of the game-history ledger.

Event dict shape (one canonical JSON line in a segment)::

    {"event_id": <sha256 hex>, "event_type": ..., "event_version": 1,
     "logical_key": <str>, "payload": {...}, "schema_version": 1}

``event_id`` is the SHA-256 of the canonical bytes of the other five fields. Events
carry no wall-clock time of their own (export and snapshot times belong in the caller's
execution receipts); only source-provided timestamps that are part of the data appear
in payloads, as source-precision strings. Numbers are never floats: every value is the
source text, and a missing value stays ``None``. Events are outcome-blind except for the
``values`` of ``result_recorded`` and ``grade_recorded``.

Identities (contract section 4):

* ``forecast_key``  = SHA-256(season, game_id, target, model_id, model_version, run_ref)
* ``content_digest`` = SHA-256 over the canonical ``values`` mapping
* ``forecast_id``   = SHA-256(forecast_key, content_digest)
* result key        = SHA-256(season, game_id, source_family)
* grade key         = SHA-256(season, game_id, target, forecast_id, unlinked_run_ref,
  grading_version, market_snapshot_id, market_quote_id)

The release locator or bundle id is not part of the key: the same run seen in several
bundles is one ``forecast_recorded`` event plus extra ``source_attestation`` events.

Stage 3 adapters use the ``build_*`` functions; each takes plain keyword arguments and
returns a validated, frozen :class:`HistoryEvent`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage import OUTCOME_BEARING_COLUMNS
from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history.errors import (
    HistoryValidationError,
    LedgerIntegrityError,
)

SCHEMA_VERSION: Final = 1
EVENT_VERSION: Final = 1

FORECAST_RECORDED: Final = "forecast_recorded"
SOURCE_ATTESTATION: Final = "source_attestation"
MARKET_SNAPSHOT_RECORDED: Final = "market_snapshot_recorded"
CATALOG_SNAPSHOT: Final = "catalog_snapshot"
ACTIVATION_SNAPSHOT: Final = "activation_snapshot"
SCHEDULE_GAME: Final = "schedule_game"
CORRECTION: Final = "correction"
CONFLICT: Final = "conflict"
RECONSTRUCTION_CERTIFICATION: Final = "reconstruction_certification"
RESULT_RECORDED: Final = "result_recorded"
GRADE_RECORDED: Final = "grade_recorded"

#: The only types whose ``values`` may carry outcome-bearing keys (exact key sets).
OUTCOME_VALUE_KEYS: Final = {
    RESULT_RECORDED: frozenset({"home_points", "away_points", "completion_state"}),
    GRADE_RECORDED: frozenset({"side", "result", "profit_units"}),
}
_SOURCE_FAMILIES: Final = frozenset({"release", "legacy", "lake"})
_GRADE_TARGETS: Final = frozenset({"spread", "total"})
_FORECAST_LINKS: Final = frozenset({"linked", "forecast_absent", "forecast_ambiguous"})

#: Closed set of reasons a correction may give.
CORRECTION_REASONS: Final = frozenset(
    {"source_corrected", "identity_fixed", "provenance_updated", "status_revised"}
)
#: Forecast values are never corrected; conflicts and corrections are not correctable.
CORRECTABLE_TYPES: Final = frozenset(
    {
        SOURCE_ATTESTATION,
        MARKET_SNAPSHOT_RECORDED,
        CATALOG_SNAPSHOT,
        ACTIVATION_SNAPSHOT,
        SCHEDULE_GAME,
        RECONSTRUCTION_CERTIFICATION,
        RESULT_RECORDED,
        GRADE_RECORDED,
    }
)

_HEX64 = re.compile(r"[0-9a-f]{64}")
_WALL_CLOCK_KEYS = frozenset({"written_at", "exported_at", "snapshot_taken_at"})
_FORBIDDEN_TEXT: Final = {
    "local_path": re.compile(r"/Users/"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "url_credentials": re.compile(r"://[^/\s:@]+:[^/\s@]+@"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "credential_name": re.compile(
        r"(?i)\b(secret_access_key|access_key_id|password|passwd|api[_-]?key)\b"
    ),
}


def forbidden_text_reasons(text: str) -> tuple[str, ...]:
    """Names of credential-shaped or local-path patterns found in ``text``."""
    return tuple(name for name, rx in _FORBIDDEN_TEXT.items() if rx.search(text))


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_of(doc: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON bytes of ``doc``."""
    return sha256_hex(_canonical_json(doc))


def _outcome_path(event_type: str, payload: Mapping[str, Any]) -> tuple | None:
    """Where outcome-bearing keys are permitted in this payload, if anywhere."""
    if event_type in OUTCOME_VALUE_KEYS:
        return ("values",)
    if event_type == CORRECTION and payload.get("target_event_type") in tuple(
        OUTCOME_VALUE_KEYS
    ):
        return ("replacement", "values")
    return None


def _check_json(node: Any, allowed: tuple | None, path: tuple = ()) -> None:
    """Allow only str, None, bool, int, list and str-keyed dict; no floats ever.

    Outcome-bearing keys are refused except in the dict at path ``allowed``.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            if not isinstance(key, str):
                raise HistoryValidationError(f"payload key must be str: {key!r}")
            if key in OUTCOME_BEARING_COLUMNS and path != allowed:
                raise HistoryValidationError(f"outcome-bearing key refused: {key!r}")
            if key in _WALL_CLOCK_KEYS:
                raise HistoryValidationError(f"wall-clock key refused: {key!r}")
            _check_json(key, allowed)
            _check_json(value, allowed, (*path, key))
    elif isinstance(node, (list, tuple)):
        for item in node:
            _check_json(item, allowed, (*path, None))
    elif isinstance(node, str):
        if reasons := forbidden_text_reasons(node):
            raise HistoryValidationError(f"forbidden text in payload: {reasons}")
    elif node is not None and not isinstance(node, (bool, int)):
        raise HistoryValidationError(
            f"unsupported payload value type {type(node).__name__} (floats are refused)"
        )


def _is_flat(node: Any) -> bool:
    return isinstance(node, dict) and all(
        isinstance(k, str) and (v is None or isinstance(v, str))
        for k, v in node.items()
    )


def _is_hex_list(node: Any, *, minimum: int = 0) -> bool:
    return (
        isinstance(node, list)
        and len(node) >= minimum
        and all(isinstance(x, str) and _HEX64.fullmatch(x) for x in node)
    )


# type -> (required non-empty str fields, nullable str fields, extra fields)
_SPECS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]]] = {
    FORECAST_RECORDED: (
        (
            "forecast_key",
            "content_digest",
            "forecast_id",
            "season",
            "game_id",
            "target",
            "model_id",
            "run_ref",
        ),
        ("model_version",),
        ("values",),
    ),
    SOURCE_ATTESTATION: (
        ("forecast_id", "axis", "status", "locator"),
        ("digest",),
        ("details",),
    ),
    MARKET_SNAPSHOT_RECORDED: (
        ("provider", "quote_id", "game_id", "captured_at"),
        ("fetched_at", "line_tag"),
        ("lines",),
    ),
    CATALOG_SNAPSHOT: (("table", "snapshot_label"), (), ("row_count", "rows")),
    ACTIVATION_SNAPSHOT: (("table", "snapshot_label"), (), ("row_count", "rows")),
    SCHEDULE_GAME: (("season", "game_id"), (), ("fields",)),
    CORRECTION: (
        ("supersedes", "target_event_type", "reason_code"),
        (),
        ("replacement",),
    ),
    CONFLICT: (("forecast_key",), (), ("forecast_ids",)),
    RECONSTRUCTION_CERTIFICATION: (
        ("forecast_id", "method_contract", "certifier", "verdict"),
        (),
        ("input_digests",),
    ),
    RESULT_RECORDED: (
        ("season", "game_id", "source_family", "content_digest"),
        (),
        ("values", "evidence"),
    ),
    GRADE_RECORDED: (
        (
            "season",
            "game_id",
            "target",
            "forecast_link",
            "grading_version",
            "content_digest",
        ),
        ("forecast_id", "unlinked_run_ref", "market_snapshot_id", "market_quote_id"),
        ("values", "evidence"),
    ),
}
_HEX_FIELDS = frozenset({"forecast_key", "content_digest", "forecast_id", "supersedes"})
_FLAT_FIELDS = ("values", "details", "lines", "fields")


def _canonical_evidence(evidence: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Unique entries in canonical order."""
    unique = {_canonical_json(dict(e)): dict(e) for e in evidence}
    return [unique[k] for k in sorted(unique)]


def _validate_outcome(event_type: str, payload: Mapping[str, Any]) -> None:
    values = payload["values"]
    keys = OUTCOME_VALUE_KEYS[event_type]
    if set(values) != keys or not all(values.values()):
        raise HistoryValidationError(
            f"{event_type}.values must be exactly {sorted(keys)}, all non-empty"
        )
    if payload["content_digest"] != digest_of(values):
        raise HistoryValidationError("content_digest does not match values")
    evidence = payload["evidence"]
    if not (
        isinstance(evidence, list)
        and evidence
        and all(_is_flat(e) for e in evidence)
        and evidence == _canonical_evidence(evidence)
    ):
        raise HistoryValidationError(
            f"{event_type}.evidence must be non-empty, flat, sorted and unique"
        )
    if event_type == RESULT_RECORDED:
        if payload["source_family"] not in _SOURCE_FAMILIES:
            raise HistoryValidationError("unknown source_family")
        return
    if payload["target"] not in _GRADE_TARGETS:
        raise HistoryValidationError("unknown grade target")
    if payload["forecast_link"] not in _FORECAST_LINKS:
        raise HistoryValidationError("unknown forecast_link")
    forecast_id, run_ref = payload["forecast_id"], payload["unlinked_run_ref"]
    if payload["forecast_link"] == "linked":
        if not _HEX64.fullmatch(forecast_id or "") or run_ref is not None:
            raise HistoryValidationError(
                "a linked grade needs a forecast_id and no unlinked_run_ref"
            )
    elif forecast_id is not None or not run_ref:
        raise HistoryValidationError(
            "an unlinked grade needs an unlinked_run_ref and no forecast_id"
        )


def _validate_payload(event_type: str, payload: Mapping[str, Any]) -> None:
    required, nullable, extra = _SPECS[event_type]
    if set(payload) != {*required, *nullable, *extra}:
        raise HistoryValidationError(
            f"{event_type} payload keys must be exactly {sorted({*required, *nullable, *extra})}"
        )
    for name in required:
        value = payload[name]
        if not isinstance(value, str) or not value:
            raise HistoryValidationError(f"{event_type}.{name} must be a non-empty str")
        if name in _HEX_FIELDS and not _HEX64.fullmatch(value):
            raise HistoryValidationError(f"{event_type}.{name} must be a SHA-256 hex")
    for name in nullable:
        if payload[name] is not None and not isinstance(payload[name], str):
            raise HistoryValidationError(f"{event_type}.{name} must be str or None")
    if (digest := payload.get("digest")) is not None and not _HEX64.fullmatch(digest):
        raise HistoryValidationError(f"{event_type}.digest must be a SHA-256 hex")
    for name in _FLAT_FIELDS:
        if name in payload and not _is_flat(payload[name]):
            raise HistoryValidationError(
                f"{event_type}.{name} must map str to str or None (source text only)"
            )
    if "rows" in payload:
        rows = payload["rows"]
        if not isinstance(rows, list) or not all(_is_flat(r) for r in rows):
            raise HistoryValidationError(f"{event_type}.rows must be flat str mappings")
        if payload["row_count"] != len(rows):
            raise HistoryValidationError(f"{event_type}.row_count does not match rows")
    if event_type == CONFLICT and not (
        _is_hex_list(payload["forecast_ids"], minimum=2)
        and payload["forecast_ids"] == sorted(set(payload["forecast_ids"]))
    ):
        raise HistoryValidationError(
            "conflict.forecast_ids must be >=2 sorted unique ids"
        )
    if event_type == RECONSTRUCTION_CERTIFICATION and not _is_hex_list(
        payload["input_digests"]
    ):
        raise HistoryValidationError("input_digests must be a list of SHA-256 hex")
    if event_type == FORECAST_RECORDED:
        key = forecast_key_of(payload)
        digest_ok = payload["content_digest"] == digest_of(payload["values"])
        if payload["forecast_key"] != key or not digest_ok:
            raise HistoryValidationError("forecast identity does not match its fields")
        if payload["forecast_id"] != forecast_id_of(key, payload["content_digest"]):
            raise HistoryValidationError("forecast_id does not match key and content")
    if event_type in OUTCOME_VALUE_KEYS:
        _validate_outcome(event_type, payload)
    if event_type == CORRECTION:
        if payload["reason_code"] not in CORRECTION_REASONS:
            raise HistoryValidationError(
                f"unknown reason_code {payload['reason_code']!r}"
            )
        target = payload["target_event_type"]
        if target not in CORRECTABLE_TYPES:
            raise HistoryValidationError(f"{target!r} events are not correctable")
        if not isinstance(payload["replacement"], dict):
            raise HistoryValidationError("correction.replacement must be an object")
        _validate_payload(target, payload["replacement"])


def forecast_key_of(fields: Mapping[str, Any]) -> str:
    return digest_of(
        {
            name: fields[name]
            for name in (
                "season",
                "game_id",
                "target",
                "model_id",
                "model_version",
                "run_ref",
            )
        }
    )


def forecast_id_of(forecast_key: str, content_digest: str) -> str:
    return digest_of({"forecast_key": forecast_key, "content_digest": content_digest})


_DERIVED_KEYS: Final[dict[str, Callable[[Mapping[str, Any]], str]]] = {
    FORECAST_RECORDED: lambda p: p["forecast_key"],
    SOURCE_ATTESTATION: lambda p: digest_of(
        {"forecast_id": p["forecast_id"], "axis": p["axis"], "locator": p["locator"]}
    ),
    MARKET_SNAPSHOT_RECORDED: lambda p: digest_of(
        {k: p[k] for k in ("provider", "quote_id", "game_id", "captured_at")}
    ),
    CATALOG_SNAPSHOT: lambda p: f"{p['table']}@{p['snapshot_label']}",
    ACTIVATION_SNAPSHOT: lambda p: f"{p['table']}@{p['snapshot_label']}",
    SCHEDULE_GAME: lambda p: f"{p['season']}/{p['game_id']}",
    CONFLICT: lambda p: p["forecast_key"],
    RECONSTRUCTION_CERTIFICATION: lambda p: digest_of(
        {k: p[k] for k in ("forecast_id", "method_contract", "certifier")}
    ),
    RESULT_RECORDED: lambda p: digest_of(
        {k: p[k] for k in ("season", "game_id", "source_family")}
    ),
    GRADE_RECORDED: lambda p: digest_of(
        {
            k: p[k]
            for k in (
                "season",
                "game_id",
                "target",
                "forecast_id",
                "unlinked_run_ref",
                "grading_version",
                "market_snapshot_id",
                "market_quote_id",
            )
        }
    ),
}


def derive_logical_key(event_type: str, payload: Mapping[str, Any]) -> str:
    """Logical key of a non-correction event (a correction reuses its target's key)."""
    return _DERIVED_KEYS[event_type](payload)


@dataclass(frozen=True, slots=True)
class HistoryEvent:
    """One validated, immutable ledger event."""

    event_type: str
    logical_key: str
    payload: Mapping[str, Any]
    event_version: int = EVENT_VERSION
    event_id: str = field(init=False)

    def __post_init__(self) -> None:
        if self.event_type not in _SPECS:
            raise HistoryValidationError(f"unknown event_type {self.event_type!r}")
        if self.event_version != EVENT_VERSION:
            raise HistoryValidationError(
                f"unsupported event_version {self.event_version!r}"
            )
        if not isinstance(self.payload, Mapping):
            raise HistoryValidationError("payload must be a mapping")
        _check_json(self.payload, _outcome_path(self.event_type, self.payload))
        # A private canonical copy: later mutation by the caller cannot change identity.
        payload = json.loads(_canonical_json(self.payload))
        _validate_payload(self.event_type, payload)
        keyed = (
            (payload["target_event_type"], payload["replacement"])
            if self.event_type == CORRECTION
            else (self.event_type, payload)
        )
        if self.logical_key != derive_logical_key(*keyed):
            raise HistoryValidationError("logical_key does not match the payload")
        if not isinstance(self.logical_key, str) or not self.logical_key:
            raise HistoryValidationError("logical_key must be a non-empty str")
        object.__setattr__(self, "payload", payload)
        object.__setattr__(self, "event_id", digest_of(self._body()))

    def _body(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "event_type": self.event_type,
            "event_version": self.event_version,
            "logical_key": self.logical_key,
            "payload": self.payload,
        }

    def to_dict(self) -> dict[str, Any]:
        return {**self._body(), "event_id": self.event_id}

    def to_canonical_bytes(self) -> bytes:
        """One canonical JSON line (sorted keys, ascii, trailing newline)."""
        return _canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, doc: Mapping[str, Any]) -> HistoryEvent:
        """Rebuild and re-verify a stored event; a wrong ``event_id`` is tamper."""
        expected = {
            "event_id",
            "event_type",
            "event_version",
            "logical_key",
            "payload",
            "schema_version",
        }
        if set(doc) != expected or doc["schema_version"] != SCHEMA_VERSION:
            raise HistoryValidationError("unsupported or malformed event document")
        event = cls(
            event_type=doc["event_type"],
            logical_key=doc["logical_key"],
            payload=doc["payload"],
            event_version=doc["event_version"],
        )
        if event.event_id != doc["event_id"]:
            raise LedgerIntegrityError(f"event_id mismatch for {doc['event_id']!r}")
        return event


def _event(event_type: str, payload: dict[str, Any]) -> HistoryEvent:
    return HistoryEvent(event_type, derive_logical_key(event_type, payload), payload)


def build_forecast_recorded(
    *,
    season: str,
    game_id: str,
    target: str,
    model_id: str,
    model_version: str | None,
    run_ref: str,
    values: Mapping[str, str | None],
) -> HistoryEvent:
    """One forecast: ``values`` are source-precision strings (``None`` when missing)."""
    fields = {
        "season": season,
        "game_id": game_id,
        "target": target,
        "model_id": model_id,
        "model_version": model_version,
        "run_ref": run_ref,
    }
    if not _is_flat(dict(values)):
        raise HistoryValidationError("values must map str to str or None")
    key = forecast_key_of(fields)
    content = digest_of(dict(values))
    return _event(
        FORECAST_RECORDED,
        {
            **fields,
            "forecast_key": key,
            "content_digest": content,
            "forecast_id": forecast_id_of(key, content),
            "values": dict(values),
        },
    )


def build_source_attestation(
    *,
    forecast_id: str,
    axis: str,
    status: str,
    locator: str,
    digest: str | None = None,
    details: Mapping[str, str | None] | None = None,
) -> HistoryEvent:
    """Evidence about one forecast on one axis; statuses are never upgraded or merged."""
    return _event(
        SOURCE_ATTESTATION,
        {
            "forecast_id": forecast_id,
            "axis": axis,
            "status": status,
            "locator": locator,
            "digest": digest,
            "details": dict(details or {}),
        },
    )


def build_market_snapshot_recorded(
    *,
    provider: str,
    quote_id: str,
    game_id: str,
    captured_at: str,
    fetched_at: str | None = None,
    line_tag: str | None = None,
    lines: Mapping[str, str | None],
) -> HistoryEvent:
    """One exact market quote in source precision (times are source-provided)."""
    return _event(
        MARKET_SNAPSHOT_RECORDED,
        {
            "provider": provider,
            "quote_id": quote_id,
            "game_id": game_id,
            "captured_at": captured_at,
            "fetched_at": fetched_at,
            "line_tag": line_tag,
            "lines": dict(lines),
        },
    )


def build_market_lineage(
    *,
    forecast_id: str,
    snapshot_event_id: str,
    policy: str,
    source_dataset_digest: str | None = None,
) -> HistoryEvent:
    """Benchmark lineage: which forecast used which exact snapshot under which policy."""
    return build_source_attestation(
        forecast_id=forecast_id,
        axis="market_lineage",
        status="USED",
        locator=snapshot_event_id,
        digest=source_dataset_digest,
        details={"policy": policy},
    )


def _build_snapshot(
    event_type: str,
    table: str,
    snapshot_label: str,
    rows: Sequence[Mapping[str, str | None]],
) -> HistoryEvent:
    ordered = sorted((dict(r) for r in rows), key=_canonical_json)
    return _event(
        event_type,
        {
            "table": table,
            "snapshot_label": snapshot_label,
            "row_count": len(ordered),
            "rows": ordered,
        },
    )


def build_catalog_snapshot(
    *, table: str, snapshot_label: str, rows: Sequence[Mapping[str, str | None]]
) -> HistoryEvent:
    """Verbatim dated catalog rows; rows are sorted canonically for determinism."""
    return _build_snapshot(CATALOG_SNAPSHOT, table, snapshot_label, rows)


def build_activation_snapshot(
    *, table: str, snapshot_label: str, rows: Sequence[Mapping[str, str | None]]
) -> HistoryEvent:
    """Verbatim dated activation-pointer rows; rows are sorted canonically."""
    return _build_snapshot(ACTIVATION_SNAPSHOT, table, snapshot_label, rows)


def build_schedule_game(
    *, season: str, game_id: str, fields: Mapping[str, str | None]
) -> HistoryEvent:
    """Schedule identity and flat metadata of one game (no outcomes)."""
    return _event(
        SCHEDULE_GAME, {"season": season, "game_id": game_id, "fields": dict(fields)}
    )


def build_conflict(*, forecast_key: str, forecast_ids: Sequence[str]) -> HistoryEvent:
    """Divergent forecasts under one key; all are kept and none is current."""
    return _event(
        CONFLICT,
        {"forecast_key": forecast_key, "forecast_ids": sorted(set(forecast_ids))},
    )


def build_reconstruction_certification(
    *,
    forecast_id: str,
    method_contract: str,
    input_digests: Sequence[str],
    certifier: str,
    verdict: str,
) -> HistoryEvent:
    """``verdict`` is the certification verdict (``result`` is an outcome column name)."""
    return _event(
        RECONSTRUCTION_CERTIFICATION,
        {
            "forecast_id": forecast_id,
            "method_contract": method_contract,
            "input_digests": sorted(set(input_digests)),
            "certifier": certifier,
            "verdict": verdict,
        },
    )


def _outcome_event(
    event_type: str,
    identity: dict[str, str | None],
    values: Mapping[str, str | None],
    evidence: Sequence[Mapping[str, str | None]],
) -> HistoryEvent:
    if not _is_flat(dict(values)) or not all(_is_flat(dict(e)) for e in evidence):
        raise HistoryValidationError("values and evidence must map str to str or None")
    return _event(
        event_type,
        {
            **identity,
            "content_digest": digest_of(dict(values)),
            "values": dict(values),
            "evidence": _canonical_evidence(evidence),
        },
    )


def build_result_recorded(
    *,
    season: str,
    game_id: str,
    source_family: str,
    values: Mapping[str, str | None],
    evidence: Sequence[Mapping[str, str | None]],
) -> HistoryEvent:
    """One source family's final score of one game, in source precision."""
    identity = {"season": season, "game_id": game_id, "source_family": source_family}
    return _outcome_event(RESULT_RECORDED, identity, values, evidence)


def build_grade_recorded(
    *,
    season: str,
    game_id: str,
    target: str,
    forecast_id: str | None,
    forecast_link: str,
    unlinked_run_ref: str | None,
    grading_version: str,
    market_snapshot_id: str | None,
    market_quote_id: str | None,
    values: Mapping[str, str | None],
    evidence: Sequence[Mapping[str, str | None]],
) -> HistoryEvent:
    """One recorded grade, never recomputed; unlinked grades name their run instead."""
    identity = {
        "season": season,
        "game_id": game_id,
        "target": target,
        "forecast_id": forecast_id,
        "forecast_link": forecast_link,
        "unlinked_run_ref": unlinked_run_ref,
        "grading_version": grading_version,
        "market_snapshot_id": market_snapshot_id,
        "market_quote_id": market_quote_id,
    }
    return _outcome_event(GRADE_RECORDED, identity, values, evidence)


def build_correction(
    *, head: HistoryEvent, reason_code: str, replacement: Mapping[str, Any]
) -> HistoryEvent:
    """Supersede the current chain ``head`` with a replacement payload of the same key.

    ``head`` is the original event, or the latest correction when the chain has one.
    """
    target_type = (
        head.payload["target_event_type"]
        if head.event_type == CORRECTION
        else head.event_type
    )
    return HistoryEvent(
        CORRECTION,
        head.logical_key,
        {
            "supersedes": head.event_id,
            "target_event_type": target_type,
            "reason_code": reason_code,
            "replacement": dict(replacement),
        },
    )
