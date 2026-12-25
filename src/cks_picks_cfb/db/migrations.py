"""Checksummed, append-only Postgres migration runner."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATION_RE = re.compile(r"^(?P<version>\d{4})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """Raised for invalid, changed, or failed migrations."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    checksum: str
    sql: str


def discover_migrations(directory: Path) -> list[Migration]:
    migrations: list[Migration] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_RE.match(path.name)
        if not match:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        version = match.group("version")
        if version in seen:
            raise MigrationError(f"Duplicate migration version: {version}")
        seen.add(version)
        sql = path.read_text(encoding="utf-8")
        migrations.append(
            Migration(
                version=version,
                name=path.name,
                checksum=hashlib.sha256(sql.encode("utf-8")).hexdigest(),
                sql=sql,
            )
        )
    return migrations


CREATE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
)
"""


def apply_migrations(
    conn_url: str,
    directory: Path,
    *,
    preview_history_only: bool = False,
    production_history_only: bool = False,
    expected_active_release: str | None = None,
) -> list[str]:
    """Apply migrations or bootstrap an empty database from the current snapshot.

    ``contracts/schema.sql`` is a reconstructed snapshot for new databases;
    ``contracts/migrations`` remains the append-only upgrade history for existing
    databases.  Both paths record checksums in ``schema_migrations``.
    """
    applied: list[str] = []
    migrations = discover_migrations(directory)
    if production_history_only:
        # Imported here: the guard module imports this one.
        from cks_picks_cfb.db import production_history

        if preview_history_only or not expected_active_release:
            raise MigrationError(
                "Production history requires the expected active release only"
            )
        production_history.check_production_url(conn_url, os.environ)
        return production_history.apply_production_history(
            conn_url, migrations, expected_active_release
        )
    if preview_history_only:
        from cks_picks_cfb.db import production_history

        production_history.check_preview_url(conn_url, os.environ)
    with psycopg.connect(conn_url) as conn:
        with conn.cursor() as cur:
            if preview_history_only:
                cur.execute(
                    "SELECT session_user, current_user, to_regclass('public.games'), to_regclass('public.schema_migrations')"
                )
                user, role, games, history = cur.fetchone()
                if (
                    user != "cks_preview_migrator"
                    or role != user
                    or not games
                    or not history
                ):
                    raise MigrationError("Refusing non-Preview or uninitialized target")
                cur.execute(
                    "LOCK TABLE public.schema_migrations IN SHARE ROW EXCLUSIVE MODE"
                )
                cur.execute("SELECT version, checksum FROM public.schema_migrations")
                installed = dict(cur.fetchall())
                expected = {m.version: m.checksum for m in migrations}
                if (
                    set(expected) - set(installed) != {"0031"}
                    or set(installed) - set(expected) - {"0000"}
                    or any(
                        installed.get(v) != checksum
                        for v, checksum in expected.items()
                        if v != "0031"
                    )
                ):
                    raise MigrationError(
                        "Preview migration history differs from reviewed state"
                    )
                # The Preview owner can provision only this schema, without granting
                # database-wide CREATE to the migrator. Reject any prior contents.
                cur.execute("""
                    SELECT pg_get_userbyid(n.nspowner) = current_user,
                           NOT EXISTS (
                               SELECT 1 FROM pg_depend d
                               WHERE d.refclassid = 'pg_namespace'::regclass
                                 AND d.refobjid = n.oid
                           )
                    FROM pg_namespace n WHERE n.nspname = 'history'
                """)
                schema = cur.fetchone()
                if schema is not None and schema != (True, True):
                    raise MigrationError(
                        "Existing history schema is not empty and migrator-owned"
                    )
                if schema is None:
                    cur.execute(
                        "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
                    )
                    if not cur.fetchone()[0]:
                        raise MigrationError(
                            "Preview requires an empty migrator-owned history schema"
                        )
            else:
                cur.execute(CREATE_HISTORY_SQL)
            cur.execute("SELECT to_regclass('public.games')")
            is_empty = cur.fetchone()[0] is None
            if is_empty:
                snapshot = directory.parent / "schema.sql"
                if not snapshot.is_file():
                    raise MigrationError(f"Schema snapshot not found: {snapshot}")
                snapshot_sql = snapshot.read_text(encoding="utf-8")
                snapshot_checksum = hashlib.sha256(
                    snapshot_sql.encode("utf-8")
                ).hexdigest()
                cur.execute(snapshot_sql)
                cur.execute(
                    "INSERT INTO schema_migrations (version, name, checksum) "
                    "VALUES (%s, %s, %s) ON CONFLICT (version) DO NOTHING",
                    ("0000", "schema_snapshot", snapshot_checksum),
                )
            cur.execute("SELECT version, checksum FROM schema_migrations")
            existing = dict(cur.fetchall())
            for migration in migrations:
                if migration.version in existing:
                    if existing[migration.version] != migration.checksum:
                        raise MigrationError(
                            f"Applied migration {migration.name} checksum changed"
                        )
                    continue
                sql_text = migration.sql
                if preview_history_only and schema is not None:
                    # PostgreSQL checks database CREATE even for IF NOT EXISTS.
                    # The owner has already satisfied this one DDL statement.
                    statement = "CREATE SCHEMA IF NOT EXISTS history;"
                    if (
                        migration.name != "0031_history_schema.sql"
                        or sql_text.count(statement) != 1
                    ):
                        raise MigrationError("Unexpected history schema declaration")
                    sql_text = sql_text.replace(statement, "", 1)
                cur.execute(sql_text)
                cur.execute(
                    "INSERT INTO schema_migrations (version, name, checksum) "
                    "VALUES (%s, %s, %s)",
                    (migration.version, migration.name, migration.checksum),
                )
                applied.append(migration.version)
        conn.commit()
    return applied
