"""Air-gapped, socket-only disposable PostgreSQL cluster for N1c archive restoration.

Design invariants
-----------------
1. Structurally incapable of connecting to Neon or any TCP/remote database: accepts NO
   ``database_url``, ``host``, or ``port`` parameters anywhere.
2. Starts local PostgreSQL with ``listen_addresses=''`` (zero TCP sockets), private
   ``0o700`` cluster and Unix socket directories, and ``unix_socket_permissions=0700``.
3. Strips all ambient ``PG*`` and ``*DATABASE_URL*`` environment variables when invoking
   ``initdb``/``pg_ctl`` and opening ``psycopg`` connections.
4. Enforces server-side disposable provenance on every connection
   (``inet_server_addr() IS NULL``, ``listen_addresses == ''``, resolved socket host,
   and per-database comment sentinel ``cks_disposable_pg_v1:<cluster_id>``).
5. Bootstraps live-equivalent non-superuser roles (``cks_owner``, ``cks_preview_pipeline``,
   ``cks_prod_pipeline``, ``cks_web_reader``) and applies canonical ``contracts/schema.sql``
   + ``contracts/migrations`` via ``cks_picks_cfb.db.migrations.apply_migrations``.
6. Guarantees deterministic teardown (``pg_ctl -m immediate stop`` + ``SIGKILL`` fallback +
   full removal of ``cluster_root`` and ``socket_dir``) via context manager and ``atexit``.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
import uuid
import weakref
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql

from cks_picks_cfb.db.migrations import (
    MigrationError,
    apply_migrations,
    discover_migrations,
)
from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive.errors import (
    ArchivePathSafetyError,
    ArchiveRestoreClusterError,
    ArchiveRestoreSchemaError,
    PgBinaryNotFoundError,
)
from cks_picks_cfb.season.archive.fs_safety import open_nofollow_dir

DISPOSABLE_SUPERUSER = "postgres"
DISPOSABLE_OWNER_ROLE = "cks_owner"
DISPOSABLE_WEB_ROLE = "cks_web_reader"
DISPOSABLE_PIPELINE_ROLES: dict[str, str] = {
    "preview": "cks_preview_pipeline",
    "production": "cks_prod_pipeline",
}
DISPOSABLE_TEMPLATE_DB = "tpl_disposable_head"
DISPOSABLE_COMMENT_PREFIX = "cks_disposable_pg_v1:"

_REQUIRED_PG_TOOLS: tuple[str, ...] = ("initdb", "pg_ctl", "postgres")
_PG_BIN_CANDIDATES: tuple[str, ...] = (
    "/opt/homebrew/opt/postgresql@17/bin",
    "/opt/homebrew/opt/postgresql@16/bin",
    "/opt/homebrew/opt/postgresql@15/bin",
    "/opt/homebrew/opt/postgresql@14/bin",
    "/opt/homebrew/bin",
    "/usr/local/opt/postgresql@17/bin",
    "/usr/local/opt/postgresql@16/bin",
    "/usr/local/opt/postgresql@15/bin",
    "/usr/local/opt/postgresql@14/bin",
    "/usr/local/bin",
    "/usr/lib/postgresql/17/bin",
    "/usr/lib/postgresql/16/bin",
    "/usr/lib/postgresql/15/bin",
    "/usr/lib/postgresql/14/bin",
)
# Only names the Unix socket filename (/.s.PGSQL.5432); zero TCP port is bound.
_SOCKET_PORT = 5432
# macOS sockaddr_un.sun_path limit is 103 bytes; leave headroom for "/.s.PGSQL.5432".
_MAX_SOCKET_DIR_LEN = 80
_DB_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,50}$")
_ALLOWED_PG_CHILD_ENV_KEYS: frozenset[str] = frozenset(
    {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "TZ"}
)
_PG_ENV_LOCK = threading.Lock()
_ACTIVE_CLUSTERS_LOCK = threading.Lock()
_ACTIVE_CLUSTERS: weakref.WeakSet[DisposablePgCluster] = weakref.WeakSet()
_SIGTERM_INSTALLED = False
_PREV_SIGTERM_HANDLER: object = None


def _handle_sigterm(signum: int, frame: object) -> None:
    with _ACTIVE_CLUSTERS_LOCK:
        clusters = list(_ACTIVE_CLUSTERS)
    for cluster in clusters:
        with contextlib.suppress(Exception):
            cluster.stop()
    prev = _PREV_SIGTERM_HANDLER
    if callable(prev):
        prev(signum, frame)
    elif prev == signal.SIG_IGN:
        return
    else:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTERM)


def _ensure_sigterm_cleanup_registered() -> None:
    global _SIGTERM_INSTALLED, _PREV_SIGTERM_HANDLER
    if _SIGTERM_INSTALLED or threading.current_thread() is not threading.main_thread():
        return
    with _ACTIVE_CLUSTERS_LOCK:
        if _SIGTERM_INSTALLED:
            return
        _PREV_SIGTERM_HANDLER = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, _handle_sigterm)
        _SIGTERM_INSTALLED = True


@contextlib.contextmanager
def _stripped_pg_env() -> Iterator[None]:
    """Thread-safely clear PG* and *DATABASE_URL* vars during libpq/migration calls."""
    with _PG_ENV_LOCK:
        saved_env: dict[str, str] = {}
        try:
            for key in list(os.environ):
                if key.startswith("PG") or "DATABASE_URL" in key:
                    val = os.environ.pop(key, None)
                    if val is not None:
                        saved_env[key] = val
            yield
        finally:
            os.environ.update(saved_env)


def default_migrations_dir() -> Path:
    """Resolve the repository's canonical ``contracts/migrations`` directory."""
    return Path(__file__).resolve().parents[4] / "contracts" / "migrations"


def find_postgres_binaries(explicit_bin_dir: Path | None = None) -> Path:
    """Locate a directory containing executable ``initdb``, ``pg_ctl``, and ``postgres``."""
    candidates: list[Path] = []
    if explicit_bin_dir is not None:
        candidates.append(Path(explicit_bin_dir))
    else:
        found = shutil.which("initdb")
        if found:
            candidates.append(Path(found).parent)
        candidates.extend(Path(p) for p in _PG_BIN_CANDIDATES)

    for directory in candidates:
        if all(
            (directory / tool).is_file() and os.access(directory / tool, os.X_OK)
            for tool in _REQUIRED_PG_TOOLS
        ):
            return directory

    raise PgBinaryNotFoundError(
        "PostgreSQL server binaries (initdb, pg_ctl, postgres) were not found "
        f"(searched explicit={explicit_bin_dir!r} and standard Homebrew/system paths)"
    )


def _sanitized_pg_env() -> dict[str, str]:
    """Return a minimal allowlisted environment for PostgreSQL child processes.

    Excludes all ambient secrets (R2/AWS/CFBD credentials, tokens, passwords) as
    well as ``PG*`` and ``*DATABASE_URL*`` variables.
    """
    return {
        k: v
        for k, v in os.environ.items()
        if k in _ALLOWED_PG_CHILD_ENV_KEYS or k.startswith("LC_")
    }


def _assert_private_0700_dir(path: Path, *, label: str) -> None:
    fd = open_nofollow_dir(path)
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ArchivePathSafetyError(f"{label} is not a directory: {path}")
        if (st.st_mode & 0o777) != 0o700:
            raise ArchivePathSafetyError(
                f"{label} permissions must be 0o700, got {oct(st.st_mode & 0o777)}"
            )
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise ArchivePathSafetyError(f"{label} owner does not match current UID")
    finally:
        os.close(fd)


def _create_short_socket_dir() -> Path:
    for base in ("/tmp", tempfile.gettempdir()):
        try:
            candidate = Path(tempfile.mkdtemp(prefix="cks-pg-", dir=base))
        except OSError:
            continue
        os.chmod(candidate, 0o700)
        candidate_str = str(candidate)
        if len(candidate_str) <= _MAX_SOCKET_DIR_LEN and not any(
            ch.isspace() or ch in "'\"" for ch in candidate_str
        ):
            _assert_private_0700_dir(candidate, label="disposable socket_dir")
            return candidate
        with contextlib.suppress(OSError):
            candidate.rmdir()
    raise ArchiveRestoreClusterError(
        "no temporary directory path is short and safe enough for a PostgreSQL Unix socket"
    )


@dataclass(frozen=True, slots=True)
class CatalogAuditSummary:
    """Verified migration, trigger, and role-privilege audit of the disposable template DB."""

    migrations_applied: tuple[str, ...]
    schema_migrations_count: int
    latest_migration_version: str
    release_tables_count: int
    triggers_verified_count: int
    role_privileges_verified: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "migrations_applied": list(self.migrations_applied),
            "schema_migrations_count": self.schema_migrations_count,
            "latest_migration_version": self.latest_migration_version,
            "release_tables_count": self.release_tables_count,
            "triggers_verified_count": self.triggers_verified_count,
            "role_privileges_verified": self.role_privileges_verified,
        }


def _read_postmaster_pid_for_dir(data_dir: Path | None) -> int | None:
    """Read postmaster PID only when line 2 of postmaster.pid matches ``data_dir``."""
    if data_dir is None:
        return None
    pid_file = data_dir / "postmaster.pid"
    try:
        lines = pid_file.read_text(encoding="utf-8").splitlines()
        if len(lines) < 2:
            return None
        pid = int(lines[0].strip())
        recorded_dir = Path(lines[1].strip()).resolve()
        if recorded_dir != data_dir.resolve():
            return None
        return pid
    except (OSError, ValueError, IndexError):
        return None


def _kill_postmaster_pid(pid: int | None) -> None:
    if pid is None or pid <= 1:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGKILL)
    for _ in range(20):
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.05)


def _teardown_cluster(
    bin_dir: Path,
    data_dir: Path | None,
    cluster_root: Path | None,
    socket_dir: Path | None,
    fallback_pid: int | None,
) -> bool:
    """Stop PostgreSQL (with SIGKILL fallback) and delete all disposable directories."""
    pid_file = (data_dir / "postmaster.pid") if data_dir is not None else None
    pid_file_exists = pid_file is not None and pid_file.exists()
    verified_pid = _read_postmaster_pid_for_dir(data_dir)
    target_pid = verified_pid if pid_file_exists else fallback_pid
    try:
        if pid_file_exists and data_dir is not None:
            try:
                result = subprocess.run(
                    [
                        str(bin_dir / "pg_ctl"),
                        "-D",
                        str(data_dir),
                        "-m",
                        "immediate",
                        "-w",
                        "-t",
                        "30",
                        "stop",
                    ],
                    capture_output=True,
                    env=_sanitized_pg_env(),
                    timeout=35,
                    check=False,
                )
                if result.returncode != 0:
                    _kill_postmaster_pid(target_pid)
            except subprocess.TimeoutExpired:
                _kill_postmaster_pid(target_pid)
        elif target_pid is not None:
            _kill_postmaster_pid(target_pid)
    finally:
        if cluster_root is not None and cluster_root.exists():
            shutil.rmtree(cluster_root, ignore_errors=True)
        if socket_dir is not None and socket_dir.exists():
            shutil.rmtree(socket_dir, ignore_errors=True)

    root_gone = cluster_root is None or not cluster_root.exists()
    sock_gone = socket_dir is None or not socket_dir.exists()
    return root_gone and sock_gone


class DisposablePgCluster:
    """Air-gapped, socket-only ephemeral PostgreSQL cluster for N1c restoration checks."""

    def __init__(
        self,
        *,
        pg_bin_dir: Path | None = None,
        migrations_dir: Path | None = None,
        work_root: Path | None = None,
    ) -> None:
        self._bin_dir = find_postgres_binaries(pg_bin_dir)
        self._migrations_dir = (
            Path(migrations_dir)
            if migrations_dir is not None
            else default_migrations_dir()
        )
        self._work_root_parent = Path(work_root) if work_root is not None else None
        self._cluster_id = uuid.uuid4().hex
        self._cluster_root: Path | None = None
        self._data_dir: Path | None = None
        self._log_file: Path | None = None
        self._socket_dir: Path | None = None
        self._postmaster_pid: int | None = None
        self._started = False
        self._stopped = False
        self._catalog_audit: CatalogAuditSummary | None = None
        self._finalizer: weakref.finalize | None = None

    @property
    def cluster_id(self) -> str:
        return self._cluster_id

    @property
    def bin_dir(self) -> Path:
        return self._bin_dir

    @property
    def migrations_dir(self) -> Path:
        return self._migrations_dir

    @property
    def cluster_root(self) -> Path | None:
        return self._cluster_root

    @property
    def data_dir(self) -> Path | None:
        return self._data_dir

    @property
    def socket_dir(self) -> Path | None:
        return self._socket_dir

    @property
    def postmaster_pid(self) -> int | None:
        return self._postmaster_pid

    @property
    def catalog_audit(self) -> CatalogAuditSummary | None:
        return self._catalog_audit

    @property
    def is_running(self) -> bool:
        return self._started and not self._stopped

    @property
    def comment_sentinel(self) -> str:
        return f"{DISPOSABLE_COMMENT_PREFIX}{self._cluster_id}"

    def __enter__(self) -> DisposablePgCluster:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()

    def _run_tool(self, tool: str, *args: str) -> None:
        result = subprocess.run(
            [str(self._bin_dir / tool), *args],
            capture_output=True,
            text=True,
            env=_sanitized_pg_env(),
            check=False,
        )
        if result.returncode != 0:
            log_tail = ""
            if self._log_file is not None and self._log_file.exists():
                with contextlib.suppress(OSError):
                    log_tail = self._log_file.read_text(
                        encoding="utf-8", errors="replace"
                    )[-2000:]
            stderr_msg = result.stderr.strip()
            hint = ""
            if "shmget" in stderr_msg or "shared memory" in stderr_msg:
                hint = (
                    " (macOS sandbox blocks PostgreSQL's 56-byte SysV shmget interlock; "
                    "run local disposable-PG commands outside Seatbelt with empty DB env vars)"
                )
            raise ArchiveRestoreClusterError(
                f"{tool} failed (rc={result.returncode}): {stderr_msg}{hint}\n{log_tail}".strip()
            )

    def _make_conninfo(
        self,
        dbname: str,
        *,
        user: str,
        read_only: bool = False,
    ) -> str:
        if self._socket_dir is None:
            raise ArchiveRestoreClusterError(
                "disposable PostgreSQL cluster is not started"
            )
        options = "-c default_transaction_read_only=on" if read_only else ""
        return psycopg.conninfo.make_conninfo(
            host=str(self._socket_dir),
            port=_SOCKET_PORT,
            dbname=dbname,
            user=user,
            password="",
            sslmode="disable",
            passfile="/dev/null",
            options=options,
        )

    def _connect_raw(
        self,
        dbname: str,
        *,
        user: str,
        read_only: bool = False,
        autocommit: bool = False,
    ) -> psycopg.Connection:
        conninfo = self._make_conninfo(dbname, user=user, read_only=read_only)
        # Temporarily clear PG* service/option variables so libpq cannot consult PGSERVICE
        # or ambient PGOPTIONS when opening the local Unix-socket connection.
        try:
            with _stripped_pg_env():
                conn = psycopg.connect(conninfo, autocommit=autocommit)
        except Exception as err:
            raise ArchiveRestoreClusterError(
                f"failed to connect to disposable PostgreSQL ({dbname} as {user}): {err}"
            ) from err
        if read_only:
            conn.read_only = True
        return conn

    def _assert_superuser_provenance(self, conn: psycopg.Connection) -> None:
        assert self._data_dir is not None and self._socket_dir is not None
        with conn.cursor() as cur:
            cur.execute(
                "SELECT inet_server_addr(), current_setting('listen_addresses'), "
                "current_setting('data_directory'), current_setting('unix_socket_directories')"
            )
            row = cur.fetchone()
        if row is None:
            raise ArchiveRestoreClusterError(
                "could not inspect disposable server provenance"
            )
        server_addr, listen_addresses, data_dir_str, socket_dirs_str = row
        if server_addr is not None:
            raise ArchiveRestoreClusterError(
                f"disposable cluster must use Unix socket only, got TCP addr {server_addr!r}"
            )
        if listen_addresses != "":
            raise ArchiveRestoreClusterError(
                f"disposable cluster must have listen_addresses='', got {listen_addresses!r}"
            )
        if Path(str(data_dir_str)).resolve() != self._data_dir.resolve():
            raise ArchiveRestoreClusterError(
                "connected PostgreSQL data_directory does not match disposable cluster root"
            )
        socket_dirs = [
            Path(p.strip()).resolve()
            for p in str(socket_dirs_str).split(",")
            if p.strip()
        ]
        if self._socket_dir.resolve() not in socket_dirs:
            raise ArchiveRestoreClusterError(
                "connected PostgreSQL unix_socket_directories does not match disposable socket_dir"
            )
        if Path(str(conn.info.host)).resolve() != self._socket_dir.resolve():
            raise ArchiveRestoreClusterError(
                "psycopg connection host does not match disposable socket_dir"
            )

    def assert_disposable_connection(
        self,
        conn: psycopg.Connection,
        *,
        expected_dbname: str,
    ) -> None:
        """Server-side assertion that ``conn`` is attached to this exact disposable database."""
        if self._socket_dir is None or not self.is_running:
            raise ArchiveRestoreClusterError(
                "disposable PostgreSQL cluster is not running"
            )
        if Path(str(conn.info.host)).resolve() != self._socket_dir.resolve():
            raise ArchiveRestoreClusterError(
                "connection host does not match disposable Unix socket directory"
            )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT inet_server_addr(), current_setting('listen_addresses'), "
                "current_database(), pg_catalog.shobj_description(oid, 'pg_database') "
                "FROM pg_database WHERE datname = current_database()"
            )
            row = cur.fetchone()
        if not conn.autocommit:
            conn.rollback()
        if row is None:
            raise ArchiveRestoreClusterError(
                "failed to verify disposable database provenance"
            )
        server_addr, listen_addresses, dbname, comment = row
        if server_addr is not None or listen_addresses != "":
            raise ArchiveRestoreClusterError(
                "refusing non-socket PostgreSQL connection in disposable restore path"
            )
        if str(dbname) != expected_dbname:
            raise ArchiveRestoreClusterError(
                f"connected database {dbname!r} != expected {expected_dbname!r}"
            )
        if str(comment) != self.comment_sentinel:
            raise ArchiveRestoreClusterError(
                "database comment sentinel does not match this disposable cluster"
            )

    def start(self) -> CatalogAuditSummary:
        """Initialize, start, bootstrap roles/migrations, and audit the disposable cluster."""
        if self._started and not self._stopped:
            assert self._catalog_audit is not None
            return self._catalog_audit
        if self._stopped:
            raise ArchiveRestoreClusterError(
                "DisposablePgCluster cannot be restarted after stop(); construct a new instance"
            )

        try:
            parent_str = (
                str(self._work_root_parent)
                if self._work_root_parent is not None
                else None
            )
            if self._work_root_parent is not None:
                self._work_root_parent.mkdir(parents=True, exist_ok=True)
            self._cluster_root = Path(
                tempfile.mkdtemp(prefix="cfb-disposable-pg-", dir=parent_str)
            )
            os.chmod(self._cluster_root, 0o700)
            _assert_private_0700_dir(
                self._cluster_root, label="disposable cluster_root"
            )
            self._data_dir = self._cluster_root / "data"
            self._log_file = self._cluster_root / "postgres.log"
            self._socket_dir = _create_short_socket_dir()

            _ensure_sigterm_cleanup_registered()
            with _ACTIVE_CLUSTERS_LOCK:
                _ACTIVE_CLUSTERS.add(self)
            self._finalizer = weakref.finalize(
                self,
                _teardown_cluster,
                self._bin_dir,
                self._data_dir,
                self._cluster_root,
                self._socket_dir,
                None,
            )

            self._run_tool(
                "initdb",
                "-D",
                str(self._data_dir),
                "-U",
                DISPOSABLE_SUPERUSER,
                "--auth=trust",
                "--no-sync",
                "--encoding=UTF8",
                "--locale=C",
            )
            options = (
                "-c listen_addresses='' "
                f"-c unix_socket_directories='{self._socket_dir}' "
                "-c unix_socket_permissions=0700 "
                f"-p {_SOCKET_PORT} "
                "-c fsync=off -c synchronous_commit=off -c full_page_writes=off "
                "-c max_connections=40"
            )
            self._run_tool(
                "pg_ctl",
                "-D",
                str(self._data_dir),
                "-l",
                str(self._log_file),
                "-o",
                options,
                "-w",
                "-t",
                "60",
                "start",
            )
            self._started = True
            self._postmaster_pid = self._read_postmaster_pid()
            if self._finalizer is not None:
                self._finalizer.detach()
            self._finalizer = weakref.finalize(
                self,
                _teardown_cluster,
                self._bin_dir,
                self._data_dir,
                self._cluster_root,
                self._socket_dir,
                self._postmaster_pid,
            )

            with self._connect_raw(
                "postgres", user=DISPOSABLE_SUPERUSER, autocommit=True
            ) as su_conn:
                self._assert_superuser_provenance(su_conn)
                self._provision_roles(su_conn)
                su_conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(DISPOSABLE_TEMPLATE_DB),
                        sql.Identifier(DISPOSABLE_OWNER_ROLE),
                    )
                )
                su_conn.execute(
                    sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                        sql.Identifier(DISPOSABLE_TEMPLATE_DB),
                        sql.Literal(self.comment_sentinel),
                    )
                )

            applied = self._apply_canonical_migrations(DISPOSABLE_TEMPLATE_DB)
            self._catalog_audit = self.verify_migrated_catalog(
                DISPOSABLE_TEMPLATE_DB, applied_versions=applied
            )
            return self._catalog_audit
        except BaseException:
            self.stop()
            raise

    def _provision_roles(self, su_conn: psycopg.Connection) -> None:
        su_conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN CREATEDB").format(
                sql.Identifier(DISPOSABLE_OWNER_ROLE)
            )
        )
        for group in (
            "cks_web",
            "cks_pipeline",
            "cks_migrator",
            "cks_release_authorizer",
        ):
            su_conn.execute(
                sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(group))
            )
        for login in DISPOSABLE_PIPELINE_ROLES.values():
            su_conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN IN ROLE cks_pipeline").format(
                    sql.Identifier(login)
                )
            )
        su_conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN IN ROLE cks_web").format(
                sql.Identifier(DISPOSABLE_WEB_ROLE)
            )
        )

    def _apply_canonical_migrations(self, dbname: str) -> tuple[str, ...]:
        if not self._migrations_dir.is_dir():
            raise ArchiveRestoreSchemaError(
                f"migrations directory not found: {self._migrations_dir}"
            )
        conninfo = self._make_conninfo(dbname, user=DISPOSABLE_OWNER_ROLE)
        try:
            with _stripped_pg_env():
                applied = apply_migrations(conninfo, self._migrations_dir)
            return tuple(applied)
        except (MigrationError, psycopg.Error, OSError, ValueError) as err:
            raise ArchiveRestoreSchemaError(
                f"failed to apply canonical migrations to disposable DB {dbname!r}: {err}"
            ) from err

    def verify_migrated_catalog(
        self,
        dbname: str,
        *,
        applied_versions: tuple[str, ...] = (),
    ) -> CatalogAuditSummary:
        """Audit schema_migrations checksums, release tables, immutability triggers, and role ACLs."""
        expected_migrations = discover_migrations(self._migrations_dir)
        expected_checksums = {m.version: m.checksum for m in expected_migrations}
        expected_tables = {
            f"season_release_{base}" for base in season_release.PROJECTION_KEYS
        }

        with self.connect(dbname, user=DISPOSABLE_OWNER_ROLE, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version, checksum FROM schema_migrations")
                recorded = {str(v): str(c) for v, c in cur.fetchall()}
                if "0000" not in recorded:
                    raise ArchiveRestoreSchemaError(
                        "disposable DB missing 0000 schema_snapshot entry in schema_migrations"
                    )
                for version, checksum in expected_checksums.items():
                    if recorded.get(version) != checksum:
                        raise ArchiveRestoreSchemaError(
                            f"schema_migrations mismatch on version {version}"
                        )

                cur.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename LIKE 'season\\_release%'"
                )
                present_tables = {str(row[0]) for row in cur.fetchall()}
                required_control = {
                    "season_releases",
                    "season_release_policies",
                    "season_release_history",
                }
                missing_tables = sorted(
                    (expected_tables | required_control) - present_tables
                )
                if missing_tables:
                    raise ArchiveRestoreSchemaError(
                        f"disposable DB missing season release tables: {missing_tables}"
                    )

                cur.execute(
                    "SELECT tgrelid::regclass::text, tgname, tgenabled "
                    "FROM pg_trigger "
                    "WHERE NOT tgisinternal "
                    "AND tgrelid::regclass::text LIKE 'season\\_release%'"
                )
                triggers = {
                    (str(tbl), str(name)): str(enabled)
                    for tbl, name, enabled in cur.fetchall()
                }
                expected_triggers = {
                    ("season_releases", "season_release_transition"),
                    ("season_release_history", "season_release_history_immutable"),
                    *((tbl, "immutable_projection") for tbl in expected_tables),
                }
                missing_triggers = sorted(expected_triggers - set(triggers))
                disabled_triggers = sorted(
                    k for k in expected_triggers if triggers.get(k) != "O"
                )
                if missing_triggers or disabled_triggers:
                    raise ArchiveRestoreSchemaError(
                        f"immutability trigger audit failed: missing={missing_triggers}, "
                        f"disabled={disabled_triggers}"
                    )

                cur.execute(
                    "SELECT "
                    "has_table_privilege('cks_pipeline', 'season_releases', 'UPDATE'), "
                    "has_table_privilege('cks_pipeline', 'season_releases', 'DELETE'), "
                    "has_table_privilege('cks_pipeline', 'season_release_policies', 'UPDATE'), "
                    "has_table_privilege('cks_pipeline', 'season_release_history', 'INSERT'), "
                    "has_table_privilege('cks_pipeline', 'season_release_games', 'UPDATE'), "
                    "has_table_privilege('cks_pipeline', 'season_release_games', 'DELETE'), "
                    "has_table_privilege('cks_web', 'season_releases', 'INSERT'), "
                    "has_table_privilege('cks_web', 'season_release_policies', 'SELECT'), "
                    "has_table_privilege('cks_web', 'season_release_history', 'SELECT')"
                )
                forbidden = cur.fetchone()
                if forbidden != (False,) * 9:
                    raise ArchiveRestoreSchemaError(
                        f"role privilege audit detected unexpected grant: {forbidden!r}"
                    )

        latest_version = (
            expected_migrations[-1].version if expected_migrations else "0000"
        )
        return CatalogAuditSummary(
            migrations_applied=applied_versions,
            schema_migrations_count=len(recorded),
            latest_migration_version=latest_version,
            release_tables_count=len(expected_tables),
            triggers_verified_count=len(expected_triggers),
            role_privileges_verified=True,
        )

    def create_database(self, prefix: str = "restore") -> str:
        """Clone a fresh isolated database from ``tpl_disposable_head`` owned by ``cks_owner``."""
        if not self.is_running:
            raise ArchiveRestoreClusterError(
                "disposable PostgreSQL cluster is not running"
            )
        clean_prefix = (
            re.sub(r"[^a-z0-9_]", "_", prefix.lower()).strip("_") or "restore"
        )
        dbname = f"{clean_prefix[:24]}_{uuid.uuid4().hex[:12]}"
        if not _DB_NAME_RE.fullmatch(dbname):
            raise ArchiveRestoreClusterError(
                f"invalid disposable database name: {dbname!r}"
            )
        with self._connect_raw(
            "postgres", user=DISPOSABLE_SUPERUSER, autocommit=True
        ) as su_conn:
            self._assert_superuser_provenance(su_conn)
            su_conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE {}").format(
                    sql.Identifier(dbname),
                    sql.Identifier(DISPOSABLE_OWNER_ROLE),
                    sql.Identifier(DISPOSABLE_TEMPLATE_DB),
                )
            )
            su_conn.execute(
                sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                    sql.Identifier(dbname),
                    sql.Literal(self.comment_sentinel),
                )
            )
        return dbname

    def drop_database(self, dbname: str) -> None:
        """Force-drop a disposable database inside this cluster."""
        if not self.is_running:
            return
        with self._connect_raw(
            "postgres", user=DISPOSABLE_SUPERUSER, autocommit=True
        ) as su_conn:
            self._assert_superuser_provenance(su_conn)
            su_conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(dbname)
                )
            )

    def connect(
        self,
        dbname: str,
        *,
        user: str,
        read_only: bool = False,
        autocommit: bool = False,
    ) -> psycopg.Connection:
        """Open a verified local Unix-socket connection to a disposable database."""
        if not self.is_running:
            raise ArchiveRestoreClusterError(
                "disposable PostgreSQL cluster is not running"
            )
        conn = self._connect_raw(
            dbname, user=user, read_only=read_only, autocommit=autocommit
        )
        try:
            self.assert_disposable_connection(conn, expected_dbname=dbname)
        except BaseException:
            with contextlib.suppress(Exception):
                conn.close()
            raise
        return conn

    def _read_postmaster_pid(self) -> int | None:
        return _read_postmaster_pid_for_dir(self._data_dir)

    def stop(self) -> bool:
        """Stop PostgreSQL forcefully if needed and delete all cluster & socket directories."""
        if self._stopped:
            if self._cluster_root is not None and self._cluster_root.exists():
                shutil.rmtree(self._cluster_root, ignore_errors=True)
            if self._socket_dir is not None and self._socket_dir.exists():
                shutil.rmtree(self._socket_dir, ignore_errors=True)
            root_gone = self._cluster_root is None or not self._cluster_root.exists()
            sock_gone = self._socket_dir is None or not self._socket_dir.exists()
            return root_gone and sock_gone

        self._stopped = True
        with _ACTIVE_CLUSTERS_LOCK:
            _ACTIVE_CLUSTERS.discard(self)
        if self._finalizer is not None:
            self._finalizer.detach()
            self._finalizer = None

        return _teardown_cluster(
            self._bin_dir,
            self._data_dir,
            self._cluster_root,
            self._socket_dir,
            self._postmaster_pid,
        )
