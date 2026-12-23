"""Verbatim dated catalog and activation snapshots plus release dispositions.

Credential scope: ``history-read`` (``DATABASE_URL`` only). Tables read, with the
policy-allowlisted columns only (``season_releases.projection_checks`` and
``ops.activation_history.metadata`` are not allowlisted and are not read):
``season_releases``, ``season_release_policies`` (``catalog_snapshot``) and
``ops.activation_history`` (``activation_snapshot``). ``season_release_history`` is held
(``NOT_VERIFIED, held``) and is refused by the policy.

Dispositions are one ``catalog_snapshot`` of the pseudo table ``release_disposition``
with a row per identity:

* ``bundled``: the release's run has an archived bundle
* ``metadata_only``: a catalog row (or a preserved legacy run) without a bundle
* ``irrecoverable``: an activation pointer with no catalog row, no bundle and no
  preserved run (``reason`` says so)

A release id is ``<environment>-<run_id>``; a bundle covers a release when its run id (or
the release id itself) is in ``bundled``.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final

from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.reads import ReadOnlyCursor, read_table
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_activation_snapshot,
    build_catalog_snapshot,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

CATALOG_TABLES: Final = ("season_releases", "season_release_policies")
ACTIVATION_TABLE: Final = "ops.activation_history"
DISPOSITION_TABLE: Final = "release_disposition"


def _run_part(release_id: str) -> str:
    return release_id.partition("-")[2] or release_id


def release_dispositions(
    release_rows: list[dict[str, str | None]],
    activation_rows: list[dict[str, str | None]],
    *,
    bundled: Collection[str],
    preserved_run_ids: Collection[str] = (),
) -> list[dict[str, str | None]]:
    """One row per release identity and per activation-pointer run not in the catalog."""
    have_bundle = set(bundled)
    rows: list[dict[str, str | None]] = []
    catalog_runs: set[str] = set()
    for r in release_rows:
        rid = r["release_id"] or ""
        run = _run_part(rid)
        catalog_runs.add(run)
        is_bundled = rid in have_bundle or run in have_bundle
        rows.append(
            {
                "identity": rid,
                "kind": "release",
                "disposition": "bundled" if is_bundled else "metadata_only",
                "reason": None if is_bundled else "catalog_row_without_bundle",
            }
        )
    pointer_runs = sorted({a["run_id"] or "" for a in activation_rows} - catalog_runs)
    for run in pointer_runs:
        if run in have_bundle:
            disposition, reason = "bundled", None
        elif run in set(preserved_run_ids):
            disposition, reason = "metadata_only", "pointer_with_preserved_legacy_run"
        else:
            disposition, reason = (
                "irrecoverable",
                "pointer_without_catalog_bundle_or_run",
            )
        rows.append(
            {
                "identity": run,
                "kind": "activation_pointer_run",
                "disposition": disposition,
                "reason": reason,
            }
        )
    return rows


def catalog_events(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    *,
    snapshot_label: str,
    bundled: Collection[str] = (),
    preserved_run_ids: Collection[str] = (),
) -> AdapterResult:
    """``snapshot_label`` is the caller's dated label (it is the only date in the events)."""
    events: list[HistoryEvent] = []
    counts: dict[str, int] = {}
    release_rows: list[dict[str, str | None]] = []
    for table in CATALOG_TABLES:
        rows = read_table(cursor, policy, table)
        counts[table] = len(rows)
        if table == "season_releases":
            release_rows = rows
        events.append(
            build_catalog_snapshot(
                table=table, snapshot_label=snapshot_label, rows=rows
            )
        )
    activation = read_table(cursor, policy, ACTIVATION_TABLE)
    counts[ACTIVATION_TABLE] = len(activation)
    events.append(
        build_activation_snapshot(
            table=ACTIVATION_TABLE, snapshot_label=snapshot_label, rows=activation
        )
    )
    dispositions = release_dispositions(
        release_rows, activation, bundled=bundled, preserved_run_ids=preserved_run_ids
    )
    events.append(
        build_catalog_snapshot(
            table=DISPOSITION_TABLE, snapshot_label=snapshot_label, rows=dispositions
        )
    )
    by_disposition: dict[str, int] = {}
    for d in dispositions:
        by_disposition[d["disposition"] or ""] = (
            by_disposition.get(d["disposition"] or "", 0) + 1
        )
    catalog_runs = {_run_part(r["release_id"] or "") for r in release_rows}
    receipts = {
        "adapter": "catalog",
        "scope": "history-read",
        "snapshot_label": snapshot_label,
        "table_rows": counts,
        "dispositions": dict(sorted(by_disposition.items())),
        "bundles_without_catalog_row": sorted(
            b
            for b in set(bundled)
            if b not in catalog_runs
            and b not in {r["release_id"] for r in release_rows}
        ),
    }
    return AdapterResult(tuple(events), receipts)
