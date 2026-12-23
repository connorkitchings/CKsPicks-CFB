"""Verbatim dated catalog and activation snapshots plus release dispositions.

Credential scope: ``history-read`` (``DATABASE_URL`` only). Tables read, with the
policy-allowlisted columns only (``season_releases.projection_checks`` and
``ops.activation_history.metadata`` are not allowlisted and are not read):
``season_releases``, ``season_release_policies`` (``catalog_snapshot``) and
``ops.activation_history`` (``activation_snapshot``). ``season_release_history`` is held
(``NOT_VERIFIED, held``) and is refused by the policy.

``evidence_disposition`` is one ``catalog_snapshot`` of that pseudo table with a row per
identity. ``disposition`` and ``reason`` are closed sets and nothing is ever inferred as
verified:

* ``bundled``: the release's run has an archived bundle. Reason
  ``catalog_row_missing_for_bundle`` when the bundle has no ``season_releases`` row.
* ``metadata_only``: a catalog row, or an activation pointer whose run is preserved in the
  legacy archive (``pointer_run_preserved_in_legacy_archive``), without a bundle.
* ``irrecoverable``: positive evidence only: the catalog row (``status = 'pruned'``) or an
  export manifest (``pruned_release_ids``) records the release as pruned and no preserved export carries it (``release_pruned_no_export``).
* ``not_verified``: everything else. ``pointer_without_catalog_bundle_or_run`` (a pointer
  with no catalog row, bundle or preserved run: absence of evidence is not proof of loss),
  ``publication_evidence_absent`` (a catalog row with no bundle, activation pointer or
  export) and ``preview_not_inspected`` (a Preview release; Preview is never read).

A release id is ``<environment>-<run_id>``; a bundle covers a release when its run id (or
the release id itself) is in ``bundled``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from typing import Any, Final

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
DISPOSITION_TABLE: Final = "evidence_disposition"


DISPOSITIONS: Final = frozenset(
    {"bundled", "metadata_only", "irrecoverable", "not_verified"}
)
REASONS: Final = frozenset(
    {
        "catalog_row_missing_for_bundle",
        "pointer_run_preserved_in_legacy_archive",
        "pointer_without_catalog_bundle_or_run",
        "preview_not_inspected",
        "publication_evidence_absent",
        "release_pruned_no_export",
    }
)
PRUNED_STATUS: Final = "pruned"


def _run_part(release_id: str) -> str:
    return release_id.partition("-")[2] or release_id


def _is_preview(environment: str | None, identity: str) -> bool:
    return (environment or identity.partition("-")[0]) == "preview"


def release_dispositions(
    release_rows: list[dict[str, str | None]],
    activation_rows: list[dict[str, str | None]],
    *,
    bundled: Collection[str],
    preserved_run_ids: Collection[str] = (),
    exported_release_ids: Collection[str] = (),
    pruned_release_ids: Collection[str] = (),
) -> list[dict[str, str | None]]:
    """One row per release, per bundle without a catalog row and per orphan pointer run.

    ``exported_release_ids`` are releases whose serving rows a preserved export carries;
    ``pruned_release_ids`` are releases an export manifest records as pruned (positive
    evidence, together with a catalog ``status = 'pruned'``, for ``irrecoverable``).
    """
    have_bundle, preserved, exported = (
        set(bundled),
        set(preserved_run_ids),
        set(exported_release_ids),
    )
    pointer_runs_all = {a["run_id"] or "" for a in activation_rows}
    rows: list[dict[str, str | None]] = []

    def add(identity: str, kind: str, disposition: str, reason: str | None) -> None:
        assert disposition in DISPOSITIONS and (reason is None or reason in REASONS)
        rows.append(
            {
                "identity": identity,
                "kind": kind,
                "disposition": disposition,
                "reason": reason,
            }
        )

    catalog_runs: set[str] = set()
    for r in release_rows:
        rid = r["release_id"] or ""
        run = _run_part(rid)
        catalog_runs.add(run)
        if rid in have_bundle or run in have_bundle:
            add(rid, "release", "bundled", None)
        elif _is_preview(r.get("environment"), rid):
            add(rid, "release", "not_verified", "preview_not_inspected")
        elif (
            r.get("status") == PRUNED_STATUS or rid in pruned_release_ids
        ) and rid not in exported:
            add(rid, "release", "irrecoverable", "release_pruned_no_export")
        elif run in pointer_runs_all or rid in exported or run in preserved:
            add(rid, "release", "metadata_only", None)
        else:
            add(rid, "release", "not_verified", "publication_evidence_absent")
    release_ids = {r["release_id"] for r in release_rows}
    for run in sorted(have_bundle - catalog_runs - release_ids):
        add(run, "bundle", "bundled", "catalog_row_missing_for_bundle")
    for rid in sorted((set(pruned_release_ids) | exported) - release_ids):
        if rid in have_bundle or _run_part(rid) in have_bundle:
            continue
        if rid in exported:
            add(rid, "release", "metadata_only", None)
        else:
            add(rid, "release", "irrecoverable", "release_pruned_no_export")
    for run in sorted(pointer_runs_all - catalog_runs - have_bundle):
        if run in preserved:
            add(
                run,
                "activation_pointer_run",
                "metadata_only",
                "pointer_run_preserved_in_legacy_archive",
            )
        else:
            add(
                run,
                "activation_pointer_run",
                "not_verified",
                "pointer_without_catalog_bundle_or_run",
            )
    return rows


def catalog_table_events(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    *,
    snapshot_label: str,
) -> tuple[list[HistoryEvent], dict[str, list[dict[str, str | None]]]]:
    """Verbatim catalog and activation snapshots plus the rows read (by table)."""
    events: list[HistoryEvent] = []
    tables: dict[str, list[dict[str, str | None]]] = {}
    for table in CATALOG_TABLES:
        tables[table] = read_table(cursor, policy, table)
        events.append(
            build_catalog_snapshot(
                table=table, snapshot_label=snapshot_label, rows=tables[table]
            )
        )
    tables[ACTIVATION_TABLE] = read_table(cursor, policy, ACTIVATION_TABLE)
    events.append(
        build_activation_snapshot(
            table=ACTIVATION_TABLE,
            snapshot_label=snapshot_label,
            rows=tables[ACTIVATION_TABLE],
        )
    )
    return events, tables


def disposition_result(
    release_rows: list[dict[str, str | None]],
    activation_rows: list[dict[str, str | None]],
    *,
    snapshot_label: str,
    bundled: Collection[str] = (),
    preserved_run_ids: Collection[str] = (),
    exported_release_ids: Collection[str] = (),
    pruned_release_ids: Collection[str] = (),
) -> tuple[HistoryEvent, dict[str, Any]]:
    """The ``evidence_disposition`` snapshot event and its counts."""
    dispositions = release_dispositions(
        release_rows,
        activation_rows,
        bundled=bundled,
        preserved_run_ids=preserved_run_ids,
        exported_release_ids=exported_release_ids,
        pruned_release_ids=pruned_release_ids,
    )
    event = build_catalog_snapshot(
        table=DISPOSITION_TABLE, snapshot_label=snapshot_label, rows=dispositions
    )
    counts = Counter(
        f"{d['disposition']}:{d['reason'] or 'none'}" for d in dispositions
    )
    return event, dict(sorted(counts.items()))


def catalog_events(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    *,
    snapshot_label: str,
    bundled: Collection[str] = (),
    preserved_run_ids: Collection[str] = (),
    exported_release_ids: Collection[str] = (),
    pruned_release_ids: Collection[str] = (),
) -> AdapterResult:
    """``snapshot_label`` is the caller's dated label (it is the only date in the events)."""
    events, tables = catalog_table_events(cursor, policy, snapshot_label=snapshot_label)
    disposition, by_disposition = disposition_result(
        tables["season_releases"],
        tables[ACTIVATION_TABLE],
        snapshot_label=snapshot_label,
        bundled=bundled,
        preserved_run_ids=preserved_run_ids,
        exported_release_ids=exported_release_ids,
        pruned_release_ids=pruned_release_ids,
    )
    release_ids = {r["release_id"] for r in tables["season_releases"]}
    catalog_runs = {_run_part(r or "") for r in release_ids}
    receipts = {
        "adapter": "catalog",
        "scope": "history-read",
        "snapshot_label": snapshot_label,
        "table_rows": {t: len(r) for t, r in tables.items()},
        "dispositions": by_disposition,
        "bundles_without_catalog_row": sorted(
            b for b in set(bundled) if b not in catalog_runs and b not in release_ids
        ),
    }
    return AdapterResult((*events, disposition), receipts)
