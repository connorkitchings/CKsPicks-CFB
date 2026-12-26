"""Rewind a bootstrapped disposable database to an earlier ``history`` state."""

from __future__ import annotations

from pathlib import Path

import psycopg

MIGRATION_0031 = (
    Path(__file__).resolve().parents[1] / "contracts/migrations/0031_history_schema.sql"
)


def drop_history(conn: psycopg.Connection) -> None:
    """The pre-0031 state: no ``history`` schema and neither row recorded."""
    conn.execute("DROP SCHEMA IF EXISTS history CASCADE")
    conn.execute(
        "DELETE FROM public.schema_migrations WHERE version IN ('0031', '0032')"
    )


def rewind_to_0031(conn: psycopg.Connection) -> None:
    """Exactly 0031, run and recorded by the connection's role (the history owner)."""
    text = MIGRATION_0031.read_text(encoding="utf-8")
    with conn.transaction():
        drop_history(conn)
        conn.execute(text)
        conn.execute(
            "INSERT INTO public.schema_migrations (version, name, checksum) VALUES"
            " ('0031', %s, encode(sha256(convert_to(%s, 'UTF8')), 'hex'))",
            (MIGRATION_0031.name, text),
        )
