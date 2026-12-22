#!/usr/bin/env python3
"""Inventory-pinned canonical Cloudflare R2 backfill CLI (N1d Phase 3 — SEPARATELY GATED).

Safety invariants
-----------------
1. Requires an owner-reviewed Phase 1 inventory report pinned by ``--inventory-sha256``.
2. Refuses any write unless ``--confirm-canonical-backfill`` is explicitly passed;
   ``--dry-run`` opens ONLY read-only ``CFB_R2_ARCHIVE_READ_*`` credentials.
3. Structurally refuses any non-eligible release class (zero fabrication).
4. Enforces distinct ``CFB_R2_ARCHIVE_READ_*`` and ``CFB_R2_ARCHIVE_WRITE_*`` credentials
   via ``validate_reader_writer_pair()`` when writing, and proves independent read-only
   R2 verification + air-gapped disposable PostgreSQL restoration equivalence.
5. Emits sanitized JSON receipts only (zero secrets, zero local filesystem paths).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.backfill import (
    load_and_verify_pinned_inventory,
    run_canonical_backfill,
)
from cks_picks_cfb.season.archive.inventory import (
    assert_sanitized_inventory_json,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    validate_reader_writer_pair,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Idempotently backfill owner-approved eligible 2026 prepared releases into "
            "canonical archives/season-releases/v1 with independent verification and "
            "disposable PostgreSQL readback equivalence (N1d Phase 3)."
        )
    )
    parser.add_argument(
        "--inventory-report",
        type=Path,
        required=True,
        help="Path to the Phase 1 season_2026_inventory_v1 JSON report.",
    )
    parser.add_argument(
        "--inventory-sha256",
        required=True,
        help="Expected SHA-256 hex digest of --inventory-report.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Repository root containing artifacts/season/2026 and .git.",
    )
    parser.add_argument(
        "--prepared-root",
        action="append",
        default=[],
        help="Optional labeled root 'label=path' matching inventory locators.",
    )
    parser.add_argument(
        "--run-id",
        action="append",
        default=None,
        help="Optional subset of eligible run_ids to backfill (repeatable).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate local bundles and inspect canonical R2 state without writing.",
    )
    parser.add_argument(
        "--confirm-canonical-backfill",
        action="store_true",
        help="Required explicit confirmation to publish canonical objects into archives/season-releases/v1.",
    )
    parser.add_argument(
        "--pg-bin-dir",
        type=Path,
        default=None,
        help="Optional directory containing local initdb, pg_ctl, and postgres binaries.",
    )
    parser.add_argument(
        "--receipt-out",
        type=Path,
        default=None,
        help="Optional path to write the sanitized JSON canonical backfill receipt.",
    )
    return parser


def _parse_root_map(raw_items: list[str], *, repo_root: Path) -> dict[str, Path]:
    if not raw_items:
        return {"repo_artifacts": repo_root / "artifacts" / "season" / "2026"}
    out: dict[str, Path] = {}
    for item in raw_items:
        if "=" not in item:
            raise ValueError(f"--prepared-root must be 'label=path', got {item!r}")
        label, path_str = item.split("=", 1)
        label = label.strip()
        if not label:
            raise ValueError(f"--prepared-root label cannot be empty: {item!r}")
        out[label] = Path(path_str)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.dry_run and not args.confirm_canonical_backfill:
        print(
            "Refusing canonical R2 backfill without --confirm-canonical-backfill "
            "(or pass --dry-run for read-only validation).",
            file=sys.stderr,
        )
        return 2
    if args.dry_run and args.confirm_canonical_backfill:
        print(
            "Pass either --dry-run or --confirm-canonical-backfill, not both.",
            file=sys.stderr,
        )
        return 2

    repo_root = args.repo_root.resolve()
    try:
        root_map = _parse_root_map(args.prepared_root, repo_root=repo_root)
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 2

    inventory_doc = load_and_verify_pinned_inventory(
        args.inventory_report, expected_sha256=args.inventory_sha256
    )

    reader_cfg = R2ArchiveConfig.reader_from_env(
        mode="canonical",
        prefix=CANONICAL_ARCHIVE_PREFIX,
    )
    forbidden_secrets = [
        reader_cfg.access_key_id,
        reader_cfg.secret_access_key,
        reader_cfg.account_id,
    ]
    writer_cfg: R2ArchiveConfig | None = None
    if not args.dry_run:
        writer_cfg = R2ArchiveConfig.writer_from_env(
            mode="canonical",
            prefix=CANONICAL_ARCHIVE_PREFIX,
        )
        validate_reader_writer_pair(reader_cfg, writer_cfg)
        forbidden_secrets.extend(
            [writer_cfg.access_key_id, writer_cfg.secret_access_key]
        )

    # Map live Neon readback digests recorded in the pinned Phase 1 inventory
    live_neon_map: dict[str, str] = {}
    for branch in inventory_doc.get("neon_branches", {}).values():
        if isinstance(branch, dict):
            for rel in branch.get("releases", []):
                if (
                    isinstance(rel, dict)
                    and rel.get("live_readback_verified") is True
                    and isinstance(rel.get("live_readback_sha256"), str)
                ):
                    live_neon_map[str(rel["release_id"])] = str(
                        rel["live_readback_sha256"]
                    )

    receipt = run_canonical_backfill(
        inventory_doc=inventory_doc,
        inventory_sha256=args.inventory_sha256,
        root_map=root_map,
        repo_root=repo_root,
        reader_config=reader_cfg,
        writer_config=writer_cfg,
        run_ids=args.run_id,
        dry_run=args.dry_run,
        verify_disposable_pg=not args.dry_run,
        live_neon_readback_by_release=live_neon_map or None,
        pg_bin_dir=args.pg_bin_dir,
    )

    serialized = json.dumps(receipt.to_dict(), indent=2, sort_keys=True) + "\n"
    assert_sanitized_inventory_json(serialized, forbidden_secrets=forbidden_secrets)

    if args.receipt_out is not None:
        args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
        args.receipt_out.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0 if receipt.overall_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
