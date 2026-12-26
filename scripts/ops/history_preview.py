#!/usr/bin/env python3
"""Preview-only inspection and load from a verified local copy of the R2 chain.

``DATABASE_URL`` must point at the pinned Preview target over TLS; this is checked
before any connection, for the pipeline and the migrator login alike.
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

enforce_credential_scope()

# ruff: noqa: E402 -- enforce credential isolation before DB imports
import psycopg
from history_ledger import LocalStore, require, write_json

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.migrations import (
    RESTRICTED,
    MigrationError,
    discover_migrations,
)
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    measure_history_size,
    reconcile,
)


def target(url):
    parsed = urlsplit(url)
    require(
        parsed.hostname
        and parsed.hostname.endswith(".neon.tech")
        and parsed.path
        and parsed.path != "/",
        "unexpected database target",
    )
    return hashlib.sha256(
        (parsed.hostname.replace("-pooler.", ".") + parsed.path).encode()
    ).hexdigest()


def state(conn, role):
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        identity = conn.execute(
            "SELECT session_user, current_user, current_database()"
        ).fetchone()
        require(identity[:2] == (role, role), "unexpected role")
        require(
            conn.execute(
                "SELECT to_regclass('public.games') IS NOT NULL AND to_regclass('public.schema_migrations') IS NOT NULL"
            ).fetchone()[0],
            "uninitialized target",
        )
        versions = dict(
            conn.execute(
                "SELECT version, checksum FROM public.schema_migrations"
            ).fetchall()
        )
        files = {
            m.version: m.checksum
            for m in discover_migrations(ROOT / "contracts/migrations")
        }
        # A held restricted migration is neither pending nor extra.
        pending = sorted(files.keys() - versions.keys() - RESTRICTED.keys())
        changed = sorted(
            k for k in files.keys() & versions.keys() if files[k] != versions[k]
        )
        extra = sorted(versions.keys() - files.keys() - {"0000"})
        history = conn.execute(
            "SELECT to_regnamespace('history') IS NOT NULL"
        ).fetchone()[0]
        can_create = conn.execute(
            "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
        ).fetchone()[0]
        size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
        return {
            "role": role,
            "database_create": can_create,
            "pending": pending,
            "changed": changed,
            "extra": extra,
            "history": history,
            "bytes": size,
        }


def serving_digest(conn):
    from cks_picks_cfb.season.archive.coverage_lake import load_deny_set
    from cks_picks_cfb.season.history.adapters.catalog import (
        ACTIVATION_TABLE,
        CATALOG_TABLES,
    )
    from cks_picks_cfb.season.history.adapters.reads import read_table
    from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

    policy = HistoryReadPolicy(held=load_deny_set())
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = {
            t: read_table(conn.cursor(), policy, t)
            for t in (*CATALOG_TABLES, ACTIVATION_TABLE)
        }
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def load(conn, root, status):
    require(
        status["history"]
        and not any(status[k] for k in ("pending", "extra", "changed")),
        "unexpected migration state",
    )
    original = json.loads((root / "cks_preview_pipeline.json").read_bytes())
    require(
        status["target_digest"] == original["target_digest"]
        and serving_digest(conn) == original["serving_digest"],
        "Preview target or serving state changed",
    )
    for table in ("history.event", "history.manifest_head"):
        flags = [
            conn.execute(
                "SELECT has_table_privilege(current_user,%s,%s)", (table, op)
            ).fetchone()[0]
            for op in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
        ]
        require(
            flags == [True, True, False, False, False], "unexpected history privileges"
        )
        triggers = {
            r[0]
            for r in conn.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid=%s::regclass AND NOT tgisinternal AND tgenabled='O'",
                (table,),
            )
        }
        required = {"no_mutation", "no_truncate"} | (
            {"event_manifest"}
            if table == "history.event"
            else {"manifest_chain", "manifest_complete"}
        )
        require(required <= triggers, "history trigger missing")
    reader = LedgerReader(LocalStore(root / "ledger"))
    baseline = json.loads((root / "rebuild.json").read_bytes())
    report = reader.report()
    require(
        [report.head_seq, report.head_sha256] == baseline["head"]
        and baseline["events"] == 91567,
        "different ledger head",
    )
    before = reconcile(conn, reader)
    require(before.in_sync, "existing Preview drift")
    projector = HistoryProjector(conn)
    result = projector.load(reader)
    check = reconcile(conn, reader)
    require(
        check.in_sync
        and check.neon_head == check.r2_head
        and check.neon_hash == baseline["hash"]
        and sum(check.neon_counts.values()) == 91567,
        "Preview projection differs",
    )
    require(not projector.load(reader).loaded, "rerun wrote rows")
    require(serving_digest(conn) == original["serving_digest"], "serving state changed")
    sizes = measure_history_size(conn)
    return {
        "loaded": result.loaded,
        "hash": check.neon_hash,
        "head": check.neon_head,
        "events": sum(check.neon_counts.values()),
        "idempotent": True,
        "serving_unchanged": True,
        "sizes": sizes,
        "database_bytes_after": state(conn, status["role"])["bytes"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--migrator", action="store_true")
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--verify-rollback", action="store_true")
    args = parser.parse_args(argv)
    require(
        os.environ.get(SCOPE_ENV_VAR) == "history-read",
        "isolated Preview scope required",
    )
    require(not (args.migrator and args.load), "migrator cannot load")
    url = os.environ.get("DATABASE_URL", "")
    try:  # the pinned Preview target, before any connection
        digest = guard.check_preview_url(url, os.environ)
    except MigrationError as exc:
        raise SystemExit(str(exc)) from None
    role = "cks_preview_migrator" if args.migrator else "cks_preview_pipeline"
    with psycopg.connect(url, autocommit=True) as conn:
        status = state(conn, role)
        status["target_digest"] = digest
        if not args.migrator and not args.load:
            status["serving_digest"] = serving_digest(conn)
        if args.load:
            status.update(load(conn, args.root, status))
        name = "loaded.json" if args.load else role + ".json"
        if args.verify_rollback:
            previous = json.loads((args.root / name).read_bytes())
            require(
                previous["target_digest"] == status["target_digest"]
                and previous["pending"] == status["pending"]
                and previous["history"] == status["history"]
                and not status["changed"]
                and not status["extra"],
                "migration state changed",
            )
            name = role + "-rollback.json"
        write_json(args.root / name, status)
    print(
        json.dumps(
            {k: v for k, v in status.items() if k != "target_digest"}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
