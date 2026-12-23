#!/usr/bin/env python3
"""Outcome-blind preservation of legacy Production Neon forecasts (SEPARATELY GATED).

Neon credentials and R2 credentials never share a process:

``--discover`` and ``--export OUT_DIR`` read ``DATABASE_URL`` (Production, env only) with
a read-only connection after ``assert_neon_identity``. Run under
``scripts/ops/run_scoped.py --scope legacy-forecast-read``. They refuse to start if any
``CFB_R2_*`` variable is present.

``--snapshot-diff A.json B.json OUT.json`` is offline (no credentials; exit 1 when an
object was removed or changed). ``--restore EXPORT_ID OUT_DIR`` and ``--bucket-snapshot
OUT.json --snapshot-label LABEL`` are R2 reader modes (``--scope archive-read``).

``--preflight-write EXPORT_DIR`` (offline), ``--write EXPORT_DIR`` (R2 writer + reader
credentials, ``--scope archive-write``) and ``--verify EXPORT_DIR`` (R2 reader, ``--scope
archive-read``) never read ``DATABASE_URL`` and refuse to start if it is set.

Output is counts, digests and key paths only: no row values, URLs or secrets. See
``cks_picks_cfb.season.archive.legacy_forecasts``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
from cks_picks_cfb.season.archive.inventory import (
    assert_sanitized_inventory_json,
    open_readonly_postgres_connection,
)
from cks_picks_cfb.season.archive.legacy_forecasts import (
    LegacyForecastReader,
    diff_bucket_snapshots,
    discover,
    export_forecasts,
    load_classification,
    preflight_legacy_forecasts,
    preserve_legacy_forecasts,
    restore_legacy_forecasts_from_r2,
    snapshot_archive_bucket,
    verify_legacy_forecasts_readback,
)
from cks_picks_cfb.season.archive.r2_store import (
    GAME_HISTORY_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)

_MODE = "game_history"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Outcome-blind export and create-only preservation of legacy forecasts "
            f"under {GAME_HISTORY_ARCHIVE_PREFIX}."
        )
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--discover", action="store_true", help="Read-only Neon survey.")
    modes.add_argument(
        "--export", type=Path, metavar="OUT_DIR", help="Export from Neon."
    )
    modes.add_argument("--preflight-write", type=Path, metavar="EXPORT_DIR")
    modes.add_argument("--write", type=Path, metavar="EXPORT_DIR")
    modes.add_argument("--verify", type=Path, metavar="EXPORT_DIR")
    modes.add_argument("--restore", nargs=2, metavar=("EXPORT_ID", "OUT_DIR"))
    modes.add_argument("--bucket-snapshot", type=Path, metavar="OUT_JSON")
    modes.add_argument(
        "--snapshot-diff", nargs=3, metavar=("A_JSON", "B_JSON", "OUT_JSON")
    )
    parser.add_argument("--snapshot-label", default=None)
    parser.add_argument(
        "--report-out", type=Path, default=None, help="Also write JSON here."
    )
    parser.add_argument(
        "--classification",
        type=Path,
        default=None,
        help='Optional JSON {"<season>/<game_id>": "fbs_fbs"|"fbs_fcs"|...}.',
    )
    return parser


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


@contextlib.contextmanager
def _open_neon() -> Iterator[LegacyForecastReader]:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required for Neon-reading modes")
    with open_readonly_postgres_connection(url) as conn:
        assert_neon_identity(conn, "production")
        yield LegacyForecastReader(conn)


def _emit(
    doc: dict[str, Any], path: Path | None, forbidden: list[str], *, echo: bool = True
) -> None:
    serialized = json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n"
    assert_sanitized_inventory_json(serialized, forbidden_secrets=forbidden)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(serialized, encoding="utf-8")
    if echo:
        print(serialized, end="")


def _neon_mode(args: argparse.Namespace) -> int:
    r2_vars = sorted(k for k in os.environ if k.startswith("CFB_R2_"))
    if r2_vars:
        return _fail(f"refusing Neon access with R2 variables present: {r2_vars}")
    classification = (
        load_classification(args.classification) if args.classification else None
    )
    with _open_neon() as reader:
        if args.discover:
            report = discover(reader, classification=classification)
            _emit(report, args.report_out, [])
            return 1 if report["stops"] else 0
        summary = export_forecasts(reader, args.export, classification=classification)
    summary.pop(
        "receipt", None
    )  # timestamps and snapshot id stay in receipt.local.json
    _emit({"mode": "export", **summary}, args.report_out, [])
    return 0


def _snapshot_diff_mode(args: argparse.Namespace) -> int:
    a, b, out = (Path(p) for p in args.snapshot_diff)
    diff = diff_bucket_snapshots(
        json.loads(a.read_text(encoding="utf-8")),
        json.loads(b.read_text(encoding="utf-8")),
    )
    _emit({"mode": "snapshot_diff", **diff}, out, [])
    return 0 if diff["clean"] else 1


def _reader_mode(args: argparse.Namespace) -> int:
    """R2 reader modes that need no local export: ``--restore`` and ``--bucket-snapshot``."""
    if os.environ.get("DATABASE_URL") or os.environ.get("PREVIEW_DATABASE_URL"):
        return _fail(
            "refusing R2 access with a database URL present in the environment"
        )
    if args.bucket_snapshot and not args.snapshot_label:
        return _fail("--bucket-snapshot requires --snapshot-label")
    reader_cfg = R2ArchiveConfig.reader_from_env(mode=_MODE)
    forbidden = [
        reader_cfg.access_key_id,
        reader_cfg.secret_access_key,
        reader_cfg.account_id,
    ]
    with R2ArchiveStoreReader(reader_cfg) as reader:
        if args.restore:
            export_id, out_dir = args.restore
            summary = restore_legacy_forecasts_from_r2(export_id, reader, Path(out_dir))
            _emit({"mode": "restore", **summary}, args.report_out, forbidden)
            return 0
        snapshot = snapshot_archive_bucket(reader, args.snapshot_label)
    _emit(snapshot, args.bucket_snapshot, forbidden, echo=False)
    print(
        json.dumps(
            {"mode": "bucket_snapshot"}
            | {k: v for k, v in snapshot.items() if k != "objects"},
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _r2_mode(args: argparse.Namespace) -> int:
    if os.environ.get("DATABASE_URL") or os.environ.get("PREVIEW_DATABASE_URL"):
        return _fail(
            "refusing R2 access with a database URL present in the environment"
        )
    export_dir = args.preflight_write or args.write or args.verify
    plan = preflight_legacy_forecasts(export_dir)
    summary: dict[str, Any] = {
        "export_id": plan.export_id,
        "blob_count": len(plan.files),
        "total_bytes": sum(f.size_bytes for f in plan.files),
        "planned_keys": list(plan.planned_keys()),
    }
    if args.preflight_write:
        _emit({"mode": "preflight_write", **summary}, args.report_out, [])
        return 0
    reader_cfg = R2ArchiveConfig.reader_from_env(mode=_MODE)
    forbidden = [
        reader_cfg.access_key_id,
        reader_cfg.secret_access_key,
        reader_cfg.account_id,
    ]
    if args.verify:
        with R2ArchiveStoreReader(reader_cfg) as reader:
            summary["readback"] = verify_legacy_forecasts_readback(plan, reader)
        _emit({"mode": "verify", **summary}, args.report_out, forbidden)
        return 0
    writer_cfg = R2ArchiveConfig.writer_from_env(mode=_MODE)
    validate_reader_writer_pair(reader_cfg, writer_cfg)
    forbidden += [writer_cfg.access_key_id, writer_cfg.secret_access_key]
    with (
        R2ArchiveStoreWriter(writer_cfg) as writer,
        R2ArchiveStoreReader(reader_cfg) as reader,
    ):
        summary["preserve"] = preserve_legacy_forecasts(plan, writer, reader).to_dict()
        summary["readback"] = verify_legacy_forecasts_readback(plan, reader)
    _emit({"mode": "write", **summary}, args.report_out, forbidden)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.discover or args.export:
        return _neon_mode(args)
    if args.snapshot_diff:
        return _snapshot_diff_mode(args)
    if args.restore or args.bucket_snapshot:
        return _reader_mode(args)
    return _r2_mode(args)


if __name__ == "__main__":
    raise SystemExit(main())
