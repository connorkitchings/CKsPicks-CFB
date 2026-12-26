#!/usr/bin/env python3
"""Certify game-history coverage from R2, a downloaded ledger, Preview or Production.

Read only everywhere. Each run builds the report twice from two independent reads and
requires identical bytes; ``--compare`` additionally requires the bytes of an earlier
report, which is how the three sources are shown to agree.

``--source`` and the ``run_scoped.py --scope`` it needs:

* ``ledger-dir`` (``offline``): a downloaded ledger in ``--ledger-dir``; SQL runs on a
  disposable PostgreSQL built from those same objects.
* ``r2`` (``archive-read``): the same, read from the ``game_history`` R2 archive.
* ``preview`` / ``production`` (``history-read``): ``DATABASE_URL`` is that target's
  pipeline-role URL; events and counts are read from it in a read-only transaction.

``--out-dir`` (mode 0700, outside every worktree) receives ``certification-<source>.json``
(identical across sources) and ``run-<source>.json`` (what this run checked).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

import psycopg
from history_ledger import LocalStore
from history_outcomes_dry_run import (
    RefusedError,
    prepare_out_dir,
    require_reviewed_commit,
)
from psycopg.conninfo import conninfo_to_dict

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.migrations import MigrationError
from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster
from cks_picks_cfb.season.archive.r2_store import (
    R2ArchiveConfig,
    R2ArchiveStoreReader,
)
from cks_picks_cfb.season.history import certification
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.projection import HistoryProjector

DENOMINATORS = ROOT / "conf/history/certification_denominators_v1.json"
SOURCE_SCOPE = {
    "ledger-dir": "offline",
    "r2": "archive-read",
    "preview": "history-read",
    "production": "history-read",
}
#: target -> (URL guard, history owner, pipeline login)
TARGETS = {
    "preview": (
        guard.check_preview_url,
        guard.PREVIEW_OWNER_ROLE,
        guard.PREVIEW_PIPELINE_ROLE,
    ),
    "production": (
        guard.check_production_url,
        guard.OWNER_ROLE,
        guard.PIPELINE_ROLE,
    ),
}


def open_reader() -> R2ArchiveStoreReader:
    return R2ArchiveStoreReader(R2ArchiveConfig.reader_from_env(mode="game_history"))


def from_ledger(store, pin, pinned) -> tuple[bytes, bytes]:
    """Two independent reads of the ledger, reconciled with a disposable projection."""
    reader = LedgerReader(store)
    with DisposablePgCluster() as cluster:
        database = cluster.create_database("certify")
        with cluster.connect(database, user="cks_owner", autocommit=True) as conn:
            HistoryProjector(conn).load(reader)
            first, second = (
                certification.certify(
                    certification.read_ledger(reader, pin), conn, pin, pinned
                )
                for _ in range(2)
            )
    return first, second


def connect_read_only(url: str) -> psycopg.Connection:
    """``read_only`` and repeatable read apply to each explicit transaction only."""
    conn = psycopg.connect(url, autocommit=True)
    conn.read_only = True
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    return conn


def from_database(conn, pin, pinned, *, owner: str, pipeline: str) -> bytes:
    """One consistent read-only snapshot of a 0032 projection."""
    with conn.transaction():
        version = guard.check_history_state(conn, owner=owner, pipeline=pipeline)
        if version != "0032":
            raise RefusedError("target is not at 0032")
        entries = certification.read_projection(conn, pin)
        return certification.certify(entries, conn, pin, pinned)


def _create(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def run(args: argparse.Namespace) -> dict:
    source = args.source
    if os.environ.get(SCOPE_ENV_VAR) != SOURCE_SCOPE[source]:
        raise RefusedError(f"source {source} requires scope {SOURCE_SCOPE[source]}")
    if (source == "ledger-dir") != (args.ledger_dir is not None):
        raise RefusedError("--ledger-dir goes with --source ledger-dir only")
    if source != "ledger-dir":
        if not args.reviewed_commit:
            raise RefusedError("--reviewed-commit is required")
        require_reviewed_commit(args.reviewed_commit)
    pin = certification.load_pin(args.pin)
    pinned = certification.load_denominators(args.denominators, ROOT)
    out = prepare_out_dir(args.out_dir)
    report_path = out / f"certification-{source}.json"
    run_path = out / f"run-{source}.json"
    if report_path.exists() or run_path.exists():
        raise RefusedError("refusing to overwrite existing outputs")

    receipt = {"source": source, "reviewed_commit": args.reviewed_commit}
    if source in TARGETS:
        check_url, owner, pipeline = TARGETS[source]
        url = os.environ.get("DATABASE_URL", "")
        receipt["target_digest"] = check_url(url, os.environ)
        if not (
            urlsplit(url).username == pipeline
            and conninfo_to_dict(url).get("user") == pipeline
        ):
            raise RefusedError(f"DATABASE_URL is not the {pipeline} login")
        with connect_read_only(url) as conn:
            first, second = (
                from_database(conn, pin, pinned, owner=owner, pipeline=pipeline)
                for _ in range(2)
            )
    elif source == "r2":
        with open_reader() as store:
            first, second = from_ledger(store, pin, pinned)
    else:
        first, second = from_ledger(LocalStore(args.ledger_dir), pin, pinned)

    if first != second:
        raise RefusedError("two builds of the report differ")
    if args.compare is not None and args.compare.read_bytes() != first:
        raise RefusedError("report differs from the --compare report")
    receipt |= {
        "report_sha256": hashlib.sha256(first).hexdigest(),
        "pin_seq": pin.seq,
        "built_twice_identical": True,
        "sql_reconciled": True,
        "compared_identical": args.compare is not None,
    }
    _create(report_path, first)
    _create(run_path, (json.dumps(receipt, sort_keys=True) + "\n").encode("ascii"))
    return {k: v for k, v in receipt.items() if k != "target_digest"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, choices=sorted(SOURCE_SCOPE))
    parser.add_argument("--pin", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--denominators", type=Path, default=DENOMINATORS)
    parser.add_argument("--ledger-dir", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--reviewed-commit", help="all but ledger-dir: a clean HEAD")
    args = parser.parse_args(argv)
    try:
        summary = run(args)
    except (RefusedError, certification.CertificationError, MigrationError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - never echo a message or a value
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        print(
            f"{type(exc).__name__} at {frame.filename}:{frame.lineno}", file=sys.stderr
        )
        return 1
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
