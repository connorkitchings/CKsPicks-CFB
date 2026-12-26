"""Checksummed, append-only Postgres migration runner."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

#: Migrations that never run implicitly: version -> reviewed sha256. They run only inside a
#: verified disposable bootstrap or through ``production_history.apply_restricted``.
RESTRICTED: dict[str, str] = {
    "0032": "2f9582b4f364acbd75d0ed398325a98c0745a2966512f3d21a8c706a52b86194",
}
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
#: libpq variables that could redirect a connection away from the reviewed target.
_REDIRECTING_ENV = (
    "PGHOST",
    "PGHOSTADDR",
    "PGPORT",
    "PGDATABASE",
    "PGSERVICE",
    "PGSERVICEFILE",
    "PGOPTIONS",
)

MIGRATION_RE = re.compile(r"^(?P<version>\d{4})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """Raised for invalid, changed, or failed migrations."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    checksum: str
    sql: str


@dataclass(frozen=True)
class MigrationResult:
    """What one run did: ``held`` versions are on disk but were deliberately not run."""

    applied: list[str]
    held: list[str]


@dataclass(frozen=True)
class DisposableBootstrap:
    """Proof that the caller created the target database (see ``db/disposable.py``).

    ``token`` must equal the database comment. It is a code argument only: no environment
    variable or ``.env`` value supplies it, and a connection option cannot set it.
    """

    token: str


def require_local_target(conn_url: str, environ: Mapping[str, str]) -> None:
    """Refuse unless the connection can only reach a Unix socket or loopback host."""
    present = [name for name in _REDIRECTING_ENV if name in environ]
    if present:
        raise MigrationError(f"{', '.join(present)} must be unset for a local target")
    try:
        parameters = conninfo_to_dict(conn_url)
    except psycopg.Error:
        raise MigrationError("unreadable database URL") from None
    host = str(parameters.get("host", ""))
    if (
        "hostaddr" in parameters
        or "service" in parameters
        or "," in host
        or not (host.startswith("/") or host in _LOOPBACK_HOSTS)
    ):
        raise MigrationError("target must be an explicit Unix socket or loopback host")


def verify_restricted(directory: Path, migrations: list[Migration]) -> None:
    """Every restricted file, and its copy in ``schema.sql``, is the reviewed one."""
    for migration in migrations:
        if RESTRICTED.get(migration.version, migration.checksum) != migration.checksum:
            raise MigrationError(
                f"{migration.name} differs from the reviewed restricted migration"
            )
    snapshot = directory.parent / "schema.sql"
    if not snapshot.is_file():
        return
    text = snapshot.read_text(encoding="utf-8")
    on_disk = {m.version for m in migrations}
    for version, checksum in RESTRICTED.items():
        begin = f"-- BEGIN restricted migration {version}\n"
        end = f"-- END restricted migration {version}\n"
        if version not in on_disk and begin not in text:
            continue
        start, stop = text.find(begin), text.find(end)
        block = text[start : stop + len(end)] if 0 <= start < stop else ""
        if (
            text.count(begin) != 1
            or hashlib.sha256(block.encode("utf-8")).hexdigest() != checksum
        ):
            raise MigrationError(
                f"schema.sql does not carry the reviewed restricted migration {version}"
            )


def _require_disposable(
    cursor: psycopg.Cursor, conn_url: str, bootstrap: DisposableBootstrap | None
) -> None:
    refusal = "Refusing to bootstrap an unverified empty database"
    if bootstrap is None or len(bootstrap.token) < 32:
        raise MigrationError(f"{refusal}: no disposable bootstrap context")
    require_local_target(conn_url, os.environ)
    cursor.execute(
        "SELECT pg_catalog.shobj_description(oid, 'pg_database')"
        " FROM pg_database WHERE datname = current_database()"
    )
    if cursor.fetchone()[0] != bootstrap.token:
        raise MigrationError(f"{refusal}: database comment does not match the context")


def _is_empty_database(cursor: psycopg.Cursor) -> bool:
    """True for an empty database, False for an initialized one; refuse anything between."""
    cursor.execute(
        "SELECT to_regclass('public.games') IS NOT NULL,"
        " to_regclass('public.schema_migrations') IS NOT NULL,"
        " to_regnamespace('history') IS NOT NULL"
    )
    games, ledger, history = cursor.fetchone()
    rows = False
    if ledger:
        cursor.execute("SELECT EXISTS (SELECT 1 FROM public.schema_migrations)")
        rows = cursor.fetchone()[0]
    if not (games or rows or history):
        return True
    if not (games and rows):
        raise MigrationError(
            "Refusing a partial database: public.games, schema_migrations rows and"
            " the history schema disagree"
        )
    return False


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
    bootstrap: DisposableBootstrap | None = None,
) -> MigrationResult:
    """Apply migrations or bootstrap an empty database from the current snapshot.

    ``contracts/schema.sql`` is a reconstructed snapshot for new databases;
    ``contracts/migrations`` remains the append-only upgrade history for existing
    databases.  Both paths record checksums in ``schema_migrations``.

    An empty database is bootstrapped only with a verified ``bootstrap`` context. On any
    other target the run commits the migrations before the first unrecorded restricted
    one and returns it, with everything behind it, as held.
    """
    applied: list[str] = []
    held: list[str] = []
    migrations = discover_migrations(directory)
    verify_restricted(directory, migrations)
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
                # A held restricted version is neither expected nor extra.
                expected = {
                    m.version: m.checksum
                    for m in migrations
                    if m.version not in RESTRICTED or m.version in installed
                }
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
                is_empty = False
            else:
                is_empty = _is_empty_database(cur)
                if is_empty:
                    _require_disposable(cur, conn_url, bootstrap)
                cur.execute(CREATE_HISTORY_SQL)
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
            for index, migration in enumerate(migrations):
                # ``is_empty`` here means a verified disposable bootstrap.
                if (
                    migration.version in RESTRICTED
                    and migration.version not in existing
                    and not is_empty
                ):
                    held = [
                        m.version
                        for m in migrations[index:]
                        if m.version not in existing
                    ]
                    break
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
    return MigrationResult(applied, held)
