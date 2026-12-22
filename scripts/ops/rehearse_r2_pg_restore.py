#!/usr/bin/env python3
"""Synthetic R2-to-disposable-PostgreSQL restoration rehearsal CLI (N1c Task 5).

Safety invariants
-----------------
1. Structurally hardcoded to ``mode="rehearsal"`` (``rehearsal/n1b/<slug>`` read-only or
   ``rehearsal/n1c/<slug>`` read/write): there is NO flag or code path to target
   ``archives/season-releases/v1``.
2. Structurally hardcoded to local, air-gapped, socket-only ``DisposablePgCluster``:
   there is NO ``--database-url`` flag and ZERO Neon or TCP database connectivity.
3. Scenario A (``--verify-existing-n1b-prefix``) loads ONLY ``CFB_R2_ARCHIVE_READ_*``
   and performs ZERO R2 writes.
4. Scenario B (``--confirm-rehearsal``) requires explicit confirmation and loads separate
   ``CFB_R2_ARCHIVE_READ_*`` and ``CFB_R2_ARCHIVE_WRITE_*`` credentials validated via
   ``validate_reader_writer_pair()``.
5. Emits sanitized JSON receipts only (IDs, digests, counts, durations — zero secrets,
   zero local filesystem paths).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.r2_store import (
    R2ArchiveConfig,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.restore import (
    run_r2_pg_restore_rehearsal,
)

DEFAULT_N1B_RECEIPT_PATH = Path(
    "session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json"
)


def _default_rehearsal_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%SZ").lower()
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run synthetic R2-to-disposable-PostgreSQL restoration rehearsal (N1c). "
            "Structurally incapable of targeting canonical archives or external databases."
        )
    )
    parser.add_argument(
        "--verify-existing-n1b-prefix",
        default=None,
        help=(
            "Scenario A (read-only on R2): restore live N1b bundles from an existing "
            "'rehearsal/n1b/<slug>' prefix using CFB_R2_ARCHIVE_READ_* only."
        ),
    )
    parser.add_argument(
        "--n1b-receipt",
        type=Path,
        default=DEFAULT_N1B_RECEIPT_PATH,
        help="Path to the N1b live rehearsal JSON receipt anchoring Scenario A.",
    )
    parser.add_argument(
        "--confirm-rehearsal",
        action="store_true",
        help=(
            "Scenario B: explicit confirmation to publish and restore the full 8-shape "
            "multi-era synthetic matrix under 'rehearsal/n1c/<rehearsal-id>'."
        ),
    )
    parser.add_argument(
        "--rehearsal-id",
        default=None,
        help="Unique lowercase slug appended to 'rehearsal/n1c/' (default: UTC timestamp + 8 hex).",
    )
    parser.add_argument(
        "--pg-bin-dir",
        type=Path,
        default=None,
        help="Optional explicit directory containing local initdb, pg_ctl, and postgres binaries.",
    )
    parser.add_argument(
        "--receipt-out",
        type=Path,
        default=None,
        help="Optional path to write the sanitized JSON restoration rehearsal receipt.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.verify_existing_n1b_prefix and not args.confirm_rehearsal:
        print(
            "Select at least one rehearsal mode: --verify-existing-n1b-prefix (Scenario A, "
            "read-only on R2) and/or --confirm-rehearsal (Scenario B, rehearsal/n1c/<slug>).",
            file=sys.stderr,
        )
        return 2

    n1b_reader_cfg: R2ArchiveConfig | None = None
    n1b_receipt_doc: dict | None = None
    if args.verify_existing_n1b_prefix:
        prefix = str(args.verify_existing_n1b_prefix).strip()
        if not prefix.startswith("rehearsal/n1b/") or ".." in prefix:
            print(
                f"Invalid --verify-existing-n1b-prefix {prefix!r}: must start with 'rehearsal/n1b/'.",
                file=sys.stderr,
            )
            return 2
        if not args.n1b_receipt.is_file():
            print(
                f"N1b receipt file not found for Scenario A: {args.n1b_receipt}",
                file=sys.stderr,
            )
            return 2
        n1b_receipt_doc = json.loads(args.n1b_receipt.read_text(encoding="utf-8"))
        # Strictly read-only on R2: writer credentials are never loaded for Scenario A.
        n1b_reader_cfg = R2ArchiveConfig.reader_from_env(
            mode="rehearsal",
            prefix=prefix,
        )

    n1c_reader_cfg: R2ArchiveConfig | None = None
    n1c_writer_cfg: R2ArchiveConfig | None = None
    if args.confirm_rehearsal:
        if args.rehearsal_id is not None and not args.rehearsal_id.strip():
            print(
                "Invalid --rehearsal-id: must be a non-empty single path slug.",
                file=sys.stderr,
            )
            return 2
        rehearsal_slug = (
            args.rehearsal_id.strip()
            if args.rehearsal_id is not None
            else _default_rehearsal_id()
        )
        if "/" in rehearsal_slug or ".." in rehearsal_slug or " " in rehearsal_slug:
            print(
                f"Invalid --rehearsal-id {rehearsal_slug!r}: must be a single path slug.",
                file=sys.stderr,
            )
            return 2
        n1c_prefix = f"rehearsal/n1c/{rehearsal_slug}"
        n1c_reader_cfg = R2ArchiveConfig.reader_from_env(
            mode="rehearsal",
            prefix=n1c_prefix,
        )
        n1c_writer_cfg = R2ArchiveConfig.writer_from_env(
            mode="rehearsal",
            prefix=n1c_prefix,
        )
        validate_reader_writer_pair(n1c_reader_cfg, n1c_writer_cfg)

    with tempfile.TemporaryDirectory(prefix="cfb-r2-pg-rehearsal-") as tmp_dir:
        receipt = run_r2_pg_restore_rehearsal(
            work_dir=Path(tmp_dir),
            n1b_reader_config=n1b_reader_cfg,
            n1b_receipt=n1b_receipt_doc,
            n1c_reader_config=n1c_reader_cfg,
            n1c_writer_config=n1c_writer_cfg,
            pg_bin_dir=args.pg_bin_dir,
        )

    serialized = json.dumps(receipt.to_dict(), indent=2, sort_keys=True) + "\n"
    if args.receipt_out is not None:
        args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
        args.receipt_out.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0 if (receipt.overall_passed and receipt.mandatory_checks_complete) else 1


if __name__ == "__main__":
    raise SystemExit(main())
