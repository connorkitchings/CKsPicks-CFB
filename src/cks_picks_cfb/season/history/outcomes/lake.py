"""The one pinned 2025 ``game_outcomes`` lake object, read after it is verified."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from cks_picks_cfb.season.archive.coverage_lake import canonical_uri
from cks_picks_cfb.season.history.outcomes import pins
from cks_picks_cfb.season.history.outcomes.policy import OutcomeReadPolicy

_COLUMNS = ("season", "game_id", "completed", "home_points", "away_points")


class Reader(Protocol):
    """The slice of ``LakeReader`` used here."""

    def head(self, uri: str) -> Any: ...

    def read_bytes(self, uri: str) -> bytes: ...


def _text(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def read_lake_outcomes(
    reader: Reader,
    bucket: str,
    policy: OutcomeReadPolicy,
    catalog_rows: Sequence[Mapping[str, str | None]],
    provenance: Mapping[str, str] = pins.PROVENANCE,
) -> dict[str, Any]:
    pin = pins.LAKE_2025
    result: dict[str, Any] = {
        "status": "NOT_VERIFIED",
        "reason": None,
        "rows": [],
        "skipped_versions": [],
        "object_last_modified": None,
    }
    pinned_row = None
    for row in catalog_rows:
        if row["dataset"] != pin["dataset"]:
            continue
        if row["version_id"] == pin["version_id"]:
            pinned_row = row
        else:
            result["skipped_versions"].append(
                {"version_id": row["version_id"], "season_cause": "unpinned_version"}
            )
    result["skipped_versions"].sort(key=lambda v: v["version_id"])
    result["catalog_row"] = "absent" if pinned_row is None else "present"

    if not pins.provenance_established(provenance):
        return result | {"reason": "provenance_not_established"}

    # A missing row is allowed (the pin and its provenance admit the object); a row
    # that contradicts the pin is not.
    if pinned_row is not None and (
        pinned_row["state"] != "validated"
        or pinned_row["content_sha"] != pin["content_sha"]
    ):
        return result | {"reason": "catalog_pin_not_validated"}

    uri = canonical_uri(bucket, pin["key"])
    policy.assert_key_allowed(uri)
    meta = reader.head(uri)
    if meta is None:
        return result | {"reason": "pinned_object_absent"}
    result["object_last_modified"] = meta.last_modified
    data = reader.read_bytes(uri)
    if hashlib.sha256(data).hexdigest() != pin["content_sha"]:
        return result | {"reason": "digest_mismatch"}

    season = pin["season"]
    table = pq.read_table(
        pa.BufferReader(data),
        columns=list(_COLUMNS),
        filters=[
            ("season", "=", season),
            ("game_id", "in", list(policy.population.ids(season))),
        ],
    )
    for raw in table.to_pylist():
        policy.population.require(int(raw["season"]), int(raw["game_id"]))
        result["rows"].append(
            {c: _text(raw[c]) for c in _COLUMNS}
            | {
                "version_id": pin["version_id"],
                "content_sha": pin["content_sha"],
                "as_of": pinned_row["as_of"] if pinned_row else None,
            }
        )
    result["rows"].sort(key=lambda r: int(r["game_id"]))
    return result | {"status": "READ"}
