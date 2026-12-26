"""Deterministic coverage certification of the game-history ledger (Step 1.5).

The report is built only from a replay of ledger events at a caller-supplied pin and
from committed denominator files, so the same events give the same bytes whether they
were read from R2 or from a ``history`` projection. Every database certified against is
also read by SQL into the same :data:`Facts` rows as the replay; any difference fails.

Outcome-blind output: scores, grade sides, grade results and profit are never emitted.
Score fields are compared only to tell whether source families agree. A status the
ledger does not evidence is ``NOT_VERIFIED``; held games are never counted as missing;
conflicts and corrections are counted, never resolved.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import psycopg

from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history.errors import HistoryError
from cks_picks_cfb.season.history.events import (
    CORRECTION,
    FORECAST_RECORDED,
    GRADE_RECORDED,
    MARKET_SNAPSHOT_RECORDED,
    RESULT_RECORDED,
    SCHEDULE_GAME,
    SOURCE_ATTESTATION,
)
from cks_picks_cfb.season.history.ledger import LedgerEntry, LedgerReader
from cks_picks_cfb.season.history.projection import ordered_hash, replay_entries

NOT_VERIFIED: Final = "NOT_VERIFIED"
_TARGETS: Final = ("spread", "total")
_GAMES_KEYS: Final = (
    "season_2025",
    "season_2026_weeks_0_6",
    "held_2026",
    "cfp_unverified",
)

#: Section name -> sorted rows. One shape for the replay and for SQL.
Facts = dict[str, list[tuple[Any, ...]]]
Game = tuple[str, str]  # (season, game_id)


class CertificationError(HistoryError):
    """A certification gate failed; the message holds names and counts only."""


def _require(ok: object, message: str) -> None:
    if not ok:
        raise CertificationError(message)


# --------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class Pin:
    """The ledger state to certify: head, event count and ordered event-id hash."""

    seq: int
    manifest_sha256: str
    events: int
    content_hash: str


@dataclass(frozen=True)
class Denominators:
    """Pinned game identities. ``slices`` maps (season, season_type, population)."""

    slices: Mapping[tuple[str, str, str], frozenset[str]]
    held: frozenset[Game]
    cfp: frozenset[Game]
    phase_f_reference: int
    digests: Mapping[str, str]  # input file name -> sha256


def load_pin(path: Path) -> Pin:
    try:
        doc = json.loads(path.read_bytes())
        _require(
            set(doc) == {"seq", "manifest_sha256", "events", "content_hash"},
            "pin keys differ",
        )
        return Pin(**doc)
    except (OSError, ValueError, TypeError):
        raise CertificationError("unreadable pin file") from None


def load_denominators(path: Path, root: Path) -> Denominators:
    """The committed denominator file and the population list it pins by digest."""
    try:
        raw = path.read_bytes()
        doc = json.loads(raw)
        population_raw = (root / doc["population"]["path"]).read_bytes()
        digest = hashlib.sha256(population_raw).hexdigest()
        _require(
            digest == doc["population"]["sha256"],
            "population file differs from its pinned digest",
        )
        population = json.loads(population_raw)
        slices: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        for game in population["games"]:
            key = (str(game["season"]), game["season_type"], game["population"])
            slices[key].add(str(game["game_id"]))
        held, cfp = (
            frozenset((str(g["season"]), str(g["game_id"])) for g in population[name])
            for name in ("held", "cfp_excluded")
        )
        listed = [(k[0], g) for k, ids in slices.items() for g in ids]
        found = dict(
            zip(
                _GAMES_KEYS,
                (
                    sum(s == "2025" for s, _ in listed),
                    sum(s == "2026" for s, _ in listed),
                    len(held),
                    len(cfp),
                ),
            )
        )
        _require(found == doc["games"], "population counts differ from the pins")
        _require(
            len(set(listed) | held | cfp) == len(listed) + len(held) + len(cfp),
            "populations overlap",
        )
        return Denominators(
            slices={k: frozenset(v) for k, v in slices.items()},
            held=held,
            cfp=cfp,
            phase_f_reference=doc["reference_only"]["phase_f_games"],
            digests={
                path.name: hashlib.sha256(raw).hexdigest(),
                Path(doc["population"]["path"]).name: digest,
            },
        )
    except (OSError, ValueError, KeyError, TypeError):
        raise CertificationError("unreadable denominator files") from None


def read_ledger(reader: LedgerReader, pin: Pin) -> list[LedgerEntry]:
    """Verified manifests up to the pinned sequence."""
    return list(reader.read(as_of_seq=pin.seq))


def read_projection(conn: psycopg.Connection, pin: Pin) -> list[LedgerEntry]:
    """The stored events up to the pinned sequence, in the reader's shape.

    :func:`verify_pin` re-derives every event id, so altered content is refused.
    """
    heads = conn.execute(
        "SELECT seq, manifest_sha256, event_count FROM history.manifest_head"
        " WHERE seq <= %s ORDER BY seq",
        (pin.seq,),
    ).fetchall()
    events: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for event_id, kind, version, key, payload, seq, index in conn.execute(
        "SELECT event_id, event_type, event_version, logical_key, payload,"
        " manifest_seq, event_index FROM history.event WHERE manifest_seq <= %s"
        " ORDER BY manifest_seq, event_index",
        (pin.seq,),
    ):
        events[seq].append(
            {
                "event_id": event_id,
                "event_type": kind,
                "event_version": version,
                "logical_key": key,
                "payload": payload,
                "schema_version": 1,
                "ledger_position": (seq, index),
            }
        )
    _require(
        all(len(events[seq]) == count for seq, _, count in heads),
        "stored manifest event counts differ from their headers",
    )
    return [LedgerEntry(seq, sha, tuple(events[seq])) for seq, sha, _ in heads]


def verify_pin(entries: list[LedgerEntry], pin: Pin) -> None:
    """Exactly the pinned head, count and hash, then a genesis replay."""
    _require(
        bool(entries)
        and (entries[-1].seq, entries[-1].manifest_sha256)
        == (pin.seq, pin.manifest_sha256),
        "ledger head differs from the pin",
    )
    rows = [
        (e["event_id"], *e["ledger_position"])
        for entry in entries
        for e in entry.events
    ]
    _require(
        len(rows) == pin.events and ordered_hash(rows) == pin.content_hash,
        "event count or content hash differs from the pin",
    )
    replay_entries(entries)


# --------------------------------------------------------------------------- facts


def replay_facts(entries: Iterable[LedgerEntry]) -> Facts:
    """Facts of a replay-valid ledger, in Python only."""
    originals: list[tuple[int, dict[str, Any]]] = []
    replaced: dict[tuple[str, str], Mapping[str, Any]] = {}
    events: Counter[tuple[int, str]] = Counter()
    corrections: Counter[str] = Counter()
    for entry in entries:
        for e in entry.events:
            events[entry.seq, e["event_type"]] += 1
            if e["event_type"] == CORRECTION:
                target = e["payload"]["target_event_type"]
                corrections[target] += 1
                replaced[target, e["logical_key"]] = e["payload"]["replacement"]
            else:
                originals.append((entry.seq, e))

    facts: Facts = {
        name: []
        for name in (
            "schedule",
            "forecast",
            "attestation",
            "market",
            "result",
            "game_result",
            "grade",
            "outcome_conflict",
        )
    }
    facts["events"] = [(seq, kind, n) for (seq, kind), n in events.items()]
    facts["correction"] = list(corrections.items())
    records: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for _, e in originals:
        kind, key = e["event_type"], e["logical_key"]
        if kind in (RESULT_RECORDED, GRADE_RECORDED):
            records[kind, key].append(e["payload"])
            continue
        p = replaced.get((kind, key), e["payload"])
        if kind == SCHEDULE_GAME:
            facts["schedule"].append((p["season"], p["game_id"]))
        elif kind == FORECAST_RECORDED:
            facts["forecast"].append(
                tuple(
                    p[name]
                    for name in (
                        "season",
                        "game_id",
                        "target",
                        "forecast_key",
                        "forecast_id",
                    )
                )
            )
        elif kind == SOURCE_ATTESTATION:
            facts["attestation"].append(
                (p["forecast_id"], p["axis"], p["status"], p["locator"])
            )
        elif kind == MARKET_SNAPSHOT_RECORDED:
            facts["market"].append((e["event_id"], p["game_id"]))
    _outcome_facts(records, replaced, facts)
    return {name: sorted(rows) for name, rows in facts.items()}


def _outcome_facts(
    records: Mapping[tuple[str, str], list[Mapping[str, Any]]],
    replaced: Mapping[tuple[str, str], Mapping[str, Any]],
    facts: Facts,
) -> None:
    """The record rules of migration 0032 for a writer-valid ledger."""
    judged = {
        slot: (
            replaced.get(slot, copies[0]),
            len({c["content_digest"] for c in copies}) > 1,
            slot in replaced,
        )
        for slot, copies in records.items()
    }
    games: dict[Game, list[tuple[Any, bool, bool]]] = defaultdict(list)
    for (kind, _), (p, conflicted, corrected) in judged.items():
        if conflicted:
            facts["outcome_conflict"].append((kind, p["season"], p["game_id"]))
        if kind == RESULT_RECORDED:
            values = None if conflicted else tuple(sorted(p["values"].items()))
            games[p["season"], p["game_id"]].append((values, conflicted, corrected))
            facts["result"].append(
                (p["season"], p["game_id"], p["source_family"], conflicted, corrected)
            )
    state: dict[Game, tuple[bool, bool]] = {}
    for game, families in games.items():
        own = any(f[1] for f in families)
        conflicted = own or len({f[0] for f in families}) > 1
        state[game] = (conflicted, any(f[2] for f in families))
        facts["game_result"].append((*game, *state[game]))
        if conflicted and not own:
            facts["outcome_conflict"].append(("cross_family_result", *game))
    for (kind, key), (p, conflicted, corrected) in judged.items():
        if kind != GRADE_RECORDED:
            continue
        game = state.get((p["season"], p["game_id"]))
        status = "absent" if game is None else "conflicted" if game[0] else "agreed"
        result_conflict, result_corrected = game or (False, False)
        facts["grade"].append(
            (
                key,
                p["season"],
                p["game_id"],
                p["target"],
                p["grading_version"],
                p["forecast_link"],
                status,
                conflicted,
                result_conflict,
                result_corrected,
                corrected,
            )
        )


#: Non-correction events up to the pin, each with its latest replacement applied.
_EFFECTIVE: Final = """
    WITH replaced AS MATERIALIZED (
        SELECT DISTINCT ON (payload ->> 'target_event_type', logical_key)
               payload ->> 'target_event_type' AS event_type, logical_key,
               payload -> 'replacement' AS payload
          FROM history.event
         WHERE event_type = 'correction' AND manifest_seq <= %(seq)s
         ORDER BY payload ->> 'target_event_type', logical_key,
                  manifest_seq DESC, event_index DESC
    ),
    effective AS (
        SELECT e.event_id, e.event_type, COALESCE(r.payload, e.payload) AS p
          FROM history.event e
          LEFT JOIN replaced r
            ON r.event_type = e.event_type AND r.logical_key = e.logical_key
         WHERE e.event_type <> 'correction' AND e.manifest_seq <= %(seq)s
    )
"""

_SQL_FACTS: Final = {
    "events": "SELECT manifest_seq, event_type, count(*) FROM history.event"
    " WHERE manifest_seq <= %(seq)s GROUP BY 1, 2",
    "correction": "SELECT payload ->> 'target_event_type', count(*) FROM history.event"
    " WHERE event_type = 'correction' AND manifest_seq <= %(seq)s GROUP BY 1",
    "schedule": _EFFECTIVE + "SELECT p ->> 'season', p ->> 'game_id' FROM effective"
    " WHERE event_type = 'schedule_game'",
    "forecast": _EFFECTIVE + "SELECT p ->> 'season', p ->> 'game_id', p ->> 'target',"
    " p ->> 'forecast_key', p ->> 'forecast_id' FROM effective"
    " WHERE event_type = 'forecast_recorded'",
    "attestation": _EFFECTIVE + "SELECT p ->> 'forecast_id', p ->> 'axis',"
    " p ->> 'status', p ->> 'locator' FROM effective"
    " WHERE event_type = 'source_attestation'",
    "market": _EFFECTIVE + "SELECT event_id, p ->> 'game_id' FROM effective"
    " WHERE event_type = 'market_snapshot_recorded'",
    "result": "SELECT season, game_id, source_family, conflicted, corrected"
    " FROM history.result_record_as_of(%(seq)s)",
    "game_result": "SELECT season, game_id, conflicted, corrected"
    " FROM history.game_result_as_of(%(seq)s)",
    "grade": "SELECT logical_key, season, game_id, target, grading_version,"
    " forecast_link, result_status, grade_conflict, result_conflict,"
    " result_corrected, corrected FROM history.grade_audit_as_of(%(seq)s)",
    "outcome_conflict": "SELECT kind, season, game_id"
    " FROM history.outcome_conflict_as_of(%(seq)s)",
}


def sql_facts(conn: psycopg.Connection, pin: Pin) -> Facts:
    """The same rows computed by the database (needs migration 0032)."""
    with conn.transaction():
        # As in 0032: row estimates over the ledger invite runaway nested loops.
        conn.execute("SET LOCAL enable_nestloop = off")
        return {
            name: sorted(
                tuple(row) for row in conn.execute(query, {"seq": pin.seq}).fetchall()
            )
            for name, query in _SQL_FACTS.items()
        }


def reconcile_facts(replay: Facts, database: Facts) -> None:
    differing = [
        f"{name} (replay {len(replay[name])}, database {len(database.get(name, []))})"
        for name in sorted(replay)
        if replay[name] != database.get(name)
    ]
    _require(
        not differing, "projection differs from the replay: " + ", ".join(differing)
    )


# --------------------------------------------------------------------------- report


def _split(total: int, found: int, name: str) -> dict[str, int]:
    return {name: found, NOT_VERIFIED: total - found}


def _counts(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def _slice_report(
    season: str, ids: frozenset[str], facts: Facts, lookup: Mapping[str, Any]
) -> dict[str, Any]:
    games, targets = len(ids), len(ids) * len(_TARGETS)

    def mine(section: str, at: int = 0) -> list[tuple[Any, ...]]:
        """Rows of this slice; ``at`` is the season column."""
        return [r for r in facts[section] if r[at] == season and r[at + 1] in ids]

    forecasts = mine("forecast")
    versions = {r[4]: (r[1], r[2]) for r in forecasts}
    keys: dict[str, set[str]] = defaultdict(set)
    for r in forecasts:
        keys[r[3]].add(r[4])
    market = [r for r in facts["market"] if r[1] in ids]
    linked = {versions[v] for v in lookup["lineage"] if v in versions}
    results = mine("game_result")
    records = mine("result")
    grades = mine("grade", 1)

    def axis(name: str) -> dict[str, Any]:
        statuses = lookup[name]
        published = {
            versions[v] for v in versions if "ORIGINAL_PUBLISHED" in statuses.get(v, ())
        }
        return {
            "forecast_versions_by_status": _counts(
                s for v in versions for s in statuses.get(v, (NOT_VERIFIED,))
            ),
            "game_targets_with_original_published": _split(
                targets, len(published), "recorded"
            ),
        }

    reconstructed = sum(
        any(
            "RECONSTRUCTED" in lookup[name].get(v, ())
            for name in ("publication", "reproducibility")
        )
        for v in versions
    )
    return {
        "games": games,
        "game_targets": targets,
        "schedule": {
            "games": _split(games, len({r[1] for r in mine("schedule")}), "recorded")
        },
        "forecast": {
            "games": _split(games, len({r[1] for r in forecasts}), "recorded"),
            "game_targets": _split(targets, len(set(versions.values())), "recorded"),
            "forecast_versions": len(versions),
            "conflicted_forecast_keys": sum(len(v) > 1 for v in keys.values()),
        },
        "market": {
            "games": _split(games, len({r[1] for r in market}), "recorded"),
            "snapshot_records": len(market),
            "game_targets_with_lineage": _split(targets, len(linked), "recorded"),
        },
        "result": {
            "games": {
                "agreed": sum(not r[2] for r in results),
                "conflicted": sum(r[2] for r in results),
                NOT_VERIFIED: games - len(results),
            },
            "corrected_games": sum(r[3] for r in results),
            "records_by_source_family": _counts(r[2] for r in records),
            "conflicted_records": sum(r[3] for r in records),
            "corrected_records": sum(r[4] for r in records),
        },
        "grade": {
            "game_targets": _split(
                targets, len({(r[2], r[3]) for r in grades}), "recorded"
            ),
            "records": len(grades),
            "records_by_grading_version": _counts(r[4] for r in grades),
            "records_by_forecast_link": _counts(r[5] for r in grades),
            "records_by_result_status": _counts(r[6] for r in grades),
            "conflicted_records": sum(r[7] for r in grades),
            "records_under_corrected_result": sum(r[9] for r in grades),
            "corrected_records": sum(r[10] for r in grades),
        },
        "publication": axis("publication"),
        "reproducibility": axis("reproducibility"),
        # No ledger evidence can show a forecast was made prospectively.
        "prospective": {
            "forecast_versions_by_status": {
                "RECONSTRUCTED": reconstructed,
                NOT_VERIFIED: len(versions) - reconstructed,
            }
        },
    }


def build_report(facts: Facts, pin: Pin, pinned: Denominators) -> dict[str, Any]:
    """The whole report from replay facts, the pin and the denominators."""
    excluded = pinned.held | pinned.cfp
    _require(
        not any((r[0], r[1]) in excluded for r in facts["result"])
        and not any((r[1], r[2]) in excluded for r in facts["grade"]),
        "outcome records exist for held or excluded games",
    )
    statuses: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    lineage = set()
    for forecast_id, axis, status, _ in facts["attestation"]:
        statuses[axis][forecast_id].add(status)
        if axis == "market_lineage" and status == "USED":
            lineage.add(forecast_id)
    lookup = {
        "publication": statuses["publication"],
        "reproducibility": statuses["reproducibility"],
        "lineage": lineage,
    }

    listed = {(k[0], g) for k, ids in pinned.slices.items() for g in ids}
    listed_ids = {g for _, g in listed}
    by_type: Counter[str] = Counter()
    by_manifest: Counter[str] = Counter()
    for seq, kind, n in facts["events"]:
        by_type[kind] += n
        by_manifest[str(seq)] += n
    scheduled = set(facts["schedule"])
    versions_by_key: dict[str, set[str]] = defaultdict(set)
    for r in facts["forecast"]:
        versions_by_key[r[3]].add(r[4])
    return {
        "schema_version": 1,
        "kind": "game_history_certification",
        "pin": {
            "seq": pin.seq,
            "manifest_sha256": pin.manifest_sha256,
            "events": pin.events,
            "content_hash": pin.content_hash,
        },
        "denominator_files": dict(pinned.digests),
        "slices": [
            {
                "season": season,
                "season_type": season_type,
                "population": population,
                **_slice_report(season, ids, facts, lookup),
            }
            for (season, season_type, population), ids in sorted(pinned.slices.items())
        ],
        "held": {
            "games": len(pinned.held),
            "disposition": "HELD",
            "schedule_identities_recorded": len(scheduled & pinned.held),
        },
        "cfp": {"games": len(pinned.cfp), "status": NOT_VERIFIED},
        "reference_only": {
            "phase_f_games": pinned.phase_f_reference,
            "note": "reference count only; Phase F is not read",
        },
        "no_denominator": [{"season": "2026", "population": "fbs_fcs"}],
        "identity_unmatched": NOT_VERIFIED,
        "ledger": {
            "events_by_type": dict(sorted(by_type.items())),
            "events_by_manifest": dict(sorted(by_manifest.items())),
            "corrections_by_target_type": dict(facts["correction"]),
            "conflicted_forecast_keys": sum(
                len(v) > 1 for v in versions_by_key.values()
            ),
            "outcome_conflicts_by_kind": _counts(
                r[0] for r in facts["outcome_conflict"]
            ),
            "outside_slices": {
                "schedule_games": len(scheduled - listed - pinned.held),
                "forecast_versions": len(
                    {r[4] for r in facts["forecast"] if (r[0], r[1]) not in listed}
                ),
                "market_snapshot_records": sum(
                    r[1] not in listed_ids for r in facts["market"]
                ),
                "result_records": sum(
                    (r[0], r[1]) not in listed for r in facts["result"]
                ),
                "grade_records": sum(
                    (r[1], r[2]) not in listed for r in facts["grade"]
                ),
            },
        },
    }


def certify(
    entries: list[LedgerEntry],
    conn: psycopg.Connection,
    pin: Pin,
    pinned: Denominators,
) -> bytes:
    """Verify the pin, reconcile the database's SQL with the replay, return the report.

    ``entries`` come from :func:`read_ledger` or :func:`read_projection`; the bytes are
    the same either way.
    """
    verify_pin(entries, pin)
    facts = replay_facts(entries)
    reconcile_facts(facts, sql_facts(conn, pin))
    return _canonical_json(build_report(facts, pin, pinned))
