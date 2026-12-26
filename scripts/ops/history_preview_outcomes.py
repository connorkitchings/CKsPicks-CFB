#!/usr/bin/env python3
"""Preview entry point of the outcome manifest load (see ``history_outcomes_load.py``).

``DATABASE_URL`` must be the ``cks_preview_pipeline`` URL of the pinned Preview target.
The database must show the Preview serving and activation digest committed at the Track L
load, and the full 0031 or 0032 state check (owner ``cks_preview_migrator``), plus the
privileges and triggers of the current role.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

# ruff: noqa: E402 -- the loader checks the credential scope before any other import
import history_outcomes_load as loader

from cks_picks_cfb.db import production_history as guard

TABLES = ("history.event", "history.manifest_head")


def pinned() -> loader.Expected:
    receipt = loader._read_json(loader.TRACK_L / "preview-preflight.json")
    return loader.pinned(receipt["pipeline"]["serving_digest"])


def _privileges(conn: Any) -> None:
    for table in TABLES:
        for privilege in (
            "SELECT",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TRUNCATE",
            "REFERENCES",
            "TRIGGER",
        ):
            held = conn.execute(
                "SELECT has_table_privilege(current_user, %s, %s)", (table, privilege)
            ).fetchone()[0]
            if privilege in ("UPDATE", "REFERENCES"):  # also grantable per column
                held = (
                    held
                    or conn.execute(
                        "SELECT has_any_column_privilege(current_user, %s, %s)",
                        (table, privilege),
                    ).fetchone()[0]
                )
            loader.require(
                held == (privilege in ("SELECT", "INSERT")),
                f"unexpected {privilege} privilege on {table}",
            )
        triggers = {
            r[0]
            for r in conn.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = %s::regclass"
                " AND NOT tgisinternal AND tgenabled = 'O'",
                (table,),
            )
        }
        second = (
            {"event_manifest"}
            if table == "history.event"
            else {"manifest_chain", "manifest_complete"}
        )
        loader.require(
            {"no_mutation", "no_truncate"} | second <= triggers,
            f"history trigger missing or disabled on {table}",
        )
    web = dict(
        conn.execute(
            "SELECT rolname, has_schema_privilege(rolname, 'history', 'USAGE')"
            " FROM pg_roles WHERE rolname LIKE 'cks%%web%%'"
        ).fetchall()
    )
    loader.require("cks_web" in web, "role cks_web is missing")
    loader.require(not any(web.values()), "a web role has history schema usage")


def check_schema(conn: Any, expected: loader.Expected) -> dict[str, Any]:
    _privileges(conn)
    guard.check_history_state(
        conn, owner=guard.PREVIEW_OWNER_ROLE, pipeline=guard.PREVIEW_PIPELINE_ROLE
    )
    return {}


TARGET = loader.Target(
    name="Preview",
    role="cks_preview_pipeline",
    prefix="",
    check_url=lambda url, environ: guard.check_preview_url(url, environ),
    check_schema=check_schema,
)


def main(argv: list[str] | None = None, expected: loader.Expected | None = None) -> int:
    return loader.main(TARGET, argv, (lambda: expected) if expected else pinned)


if __name__ == "__main__":
    sys.exit(main())
