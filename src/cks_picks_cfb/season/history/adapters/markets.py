"""Exact market snapshots and benchmark lineage from approved Neon tables.

Credential scope: ``history-read`` (``DATABASE_URL`` only, read-only connection). The
caller injects a cursor (a read-only connection cursor, the disposable PostgreSQL in
tests, or a fake); every read is ``policy``-projected text (see :mod:`.reads`).

Tables read (columns are the policy allowlist, nothing else):

* release family: ``season_release_market_quotes``, ``season_release_market_snapshots``,
  ``season_release_market_snapshot_quotes``,
  ``season_release_prediction_market_selections``, ``season_release_predictions``
  (only ``release_id run_id game_id market_snapshot_id``)
* legacy family: ``market_quotes``, ``market_snapshots``, ``market_snapshot_quotes``,
  ``prediction_market_selections``

Never read: grades, results, outcomes, ``season_release_history``.

Events: one ``market_snapshot_recorded`` per quote (``provider`` = the quote provider)
and per consensus snapshot (``provider`` = ``snapshot``), with ``lines`` keys ``spread``
and ``total`` plus source-text companions. The same quote in several releases with equal
content is one event; if content differs the quote ids are scoped ``<release_id>/<id>``.
Lineage (``market_lineage`` attestations) links an already-known forecast, found through
``forecast_ids`` (``adapters.forecast_index``), to the exact quote or snapshot event.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.reads import ReadOnlyCursor, read_table
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_market_lineage,
    build_market_snapshot_recorded,
    digest_of,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

_QUOTE_LINES = (
    "spread",
    "total",
    "home_spread_price",
    "away_spread_price",
    "over_price",
    "under_price",
    "source_capture_id",
    "source_event_id",
)
_SNAPSHOT_LINES = (
    "spread",
    "total",
    "spread_rule",
    "total_rule",
    "spread_provider_count",
    "total_provider_count",
    "source_quote_ids",
    "policy_version",
)
SNAPSHOT_PROVIDER = "snapshot"
ForecastIds = Mapping[tuple[str, str, str], Sequence[str]]

_FAMILIES = {
    "release": {
        "quotes": "season_release_market_quotes",
        "snapshots": "season_release_market_snapshots",
        "links": "season_release_market_snapshot_quotes",
        "selections": "season_release_prediction_market_selections",
        "predictions": "season_release_predictions",
    },
    "legacy": {
        "quotes": "market_quotes",
        "snapshots": "market_snapshots",
        "links": "market_snapshot_quotes",
        "selections": "prediction_market_selections",
        "predictions": None,
    },
}


def _cols(family: str, *names: str) -> list[str]:
    return (["release_id"] if family == "release" else []) + list(names)


class _Candidate:
    __slots__ = ("release_id", "kind", "source_id", "args")

    def __init__(
        self, release_id: str, kind: str, source_id: str, args: dict[str, Any]
    ):
        self.release_id, self.kind, self.source_id, self.args = (
            release_id,
            kind,
            source_id,
            args,
        )

    def group_key(self) -> tuple[str, ...]:
        a = self.args
        return (a["provider"], self.source_id, a["game_id"], a["captured_at"])

    def content(self) -> dict[str, Any]:
        return {k: self.args[k] for k in ("fetched_at", "line_tag", "lines")}


def _quote_candidates(family: str, quotes: list[dict[str, Any]]) -> list[_Candidate]:
    return [
        _Candidate(
            q.get("release_id") or "",
            "quote",
            q["quote_id"],
            {
                "provider": q["provider"],
                "game_id": q["game_id"],
                "captured_at": q["captured_at"],
                "fetched_at": q["quote_updated_at"],
                "line_tag": None,
                "lines": {k: q[k] for k in _QUOTE_LINES},
            },
        )
        for q in quotes
    ]


def _snapshot_candidates(
    snapshots: list[dict[str, Any]], links: list[dict[str, Any]]
) -> list[_Candidate]:
    linked: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for link in links:
        linked[
            (link.get("release_id") or "", link["snapshot_id"], link["target"])
        ].append(link["quote_id"])
    out = []
    for s in snapshots:
        release = s.get("release_id") or ""
        lines = {k: s[k] for k in _SNAPSHOT_LINES}
        for target in ("spread", "total"):
            ids = sorted(linked.get((release, s["snapshot_id"], target), ()))
            lines[f"quote_links_{target}"] = ",".join(ids) if ids else None
        out.append(
            _Candidate(
                release,
                "snapshot",
                s["snapshot_id"],
                {
                    "provider": SNAPSHOT_PROVIDER,
                    "game_id": s["game_id"],
                    "captured_at": s["captured_at"],
                    "fetched_at": None,
                    "line_tag": None,
                    "lines": lines,
                },
            )
        )
    return out


def _build_events(
    candidates: list[_Candidate],
) -> tuple[dict[tuple[str, str, str], HistoryEvent], int]:
    """Events keyed by ``(release_id, kind, source_id)``; scoped ids on content collisions."""
    groups: dict[tuple[str, ...], list[_Candidate]] = defaultdict(list)
    for c in candidates:
        groups[c.group_key()].append(c)
    events: dict[tuple[str, str, str], HistoryEvent] = {}
    scoped = 0
    for group in groups.values():
        diverges = len({digest_of(c.content()) for c in group}) > 1
        scoped += len(group) if diverges else 0
        for c in group:
            quote_id = f"{c.release_id}/{c.source_id}" if diverges else c.source_id
            events[(c.release_id, c.kind, c.source_id)] = (
                build_market_snapshot_recorded(**{**c.args, "quote_id": quote_id})
            )
    return events, scoped


def market_events(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    *,
    forecast_ids: ForecastIds | None = None,
) -> AdapterResult:
    """Exact quote/snapshot events and lineage attestations from the approved tables."""
    forecast_ids = forecast_ids or {}
    tables: dict[str, list[dict[str, str | None]]] = {}
    candidates: list[_Candidate] = []
    for family, names in _FAMILIES.items():
        quotes = read_table(
            cursor,
            policy,
            names["quotes"],
            _cols(
                family,
                "quote_id",
                "game_id",
                "provider",
                "captured_at",
                "quote_updated_at",
                *_QUOTE_LINES,
            ),
        )
        snapshots = read_table(
            cursor,
            policy,
            names["snapshots"],
            _cols(family, "snapshot_id", "game_id", "captured_at", *_SNAPSHOT_LINES),
        )
        links = read_table(
            cursor,
            policy,
            names["links"],
            _cols(family, "snapshot_id", "quote_id", "target"),
        )
        selections = read_table(
            cursor,
            policy,
            names["selections"],
            _cols(
                family,
                "run_id",
                "game_id",
                "target",
                "snapshot_id",
                "quote_id",
                "policy_version",
            ),
        )
        predictions = (
            read_table(
                cursor,
                policy,
                names["predictions"],
                ["release_id", "run_id", "game_id", "market_snapshot_id"],
            )
            if names["predictions"]
            else []
        )
        tables[f"{family}.quotes"] = quotes
        tables[f"{family}.snapshots"] = snapshots
        tables[f"{family}.links"] = links
        tables[f"{family}.selections"] = selections
        tables[f"{family}.predictions"] = predictions
        candidates += _quote_candidates(
            family, [{**q, "release_id": q.get("release_id") or family} for q in quotes]
        )
        candidates += _snapshot_candidates(
            [{**s, "release_id": s.get("release_id") or family} for s in snapshots],
            [{**k, "release_id": k.get("release_id") or family} for k in links],
        )
    by_source, scoped = _build_events(candidates)
    digests = {name: digest_of({"rows": rows}) for name, rows in sorted(tables.items())}
    events: dict[str, HistoryEvent] = {e.event_id: e for e in by_source.values()}
    stats: Counter[str] = Counter()

    def link(
        family: str,
        release: str,
        kind: str,
        source_id: str,
        run_id: str,
        game_id: str,
        targets: Sequence[str],
        policy_version: str | None,
        dataset: str,
    ) -> None:
        target_event = by_source.get((release or family, kind, source_id))
        for target in targets:
            ids = forecast_ids.get((run_id, game_id, target), ())
            if target_event is None:
                stats["lineage_unresolved_market_event"] += 1
            elif not ids:
                stats["lineage_without_known_forecast"] += 1
            for fid in ids if target_event is not None else ():
                lineage = build_market_lineage(
                    forecast_id=fid,
                    snapshot_event_id=target_event.event_id,
                    policy=policy_version or "unspecified",
                    source_dataset_digest=digests[dataset],
                )
                events[lineage.event_id] = lineage
                stats["lineage_attestations"] += 1

    snapshot_policy = {
        ((s.get("release_id") or family), s["snapshot_id"]): s["policy_version"]
        for family in _FAMILIES
        for s in tables[f"{family}.snapshots"]
    }
    for family in _FAMILIES:
        for sel in tables[f"{family}.selections"]:
            link(
                family,
                sel.get("release_id") or "",
                "quote",
                sel["quote_id"] or "",
                sel["run_id"] or "",
                sel["game_id"] or "",
                [sel["target"] or ""],
                sel["policy_version"],
                f"{family}.quotes",
            )
        for pred in tables[f"{family}.predictions"]:
            if pred["market_snapshot_id"]:
                link(
                    family,
                    pred["release_id"] or "",
                    "snapshot",
                    pred["market_snapshot_id"],
                    pred["run_id"] or "",
                    pred["game_id"] or "",
                    ["spread", "total"],
                    snapshot_policy.get(
                        (pred["release_id"] or family, pred["market_snapshot_id"])
                    ),
                    f"{family}.snapshots",
                )
    receipts = {
        "adapter": "markets",
        "scope": "history-read",
        "table_rows": {k: len(v) for k, v in sorted(tables.items())},
        "dataset_digests": digests,
        "market_events": len(by_source),
        "distinct_market_events": sum(
            1 for e in events.values() if e.event_type == "market_snapshot_recorded"
        ),
        "scoped_quote_ids": scoped,
        **dict(sorted(stats.items())),
    }
    return AdapterResult(
        tuple(sorted(events.values(), key=lambda e: e.event_id)), receipts
    )
