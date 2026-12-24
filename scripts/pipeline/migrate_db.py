#!/usr/bin/env python3
"""Apply the append-only SQL migration history to a configured Neon branch."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from cks_picks_cfb.db.migrations import apply_migrations
from cks_picks_cfb.ops.credential_scope import enforce_credential_scope

REPO_MIGRATIONS = Path(__file__).resolve().parents[2] / "contracts/migrations"


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--database-url", help="Explicit URL for the reviewed Neon branch"
    )
    target.add_argument(
        "--database-env",
        choices=("DATABASE_URL", "PREVIEW_DATABASE_URL"),
        help="Explicit environment variable containing the reviewed Neon branch URL",
    )
    parser.add_argument("--migrations", type=Path, default=Path("contracts/migrations"))
    history = parser.add_mutually_exclusive_group()
    history.add_argument("--preview-history-only", action="store_true")
    history.add_argument("--production-history-only", action="store_true")
    parser.add_argument("--expected-active-release")
    args = parser.parse_args()
    database_url = args.database_url or os.getenv(args.database_env)
    if not database_url:
        raise SystemExit("Selected database URL is not set")
    isolated = (
        args.database_env == "DATABASE_URL"
        and os.environ.get("CKS_CREDENTIAL_SCOPE") == "history-read"
        and os.environ.get("PYTHON_DOTENV_DISABLED") == "1"
    )
    if args.expected_active_release and not args.production_history_only:
        parser.error("--expected-active-release needs --production-history-only")
    if args.production_history_only:
        if not isolated:
            parser.error("Production history requires the isolated owner environment")
        if not args.expected_active_release:
            parser.error("--expected-active-release is required")
        if args.migrations.resolve() != REPO_MIGRATIONS:
            parser.error("Production history uses only the repository migrations")
        enforce_credential_scope()
        applied = apply_migrations(
            database_url,
            args.migrations,
            production_history_only=True,
            expected_active_release=args.expected_active_release,
        )
    elif args.preview_history_only:
        if not isolated:
            parser.error("Preview history requires the isolated migrator environment")
        applied = apply_migrations(
            database_url, args.migrations, preview_history_only=True
        )
    else:
        applied = apply_migrations(database_url, args.migrations)
    print("Applied migrations: " + (", ".join(applied) if applied else "none"))


if __name__ == "__main__":
    main()
