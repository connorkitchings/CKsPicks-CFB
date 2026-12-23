#!/usr/bin/env python3
"""Step 1.5 Track L adapter dry run: writes event streams and receipts to a directory.

Two stages, two credential families, never one process:

``--stage neon`` (``run_scoped.py --scope history-read``): markets and catalog adapters.
    Needs ``DATABASE_URL``; refuses to start if any ``CFB_R2_*`` variable is present.
``--stage r2`` (``run_scoped.py --scope archive-read``): legacy, releases and schedule.
    Refuses to start if a database URL is present.

Each stage writes ``<out>/<stage>-events.jsonl`` (deterministic canonical events) and
``<out>/<stage>-receipts.json`` (counts and source times). Merge the streams afterwards
with ``cks_picks_cfb.season.history.adapters.merge_streams``. Nothing is written to R2,
Neon or the ledger.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.coverage_lake import load_deny_set
from cks_picks_cfb.season.history import HistoryReadPolicy
from cks_picks_cfb.season.history.adapters import (
    EventStreamFile,
    forecast_index,
    write_receipts,
)

STAGE_SCOPE = {"neon": "history-read", "r2": "archive-read"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--snapshot-label", help="neon stage: dated catalog label")
    p.add_argument(
        "--forecast-stream", type=Path, help="neon stage: forecasts JSONL for lineage"
    )
    p.add_argument(
        "--bundled-run-ids", type=Path, help="neon stage: JSON list of bundled run ids"
    )
    p.add_argument(
        "--legacy-dir",
        type=Path,
        help="r2 stage: preserved legacy export (default env)",
    )
    p.add_argument("--serving-export-dir", type=Path)
    p.add_argument(
        "--catalog-stream",
        type=Path,
        help="r2 stage: neon catalog JSONL (release info)",
    )
    p.add_argument("--cfp-file", type=Path)
    return p


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _neon(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
    from cks_picks_cfb.season.archive.inventory import open_readonly_postgres_connection
    from cks_picks_cfb.season.history.adapters.catalog import catalog_events
    from cks_picks_cfb.season.history.adapters.markets import market_events

    if not args.snapshot_label:
        raise SystemExit("--snapshot-label is required for the neon stage")
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required for the neon stage")
    index = (
        forecast_index(EventStreamFile(args.forecast_stream).read())
        if args.forecast_stream
        else {}
    )
    bundled = (
        json.loads(args.bundled_run_ids.read_text()) if args.bundled_run_ids else []
    )
    with open_readonly_postgres_connection(url) as conn:
        assert_neon_identity(conn, "production")
        with conn.cursor() as cur:
            markets = market_events(cur, policy, forecast_ids=index)
            catalog = catalog_events(
                cur, policy, snapshot_label=args.snapshot_label, bundled=bundled
            )
    return [*markets.events, *catalog.events], {
        "markets": dict(markets.receipts),
        "catalog": dict(catalog.receipts),
    }


def _export_release_info(export_dir: Path, policy: HistoryReadPolicy) -> dict:
    """Release identities of the pruned releases, from the export's own catalog CSV."""
    import hashlib

    from cks_picks_cfb.season.history.adapters.reads import project_csv
    from cks_picks_cfb.season.history.adapters.releases import (
        release_info_from_catalog_rows,
    )

    pins = {
        f["relative_path"]: f["sha256"]
        for f in json.loads((export_dir / "manifest.json").read_bytes())["files"]
    }
    rows: list[dict] = []
    for env in ("production", "preview"):
        rel = f"{env}/season_releases.csv"
        policy.assert_key_allowed(rel)
        data = (export_dir / rel).read_bytes()
        if pins.get(rel) != hashlib.sha256(data).hexdigest():
            raise SystemExit(f"serving export digest mismatch for {rel}")
        rows.extend(
            project_csv(
                policy,
                "season_releases",
                data,
                ("release_id", "season", "model_manifest_sha256"),
            )
        )
    return release_info_from_catalog_rows(rows)


def _r2(args: argparse.Namespace, policy: HistoryReadPolicy) -> tuple[list, dict]:
    from cks_picks_cfb.season.archive.coverage_sources import list_bundle_ids
    from cks_picks_cfb.season.archive.r2_store import (
        R2ArchiveConfig,
        R2ArchiveStoreReader,
    )
    from cks_picks_cfb.season.history.adapters.bundles import load_identity_bundles
    from cks_picks_cfb.season.history.adapters.legacy import (
        default_export_dir,
        legacy_events,
    )
    from cks_picks_cfb.season.history.adapters.releases import (
        release_events,
        release_info_from_catalog_rows,
    )
    from cks_picks_cfb.season.history.adapters.schedule import schedule_events

    legacy_dir = args.legacy_dir or default_export_dir()
    if legacy_dir is None:
        raise SystemExit("--legacy-dir or CKS_LEGACY_FORECAST_DIR is required")
    info = {}
    if args.catalog_stream:
        for e in EventStreamFile(args.catalog_stream).read():
            if (
                e.event_type == "catalog_snapshot"
                and e.payload["table"] == "season_releases"
            ):
                info = release_info_from_catalog_rows(e.payload["rows"])
    if args.serving_export_dir:
        info = {**_export_release_info(args.serving_export_dir, policy), **info}
    cfp = None
    if args.cfp_file:
        import hashlib

        payload = args.cfp_file.read_bytes()
        cfp = (payload, hashlib.sha256(payload).hexdigest())
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="canonical")
    ) as reader:
        bundles = load_identity_bundles(reader, list_bundle_ids(reader), policy)
    legacy = legacy_events(legacy_dir, policy)
    releases = release_events(
        bundles, policy, serving_export_dir=args.serving_export_dir, release_info=info
    )
    schedule = schedule_events(bundles, cfp=cfp)
    return [*legacy.events, *releases.events, *schedule.events], {
        "legacy": dict(legacy.receipts),
        "releases": dict(releases.receipts),
        "schedule": dict(schedule.receipts),
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scope = os.environ.get(SCOPE_ENV_VAR)
    if scope is not None and scope != STAGE_SCOPE[args.stage]:
        return _fail(f"stage {args.stage} requires scope {STAGE_SCOPE[args.stage]}")
    r2_vars = sorted(k for k in os.environ if k.startswith("CFB_R2_"))
    if args.stage == "neon" and r2_vars:
        return _fail(f"refusing Neon access with R2 variables present: {r2_vars}")
    if args.stage == "r2" and (
        os.environ.get("DATABASE_URL") or os.environ.get("PREVIEW_DATABASE_URL")
    ):
        return _fail("refusing R2 access with a database URL present")
    policy = HistoryReadPolicy(held=load_deny_set())
    events, receipts = (_neon if args.stage == "neon" else _r2)(args, policy)
    count = EventStreamFile(args.out_dir / f"{args.stage}-events.jsonl").write(events)
    write_receipts(args.out_dir / f"{args.stage}-receipts.json", receipts)
    print(json.dumps({"stage": args.stage, "events": count}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
