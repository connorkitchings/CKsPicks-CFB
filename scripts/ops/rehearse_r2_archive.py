#!/usr/bin/env python3
"""Synthetic Cloudflare R2 immutable archive publication rehearsal CLI (N1b Task 5).

Safety invariants
-----------------
1. Structurally hardcoded to ``mode="rehearsal"``: there is NO flag or code path to target
   the canonical ``archives/season-releases/v1`` namespace.
2. Refuses execution unless ``--confirm-rehearsal`` is explicitly passed.
3. Loads reader and writer credentials strictly from ``CFB_R2_ARCHIVE_READ_*`` and
   ``CFB_R2_ARCHIVE_WRITE_*`` with zero fallback to lake/preview/source R2 variables.
4. Executes ALL mandatory Task 5 checks (no skip flag) and exits non-zero if any
   mandatory check is incomplete or fails.
5. Uses synthetic fixtures exclusively; never touches Neon or real 2026 datasets.
6. Emits sanitized JSON receipts only (IDs, digests, counts, durations — zero secrets).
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
from cks_picks_cfb.season.archive.rehearsal import (
    DEFAULT_MULTIPART_SYNTHETIC_BYTES,
    run_r2_archive_rehearsal,
)


def _default_rehearsal_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%SZ").lower()
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run the complete mandatory synthetic Cloudflare R2 immutable archive rehearsal "
            "under rehearsal/n1b/<rehearsal-id> (structurally incapable of targeting canonical archives)."
        )
    )
    parser.add_argument(
        "--confirm-rehearsal",
        action="store_true",
        help="Required explicit confirmation to perform synthetic rehearsal writes.",
    )
    parser.add_argument(
        "--rehearsal-id",
        default=None,
        help="Unique lowercase slug appended to 'rehearsal/n1b/' (default: UTC timestamp + 8 hex).",
    )
    parser.add_argument(
        "--locked-rehearsal-id",
        default=None,
        help=(
            "Optional slug appended to 'rehearsal-locked/n1b/' to run the Bucket Lock "
            "409 ObjectLockedByBucketPolicy + AbortMultipartUpload experiment."
        ),
    )
    parser.add_argument(
        "--receipt-out",
        type=Path,
        default=None,
        help="Optional path to write the sanitized JSON rehearsal receipt.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.confirm_rehearsal:
        print(
            "Refusing to run R2 archive rehearsal without --confirm-rehearsal.",
            file=sys.stderr,
        )
        return 2

    rehearsal_slug = args.rehearsal_id or _default_rehearsal_id()
    if "/" in rehearsal_slug or ".." in rehearsal_slug:
        print(
            f"Invalid --rehearsal-id {rehearsal_slug!r}: must be a single path slug.",
            file=sys.stderr,
        )
        return 2
    rehearsal_prefix = f"rehearsal/n1b/{rehearsal_slug}"

    # Structurally hardcoded to mode="rehearsal" — canonical namespace is unreachable.
    reader_cfg = R2ArchiveConfig.reader_from_env(
        mode="rehearsal",
        prefix=rehearsal_prefix,
    )
    writer_cfg = R2ArchiveConfig.writer_from_env(
        mode="rehearsal",
        prefix=rehearsal_prefix,
    )
    validate_reader_writer_pair(reader_cfg, writer_cfg)

    locked_reader_cfg: R2ArchiveConfig | None = None
    locked_writer_cfg: R2ArchiveConfig | None = None
    if args.locked_rehearsal_id is not None:
        locked_slug = args.locked_rehearsal_id
        if "/" in locked_slug or ".." in locked_slug:
            print(
                f"Invalid --locked-rehearsal-id {locked_slug!r}: must be a single path slug.",
                file=sys.stderr,
            )
            return 2
        locked_prefix = f"rehearsal-locked/n1b/{locked_slug}"
        locked_reader_cfg = R2ArchiveConfig.reader_from_env(
            mode="rehearsal",
            prefix=locked_prefix,
            allow_locked_rehearsal_prefix=True,
        )
        locked_writer_cfg = R2ArchiveConfig.writer_from_env(
            mode="rehearsal",
            prefix=locked_prefix,
            allow_locked_rehearsal_prefix=True,
        )
        validate_reader_writer_pair(locked_reader_cfg, locked_writer_cfg)

    with tempfile.TemporaryDirectory(prefix="cfb-r2-rehearsal-") as tmp_dir:
        report = run_r2_archive_rehearsal(
            reader_config=reader_cfg,
            writer_config=writer_cfg,
            work_dir=Path(tmp_dir),
            multipart_payload_bytes=DEFAULT_MULTIPART_SYNTHETIC_BYTES,
            locked_reader_config=locked_reader_cfg,
            locked_writer_config=locked_writer_cfg,
        )

    serialized = json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
    if args.receipt_out is not None:
        args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
        args.receipt_out.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0 if (report.overall_passed and report.mandatory_checks_complete) else 1


if __name__ == "__main__":
    raise SystemExit(main())
