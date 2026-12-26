"""Create the throwaway databases that may be bootstrapped with restricted migrations.

The one place a bootstrap token is written to a database. It only ever comments a
database it has just created itself, so an existing database is never stamped.
"""

from __future__ import annotations

import os
import re
import secrets
import uuid
from dataclasses import dataclass

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from cks_picks_cfb.db.migrations import (
    DisposableBootstrap,
    MigrationError,
    require_local_target,
)

_NAME_RE = re.compile(r"[a-z][a-z0-9_]{1,62}")


@dataclass(frozen=True)
class DisposableDatabase:
    name: str
    url: str  # the server URL with this database; may carry the server password
    bootstrap: DisposableBootstrap


def create_disposable_database(
    server_url: str,
    *,
    name: str | None = None,
    owner: str | None = None,
    template: str | None = None,
    token: str | None = None,
) -> DisposableDatabase:
    """``CREATE DATABASE`` on a local server, then stamp it with the bootstrap token.

    An existing ``name`` fails at ``CREATE DATABASE``, before anything is stamped.
    """
    require_local_target(server_url, os.environ)
    name = name or f"disposable_{uuid.uuid4().hex}"
    if not _NAME_RE.fullmatch(name):
        raise MigrationError(f"invalid database name: {name!r}")
    token = token or f"cks_bootstrap:{secrets.token_hex(32)}"
    statement = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
    if owner:
        statement += sql.SQL(" OWNER {}").format(sql.Identifier(owner))
    if template:
        statement += sql.SQL(" TEMPLATE {}").format(sql.Identifier(template))
    with psycopg.connect(server_url, autocommit=True) as conn:
        conn.execute(statement)
        conn.execute(
            sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                sql.Identifier(name), sql.Literal(token)
            )
        )
    return DisposableDatabase(
        name, make_conninfo(server_url, dbname=name), DisposableBootstrap(token)
    )


def drop_database(server_url: str, name: str) -> None:
    """Force-drop a database on a local server."""
    require_local_target(server_url, os.environ)
    with psycopg.connect(server_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                sql.Identifier(name)
            )
        )
