"""The committed, reviewed description of one ledger increment.

One JSON file per increment under ``conf/history/increments/``. It pins the base ledger
(head, events, hash and every object), the allowed event types, the added counts and
schedule keys, and the whole-ledger expectations after the append. Digests of objects
that have not been built yet are ``null`` with ``review.status`` ``unbuilt``. Appending
and projecting require every one of them filled and ``review.status`` ``reviewed``
(:func:`require_ready`). The filled file is reviewed and committed, so the
``--reviewed-commit`` gate of the tools that read it covers its content.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import _SPECS

INCREMENT_DIR: Final = Path(__file__).resolve().parents[4] / "conf/history/increments"
SCHEMA_VERSION: Final = 1
UNBUILT: Final = "unbuilt"
REVIEWED: Final = "reviewed"
#: Filled from a build; ``None`` until then, all together.
BUILT_FIELDS: Final = (
    "head_sha256",
    "content_hash",
    "events_sha256",
    "total_bytes",
    "objects",
)
DISTINCTIONS: Final = (
    "events_by_type_and_family",
    "grades_by_grading_version",
    "grades_by_publication_status",
    "results_by_completion_basis",
)
_FIELDS: Final = frozenset(
    {
        "schema_version",
        "name",
        "review",
        "base",
        "allowed_event_types",
        "added_by_type",
        "added_schedule_keys",
        "events",
        "events_by_type",
        "distinctions",
        "growth_bytes",
        "head_seq",
        *BUILT_FIELDS,
    }
)
_HEX = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


class IncrementError(HistoryValidationError):
    """The increment description is missing, malformed, inconsistent or not reviewed."""


@dataclass(frozen=True)
class Increment:
    name: str
    review_status: str
    review_reference: str | None
    base_seq: int
    base_head: str
    base_events: int
    base_hash: str
    base_objects: Mapping[str, Mapping[str, Any]]  # key -> {size, sha256}
    allowed_event_types: tuple[str, ...]  # in manifest (batch) order
    added_by_type: Mapping[str, int]
    added_schedule_keys: frozenset[tuple[int, int]]
    head_seq: int
    head_sha256: str | None
    events: int
    events_by_type: Mapping[str, int]
    content_hash: str | None
    events_sha256: str | None  # all new segments, concatenated in write order
    total_bytes: int | None
    objects: tuple[Mapping[str, Any], ...] | None  # {key, size, sha256}, write order
    distinctions: Mapping[str, Mapping[str, int]]
    growth_bytes: int

    @property
    def built(self) -> bool:
        return self.objects is not None

    @property
    def base_bytes(self) -> int:
        return sum(o["size"] for o in self.base_objects.values())


def _require(ok: object, message: str) -> None:
    if not ok:
        raise IncrementError(f"increment: {message}")


def _digest(value: Any) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def _count(value: Any) -> bool:
    return type(value) is int and value > 0


def _object(key: str, obj: Mapping[str, Any]) -> bool:
    return (
        key.startswith(("ledger/segments/sha256/", "ledger/manifests/"))
        and ".." not in key
        and _count(obj["size"])
        and _digest(obj["sha256"])
    )


def parse_increment(doc: Mapping[str, Any]) -> Increment:
    """Validate shape and arithmetic. Unbuilt fields are allowed only all together."""
    try:
        return _parse(doc)
    except IncrementError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        raise IncrementError("increment: malformed") from None


def _parse(doc: Mapping[str, Any]) -> Increment:
    _require(set(doc) == _FIELDS, "unexpected or missing fields")
    _require(doc["schema_version"] == SCHEMA_VERSION, "unknown schema version")
    _require(_NAME.fullmatch(doc["name"]), "bad name")
    base, review = doc["base"], doc["review"]
    _require(
        set(base) == {"seq", "head", "events", "content_hash", "objects"},
        "unexpected base fields",
    )
    _require(set(review) == {"status", "reference"}, "unexpected review fields")
    _require(
        _count(base["seq"])
        and _count(base["events"])
        and _digest(base["head"])
        and _digest(base["content_hash"])
        and base["objects"]
        and all(_object(k, o) for k, o in base["objects"].items()),
        "bad base",
    )
    allowed = tuple(doc["allowed_event_types"])
    added = doc["added_by_type"]
    _require(
        allowed and len(set(allowed)) == len(allowed) and set(allowed) <= set(_SPECS),
        "bad allowed event types",
    )
    _require(
        added and set(added) <= set(allowed) and all(map(_count, added.values())),
        "added events outside the allowed types",
    )
    _require(doc["head_seq"] == base["seq"] + len(added), "one manifest per added type")
    _require(doc["events"] == base["events"] + sum(added.values()), "event total")
    totals = doc["events_by_type"]
    _require(
        all(map(_count, totals.values()))
        and sum(totals.values()) == doc["events"]
        and all(totals.get(t, 0) >= n for t, n in added.items()),
        "events by type",
    )
    keys = [(season, game) for season, game in doc["added_schedule_keys"]]
    _require(
        len(set(keys)) == len(keys) == added.get("schedule_game", 0),
        "added schedule keys differ from the schedule count",
    )
    _require(set(doc["distinctions"]) == set(DISTINCTIONS), "distinctions")
    _require(_count(doc["growth_bytes"]), "growth bytes")

    unbuilt = [name for name in BUILT_FIELDS if doc[name] is None]
    status, reference = review["status"], review["reference"]
    _require(status in (UNBUILT, REVIEWED), "unknown review status")
    _require(
        not unbuilt or (len(unbuilt) == len(BUILT_FIELDS) and status == UNBUILT),
        "built fields are filled together, and unbuilt ones cannot be reviewed",
    )
    objects = None
    if not unbuilt:
        objects = tuple(dict(o) for o in doc["objects"])
        new = [o["key"] for o in objects]
        _require(
            all(
                set(o) == {"key", "size", "sha256"} and _object(o["key"], o)
                for o in objects
            )
            and len(set(new)) == len(new)
            and not set(new) & set(base["objects"]),
            "bad new objects",
        )
        _require(
            all(map(_digest, (doc["head_sha256"], doc["content_hash"])))
            and _digest(doc["events_sha256"]),
            "bad digest",
        )
        _require(
            doc["total_bytes"]
            == sum(o["size"] for o in base["objects"].values())
            + sum(o["size"] for o in objects),
            "total bytes",
        )
    return Increment(
        name=doc["name"],
        review_status=status,
        review_reference=reference,
        base_seq=base["seq"],
        base_head=base["head"],
        base_events=base["events"],
        base_hash=base["content_hash"],
        base_objects=base["objects"],
        allowed_event_types=allowed,
        added_by_type=added,
        added_schedule_keys=frozenset(keys),
        head_seq=doc["head_seq"],
        head_sha256=doc["head_sha256"],
        events=doc["events"],
        events_by_type=totals,
        content_hash=doc["content_hash"],
        events_sha256=doc["events_sha256"],
        total_bytes=doc["total_bytes"],
        objects=objects,
        distinctions=doc["distinctions"],
        growth_bytes=doc["growth_bytes"],
    )


def load_increment(name: str, directory: Path | None = None) -> Increment:
    """``<directory>/<name>.json``. A name, never a path, so it stays in the repository."""
    _require(_NAME.fullmatch(name), "bad name")
    try:
        data = ((directory or INCREMENT_DIR) / f"{name}.json").read_bytes()
        doc = json.loads(data, object_pairs_hook=_no_duplicates)
    except (OSError, ValueError):
        raise IncrementError(f"increment: {name} is missing or not JSON") from None
    increment = parse_increment(doc)
    _require(increment.name == name, "name differs from the file name")
    return increment


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if repeated := [k for k, n in Counter(k for k, _ in pairs).items() if n > 1]:
        raise ValueError(f"duplicate keys {repeated}")
    return dict(pairs)


def require_ready(increment: Increment) -> Increment:
    """Fail closed until every built field is filled and the file is marked reviewed."""
    _require(
        increment.built
        and increment.review_status == REVIEWED
        and bool(increment.review_reference),
        f"{increment.name} is not built and reviewed",
    )
    return increment
