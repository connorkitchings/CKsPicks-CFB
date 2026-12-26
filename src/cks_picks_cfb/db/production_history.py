"""Target guards, state checks and the restricted apply for the ``history`` schema.

Used by ``migrate_db.py`` and the Preview and Production history tools under
``scripts/ops``. Targets, roles, fingerprints and the reviewed ledger values are pinned
here: no flag or environment variable changes them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict

from cks_picks_cfb.db.migrations import (
    RESTRICTED,
    Migration,
    MigrationError,
    MigrationResult,
    discover_migrations,
    require_local_target,
    verify_restricted,
)

#: sha256 of the Production hostname (``-pooler.`` replaced by ``.``) plus path.
PRODUCTION_TARGET_DIGEST = (
    "b44fa60c743e903c4df5570580aea69378b51425bd6b9be30523dece9b5bc218"
)
#: Same formula for the verified Preview target.
PREVIEW_TARGET_DIGEST = (
    "8e2305803e6afad387be99bfe60209407a2fb1f10c5ccce5411313d077c9126f"
)
MIGRATION_CHECKSUM = "a1dfa68d9a5b01d2ab735b0eebb63652878cea96faf67b5465c819588dd0bcfe"
OWNER_ROLE = "neondb_owner"
PIPELINE_ROLE = "cks_prod_pipeline"
PREVIEW_OWNER_ROLE = "cks_preview_migrator"
PREVIEW_PIPELINE_ROLE = "cks_preview_pipeline"


@dataclass(frozen=True)
class LedgerPin:
    """The projected ledger a restricted apply was reviewed against."""

    seq: int
    manifest_sha256: str
    events: int


#: Sequence 8, the state of R2, Preview and Production at the 0032 approval.
REVIEWED_LEDGER = LedgerPin(
    8, "b2b88fd93081f84f440e5beac7fa773532313c076abab6c21013c7e21aa41dac", 102_815
)
_QUERY_KEYS = {"sslmode", "channel_binding", "connect_timeout", "application_name"}
_SSL_MODES = ("require", "verify-ca", "verify-full")
_WEB_ROLES = ("cks_web", "cks_prod_web")

#: One hash per section of :func:`history_fingerprint` for the schema 0031 creates.
PINNED_FINGERPRINT: dict[str, str] = {
    "relations": "f5ab0626d6e83698c6850ec84891c0e628e23b5f6863a0e733672b0360ae886e",
    "columns": "caf44dce0a3ee2b710d6fbc23ce663348cde2c6588a7df119cf341a284b7dccf",
    "constraints": "e69c65d429c50576899dab113ccc1b0c356167b136fba6c31eb53a4efb9591bf",
    "indexes": "032f7162b11db8ed0d565332ba418a64eede327fa1a1e96120ccab61646242c6",
    "triggers": "d5ad74cd783cb47c8a04659936dc30a2cab20210ca18a9fd3e75bb25b0491938",
    "functions": "fea720b575ea80410a30ec231fac5f177671ac11202ffc4ca194a4afb603477d",
    "inherits": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "other": "a45c9d45bbc196cfd40c1d4f7fe7107acf25202cdd74182c0908bb4c2266a785",
}

#: The same facts for the schema after 0032.
PINNED_FINGERPRINT_0032: dict[str, str] = PINNED_FINGERPRINT | {
    "relations": "efa64a4d92320120f09cb56ab0fdc89223806300702e369df465cf45d6d5b660",
    "columns": "7ef1482fc61945c7cc5a95fb61969d12fb00fea2db689daa5991ae39686bc4ad",
    "functions": "3cc82cd77437afb701068aa7c48ec065eb38cd9a4250eee0caf62d25a33b2b96",
    "other": "5568b8f248d878382fbbbcb497db416323410bf52b8fa4b4e14d887a20c42812",
}
#: Recorded version -> pinned fingerprint.
FINGERPRINTS = {"0031": PINNED_FINGERPRINT, "0032": PINNED_FINGERPRINT_0032}

_IN_HISTORY = "n.nspname = 'history'"
_FINGERPRINT_QUERIES = {
    "relations": f"""
        SELECT c.relname, c.relkind::text, c.relrowsecurity, c.relforcerowsecurity,
               c.relpersistence::text, c.reloptions::text
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE {_IN_HISTORY}""",
    "columns": f"""
        SELECT c.relname, a.attname, a.attnum, format_type(a.atttypid, a.atttypmod),
               a.attnotnull, a.atthasdef
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE {_IN_HISTORY} AND c.relkind <> 'i' AND a.attnum > 0
          AND NOT a.attisdropped""",
    "constraints": f"""
        SELECT c.relname, k.conname, pg_get_constraintdef(k.oid), k.condeferrable,
               k.condeferred
        FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE {_IN_HISTORY} AND k.contype <> 'n'""",
    "indexes": f"""
        SELECT i.relname, c.relname, x.indisunique, x.indisvalid,
               pg_get_indexdef(x.indexrelid),
               ARRAY(SELECT a.attname::text
                     FROM unnest(x.indkey::int2[]) WITH ORDINALITY AS key(num, pos)
                     LEFT JOIN pg_attribute a
                       ON a.attrelid = c.oid AND a.attnum = key.num
                     ORDER BY key.pos)
        FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid
        JOIN pg_class c ON c.oid = x.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE {_IN_HISTORY}""",
    "triggers": f"""
        SELECT c.relname, t.tgname, t.tgtype, t.tgenabled::text, t.tgdeferrable,
               t.tginitdeferred, p.pronamespace::regnamespace::text, p.proname,
               t.tgattr::text, t.tgqual IS NOT NULL
        FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_proc p ON p.oid = t.tgfoid
        WHERE {_IN_HISTORY} AND NOT t.tgisinternal""",
    "functions": f"""
        SELECT p.proname, pg_get_function_identity_arguments(p.oid),
               pg_get_function_arguments(p.oid), pg_get_function_result(p.oid),
               l.lanname, p.provolatile::text, p.prosecdef, p.proisstrict,
               p.proparallel::text, p.proleakproof, p.proconfig::text,
               encode(sha256(convert_to(p.prosrc, 'UTF8')), 'hex')
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        JOIN pg_language l ON l.oid = p.prolang
        WHERE {_IN_HISTORY}""",
    "inherits": """
        SELECT cn.nspname::text, c.relname, pn.nspname::text, p.relname
        FROM pg_inherits i
        JOIN pg_class c ON c.oid = i.inhrelid
        JOIN pg_namespace cn ON cn.oid = c.relnamespace
        JOIN pg_class p ON p.oid = i.inhparent
        JOIN pg_namespace pn ON pn.oid = p.relnamespace
        WHERE 'history' IN (cn.nspname, pn.nspname)""",
    # Rewrite rules, policies and standalone types: nothing but view rules expected.
    "other": f"""
        SELECT 'rule', c.relname::text, r.rulename::text
        FROM pg_rewrite r JOIN pg_class c ON c.oid = r.ev_class
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {_IN_HISTORY}
        UNION ALL
        SELECT 'policy', c.relname::text, p.polname::text
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {_IN_HISTORY}
        UNION ALL
        SELECT 'type', t.typname::text, t.typtype::text
        FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE {_IN_HISTORY} AND t.typrelid = 0 AND t.typcategory <> 'A'""",
}


def _require(ok: object, message: str) -> None:
    if not ok:
        raise MigrationError(message)


def _neon_url_digest(url: str, environ: Mapping[str, str]) -> str:
    """Strict URL and TLS rules shared by both targets; returns the target digest.

    Messages are fixed: they never carry the URL, a password or a digest.
    """
    _require(
        not any(key.startswith("PG") for key in environ),
        "PG* environment variables must be unset",
    )
    try:
        parsed = urlsplit(url)
        port = parsed.port
        libpq = conninfo_to_dict(url)
    except (ValueError, psycopg.Error):
        raise MigrationError("unreadable database URL") from None
    _require(parsed.scheme in ("postgres", "postgresql"), "unexpected URL scheme")
    host = parsed.hostname or ""
    _require(host.endswith(".neon.tech"), "unexpected database host")
    _require(port in (None, 5432), "unexpected database port")
    query = {key for key, _ in parse_qsl(parsed.query, keep_blank_values=True)}
    _require(
        query <= _QUERY_KEYS and not parsed.fragment,
        "URL parameters may only set SSL, timeout or application name",
    )
    # libpq must read the same server and database as the digest does.
    _require(
        str(libpq.get("host", "")).lower() == host
        and f"/{libpq.get('dbname', '')}" == parsed.path
        and str(libpq.get("port", 5432)) == "5432"
        and set(libpq) <= _QUERY_KEYS | {"host", "port", "dbname", "user", "password"},
        "ambiguous database URL",
    )
    _require(libpq.get("sslmode") in _SSL_MODES, "URL must require SSL")
    return hashlib.sha256(
        (host.replace("-pooler.", ".") + parsed.path).encode()
    ).hexdigest()


def check_production_url(url: str, environ: Mapping[str, str]) -> str:
    """Return the Production target digest, or refuse before any connection."""
    digest = _neon_url_digest(url, environ)
    _require(digest == PRODUCTION_TARGET_DIGEST, "not the pinned Production target")
    return digest


def check_preview_url(url: str, environ: Mapping[str, str]) -> str:
    """Return the Preview target digest, or refuse before any connection."""
    digest = _neon_url_digest(url, environ)
    _require(digest == PREVIEW_TARGET_DIGEST, "not the pinned Preview target")
    return digest


def history_fingerprint(conn: psycopg.Connection) -> dict[str, str]:
    """One SHA-256 per section over version-stable facts about schema ``history``."""
    result = {}
    # Rolled back so that SET LOCAL never leaks into an enclosing transaction.
    with conn.transaction(force_rollback=True):
        # Keeps schema qualification in constraint and type text independent of role.
        conn.execute("SET LOCAL search_path = pg_catalog")
        for section, query in _FINGERPRINT_QUERIES.items():
            rows = sorted(
                json.dumps(list(row), separators=(",", ":"))
                for row in conn.execute(query).fetchall()
            )
            result[section] = hashlib.sha256("\n".join(rows).encode()).hexdigest()
    return result


def _check_ownership(conn: psycopg.Connection, owner: str) -> None:
    owners = conn.execute(
        """
        SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'history'
        UNION SELECT pg_get_userbyid(c.relowner) FROM pg_class c
          WHERE c.relnamespace = to_regnamespace('history')
        UNION SELECT pg_get_userbyid(p.proowner) FROM pg_proc p
          WHERE p.pronamespace = to_regnamespace('history')
        UNION SELECT pg_get_userbyid(t.typowner) FROM pg_type t
          WHERE t.typnamespace = to_regnamespace('history')
        """
    ).fetchall()
    _require(owners == [(owner,)], f"history objects not all owned by {owner}")


def _check_views(conn: psycopg.Connection) -> None:
    """Each view is exactly its ``<name>_as_of(NULL)`` function, column for column.

    Definition text differs between PostgreSQL versions (14 qualifies each column
    with the function alias, later ones do not), so it is normalized, not hashed.
    """
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL search_path = pg_catalog")
        views = conn.execute(
            """
            SELECT c.relname, pg_get_viewdef(c.oid),
                   ARRAY(SELECT quote_ident(a.attname) FROM pg_attribute a
                         WHERE a.attrelid = c.oid AND a.attnum > 0
                           AND NOT a.attisdropped ORDER BY a.attnum)
            FROM pg_class c
            WHERE c.relnamespace = to_regnamespace('history') AND c.relkind = 'v'
            """
        ).fetchall()
    for name, definition, columns in views:
        function = f"{name}_as_of"
        text = " ".join(definition.split()).removesuffix(";")
        text = re.sub(rf"(?<![\w.]){re.escape(function)}\.", "", text)
        listed = re.escape(", ".join(columns))
        _require(
            re.fullmatch(
                rf"SELECT {listed} FROM history\.{function}\(NULL::bigint\)"
                rf" {function}(\({listed}\))?",
                text,
            ),
            f"history.{name} view definition differs",
        )


#: Every object of the schema with its ACL and the built-in default for its type.
_ACL_OBJECTS = """
    SELECT 'schema' AS kind, nspname::text AS name,
           coalesce(nspacl, acldefault('n', nspowner)) AS acl,
           acldefault('n', nspowner) AS dflt, nspowner AS owner
      FROM pg_namespace WHERE nspname = 'history'
    UNION ALL
    SELECT CASE relkind WHEN 'r' THEN 'table' WHEN 'v' THEN 'view'
                        ELSE 'relation' END, relname::text,
           coalesce(relacl, acldefault(t, relowner)), acldefault(t, relowner), relowner
      FROM (SELECT *, CASE WHEN relkind = 'S' THEN 's' ELSE 'r' END::"char" AS t
              FROM pg_class) c
      WHERE relnamespace = to_regnamespace('history') AND relkind <> 'i'
    UNION ALL
    SELECT 'column', c.relname || '.' || a.attname, a.attacl, NULL, c.relowner
      FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
      WHERE c.relnamespace = to_regnamespace('history') AND a.attacl IS NOT NULL
    UNION ALL
    SELECT 'function',
           proname || '(' || pg_get_function_identity_arguments(oid) || ')',
           coalesce(proacl, acldefault('f', proowner)), acldefault('f', proowner),
           proowner
      FROM pg_proc WHERE pronamespace = to_regnamespace('history')
"""


def _check_grants(conn: psycopg.Connection) -> None:
    """The exact ACL set: the owner's own rights plus what 0031/0032 grant cks_pipeline."""
    found = set(
        conn.execute(
            f"""
            SELECT kind, name,
                   CASE x.grantee WHEN 0 THEN 'PUBLIC'
                                  ELSE pg_get_userbyid(x.grantee)::text END,
                   x.privilege_type, x.is_grantable
            FROM ({_ACL_OBJECTS}) o, aclexplode(o.acl) x
            """
        ).fetchall()
    )
    # The owner's rights come from the server's default, which varies by version.
    owner = conn.execute(
        f"""
        SELECT kind, name, pg_get_userbyid(o.owner)::text, x.privilege_type, false
        FROM ({_ACL_OBJECTS}) o, aclexplode(o.dflt) x
        WHERE x.grantee = o.owner
        """
    ).fetchall()
    granted = {
        "schema": ("USAGE",),
        "table": ("SELECT", "INSERT"),
        "view": ("SELECT",),
        "function": ("EXECUTE",),
    }
    expected = set(owner) | {
        (kind, name, "cks_pipeline", privilege, False)
        for kind, name, *_ in owner
        for privilege in granted.get(kind, ())
    }
    differing = sorted(found ^ expected)
    _require(
        not differing,
        "unexpected history grants: "
        + "; ".join(
            f"{'extra' if row in found else 'missing'} {' '.join(map(str, row[:4]))}"
            for row in differing[:5]
        ),
    )


def _check_privileges(conn: psycopg.Connection, owner: str, pipeline: str) -> None:
    def one(query: str, *params: object) -> bool:
        return conn.execute(query, params).fetchone()[0]

    def schema(role: str, privilege: str) -> bool:
        return one("SELECT has_schema_privilege(%s, 'history', %s)", role, privilege)

    _require(
        schema(pipeline, "USAGE") and not schema(pipeline, "CREATE"),
        "unexpected pipeline schema privileges",
    )
    for table in ("history.event", "history.manifest_head"):
        for privilege in (
            "SELECT",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TRUNCATE",
            "REFERENCES",
            "TRIGGER",
        ):
            held = one(
                "SELECT has_table_privilege(%s, %s, %s)",
                pipeline,
                table,
                privilege,
            )
            if privilege in ("UPDATE", "REFERENCES"):  # also grantable per column
                held = held or one(
                    "SELECT has_any_column_privilege(%s, %s, %s)",
                    pipeline,
                    table,
                    privilege,
                )
            _require(
                held == (privilege in ("SELECT", "INSERT")),
                f"unexpected pipeline {privilege} privilege on {table}",
            )

    roles = existing_roles(conn, _WEB_ROLES)
    _require("cks_web" in roles, "role cks_web is missing")
    for role in sorted(roles):
        # MEMBER covers NOINHERIT memberships, which SET ROLE can still use.
        for group in ("cks_pipeline", pipeline, owner):
            _require(
                not one("SELECT pg_has_role(%s, %s, 'MEMBER')", role, group),
                f"{role} is a member of {group}",
            )
        _require(
            not schema(role, "USAGE") and not schema(role, "CREATE"),
            f"{role} has history schema privileges",
        )
        _require(
            not one(
                """
                SELECT EXISTS (
                  SELECT 1 FROM pg_class c
                  WHERE c.relnamespace = to_regnamespace('history')
                    AND c.relkind IN ('r', 'v', 'm', 'p', 'f')
                    AND (has_table_privilege(%s, c.oid,
                           'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                         OR has_any_column_privilege(%s, c.oid,
                           'SELECT,INSERT,UPDATE,REFERENCES')))
                """,
                role,
                role,
            ),
            f"{role} has history table or column privileges",
        )


def existing_roles(conn: psycopg.Connection, names: tuple[str, ...]) -> set[str]:
    rows = conn.execute(
        "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (list(names),)
    ).fetchall()
    return {row[0] for row in rows}


def history_version(conn: psycopg.Connection) -> str:
    """``0031`` or ``0032`` as recorded in ``schema_migrations``, checksums verified."""
    recorded = dict(
        conn.execute(
            "SELECT version, checksum FROM public.schema_migrations"
            " WHERE version IN ('0031', '0032')"
        ).fetchall()
    )
    _require(
        recorded.get("0031") == MIGRATION_CHECKSUM,
        "0031 is not recorded with the reviewed checksum",
    )
    if "0032" not in recorded:
        return "0031"
    _require(
        recorded["0032"] == RESTRICTED["0032"],
        "0032 is recorded with an unreviewed checksum",
    )
    return "0032"


def check_history_state(
    conn: psycopg.Connection,
    *,
    owner: str = OWNER_ROLE,
    pipeline: str = PIPELINE_ROLE,
) -> str:
    """Refuse unless ``history`` is exactly what the recorded version creates.

    Checks ownership, fingerprint, view definitions, privileges and grants; returns the
    version (``0031`` or ``0032``).
    """
    with conn.transaction():
        _require(
            conn.execute("SELECT to_regnamespace('history') IS NOT NULL").fetchone()[0],
            "history schema is missing",
        )
        version = history_version(conn)
        _check_ownership(conn, owner)
        found = history_fingerprint(conn)
        pinned = FINGERPRINTS[version]
        differing = [k for k in found if found[k] != pinned.get(k)]
        _require(not differing, f"history schema differs in: {', '.join(differing)}")
        _check_views(conn)
        _check_privileges(conn, owner, pipeline)
        _check_grants(conn)
    return version


def active_production_release(conn: psycopg.Connection) -> str:
    rows = conn.execute(
        "SELECT release_id FROM public.season_releases"
        " WHERE environment = 'production' AND status = 'active'"
    ).fetchall()
    _require(len(rows) == 1, "expected exactly one active Production release")
    return rows[0][0]


def apply_production_history(
    conn_url: str, migrations: list[Migration], expected_active_release: str
) -> MigrationResult:
    """Apply only 0031 to Production, or re-verify it; one transaction either way."""
    files = {m.version: m for m in migrations}
    _require(
        "0031" in files and files["0031"].checksum == MIGRATION_CHECKSUM,
        "0031 differs from the reviewed migration",
    )
    # Leaving the block on an exception rolls back schema and ledger row together.
    with psycopg.connect(conn_url) as conn:
        _require(
            conn.execute(
                "SELECT to_regclass('public.games') IS NOT NULL"
                " AND to_regclass('public.schema_migrations') IS NOT NULL"
            ).fetchone()[0],
            "refusing uninitialized target",
        )
        _require(
            conn.execute("SELECT session_user, current_user").fetchone()
            == (OWNER_ROLE, OWNER_ROLE),
            f"migration requires role {OWNER_ROLE}",
        )
        conn.execute("LOCK TABLE public.schema_migrations IN SHARE ROW EXCLUSIVE MODE")
        _require(
            active_production_release(conn) == expected_active_release,
            "active Production release differs from the expected one",
        )
        installed = dict(
            conn.execute(
                "SELECT version, checksum FROM public.schema_migrations"
            ).fetchall()
        )
        _require(
            not set(installed) - set(files) - {"0000"}
            and all(
                installed.get(v) == m.checksum
                for v, m in files.items()
                if v != "0031" and (v not in RESTRICTED or v in installed)
            )
            and installed.get("0031", MIGRATION_CHECKSUM) == MIGRATION_CHECKSUM,
            "Production migration history differs from reviewed state",
        )
        applied: list[str] = []
        if "0031" not in installed:
            _require(
                conn.execute("SELECT to_regnamespace('history') IS NULL").fetchone()[0],
                "history schema already exists without a recorded 0031",
            )
            migration = files["0031"]
            conn.execute(migration.sql)
            conn.execute(
                "INSERT INTO public.schema_migrations (version, name, checksum)"
                " VALUES (%s, %s, %s)",
                (migration.version, migration.name, migration.checksum),
            )
            applied.append(migration.version)
        check_history_state(conn)
    held = [v for v in files if v in RESTRICTED and v not in installed]
    return MigrationResult(applied, held)


def apply_restricted(
    conn: psycopg.Connection,
    migrations: list[Migration],
    version: str,
    *,
    owner: str | None,
    pipeline: str,
    ledger: LedgerPin | None,
    expected_active_release: str | None = None,
    lock_timeout: str = "10s",
) -> list[str]:
    """Apply one restricted migration in one transaction, or re-verify it.

    The connection-level core shared by real targets and the disposable rehearsal; the
    caller has already checked the target. ``owner`` None means the login itself. The
    ledger pin and active release gate the apply only, so a rerun verifies the schema
    alone and still passes after later manifests.
    """
    # Imported here: the history package imports the archive package, which imports
    # the migration runner.
    from cks_picks_cfb.season.history.projection import ADVISORY_LOCK_KEY

    files = {m.version: m for m in migrations}
    _require(
        version in RESTRICTED
        and version in files
        and files[version].checksum == RESTRICTED[version],
        f"{version} is not the reviewed restricted migration",
    )
    _require(
        conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE,
        "restricted apply needs a connection outside a transaction",
    )
    with conn.transaction():
        session, current = conn.execute("SELECT session_user, current_user").fetchone()
        owner = owner or session
        _require(
            (session, current) == (owner, owner), f"migration requires role {owner}"
        )
        conn.execute("SELECT set_config('lock_timeout', %s, true)", (lock_timeout,))
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_KEY,))
        conn.execute("LOCK TABLE public.schema_migrations IN SHARE ROW EXCLUSIVE MODE")
        installed = dict(
            conn.execute(
                "SELECT version, checksum FROM public.schema_migrations"
            ).fetchall()
        )
        _require(
            not set(installed) - set(files) - {"0000"}
            and all(installed[v] == files[v].checksum for v in installed if v in files)
            and all(
                v in installed for v in files if v < version and v not in RESTRICTED
            ),
            "migration history differs from reviewed state",
        )
        if version in installed:
            check_history_state(conn, owner=owner, pipeline=pipeline)
            return []
        _require(
            check_history_state(conn, owner=owner, pipeline=pipeline) == "0031",
            "target is not at 0031",
        )
        if ledger is not None:
            head = conn.execute(
                "SELECT seq, manifest_sha256 FROM history.manifest_head"
                " ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            events = conn.execute("SELECT count(*) FROM history.event").fetchone()[0]
            _require(
                head == (ledger.seq, ledger.manifest_sha256)
                and events == ledger.events,
                "ledger head or event count differs from the reviewed approval",
            )
        if expected_active_release is not None:
            _require(
                active_production_release(conn) == expected_active_release,
                "active Production release differs from the expected one",
            )
        migration = files[version]
        conn.execute(migration.sql)
        conn.execute(
            "INSERT INTO public.schema_migrations (version, name, checksum)"
            " VALUES (%s, %s, %s)",
            (migration.version, migration.name, migration.checksum),
        )
        check_history_state(conn, owner=owner, pipeline=pipeline)
    return [version]


def apply_restricted_target(
    conn_url: str,
    directory: Path,
    version: str,
    target: str,
    *,
    expected_active_release: str | None = None,
) -> list[str]:
    """Check the URL of ``preview``, ``production`` or ``local``, then apply."""
    migrations = discover_migrations(directory)
    verify_restricted(directory, migrations)
    if target == "preview":
        check_preview_url(conn_url, os.environ)
        owner, pipeline, ledger = (
            PREVIEW_OWNER_ROLE,
            PREVIEW_PIPELINE_ROLE,
            REVIEWED_LEDGER,
        )
    elif target == "production":
        _require(
            expected_active_release, "Production requires the expected active release"
        )
        check_production_url(conn_url, os.environ)
        owner, pipeline, ledger = OWNER_ROLE, PIPELINE_ROLE, REVIEWED_LEDGER
    else:
        _require(target == "local", f"unknown restricted target: {target}")
        require_local_target(conn_url, os.environ)
        owner, pipeline, ledger = None, "cks_pipeline", None
    with psycopg.connect(conn_url, autocommit=True) as conn:
        return apply_restricted(
            conn,
            migrations,
            version,
            owner=owner,
            pipeline=pipeline,
            ledger=ledger,
            expected_active_release=expected_active_release
            if target == "production"
            else None,
        )
