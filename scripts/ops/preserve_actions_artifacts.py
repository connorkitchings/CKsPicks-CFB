#!/usr/bin/env python3
"""Preserve raw GitHub Actions artifact ZIPs in R2 (SEPARATELY GATED).

ZIP contents are never opened or scanned: only their bytes are hashed and sized, so the
bucket lock on this prefix must be fixed-term. See the module docstring of
``cks_picks_cfb.season.archive.actions_artifacts``.

Modes
-----
``--dry-run`` (default): local preflight only (exact file set, digests against the API
digests and committed evidence, sensitive scan of ``provenance.json``) plus manifest
construction. Opens no R2 client and needs no credentials.

``--confirm-actions-artifact-write``: preflight, then sentinel + bucket-lock probe, then
create-only upload of every blob, manifest, and commit marker, then an independent
readback with the separate read-only credentials. Requires both
``CFB_R2_ARCHIVE_WRITE_*`` and ``CFB_R2_ARCHIVE_READ_*``.

``--verify-only``: readback with ``CFB_R2_ARCHIVE_READ_*`` only.

``--restore-rehearsal DIR``: restore into an empty directory with read-only credentials
and byte-compare against the manifest.

Receipts are sanitized JSON: no secrets, no absolute local paths.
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

from cks_picks_cfb.season.archive.actions_artifacts import (
    DEFAULT_EVIDENCE,
    ActionsArtifactPlan,
    ActionsArtifactSpec,
    build_actions_artifact_manifest,
    preflight_actions_artifacts,
    preserve_actions_artifacts,
    restore_actions_artifacts,
    verify_actions_artifacts_readback,
)
from cks_picks_cfb.season.archive.inventory import (
    assert_sanitized_inventory_json,
)
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)

_MODE = "actions_artifacts"
_SCHEMA = "actions_artifact_receipt_v1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preserve pinned GitHub Actions artifact ZIPs under "
            f"{ACTIONS_ARTIFACTS_ARCHIVE_PREFIX} (create-only, content-addressed)."
        )
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Local preflight only (default)."
    )
    parser.add_argument(
        "--confirm-actions-artifact-write",
        action="store_true",
        help="Required explicit confirmation to write objects to R2.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Read back and verify an existing export with read-only credentials.",
    )
    parser.add_argument(
        "--restore-rehearsal",
        type=Path,
        default=None,
        metavar="DIR",
        help="Restore the export into this empty directory (read-only credentials).",
    )
    parser.add_argument(
        "--receipt", type=Path, default=None, help="Write the JSON receipt here."
    )
    parser.add_argument(
        "--repo-root", type=Path, default=Path.cwd(), help="Repository root."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        required=True,
        help="Directory holding <artifact_id>.zip files and provenance.json.",
    )
    parser.add_argument(
        "--evidence",
        default=DEFAULT_EVIDENCE,
        help="Repo-relative committed evidence file.",
    )
    return parser


def _plan_summary(plan: ActionsArtifactPlan, manifest: bytes) -> dict[str, Any]:
    return {
        "schema": _SCHEMA,
        "export_id": plan.spec.export_id,
        "file_count": len(plan.files),
        "artifact_zip_count": len(plan.zip_files),
        "unique_blob_count": len(plan.unique_digests),
        "total_bytes": sum(f.size_bytes for f in plan.files),
        "mismatches": 0,  # preflight raises on the first mismatch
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


def _reader_forbidden(cfg: R2ArchiveConfig) -> list[str]:
    return [cfg.access_key_id, cfg.secret_access_key, cfg.account_id]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    selected = [
        args.dry_run,
        args.confirm_actions_artifact_write,
        args.verify_only,
        args.restore_rehearsal is not None,
    ]
    if sum(bool(x) for x in selected) > 1:
        print(
            "Pass at most one of --dry-run, --confirm-actions-artifact-write, "
            "--verify-only, --restore-rehearsal.",
            file=sys.stderr,
        )
        return 2

    repo_root = args.repo_root.resolve()
    spec = ActionsArtifactSpec(source_dir=args.source_dir, evidence=args.evidence)

    if args.verify_only or args.restore_rehearsal is not None:
        reader_cfg = R2ArchiveConfig.reader_from_env(mode=_MODE)
        with R2ArchiveStoreReader(reader_cfg) as reader:
            if args.verify_only:
                receipt: dict[str, Any] = {
                    "schema": _SCHEMA,
                    "mode": "verify_only",
                    "readback": verify_actions_artifacts_readback(
                        spec, reader, repo_root=repo_root
                    ),
                }
            else:
                receipt = {
                    "schema": _SCHEMA,
                    "mode": "restore_rehearsal",
                    "restore": restore_actions_artifacts(
                        spec, reader, args.restore_rehearsal
                    ),
                }
        _emit(receipt, args.receipt, _reader_forbidden(reader_cfg))
        return 0

    plan = preflight_actions_artifacts(spec, repo_root)
    manifest = build_actions_artifact_manifest(plan)
    receipt = _plan_summary(plan, manifest)

    if not args.confirm_actions_artifact_write:
        receipt["mode"] = "dry_run"
        _emit(receipt, args.receipt, [])
        return 0

    reader_cfg = R2ArchiveConfig.reader_from_env(mode=_MODE)
    writer_cfg = R2ArchiveConfig.writer_from_env(mode=_MODE)
    validate_reader_writer_pair(reader_cfg, writer_cfg)
    forbidden = [
        *_reader_forbidden(reader_cfg),
        writer_cfg.access_key_id,
        writer_cfg.secret_access_key,
    ]
    with (
        R2ArchiveStoreWriter(writer_cfg) as writer,
        R2ArchiveStoreReader(reader_cfg) as reader,
    ):
        receipt["mode"] = "write"
        receipt["preserve"] = preserve_actions_artifacts(plan, writer, reader).to_dict()
        receipt["readback"] = verify_actions_artifacts_readback(
            spec, reader, repo_root=repo_root
        )
    _emit(receipt, args.receipt, forbidden)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
