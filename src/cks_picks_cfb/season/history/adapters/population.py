"""Registered ``fbs_involved_games`` population read from the lake (``lake-read`` scope).

The lake stage holds the read-only lake token and no database or archive credential. It
receives dataset refs (a JSON file written by the Neon ``refs`` stage), reads each
``validated`` object through ``LakeReader`` (held keys refused, size bounded), verifies the
catalog ``content_sha``, and projects identity columns only
(``IDENTITY_ALLOWLIST['fbs_involved_games']``; no outcome, line or prediction column
exists in that set). The result is a deterministic JSONL file, one registered game per
line, that the ``r2`` stage consumes through :func:`load_population`.

A game found in several dataset versions keeps the newest ``as_of`` version's row;
disagreements are counted (``population_conflicts``), never silently chosen. A ref that
cannot be verified or read is reported by cause and contributes no game: nothing is
fabricated and a failed ref never widens a population.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage_sources import (
    IDENTITY_ALLOWLIST,
    POPULATIONS,
    CoverageSourceError,
    lake_uri_for,
    read_identity_frame,
)
from cks_picks_cfb.season.history.errors import HistoryValidationError

DATASET: Final = "fbs_involved_games"
VALIDATED_STATE: Final = "validated"
#: Identity columns copied into a population record (a subset of the allowlist).
REQUIRED_COLUMNS: Final = (
    "season",
    "game_id",
    "week",
    "kickoff_utc",
    "home_team",
    "away_team",
    "population",
)
OPTIONAL_COLUMNS: Final = (
    "season_type",
    "provider_week",
    "neutral_site",
    "home_id",
    "away_id",
    "home_classification",
    "away_classification",
)
RECORD_FIELDS: Final = (*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS)
REF_FIELDS: Final = ("dataset", "version_id", "uri", "content_sha", "state", "as_of")

assert set(RECORD_FIELDS) <= IDENTITY_ALLOWLIST[DATASET]

PopulationKey = tuple[int, int]
PopulationMap = Mapping[PopulationKey, Mapping[str, str | None]]


def text_value(value: Any) -> str | None:
    """Source text of one cell; missing markers (``None``, NaN, NaT, NA) become ``None``."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    if hasattr(value, "item"):
        return text_value(value.item())
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if str(value) in ("NaT", "<NA>", "nan"):
        return None
    return str(value)


def _row(record: Mapping[str, Any], ref: Mapping[str, str]) -> dict[str, str | None]:
    out = {name: text_value(record.get(name)) for name in RECORD_FIELDS}
    if out["population"] not in POPULATIONS:
        raise CoverageSourceError("population_not_allowed")
    if out["season"] is None or out["game_id"] is None:
        raise CoverageSourceError("identity_null")
    out["registered"] = "true"
    out["source_version_id"] = ref["version_id"]
    out["source_content_sha"] = ref["content_sha"]
    return out


def read_dataset_refs(path: Path | str) -> list[dict[str, str]]:
    """Validate the refs JSON written by the ``refs`` stage (closed field set)."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    refs = doc["refs"] if isinstance(doc, dict) else doc
    out = []
    for ref in refs:
        if set(ref) != set(REF_FIELDS) or ref["dataset"] != DATASET:
            raise HistoryValidationError("dataset ref has an unexpected shape")
        out.append({k: str(ref[k]) for k in REF_FIELDS})
    return out


def lake_population(
    storage: Any,
    refs: Sequence[Mapping[str, str]],
    *,
    bucket: str | None,
) -> tuple[list[dict[str, str | None]], dict[str, Any]]:
    """Registered population rows plus receipts, from catalog refs.

    ``storage`` offers ``read_bytes(uri)`` (a ``LakeReader``); ``bucket`` is the lake bucket
    a relative catalog uri resolves into. Only refs in state ``validated`` are read, oldest ``as_of`` first so
    the newest version wins.
    """
    unread: Counter[str] = Counter()
    unread_refs: dict[str, str] = {}
    usable = []
    for ref in sorted(refs, key=lambda r: (r["as_of"], r["version_id"])):
        if ref["state"] != VALIDATED_STATE:
            unread["ref_state_not_validated"] += 1
            unread_refs[ref["version_id"]] = "ref_state_not_validated"
        else:
            usable.append(ref)
    rows: dict[PopulationKey, dict[str, str | None]] = {}
    conflicts = 0
    read_versions: list[str] = []
    for ref in usable:
        try:
            frame = read_identity_frame(
                storage.read_bytes(lake_uri_for(bucket, ref["uri"])),
                expected_sha256=ref["content_sha"],
                dataset=DATASET,
                columns=REQUIRED_COLUMNS,
                optional=OPTIONAL_COLUMNS,
            )
            batch = [_row(r, ref) for r in frame.to_dict("records")]
        except (CoverageSourceError, KeyError, OSError, ValueError) as err:
            reason = str(err) or type(err).__name__
            unread[reason] += 1
            unread_refs[ref["version_id"]] = reason
            continue
        read_versions.append(ref["version_id"])
        for row in batch:
            key = (int(row["season"] or 0), int(row["game_id"] or 0))
            old = rows.get(key)
            if old is not None and _identity(old) != _identity(row):
                conflicts += 1
            rows[key] = row
    ordered = [rows[k] for k in sorted(rows)]
    by_pop = Counter(f"{r['season']}/{r['population']}" for r in ordered)
    receipts = {
        "adapter": "population",
        "scope": "lake-read",
        "unit": "games (not forecast events)",
        "dataset": DATASET,
        "refs_total": len(refs),
        "refs_read": sorted(read_versions),
        "refs_unread_by_cause": dict(sorted(unread.items())),
        "refs_unread": dict(sorted(unread_refs.items())),
        "population_conflicts": conflicts,
        "games": len(ordered),
        "games_by_season_population": dict(sorted(by_pop.items())),
    }
    return ordered, receipts


def _identity(row: Mapping[str, str | None]) -> tuple[str | None, ...]:
    return tuple(row.get(f) for f in RECORD_FIELDS)


def write_population(path: Path | str, rows: Iterable[Mapping[str, str | None]]) -> int:
    """Deterministic JSONL (sorted by season, game id; sorted keys; atomic replace)."""
    ordered = sorted(
        rows, key=lambda r: (int(r["season"] or 0), int(r["game_id"] or 0))
    )
    data = "".join(
        json.dumps(r, sort_keys=True, ensure_ascii=True) + "\n" for r in ordered
    ).encode()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".population-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return len(ordered)


def population_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_population(path: Path | str) -> dict[PopulationKey, dict[str, str | None]]:
    """``(season, game_id) -> record``; a duplicate key or foreign field is an error."""
    out: dict[PopulationKey, dict[str, str | None]] = {}
    for number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), start=1
    ):
        record = json.loads(line)
        extra = set(record) - {
            *RECORD_FIELDS,
            "registered",
            "source_version_id",
            "source_content_sha",
        }
        if extra or record.get("population") not in POPULATIONS:
            raise HistoryValidationError(f"population line {number} is malformed")
        key = (int(record["season"]), int(record["game_id"]))
        if key in out:
            raise HistoryValidationError(f"population line {number} repeats {key}")
        out[key] = record
    return out
