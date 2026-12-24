"""Verify dated catalog projections without manufacturing omitted serving columns."""

from collections.abc import Iterable, Mapping
from typing import Any

from psycopg.types.json import Jsonb

from cks_picks_cfb.season.archive.contracts import ArchiveInspectionSummary
from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster
from cks_picks_cfb.season.history.adapters.catalog import (
    ACTIVATION_TABLE,
    CATALOG_TABLES,
    DISPOSITION_TABLE,
    release_dispositions,
)
from cks_picks_cfb.season.history.errors import LedgerIntegrityError
from cks_picks_cfb.season.history.events import (
    ACTIVATION_SNAPSHOT,
    CATALOG_SNAPSHOT,
    HistoryEvent,
    build_activation_snapshot,
    build_catalog_snapshot,
)
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.read_policy import DEFAULT_TABLE_COLUMNS


def restore_catalog_snapshots(
    cluster: DisposablePgCluster,
    dbname: str,
    reader: LedgerReader,
    *,
    snapshot_label: str,
    bundles: Iterable[ArchiveInspectionSummary],
    approved_bundle_only_pins: Mapping[str, Mapping[str, str]],
    preserved_run_ids: set[str],
    exported_release_ids: set[str],
    pruned_release_ids: set[str],
) -> dict[str, Any]:
    snapshots = {}
    for entry in reader.read():
        for event in entry.events:
            if event["event_type"] not in (CATALOG_SNAPSHOT, ACTIVATION_SNAPSHOT):
                continue
            payload = event["payload"]
            table = payload["table"]
            if table in snapshots or payload["snapshot_label"] != snapshot_label:
                raise LedgerIntegrityError("unexpected or duplicate catalog snapshot")
            snapshots[table] = event
    if set(snapshots) != {*CATALOG_TABLES, ACTIVATION_TABLE, DISPOSITION_TABLE}:
        raise LedgerIntegrityError("catalog snapshots incomplete")
    keys = {
        "season_releases": ("release_id",),
        "season_release_policies": ("environment", "season"),
        ACTIVATION_TABLE: ("activation_id",),
        DISPOSITION_TABLE: ("kind", "identity"),
    }
    restored = {}
    with cluster.connect(dbname, user="cks_owner") as conn:
        conn.execute(
            "CREATE TEMP TABLE evidence_rows (source text, row_key text, body jsonb NOT NULL, PRIMARY KEY(source, row_key))"
        )
        for table, event in snapshots.items():
            payload = event["payload"]
            for row in payload["rows"]:
                if (
                    table != DISPOSITION_TABLE
                    and set(row) != DEFAULT_TABLE_COLUMNS[table]
                ):
                    raise LedgerIntegrityError("catalog projection columns differ")
                key = tuple(row[k] for k in keys[table])
                if not all(key):
                    raise LedgerIntegrityError("missing catalog key")
                conn.execute(
                    "INSERT INTO evidence_rows VALUES (%s, %s, %s)",
                    (table, repr(key), Jsonb(row)),
                )
            rows = [
                r[0]
                for r in conn.execute(
                    "SELECT body FROM evidence_rows WHERE source = %s", (table,)
                )
            ]
            builder = (
                build_activation_snapshot
                if table == ACTIVATION_TABLE
                else build_catalog_snapshot
            )
            actual = builder(table=table, snapshot_label=snapshot_label, rows=rows)
            expected = HistoryEvent.from_dict(
                {k: v for k, v in event.items() if k != "ledger_position"}
            )
            if actual != expected or len(rows) != payload["row_count"]:
                raise LedgerIntegrityError("restored snapshot differs")
            restored[table] = rows
    registered = {}
    for bundle in bundles:
        if not bundle.registered or bundle.run_id in registered:
            raise LedgerIntegrityError("unregistered or ambiguous bundle")
        registered[bundle.run_id] = {
            "bundle_id": bundle.bundle_id,
            "archive_manifest_sha256": bundle.archive_manifest_sha256,
        }
    releases = restored["season_releases"]
    pointers = restored[ACTIVATION_TABLE]
    dispositions = restored[DISPOSITION_TABLE]
    exceptions = {r["identity"] for r in dispositions if r["kind"] == "bundle"}
    if (
        len(exceptions) != 9
        or exceptions != set(approved_bundle_only_pins)
        or any(
            registered.get(run) != approved_bundle_only_pins[run] for run in exceptions
        )
    ):
        raise LedgerIntegrityError("bundle-only exceptions differ from approved pins")
    expected_rows = release_dispositions(
        releases,
        pointers,
        bundled=registered,
        preserved_run_ids=preserved_run_ids,
        exported_release_ids=exported_release_ids,
        pruned_release_ids=pruned_release_ids,
    )
    if (
        build_catalog_snapshot(
            table=DISPOSITION_TABLE, snapshot_label=snapshot_label, rows=expected_rows
        ).event_id
        != snapshots[DISPOSITION_TABLE]["event_id"]
    ):
        raise LedgerIntegrityError("release dispositions differ from restored sources")
    release_keys = {
        (r["environment"], r["release_id"].partition("-")[2]) for r in releases
    }
    pointer_runs = {
        r["identity"] for r in dispositions if r["kind"] == "activation_pointer_run"
    }
    for row in pointers:
        run = row["run_id"]
        if (
            (row["environment"], run) not in release_keys
            and run not in pointer_runs
            and run not in registered
        ):
            raise LedgerIntegrityError("activation pointer has no verified disposition")
        if run in pointer_runs and run not in preserved_run_ids:
            raise LedgerIntegrityError("activation pointer missing from Track P")
    return {
        "rows": {k: len(v) for k, v in restored.items()},
        "bundle_exceptions": len(exceptions),
        "legacy_pointer_runs": len(pointer_runs),
        "registered_bundles": len(registered),
        "snapshot_digests": {k: v["event_id"] for k, v in snapshots.items()},
    }
