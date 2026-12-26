#!/usr/bin/env python3
"""Production preflight, load and verification of the ``history.*`` projection.

``--check-ledger`` runs offline on the downloaded ledger in ``<root>/ledger``.
The other modes connect only to the pinned Production target. Migration 0031 is
applied separately by ``migrate_db.py --production-history-only``.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

enforce_credential_scope()

# ruff: noqa: E402 -- enforce credential isolation before DB imports
import psycopg
from history_ledger import LocalStore, require, write_json
from history_preview import serving_digest, state

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.migrations import (
    RESTRICTED,
    MigrationError,
    discover_migrations,
)
from cks_picks_cfb.season.archive.errors import SeasonArchiveError
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    measure_history_size,
    ordered_hash,
    reconcile,
)

EVIDENCE = ROOT / "docs/plans/2026-12-23/evidence/track-l-g2"
ROLES = {"pipeline": guard.PIPELINE_ROLE, "owner": guard.OWNER_ROLE}
EXPECTED_GROWTH_BYTES = 101_662_720  # measured on Preview
CAPACITY_MARGIN = 3  # operational safety margin, not a Neon requirement
_UNITS = {"B": 1, "kB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}


@dataclass(frozen=True)
class Baseline:
    """The committed ledger: its objects, head, event count and ordered hash."""

    objects: dict
    head: tuple[int, str]
    events: int
    hash: str


def committed_baseline(evidence=EVIDENCE):
    def read(name):
        return json.loads((evidence / name).read_bytes())

    loaded = read("preview-load.json")
    expected = (loaded["head"], loaded["events"], loaded["hash"])
    require(
        all(
            (r["head"], r["events"], r["hash"]) == expected
            for r in read("rebuilds.json")
        ),
        "committed evidence disagrees",
    )
    return Baseline(
        read("objects.json"), tuple(loaded["head"]), loaded["events"], loaded["hash"]
    )


def check_ledger(root, baseline):
    """Exact archived object set, then a clean chain from genesis at the head."""
    directory = root / "ledger"
    found = {
        p.relative_to(directory).as_posix(): p
        for p in directory.rglob("*")
        if p.is_symlink() or not p.is_dir()
    }
    require(set(found) == set(baseline.objects), "ledger object set differs")
    for key, path in found.items():
        require(not path.is_symlink(), "ledger contains a link")
        raw = path.read_bytes()
        require(
            len(raw) == baseline.objects[key]["size"]
            and hashlib.sha256(raw).hexdigest() == baseline.objects[key]["sha256"],
            "ledger object differs",
        )
    reader = LedgerReader(LocalStore(directory))
    report = reader.report()
    require(
        not any(
            (
                report.uncommitted,
                report.abandoned,
                report.orphan_segments,
                report.stranded_finals,
                report.unexpected_keys,
            )
        ),
        "unexpected ledger state",
    )
    rows = [
        (e["event_id"], *e["ledger_position"])
        for entry in reader.read()
        for e in entry.events
    ]
    require(
        (report.head_seq, report.head_sha256) == baseline.head
        and len(rows) == baseline.events
        and ordered_hash(rows) == baseline.hash,
        "ledger head, event count or hash differs",
    )
    return reader


def _parse_size(value, unit):
    """Bytes from a server setting, or None when absent, unreadable or not positive."""
    number = re.fullmatch(r"\s*(-?\d+)\s*([kMGT]?B)?\s*", value or "")
    base = re.fullmatch(r"(\d*)([kMGT]?B)", unit or "MB")
    if not number or not base or int(number[1]) <= 0:
        return None
    if number[2]:
        return int(number[1]) * _UNITS[number[2]]
    return int(number[1]) * int(base[1] or 1) * _UNITS[base[2]]


def neon_limit(conn):
    try:
        with conn.transaction():
            row = conn.execute(
                "SELECT setting, unit FROM pg_settings"
                " WHERE name = 'neon.max_cluster_size'"
            ).fetchone() or (
                conn.execute(
                    "SELECT current_setting('neon.max_cluster_size', true)"
                ).fetchone()[0],
                None,
            )
    except psycopg.Error:
        return None
    return _parse_size(*row)


def cluster_bytes(conn):
    """Size of all databases, or None (unknown) when any of them cannot be read."""
    try:
        with conn.transaction():
            total = conn.execute(
                "SELECT sum(pg_database_size(oid)) FROM pg_database"
            ).fetchone()[0]
    except psycopg.errors.InsufficientPrivilege:
        return None
    return int(total)


def capacity(current, neon, ceiling, complete):
    """The gate needs a known size and limit; unknown is never treated as room."""
    known = {
        source: value
        for source, value in (("neon.max_cluster_size", neon), ("owner", ceiling))
        if value is not None and value > 0
    }
    source = min(known, key=known.get) if known else None
    limit = known.get(source)
    growth = 0 if complete else EXPECTED_GROWTH_BYTES
    unknown = limit is None or current is None
    headroom = None if unknown else limit - current
    return {
        "current_bytes": current,
        "expected_growth_bytes": growth,
        "projected_bytes": None if current is None else current + growth,
        "limit_bytes": limit,
        "limit_source": source,
        "headroom_bytes": headroom,
        "passes": headroom is not None and headroom >= CAPACITY_MARGIN * growth,
    }


def migration_problems(status):
    """Disagreements between the recorded migrations and the reviewed files."""
    checksums = {
        m.version: m.checksum
        for m in discover_migrations(ROOT / "contracts/migrations")
    }
    problems = []
    if checksums.get("0031") != guard.MIGRATION_CHECKSUM:
        problems.append("0031 file differs from the reviewed migration")
    if any(checksums.get(v) != sha for v, sha in RESTRICTED.items()):
        problems.append("a restricted migration file differs from the reviewed one")
    if set(status["pending"]) - {"0031"} or status["changed"] or status["extra"]:
        problems.append("unexpected migration state")
    return problems


def _history_problems(conn, status):
    if "0031" in status["pending"]:
        return ["history exists while 0031 is pending"] if status["history"] else []
    try:
        guard.check_history_state(conn)
    except MigrationError as exc:
        return [str(exc)]
    return []


def _projection_complete(conn, baseline):
    head = conn.execute(
        "SELECT seq, manifest_sha256 FROM history.manifest_head"
        " ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    count = conn.execute("SELECT count(*) FROM history.event").fetchone()[0]
    return head == baseline.head and count == baseline.events


def _role_report(conn, role, status):
    """Roles the migration and load rely on; the owner preflight gates on them."""
    names = ("cks_pipeline", "cks_web", "cks_prod_web", guard.PIPELINE_ROLE)
    roles = guard.existing_roles(conn, names)
    status["cks_prod_web"] = "present" if "cks_prod_web" in roles else "absent"
    if role != "owner":
        return []
    member = {"cks_pipeline", guard.PIPELINE_ROLE} <= roles and conn.execute(
        "SELECT pg_has_role(%s, 'cks_pipeline', 'MEMBER')", (guard.PIPELINE_ROLE,)
    ).fetchone()[0]
    checks = {
        "role cks_pipeline is missing": "cks_pipeline" in roles,
        f"{guard.PIPELINE_ROLE} is not a member of cks_pipeline": member,
        "role cks_web is missing": "cks_web" in roles,
        "owner lacks database CREATE": "0031" not in status["pending"]
        or status["database_create"],
    }
    return [problem for problem, ok in checks.items() if not ok]


def preflight(conn, role, expected_release, ceiling, baseline):
    """Read-only inspection; ``problems`` is empty only when everything matches."""
    status = state(conn, ROLES[role])
    problems = migration_problems(status)
    history = _history_problems(conn, status)
    problems += history
    complete = False
    size = cluster_bytes(conn)
    with conn.transaction():
        problems += _role_report(conn, role, status)
        release = guard.active_production_release(conn)
        if status["history"] and not history and not problems:
            complete = _projection_complete(conn, baseline)
        limit = neon_limit(conn)
    if release != expected_release:
        problems.append("active Production release differs from the expected one")
    status["active_release"] = release
    status["capacity"] = capacity(size, limit, ceiling, complete)
    if not status["capacity"]["passes"]:
        problems.append("capacity gate failed, or size or limit unknown")
    if role == "pipeline":
        status["serving_digest"] = serving_digest(conn)
    status["problems"] = problems
    return status


def load(conn, root, digest, ceiling, baseline):
    reader = check_ledger(root, baseline)
    receipt = root / "preflight-pipeline.json"
    require(receipt.is_file(), "pipeline preflight receipt missing")
    original = json.loads(receipt.read_bytes())
    require(not original["problems"], "pipeline preflight did not pass")
    status = state(conn, guard.PIPELINE_ROLE)
    require(
        not migration_problems(status) and not status["pending"] and status["history"],
        "migration 0031 is not applied cleanly",
    )
    guard.check_history_state(conn)
    size = cluster_bytes(conn)
    with conn.transaction():
        release = guard.active_production_release(conn)
        limit = neon_limit(conn)
    require(
        original["target_digest"] == digest
        and original["active_release"] == release
        and original["serving_digest"] == serving_digest(conn),
        "Production target or serving state changed since preflight",
    )
    before = reconcile(conn, reader)
    require(before.in_sync, "projection drift, fork or Neon ahead; nothing written")
    gate = capacity(size, limit, ceiling, before.neon_head == before.r2_head)
    require(gate["passes"], "capacity gate failed, or size or limit unknown")
    projector = HistoryProjector(conn)
    result = projector.load(reader)
    check = require_complete(conn, reader, baseline)
    require(not projector.load(reader).loaded, "rerun wrote rows")
    require(serving_digest(conn) == original["serving_digest"], "serving state changed")
    return {
        "target_digest": digest,
        "active_release": release,
        "loaded": result.loaded,
        "head": check.neon_head,
        "hash": check.neon_hash,
        "events": sum(check.neon_counts.values()),
        "idempotent": True,
        "serving_unchanged": True,
        "capacity_before": gate,
        "sizes": measure_history_size(conn),
        "database_bytes_after": state(conn, guard.PIPELINE_ROLE)["bytes"],
    }


def require_complete(conn, reader, baseline):
    check = reconcile(conn, reader)
    require(
        check.in_sync
        and not check.pending_seqs
        and check.neon_head == check.r2_head == baseline.head
        and check.neon_hash == baseline.hash
        and sum(check.neon_counts.values()) == baseline.events,
        "Production projection differs from the ledger",
    )
    return check


def verify(conn, root, digest, baseline):
    reader = check_ledger(root, baseline)
    status = state(conn, guard.PIPELINE_ROLE)
    require(
        not migration_problems(status) and not status["pending"],
        "migration 0031 is not applied cleanly",
    )
    guard.check_history_state(conn)
    check = require_complete(conn, reader, baseline)
    with conn.transaction():
        sizes = measure_history_size(conn)
    return {
        "target_digest": digest,
        "head": check.neon_head,
        "hash": check.neon_hash,
        "events": sum(check.neon_counts.values()),
        "events_by_type": check.neon_counts,
        "sizes": sizes,
        "database_bytes": status["bytes"],
    }


def connect(url, *, read_only):
    """``read_only`` covers each explicit transaction, so every read must use one.

    No session setting is changed: a transaction pooler would pass it on to others.
    """
    conn = psycopg.connect(url, autocommit=True)
    if read_only:
        conn.read_only = True
    return conn


def main(argv=None):
    """Errors that may name the host are reported by class only."""
    try:
        _run(argv)
    except MigrationError as exc:
        raise SystemExit(str(exc)) from None
    except (psycopg.Error, SeasonArchiveError) as exc:
        raise SystemExit(type(exc).__name__) from None


def _run(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    for mode in ("--check-ledger", "--preflight", "--load", "--verify"):
        modes.add_argument(mode, action="store_true")
    parser.add_argument("--role", choices=sorted(ROLES))
    parser.add_argument("--expected-active-release")
    parser.add_argument("--capacity-limit-bytes", type=int)
    args = parser.parse_args(argv)
    if args.preflight != bool(args.role) or args.preflight != bool(
        args.expected_active_release
    ):
        parser.error("--preflight takes both --role and --expected-active-release")
    if args.capacity_limit_bytes is not None and not (args.preflight or args.load):
        parser.error("--capacity-limit-bytes applies to --preflight and --load")
    scope = "offline" if args.check_ledger else "history-read"
    require(
        os.environ.get(SCOPE_ENV_VAR) == scope
        and os.environ.get("PYTHON_DOTENV_DISABLED") == "1",
        f"isolated {scope} scope required",
    )
    root = args.root
    root.mkdir(mode=0o700, exist_ok=True)
    require(not root.stat().st_mode & 0o077, "root must be private (mode 700)")
    baseline = committed_baseline()

    if args.check_ledger:
        check_ledger(root, baseline)
        result = {
            "head": baseline.head,
            "hash": baseline.hash,
            "events": baseline.events,
            "objects": len(baseline.objects),
        }
        print(json.dumps(result, sort_keys=True))
        return
    name = (
        f"preflight-{args.role}.json"
        if args.preflight
        else "loaded.json"
        if args.load
        else "verified.json"
    )
    (root / name).unlink(missing_ok=True)  # never leave an earlier receipt standing
    url = os.environ.get("DATABASE_URL", "")
    digest = guard.check_production_url(url, os.environ)
    with connect(url, read_only=not args.load) as conn:
        if args.preflight:
            result = preflight(
                conn,
                args.role,
                args.expected_active_release,
                args.capacity_limit_bytes,
                baseline,
            )
            result["target_digest"] = digest
        elif args.load:
            result = load(conn, root, digest, args.capacity_limit_bytes, baseline)
        else:
            result = verify(conn, root, digest, baseline)
    write_json(root / name, result)
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "target_digest"}, sort_keys=True
        )
    )
    require(not result.get("problems"), "preflight failed")


if __name__ == "__main__":
    main()
