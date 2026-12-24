#!/usr/bin/env python3
"""Step 1.5 Track L adapter dry run: writes event streams and receipts to a directory.

Pipeline order and credential families (each stage is its own process, never mixed):

1. ``--stage refs`` (``run_scoped.py --scope history-read``): Neon. Reads the catalog
   snapshot tables and ONLY the ``catalog.dataset_versions`` rows of dataset
   ``fbs_involved_games`` (``dataset``, ``version_id``, ``uri``, ``content_sha``,
   ``state``, ``as_of``). Writes ``refs-events.jsonl``, ``refs-receipts.json`` and
   ``dataset-refs.json``. Needs ``DATABASE_URL`` and ``--snapshot-label``.
2. ``--stage lake`` (``--scope lake-read``): reads each ``validated`` ref through
   ``LakeReader`` (held keys refused), verifies ``content_sha`` and projects identity
   columns only. Needs ``--dataset-refs``. Writes ``population.jsonl`` and
   ``lake-receipts.json`` (no events).
3. ``--stage r2`` (``--scope archive-read``): legacy, releases, schedule, and the
   ``evidence_disposition`` snapshot. Needs ``--legacy-dir`` (or ``CKS_LEGACY_FORECAST_DIR``);
   optional ``--serving-export-dir``, ``--cfp-file``, ``--population-file``,
   ``--catalog-stream`` (``refs-events.jsonl``: release info and dispositions) and
   ``--forecast-stream`` (extra forecasts whose games are scheduled). Games with a
   forecast from the legacy export and the releases get their identity from the
   population file; preserved run ids come from the legacy export and bundled run ids
   from the archive bundles.
4. ``--stage merge`` (``--scope offline``): ``--streams`` (JSONL files) merged with
   ``merge_streams`` into ``merged-events.jsonl``. Merge the refs and r2 streams here to
   build the forecast stream the next stage needs.
5. ``--stage neon`` (``--scope history-read``): markets, live releases and freeze
   attestations. Needs ``DATABASE_URL`` and ``--forecast-stream`` (merged forecasts);
   optional ``--serving-export-dir`` and ``--legacy-dir`` (market CSVs).

Each stage refuses to start when foreign credentials are in the environment (refs and
neon: any ``CFB_R2_*``; lake: a database URL or ``CFB_R2_ARCHIVE_*``; r2: a database URL;
merge: either). Event stages write ``<out>/<stage>-events.jsonl`` and
``<out>/<stage>-receipts.json``. Nothing is written to R2, Neon or the ledger; The separate preview-refs stage reads only the A4 dataset references.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.coverage_lake import load_deny_set
from cks_picks_cfb.season.history import HistoryReadPolicy
from cks_picks_cfb.season.history.adapters import (
    EventStreamFile,
    forecast_index,
    merge_streams,
    write_receipts,
)
from cks_picks_cfb.season.history.events import (
    CATALOG_SNAPSHOT,
    FORECAST_RECORDED,
    HistoryEvent,
)
from cks_picks_cfb.season.history.read_policy import DEFAULT_TABLE_COLUMNS

STAGE_SCOPE = {
    "refs": "history-read",
    "preview-refs": "history-read",
    "lake": "lake-read",
    "r2": "archive-read",
    "sources": "archive-read",
    "merge": "offline",
    "neon": "history-read",
}
DATABASE_URL_VARS = ("DATABASE_URL", "PREVIEW_DATABASE_URL")
REFS_TABLE = "catalog.dataset_versions"
REFS_DATASET = "fbs_involved_games"
REF_COLUMNS = ("dataset", "version_id", "uri", "content_sha", "state", "as_of")


def foreign_credentials(stage: str, environ: Mapping[str, str]) -> list[str]:
    """Names of variables that do not belong in ``stage``'s process (names only)."""

    def r2(name: str) -> bool:
        return name.startswith("CFB_R2_")

    def database(name: str) -> bool:
        return name in DATABASE_URL_VARS

    def archive(name: str) -> bool:
        return name.startswith("CFB_R2_ARCHIVE_")

    foreign: dict[str, Callable[[str], bool]] = {
        "refs": r2,
        "preview-refs": r2,
        "neon": r2,
        "lake": lambda n: database(n) or archive(n),
        "r2": database,
        "sources": database,
        "merge": lambda n: database(n) or r2(n),
    }
    return sorted(k for k in environ if foreign[stage](k))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--snapshot-label", help="refs stage: dated catalog label")
    p.add_argument("--dataset-refs", type=Path, help="lake stage: refs stage output")
    p.add_argument(
        "--population-file", type=Path, help="r2 stage: lake stage population.jsonl"
    )
    p.add_argument(
        "--forecast-stream",
        type=Path,
        help="neon stage: merged forecasts JSONL (r2: extra forecasts to schedule)",
    )
    p.add_argument(
        "--streams", type=Path, nargs="+", help="merge stage: event streams to merge"
    )
    p.add_argument(
        "--legacy-dir",
        type=Path,
        help="r2/neon stage: preserved legacy export (r2 default: env)",
    )
    p.add_argument("--serving-export-dir", type=Path, help="r2/neon stage")
    p.add_argument(
        "--catalog-stream", type=Path, help="r2 stage: refs-events.jsonl (catalog)"
    )
    p.add_argument("--cfp-file", type=Path, help="r2 stage: web/src/data/cfp-2026.json")
    return p


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


# ------------------------------------------------------------------------------ refs


def refs_policy(held: Any) -> HistoryReadPolicy:
    """The default policy plus exactly the six ``catalog.dataset_versions`` columns."""
    return HistoryReadPolicy(
        held=held,
        columns={**DEFAULT_TABLE_COLUMNS, REFS_TABLE: frozenset(REF_COLUMNS)},
    )


def read_dataset_refs(cursor: Any, policy: HistoryReadPolicy) -> list[dict[str, str]]:
    """``fbs_involved_games`` dataset version rows only, projected and sorted."""
    from cks_picks_cfb.season.history.adapters.reads import select_sql

    columns = policy.project_columns(REFS_TABLE, REF_COLUMNS)
    cursor.execute(
        f"{select_sql(REFS_TABLE, columns)} WHERE dataset = '{REFS_DATASET}'"  # noqa: S608
    )
    rows = [dict(zip(columns, raw, strict=True)) for raw in cursor.fetchall()]
    return sorted(rows, key=lambda r: (r["as_of"] or "", r["version_id"] or ""))


def refs_from_cursor(
    cursor: Any, policy: HistoryReadPolicy, snapshot_label: str, out_dir: Path
) -> tuple[list[HistoryEvent], dict]:
    from cks_picks_cfb.season.history.adapters.catalog import catalog_table_events

    events, tables = catalog_table_events(cursor, policy, snapshot_label=snapshot_label)
    refs = read_dataset_refs(cursor, policy)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "dataset-refs.json").write_text(
        json.dumps({"refs": refs}, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return events, {
        "catalog": {
            "scope": "history-read",
            "snapshot_label": snapshot_label,
            "table_rows": {t: len(r) for t, r in tables.items()},
        },
        "dataset_refs": {"dataset": REFS_DATASET, "count": len(refs)},
    }


def _refs(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
    from cks_picks_cfb.season.archive.inventory import open_readonly_postgres_connection

    if not args.snapshot_label:
        raise SystemExit("--snapshot-label is required for the refs stage")
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required for the refs stage")
    with open_readonly_postgres_connection(url) as conn:
        assert_neon_identity(conn, "production")
        with conn.cursor() as cur:
            return refs_from_cursor(
                cur, refs_policy(policy.held), args.snapshot_label, args.out_dir
            )


def _preview_refs(
    args: argparse.Namespace, policy: HistoryReadPolicy
) -> tuple[None, dict]:
    """A4 exception: only the ten Preview population references, never catalog events."""
    from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
    from cks_picks_cfb.season.archive.inventory import open_readonly_postgres_connection

    with open_readonly_postgres_connection(os.environ["DATABASE_URL"]) as conn:
        assert_neon_identity(conn, "preview")
        with conn.cursor() as cur:
            rows = read_dataset_refs(cur, refs_policy(policy.held))
    if len(rows) != 10 or len({row["version_id"] for row in rows}) != 10:
        raise SystemExit("Preview population references differ from A4")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "dataset-refs.json").write_text(
        json.dumps({"refs": rows}, default=str, sort_keys=True) + "\n", encoding="utf-8"
    )
    return None, {"dataset_refs": {"dataset": REFS_DATASET, "count": len(rows)}}


# ------------------------------------------------------------------------------ lake


def _lake(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[None, dict]:
    from cks_picks_cfb.season.archive import coverage_lake as cl
    from cks_picks_cfb.season.history.adapters.population import (
        lake_population,
        write_population,
    )
    from cks_picks_cfb.season.history.adapters.population import (
        read_dataset_refs as load_refs,
    )

    if not args.dataset_refs:
        raise SystemExit("--dataset-refs is required for the lake stage")
    bucket = os.environ.get("CFB_R2_BUCKET", "").strip()
    if not bucket:
        raise SystemExit("CFB_R2_BUCKET is required for the lake stage")
    # Production bucket only: the Preview and source buckets are never authorized.
    reader = cl.LakeReader(
        cl.build_lake_client(os.environ), {"production": bucket}, policy.held
    )
    rows, receipts = lake_population(
        reader, load_refs(args.dataset_refs), bucket=bucket
    )
    write_population(args.out_dir / "population.jsonl", rows)
    receipts["objects_read"] = reader.accessed_object_uris()
    return None, {"population": receipts}


# -------------------------------------------------------------------------------- r2


def _sources(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[None, dict]:
    """Restore only the Track P archive and the CSVs required by Track L."""
    from cks_picks_cfb.season.archive import serving_exports as se
    from cks_picks_cfb.season.archive.r2_store import (
        R2ArchiveConfig,
        R2ArchiveStoreReader,
    )
    from cks_picks_cfb.season.history.adapters.legacy import restore_export

    root = args.out_dir
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="game_history")
    ) as reader:
        legacy = restore_export(
            "legacy-neon-forecasts-d7f291aa5816be0a", reader, root / "legacy"
        )
    if (
        hashlib.sha256((legacy / "manifest.json").read_bytes()).hexdigest()
        != "d321bd5c0da362909be5992b19e1fce5ac9677cb210cbe5f23b4e87509054c99"
    ):
        raise SystemExit("Track P manifest changed")
    paths = {
        f"{env}/{table}.csv"
        for env in ("preview", "production")
        for table in ("season_releases", "season_release_predictions")
    }
    paths.update(
        f"production/season_release_{name}.csv"
        for name in (
            "market_quotes",
            "market_snapshots",
            "market_snapshot_quotes",
            "prediction_market_selections",
        )
    )
    spec = se.default_serving_export_spec(Path.cwd())
    dest = root / "serving"
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="serving_exports")
    ) as reader:
        raw, doc = se._read_committed_manifest(spec, reader)
        if (
            hashlib.sha256(raw).hexdigest()
            != "03587bd58d8faa16ce2511244b072c1a028b32283cb520dda2e0f6536382ed53"
        ):
            raise SystemExit("Serving export manifest changed")
        entries = {e["relative_path"]: e for e in se._manifest_entries(doc)}
        if not paths <= entries.keys():
            raise SystemExit("Missing required serving export files")
        dest.mkdir()
        (dest / "manifest.json").write_bytes(raw)
        for rel in sorted(paths):
            policy.assert_key_allowed(rel)
            policy.assert_key_allowed(spec.key(entries[rel]["blob_key"]))
            target = dest / rel
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(se._download_blob(spec, reader, entries[rel]))
    return None, {"verified_csv_files": len(paths), "track_p_verified": True}


def _export_csv_rows(
    export_dir: Path,
    policy: HistoryReadPolicy,
    environment: str,
    table: str,
    columns: tuple[str, ...],
) -> list[dict[str, str]]:
    """Projected rows of ``<environment>/<table>.csv`` of the export (digest pinned)."""
    from cks_picks_cfb.season.history.adapters.reads import project_csv

    pins = {
        f["relative_path"]: f["sha256"]
        for f in json.loads((export_dir / "manifest.json").read_bytes())["files"]
    }
    rel = f"{environment}/{table}.csv"
    policy.assert_key_allowed(rel)
    data = (export_dir / rel).read_bytes()
    if pins.get(rel) != hashlib.sha256(data).hexdigest():
        raise SystemExit(f"serving export digest mismatch for {rel}")
    return list(project_csv(policy, table, data, columns))


def _export_release_info(export_dir: Path, policy: HistoryReadPolicy) -> dict:
    """Release identities of the pruned releases, from the export's own catalog CSV."""
    from cks_picks_cfb.season.history.adapters.releases import (
        release_info_from_catalog_rows,
    )

    rows = [
        row
        for env in ("production", "preview")
        for row in _export_csv_rows(
            export_dir,
            policy,
            env,
            "season_releases",
            ("release_id", "season", "model_manifest_sha256"),
        )
    ]
    return release_info_from_catalog_rows(rows)


def catalog_rows_from_stream(
    path: Path,
) -> tuple[list[dict], list[dict], str | None]:
    """``season_releases`` rows, activation rows and the label of a refs event stream."""
    releases: list[dict] = []
    activation: list[dict] = []
    label: str | None = None
    for e in EventStreamFile(path).read():
        table = e.payload.get("table")
        if e.event_type == CATALOG_SNAPSHOT and table == "season_releases":
            releases, label = e.payload["rows"], e.payload["snapshot_label"]
        elif e.event_type != CATALOG_SNAPSHOT and table == "ops.activation_history":
            activation = e.payload["rows"]
    return releases, activation, label


def forecast_games_of(events: list[HistoryEvent]) -> set[tuple[int, int]]:
    return {
        (int(e.payload["season"]), int(e.payload["game_id"]))
        for e in events
        if e.event_type == FORECAST_RECORDED
    }


def _r2(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    from cks_picks_cfb.season.archive.coverage_sources import list_bundle_ids
    from cks_picks_cfb.season.archive.r2_store import (
        R2ArchiveConfig,
        R2ArchiveStoreReader,
    )
    from cks_picks_cfb.season.history.adapters.bundles import load_identity_bundles
    from cks_picks_cfb.season.history.adapters.catalog import disposition_result
    from cks_picks_cfb.season.history.adapters.legacy import (
        default_export_dir,
        legacy_events,
    )
    from cks_picks_cfb.season.history.adapters.population import load_population
    from cks_picks_cfb.season.history.adapters.releases import (
        release_events,
        release_info_from_catalog_rows,
    )
    from cks_picks_cfb.season.history.adapters.schedule import schedule_events

    legacy_dir = args.legacy_dir or default_export_dir()
    if legacy_dir is None:
        raise SystemExit("--legacy-dir or CKS_LEGACY_FORECAST_DIR is required")
    release_rows: list[dict] = []
    activation_rows: list[dict] = []
    label: str | None = None
    info = {}
    if args.catalog_stream:
        release_rows, activation_rows, label = catalog_rows_from_stream(
            args.catalog_stream
        )
        info = release_info_from_catalog_rows(release_rows)
    exported_ids: set[str] = set()
    pruned_ids: set[str] = set()
    if args.serving_export_dir:
        info = {**_export_release_info(args.serving_export_dir, policy), **info}
        pruned_ids = {
            r["release_id"]
            for r in _export_csv_rows(
                args.serving_export_dir,
                policy,
                "production",
                "season_releases",
                ("release_id",),
            )
        }
        exported_ids = {
            r["release_id"]
            for r in _export_csv_rows(
                args.serving_export_dir,
                policy,
                "production",
                "season_release_predictions",
                ("release_id",),
            )
        }
    cfp = None
    if args.cfp_file:
        payload = args.cfp_file.read_bytes()
        cfp = (payload, hashlib.sha256(payload).hexdigest())
    population = load_population(args.population_file) if args.population_file else None
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="canonical")
    ) as reader:
        bundles = load_identity_bundles(reader, list_bundle_ids(reader), policy)
    legacy = legacy_events(legacy_dir, policy)
    releases = release_events(
        bundles, policy, serving_export_dir=args.serving_export_dir, release_info=info
    )
    extra = EventStreamFile(args.forecast_stream).read() if args.forecast_stream else []
    schedule = schedule_events(
        bundles,
        cfp,
        population=population,
        forecast_games=forecast_games_of([*legacy.events, *releases.events, *extra]),
    )
    preserved_run_ids = sorted(
        {
            e.payload["run_ref"]
            for e in legacy.events
            if e.event_type == FORECAST_RECORDED
        }
    )
    bundled_run_ids = sorted({b.manifest.run_id for b in bundles.bundles})
    events = [*legacy.events, *releases.events, *schedule.events]
    receipts = {
        "legacy": dict(legacy.receipts),
        "releases": dict(releases.receipts),
        "schedule": dict(schedule.receipts),
        "preserved_run_ids": preserved_run_ids,
        "bundled_run_ids": bundled_run_ids,
    }
    if label is not None:
        disposition, counts = disposition_result(
            release_rows,
            activation_rows,
            snapshot_label=label,
            bundled=bundled_run_ids,
            preserved_run_ids=preserved_run_ids,
            exported_release_ids=exported_ids,
            pruned_release_ids=pruned_ids,
        )
        events.append(disposition)
        receipts["evidence_disposition"] = counts
    return events, receipts


# ----------------------------------------------------------------------- merge, neon


def _merge(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    if not args.streams:
        raise SystemExit("--streams is required for the merge stage")
    merged = merge_streams(*(EventStreamFile(p).read() for p in args.streams))
    return merged, {"merge": {"streams": [p.name for p in args.streams]}}


def _neon(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
    from cks_picks_cfb.season.archive.inventory import open_readonly_postgres_connection
    from cks_picks_cfb.season.history.adapters.freeze import freeze_events
    from cks_picks_cfb.season.history.adapters.markets import market_events
    from cks_picks_cfb.season.history.adapters.releases import live_release_events

    if not args.forecast_stream:
        raise SystemExit("--forecast-stream (merged forecasts) is required")
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required for the neon stage")
    index_events = EventStreamFile(args.forecast_stream).read()
    index = forecast_index(index_events)
    with open_readonly_postgres_connection(url) as conn:
        assert_neon_identity(conn, "production")
        with conn.cursor() as cur:
            # Live-release forecasts first: markets and freeze resolve against them too.
            live = live_release_events(cur, policy, forecast_ids=index)
            index = forecast_index([*index_events, *live.events])
            markets = market_events(
                cur,
                policy,
                forecast_ids=index,
                export_dir=args.serving_export_dir,
                legacy_dir=args.legacy_dir,
            )
            freeze = freeze_events(cur, policy, forecast_ids=index)
    return [*markets.events, *live.events, *freeze.events], {
        "markets": dict(markets.receipts),
        "live_releases": dict(live.receipts),
        "freeze": dict(freeze.receipts),
    }


_STAGES = {
    "refs": _refs,
    "preview-refs": _preview_refs,
    "lake": _lake,
    "r2": _r2,
    "sources": _sources,
    "merge": _merge,
    "neon": _neon,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scope = os.environ.get(SCOPE_ENV_VAR)
    if scope is not None and scope != STAGE_SCOPE[args.stage]:
        return _fail(f"stage {args.stage} requires scope {STAGE_SCOPE[args.stage]}")
    foreign = foreign_credentials(args.stage, os.environ)
    if foreign:
        return _fail(f"refusing stage {args.stage} with foreign variables: {foreign}")
    policy = HistoryReadPolicy(held=load_deny_set())
    events, receipts = _STAGES[args.stage](args, policy)
    summary: dict[str, Any] = {"stage": args.stage}
    if events is not None:
        name = "merged" if args.stage == "merge" else args.stage
        summary["events"] = EventStreamFile(
            args.out_dir / f"{name}-events.jsonl"
        ).write(events)
    write_receipts(args.out_dir / f"{args.stage}-receipts.json", receipts)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
