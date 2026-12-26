#!/usr/bin/env python3
"""Apply the append-only SQL migration history to a configured Neon branch."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from cks_picks_cfb.db.disposable import create_disposable_database, drop_database
from cks_picks_cfb.db.migrations import RESTRICTED, MigrationResult, apply_migrations
from cks_picks_cfb.db.production_history import apply_restricted_target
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
    history.add_argument(
        "--restricted",
        choices=sorted(RESTRICTED),
        help="Apply one restricted migration to the --target",
    )
    history.add_argument(
        "--bootstrap-local",
        metavar="NAME",
        help="Create database NAME on a local (socket or loopback) server and"
        " bootstrap it; the database URL names the server",
    )
    parser.add_argument("--target", choices=("preview", "production", "local"))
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
    production = args.production_history_only or args.target == "production"
    if bool(args.restricted) != bool(args.target):
        parser.error("--restricted and --target go together")
    if args.expected_active_release and not production:
        parser.error(
            "--expected-active-release needs --production-history-only"
            " or --target production"
        )
    if production:
        if not isolated:
            parser.error("Production history requires the isolated owner environment")
        if not args.expected_active_release:
            parser.error("--expected-active-release is required")
    elif (args.preview_history_only or args.target == "preview") and not isolated:
        parser.error("Preview history requires the isolated migrator environment")
    if production or args.target == "preview":
        if args.migrations.resolve() != REPO_MIGRATIONS:
            parser.error("Reviewed targets use only the repository migrations")
        enforce_credential_scope()

    if args.restricted:
        applied = apply_restricted_target(
            database_url,
            args.migrations,
            args.restricted,
            args.target,
            expected_active_release=args.expected_active_release,
        )
        print("Applied migrations: " + (", ".join(applied) if applied else "none"))
        return
    if args.bootstrap_local:
        database = create_disposable_database(database_url, name=args.bootstrap_local)
        try:
            result = apply_migrations(
                database.url, args.migrations, bootstrap=database.bootstrap
            )
        except BaseException:
            drop_database(database_url, database.name)
            raise
        print(f"Created database {database.name}")
    elif args.production_history_only:
        result = apply_migrations(
            database_url,
            args.migrations,
            production_history_only=True,
            expected_active_release=args.expected_active_release,
        )
    elif args.preview_history_only:
        result = apply_migrations(
            database_url, args.migrations, preview_history_only=True
        )
    else:
        result = apply_migrations(database_url, args.migrations)
    report(result)


def report(result: MigrationResult) -> None:
    """Print applied and held; fail when an unrestricted migration is stuck."""
    print("Applied migrations: " + (", ".join(result.applied) or "none"))
    if not result.held:
        return
    print("Held migrations: " + ", ".join(result.held))
    blocked = [v for v in result.held if v not in RESTRICTED]
    if blocked:
        raise SystemExit(
            "Unrestricted migrations wait behind a restricted one: "
            + ", ".join(blocked)
        )


if __name__ == "__main__":
    main()
