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
``forecast_ids`` (``adapters.forecast_index``), to the exact quote or snapshot event of
the source release. One attestation per ``(forecast, market event)`` lists every source
release and policy that named it. Link sources: Neon selections, Neon release
predictions (``market_snapshot_id``), the Production serving export's market CSVs for
releases pruned from Neon (``export_dir``; Preview is never read) and the Track P legacy
export's ``predictions`` (``legacy_dir``).

A link that cannot be resolved is never dropped or guessed: it is counted under exactly
one cause in ``lineage_unresolved_by_cause`` (``UNRESOLVED_CAUSES``):
``forecast_not_in_ledger`` (no forecast for the run, game and target),
``ambiguous_forecast_identity`` (several differing forecasts share them, none is chosen),
``release_pruned_without_export`` (the release left Neon and its market rows are not in
any export) and ``market_row_missing`` (the release is present but not the quote or
snapshot).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, NamedTuple

from cks_picks_cfb.season.archive.coverage_sources import CoverageSourceError
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.legacy import legacy_snapshot_links
from cks_picks_cfb.season.history.adapters.reads import (
    TIMESTAMP_COLUMNS,
    ReadOnlyCursor,
    read_table,
)
from cks_picks_cfb.season.history.adapters.releases import (
    PRODUCTION_ENVIRONMENT,
    read_export_csv,
)
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_market_snapshot_recorded,
    build_source_attestation,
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
TARGETS: Final = ("spread", "total")
#: Closed set of reasons a lineage link stays unresolved; every link is counted once.
UNRESOLVED_CAUSES: Final = frozenset(
    {
        "forecast_not_in_ledger",
        "market_row_missing",
        "release_pruned_without_export",
        "ambiguous_forecast_identity",
    }
)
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


class _Link(NamedTuple):
    """One claimed forecast-to-market link, resolved later against exact identities."""

    family: str
    release: str
    kind: str
    source_id: str
    run_id: str
    game_id: str
    target: str
    policy_version: str | None
    dataset: str


_TS_RE = re.compile(
    r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:\+00(?::00)?|Z)"
)


def _export_value(column: str, value: str) -> str | None:
    """CSV cell to the text a Neon read returns: empty is NULL, UTC times are canonical."""
    if value == "":
        return None
    if column in TIMESTAMP_COLUMNS and (m := _TS_RE.fullmatch(value)):
        return f"{m[1]}T{m[2]}.{(m[3] or '').ljust(6, '0')}Z"
    return value


def _export_table(
    export_dir: Path,
    policy: HistoryReadPolicy,
    table: str,
    columns: Sequence[str],
    neon_releases: set[str],
    stats: dict[str, Any],
) -> list[dict[str, str | None]]:
    """Rows of ``production/<table>.csv`` for releases that are no longer in Neon.

    Only that file is opened (policy-projected columns, digest pinned by the manifest);
    Preview and outcome files are never touched.
    """
    try:
        raw, digest = read_export_csv(
            export_dir, policy, PRODUCTION_ENVIRONMENT, columns, table=table
        )
    except CoverageSourceError:
        stats.setdefault("unreadable", []).append(table)
        return []
    rows = [
        {c: _export_value(c, v) for c, v in r.items()}
        for r in raw
        if r["release_id"] not in neon_releases
    ]
    stats.setdefault("rows_added", {})[table] = len(rows)
    stats.setdefault("sha256", {})[table] = digest
    return rows


def _export_columns() -> dict[str, list[str]]:
    """Release-family table key to the projected columns read from the export too."""
    return {
        "quotes": _cols(
            "release",
            "quote_id",
            "game_id",
            "provider",
            "captured_at",
            "quote_updated_at",
            *_QUOTE_LINES,
        ),
        "snapshots": _cols(
            "release", "snapshot_id", "game_id", "captured_at", *_SNAPSHOT_LINES
        ),
        "links": _cols("release", "snapshot_id", "quote_id", "target"),
        "selections": _cols(
            "release",
            "run_id",
            "game_id",
            "target",
            "snapshot_id",
            "quote_id",
            "policy_version",
        ),
        "predictions": ["release_id", "run_id", "game_id", "market_snapshot_id"],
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
    export_dir: Path | None = None,
    legacy_dir: Path | None = None,
) -> AdapterResult:
    """Exact quote/snapshot events and lineage attestations from the approved tables.

    ``export_dir`` is the preserved serving export: for releases that left Neon, the five
    Production CSVs (quotes, snapshots, snapshot quotes, selections, predictions) are read
    with the Neon release-family projections and join the Neon rows, so an equal quote
    collapses to one event; ``legacy_dir`` is the Track P export (``predictions``
    snapshot ids of legacy runs). Both are optional.
    """
    forecast_ids = forecast_ids or {}
    tables: dict[str, list[dict[str, str | None]]] = {}
    candidates: list[_Candidate] = []
    neon_release_ids: set[str] = set()
    export_releases: set[str] = set()
    export_stats: dict[str, Any] = {}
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
        if family == "release":
            neon_release_ids.update(
                r["release_id"] or ""
                for rows in (quotes, snapshots, links, selections, predictions)
                for r in rows
            )
            if export_dir is not None:
                added = [
                    _export_table(
                        export_dir,
                        policy,
                        names[k],
                        cols,
                        neon_release_ids,
                        export_stats,
                    )
                    for k, cols in _export_columns().items()
                ]
                quotes, snapshots, links, selections, predictions = (
                    [*old, *new]
                    for old, new in zip(
                        (quotes, snapshots, links, selections, predictions),
                        added,
                        strict=True,
                    )
                )
                export_releases.update(
                    r["release_id"] or "" for rows in added for r in rows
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
    snapshot_policy = {
        ((s.get("release_id") or family), s["snapshot_id"]): s["policy_version"]
        for family in _FAMILIES
        for s in tables[f"{family}.snapshots"]
    }
    links: list[_Link] = []
    for family in _FAMILIES:
        links += [
            _Link(
                family,
                sel.get("release_id") or family,
                "quote",
                sel["quote_id"] or "",
                sel["run_id"] or "",
                sel["game_id"] or "",
                sel["target"] or "",
                sel["policy_version"],
                f"{family}.quotes",
            )
            for sel in tables[f"{family}.selections"]
        ]
        links += [
            _Link(
                family,
                pred["release_id"] or family,
                "snapshot",
                pred["market_snapshot_id"],
                pred["run_id"] or "",
                pred["game_id"] or "",
                target,
                snapshot_policy.get(
                    (pred["release_id"] or family, pred["market_snapshot_id"])
                ),
                f"{family}.snapshots",
            )
            for pred in tables[f"{family}.predictions"]
            if pred["market_snapshot_id"]
            for target in TARGETS
        ]
    extra_receipts: dict[str, Any] = {}
    if export_dir is not None:
        extra_receipts["export"] = {
            **export_stats,
            "releases_from_export": len(export_releases),
        }
    if legacy_dir is not None:
        legacy_rows, digests["legacy.predictions"] = legacy_snapshot_links(
            legacy_dir, policy
        )
        extra_receipts["legacy_dir_links"] = len(legacy_rows)
        links += [
            _Link(
                "legacy",
                "legacy",
                "snapshot",
                row["market_snapshot_id"] or "",
                row["run_id"] or "",
                row["game_id"] or "",
                target,
                snapshot_policy.get(("legacy", row["market_snapshot_id"])),
                "legacy.predictions",
            )
            for row in legacy_rows
            if row["market_snapshot_id"]
            for target in TARGETS
        ]
    # A release that left Neon: if the export lacks the row, it is truly absent.
    neon_market_releases = neon_release_ids
    resolved: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    unresolved: Counter[str] = Counter()
    by_family_cause: Counter[str] = Counter()
    for lk in links:
        ids = forecast_ids.get((lk.run_id, lk.game_id, lk.target), ())
        event = by_source.get((lk.release, lk.kind, lk.source_id))
        cause = None
        if not ids:
            cause = "forecast_not_in_ledger"
        elif len(ids) > 1:
            cause = "ambiguous_forecast_identity"
        elif event is None:
            cause = (
                "release_pruned_without_export"
                if lk.release not in neon_market_releases and lk.family == "release"
                else "market_row_missing"
            )
        if cause is not None:
            unresolved[cause] += 1
            by_family_cause[f"{lk.family}/{cause}"] += 1
            continue
        slot = resolved[(ids[0], event.event_id)]  # type: ignore[union-attr]
        slot["policy"].add(lk.policy_version or "unspecified")
        slot["release"].add(lk.release)
        slot["source"].add("export" if lk.release in export_releases else lk.family)
        slot["dataset"].add(digests[lk.dataset])
    for (fid, event_id), slot in sorted(resolved.items()):
        dataset_digests = sorted(slot["dataset"])
        lineage = build_source_attestation(
            forecast_id=fid,
            axis="market_lineage",
            status="USED",
            locator=event_id,
            digest=dataset_digests[0]
            if len(dataset_digests) == 1
            else digest_of({"datasets": dataset_digests}),
            details={
                "policy": ",".join(sorted(slot["policy"])),
                "releases": ",".join(sorted(slot["release"])),
                "sources": ",".join(sorted(slot["source"])),
            },
        )
        events[lineage.event_id] = lineage
    resolved_links = len(links) - sum(unresolved.values())
    receipts = {
        "adapter": "markets",
        "scope": "history-read",
        "table_rows": {k: len(v) for k, v in sorted(tables.items())},
        "dataset_digests": dict(sorted(digests.items())),
        "market_events": len(by_source),
        "distinct_market_events": sum(
            1 for e in events.values() if e.event_type == "market_snapshot_recorded"
        ),
        "scoped_quote_ids": scoped,
        "lineage_links_total": len(links),
        "lineage_attestations": resolved_links,
        "lineage_attestation_events": len(resolved),
        "lineage_unresolved_by_cause": {
            c: unresolved[c] for c in sorted(UNRESOLVED_CAUSES)
        },
        "lineage_unresolved_by_family_cause": dict(sorted(by_family_cause.items())),
        **extra_receipts,
    }
    return AdapterResult(
        tuple(sorted(events.values(), key=lambda e: e.event_id)), receipts
    )
