#!/usr/bin/env python3
"""Preserve the 2026-12-13 Neon prune row exports in R2 (SEPARATELY GATED).

Modes
-----
``--dry-run`` (default): local preflight only (pins, exact file set, digests, row
counts, sensitive scan) plus manifest construction. Opens no R2 client and needs no
credentials.

``--confirm-serving-export-write``: preflight, then sentinel + bucket-lock probe, then
create-only upload of every blob, manifest, and commit marker, then an independent
readback with the separate read-only credentials, and optionally ``--restore-to``.
Requires both ``CFB_R2_ARCHIVE_WRITE_*`` and ``CFB_R2_ARCHIVE_READ_*``.

``--verify-only``: readback with ``CFB_R2_ARCHIVE_READ_*`` only.

Receipts are sanitized JSON: no secrets, no matched text, no absolute local paths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.inventory import (
    assert_sanitized_inventory_json,
)
from cks_picks_cfb.season.archive.r2_store import (
    SERVING_EXPORTS_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.serving_exports import (
    DEFAULT_DISPOSITION_REGISTER,
    DEFAULT_INTEGRITY_REPORT,
    DEFAULT_INTEGRITY_SHA256,
    DEFAULT_INVENTORY_REPORT,
    DEFAULT_INVENTORY_SHA256,
    ServingExportPlan,
    build_serving_export_manifest,
    default_serving_export_spec,
    preflight_serving_export,
    preserve_serving_export,
    restore_serving_export,
    verify_serving_export_readback,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preserve the pinned 2026-12-13 Neon prune row exports under "
            f"{SERVING_EXPORTS_ARCHIVE_PREFIX} (create-only, content-addressed)."
        )
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Local preflight only (default)."
    )
    parser.add_argument(
        "--confirm-serving-export-write",
        action="store_true",
        help="Required explicit confirmation to write objects to R2.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Read back and verify an existing export with read-only credentials.",
    )
    parser.add_argument(
        "--receipt",
        type=Path,
        default=None,
        help="Write the sanitized JSON receipt here.",
    )
    parser.add_argument(
        "--repo-root", type=Path, default=Path.cwd(), help="Repository root."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Export directory (default: <repo-root>/artifacts/season/2026/prune-2026-12-13).",
    )
    parser.add_argument(
        "--inventory-report",
        default=DEFAULT_INVENTORY_REPORT,
        help="Repo-relative inventory report.",
    )
    parser.add_argument("--inventory-sha256", default=DEFAULT_INVENTORY_SHA256)
    parser.add_argument(
        "--integrity-report",
        default=DEFAULT_INTEGRITY_REPORT,
        help="Repo-relative integrity report.",
    )
    parser.add_argument("--integrity-sha256", default=DEFAULT_INTEGRITY_SHA256)
    parser.add_argument(
        "--disposition-register",
        default=DEFAULT_DISPOSITION_REGISTER,
        help="Repo-relative release disposition register.",
    )
    parser.add_argument(
        "--restore-to",
        type=Path,
        default=None,
        help="After a confirmed write, restore the export into this empty directory.",
    )
    return parser


def _plan_summary(plan: ServingExportPlan, manifest: bytes) -> dict[str, Any]:
    csv_files, aux_files = plan.csv_files, plan.aux_files
    return {
        "schema": "serving_row_export_receipt_v1",
        "export_id": plan.spec.export_id,
        "committed_file_count": len(csv_files),
        "baseline_file_count": len(aux_files),
        "unique_blob_count": len(plan.unique_digests),
        "csv_total_bytes": sum(f.size_bytes for f in csv_files),
        "auxiliary_total_bytes": sum(f.size_bytes for f in aux_files),
        "max_file_size_bytes": max((f.size_bytes for f in plan.files), default=0),
        "sensitive_scan": "clean" if plan.scan_clean else "findings",
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "planned_keys": list(plan.planned_keys()),
    }


def _emit(receipt: dict[str, Any], path: Path | None, forbidden: list[str]) -> None:
    serialized = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    assert_sanitized_inventory_json(serialized, forbidden_secrets=forbidden)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(serialized, encoding="utf-8")
    print(serialized, end="")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    selected = [args.dry_run, args.confirm_serving_export_write, args.verify_only]
    if sum(bool(x) for x in selected) > 1:
        print(
            "Pass at most one of --dry-run, --confirm-serving-export-write, --verify-only.",
            file=sys.stderr,
        )
        return 2
    write = bool(args.confirm_serving_export_write)
    verify_only = bool(args.verify_only)
    if args.restore_to is not None and not write:
        print("--restore-to requires --confirm-serving-export-write.", file=sys.stderr)
        return 2

    repo_root = args.repo_root.resolve()
    spec = default_serving_export_spec(
        repo_root,
        source_dir=args.source_dir,
        inventory_sha256=args.inventory_sha256,
        integrity_sha256=args.integrity_sha256,
        inventory_report=args.inventory_report,
        integrity_report=args.integrity_report,
        disposition_register=args.disposition_register,
    )

    if verify_only:
        reader_cfg = R2ArchiveConfig.reader_from_env(mode="serving_exports")
        forbidden = [
            reader_cfg.access_key_id,
            reader_cfg.secret_access_key,
            reader_cfg.account_id,
        ]
        with R2ArchiveStoreReader(reader_cfg) as reader:
            readback = verify_serving_export_readback(spec, reader, repo_root=repo_root)
        _emit(
            {
                "schema": "serving_row_export_receipt_v1",
                "mode": "verify_only",
                "readback": readback,
            },
            args.receipt,
            forbidden,
        )
        return 0

    plan = preflight_serving_export(spec, repo_root)
    manifest = build_serving_export_manifest(plan)
    receipt = _plan_summary(plan, manifest)

    if not write:
        receipt["mode"] = "dry_run"
        _emit(receipt, args.receipt, [])
        return 0

    reader_cfg = R2ArchiveConfig.reader_from_env(mode="serving_exports")
    writer_cfg = R2ArchiveConfig.writer_from_env(mode="serving_exports")
    validate_reader_writer_pair(reader_cfg, writer_cfg)
    forbidden = [
        reader_cfg.access_key_id,
        reader_cfg.secret_access_key,
        reader_cfg.account_id,
        writer_cfg.access_key_id,
        writer_cfg.secret_access_key,
    ]
    with (
        R2ArchiveStoreWriter(writer_cfg) as writer,
        R2ArchiveStoreReader(reader_cfg) as reader,
    ):
        receipt["mode"] = "write"
        receipt["preserve"] = preserve_serving_export(plan, writer, reader).to_dict()
        receipt["readback"] = verify_serving_export_readback(
            spec, reader, repo_root=repo_root
        )
        if args.restore_to is not None:
            receipt["restore"] = restore_serving_export(spec, reader, args.restore_to)
    _emit(receipt, args.receipt, forbidden)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
