#!/usr/bin/env python3
"""Read-only historical 2026 season-release inventory CLI (N1d Phase 1).

Safety invariants
-----------------
1. Strictly read-only across Neon, Cloudflare R2, and local disk: ZERO writes to any
   database, object bucket, or prepared artifact directory.
2. Live Neon connections enforce server-side ``default_transaction_read_only=on`` and
   verify ``season_release._server_read_only(cur)`` before issuing any query.
3. Live R2 inspection uses ONLY ``CFB_R2_ARCHIVE_READ_*`` (never loads writer tokens).
4. Emits sanitized JSON reports only (repo-relative/logical locators; zero secrets,
   zero ``/Users/...`` or ``/Volumes/...`` paths, zero database URLs).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.inventory import (
    assert_sanitized_inventory_json,
    build_2026_release_inventory,
    collect_local_prepared_inventory,
    collect_neon_release_inventory,
    collect_prune_export_inventory,
    collect_r2_archive_inventory,
    open_readonly_postgres_connection,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    create_hermetic_r2_client,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Collect a strictly read-only inventory of 2026 season releases across "
            "live Neon, prior prune exports, local prepared directories, and R2 archive."
        )
    )
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Repository root containing artifacts/season/2026, session_logs/, and .git.",
    )
    parser.add_argument(
        "--prepared-root",
        action="append",
        default=[],
        help=(
            "Optional labeled search root 'label=path' for prepared directories "
            "(default: repo_artifacts=<repo_root>/artifacts/season/<season>)."
        ),
    )
    parser.add_argument(
        "--preview-url-env",
        default=None,
        help="Env var name holding Preview Neon read-only/pipeline URL (e.g. PREVIEW_DATABASE_URL).",
    )
    parser.add_argument(
        "--production-url-env",
        default=None,
        help="Env var name holding Production Neon pipeline URL (e.g. DATABASE_URL).",
    )
    parser.add_argument(
        "--verify-live-readback",
        action="store_true",
        help="Run full server-enforced read-only verify_release_readback() on every retained Neon release.",
    )
    parser.add_argument(
        "--include-r2",
        action="store_true",
        help="Inspect canonical R2 archive namespace via strictly read-only CFB_R2_ARCHIVE_READ_*.",
    )
    parser.add_argument(
        "--measure-compression",
        action="store_true",
        help="Measure exact streaming gzip sizes (compresslevel=6, mtime=0) for valid local prepared runs.",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=None,
        help="Optional path to write the sanitized JSON inventory report.",
    )
    return parser


def _parse_labeled_roots(
    raw_items: list[str], *, repo_root: Path, season: int
) -> list[tuple[str, Path]]:
    if not raw_items:
        return [("repo_artifacts", repo_root / "artifacts" / "season" / str(season))]
    roots: list[tuple[str, Path]] = []
    for item in raw_items:
        if "=" not in item:
            raise ValueError(f"--prepared-root must be 'label=path', got {item!r}")
        label, path_str = item.split("=", 1)
        label = label.strip()
        if not label:
            raise ValueError(f"--prepared-root label cannot be empty: {item!r}")
        roots.append((label, Path(path_str)))
    return roots


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()

    try:
        search_roots = _parse_labeled_roots(
            args.prepared_root, repo_root=repo_root, season=args.season
        )
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 2

    neon_inventories = {}
    forbidden_secrets: list[str] = []

    for env_name, env_var in (
        ("preview", args.preview_url_env),
        ("production", args.production_url_env),
    ):
        if not env_var:
            continue
        url = os.environ.get(env_var, "").strip()
        if not url:
            print(
                f"Missing PostgreSQL URL in environment variable {env_var!r} for {env_name}.",
                file=sys.stderr,
            )
            return 2
        forbidden_secrets.append(url)
        with open_readonly_postgres_connection(url) as conn:
            neon_inventories[env_name] = collect_neon_release_inventory(
                conn,
                environment=env_name,
                season=args.season,
                verify_live_readback=args.verify_live_readback,
            )

    prune_exports = collect_prune_export_inventory(repo_root, season=args.season)
    local_candidates = collect_local_prepared_inventory(
        search_roots,
        repo_root=repo_root,
        season=args.season,
        measure_compression=args.measure_compression,
    )

    r2_archive: dict[str, Any] = {"inspected": False}
    if args.include_r2:
        cfg = R2ArchiveConfig.reader_from_env(
            mode="canonical",
            prefix=CANONICAL_ARCHIVE_PREFIX,
        )
        forbidden_secrets.extend(
            [cfg.access_key_id, cfg.secret_access_key, cfg.account_id]
        )
        with R2ArchiveStoreReader(cfg, client=create_hermetic_r2_client(cfg)) as reader:
            r2_archive = {
                "inspected": True,
                **collect_r2_archive_inventory(reader),
            }

    report = build_2026_release_inventory(
        neon_inventories=neon_inventories,
        prune_exports=prune_exports,
        local_candidates=local_candidates,
        r2_archive=r2_archive,
        season=args.season,
    )
    serialized = json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
    assert_sanitized_inventory_json(serialized, forbidden_secrets=forbidden_secrets)

    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
