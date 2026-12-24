#!/usr/bin/env python3
"""Owner-approved (G4a) read-only dry run of game results and grades as ledger proposals.

Each stage is its own process with one credential family (``run_scoped.py --scope``).
``neon`` and ``lake`` refuse to start unless ``CKS_CREDENTIAL_SCOPE`` is their scope.

0. ``--stage verify`` (``offline``; ``--ledger-dir``): writes ``population-check.json``,
   which the two read stages require (``--population-check``).
1. ``--stage neon`` (``history-read``; needs ``DATABASE_URL``, ``--reviewed-commit``):
   writes ``neon.json``, ``neon-receipts.json`` and ``neon-state.json``.
2. ``--stage lake`` (``lake-read``; ``--reviewed-commit``, ``--neon-file``): writes
   ``lake.json`` and ``lake-receipts.json``.
3. ``--stage assemble`` (``offline``; ``--neon-file --lake-file --ledger-dir``): writes
   ``events.jsonl``, ``coverage.json``, ``plan-ledger/`` and ``plan.json``.
4. ``--stage project`` (``offline``; ``--ledger-dir --planned-dir``): disposable
   PostgreSQL only; writes ``projection.json``.
5. ``--stage compare`` (``offline``; ``--first --second``): writes ``determinism.json``.

``--out-dir`` must be a mode 0700 directory outside every worktree of this repository.
Stdout carries counts, sizes and digests only; on failure stderr carries the exception
type and location only, and the traceback goes to ``<out>/error.log``. Nothing is ever
written to R2, Neon or the ledger.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import stat
import subprocess
import sys
import traceback
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts, on demand

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive.coverage_lake import load_deny_set
from cks_picks_cfb.season.history.events import sha256_hex
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.outcomes.assemble import assemble
from cks_picks_cfb.season.history.outcomes.lake import read_lake_outcomes
from cks_picks_cfb.season.history.outcomes.neon import read_neon_outcomes
from cks_picks_cfb.season.history.outcomes.plan import (
    EXPECTED_HEAD,
    EXPECTED_SEQ,
    plan_append,
)
from cks_picks_cfb.season.history.outcomes.policy import (
    G4A_REFERENCE,
    OutcomeReadPolicy,
)
from cks_picks_cfb.season.history.outcomes.population import (
    CONFIG_SHA256,
    load_population,
    verify_against_ledger,
)
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    content_hash,
    measure_history_size,
    reconcile,
)

DRAFT_SQL = ROOT / "contracts/drafts/0032_history_outcomes.sql"
STAGE_SCOPE = {
    "verify": "offline",
    "neon": "history-read",
    "lake": "lake-read",
    "assemble": "offline",
    "project": "offline",
    "compare": "offline",
}
STAGE_ARGS = {
    "verify": ("ledger_dir",),
    "neon": ("reviewed_commit", "population_check"),
    "lake": ("reviewed_commit", "population_check", "neon_file"),
    "assemble": ("neon_file", "lake_file", "ledger_dir"),
    "project": ("ledger_dir", "planned_dir"),
    "compare": ("first", "second"),
}
STAGE_OUTPUTS = {
    "verify": ("population-check.json",),
    "neon": ("neon.json", "neon-receipts.json", "neon-state.json"),
    "lake": ("lake.json", "lake-receipts.json"),
    "assemble": (
        "events.jsonl",
        "coverage.json",
        "plan-ledger",
        "plan.json",
    ),
    "project": ("projection.json",),
    "compare": ("determinism.json",),
}
COMPARED = ("neon.json", "lake.json", "events.jsonl", "coverage.json", "plan.json")
DATABASE_URL_VARS = ("DATABASE_URL", "PREVIEW_DATABASE_URL")
NEON_FILTERS = {
    "season_release_game_results": "authorized games, exact release association",
    "season_release_prediction_grades": "authorized games, exact release association",
    "game_results": "authorized games, season-matched games row",
    "prediction_grades": "authorized games, season-matched run and games row",
    "season_releases": "seasons 2025 and 2026",
    "ops.activation_history": "seasons 2025 and 2026",
    "catalog.dataset_versions": "dataset game_outcomes",
}


class RefusedError(Exception):
    """A gate failed; the message holds names only, never data."""


def foreign_credentials(stage: str, environ: Mapping[str, str]) -> list[str]:
    """Names of variables that do not belong in ``stage``'s process (names only)."""

    def foreign(name: str) -> bool:
        if stage == "neon":
            return name.startswith("CFB_R2_")
        if stage == "lake":
            return name in DATABASE_URL_VARS or name.startswith("CFB_R2_ARCHIVE_")
        return name in DATABASE_URL_VARS or name.startswith("CFB_R2_")

    return sorted(k for k in environ if foreign(k))


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def require_reviewed_commit(sha: str) -> None:
    if _git("rev-parse", "HEAD") != sha:
        raise RefusedError("HEAD differs from --reviewed-commit")
    if _git("status", "--porcelain"):
        raise RefusedError("working tree is not clean")


def prepare_out_dir(path: Path) -> Path:
    out = path.resolve()
    trees = [
        Path(line.removeprefix("worktree ")).resolve()
        for line in _git("worktree", "list", "--porcelain").splitlines()
        if line.startswith("worktree ")
    ]
    if any(out.is_relative_to(tree) for tree in (ROOT, *trees)):
        raise RefusedError("--out-dir must be outside the repository and its worktrees")
    if not out.exists():
        out.mkdir(mode=0o700, parents=True)
    if stat.S_IMODE(out.stat().st_mode) != 0o700:
        raise RefusedError("--out-dir must have mode 0700")
    return out


def _write(path: Path, data: bytes) -> str:
    """Create-only, owner-only write; returns the digest."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return sha256_hex(data)


def _write_json(path: Path, doc: Any) -> str:
    text = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _write(path, (text + "\n").encode("ascii"))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_bytes())


def _policy() -> OutcomeReadPolicy:
    return OutcomeReadPolicy(
        authorization=G4A_REFERENCE, held=load_deny_set(), population=load_population()
    )


def _reader(directory: Path) -> LedgerReader:
    from history_ledger import LocalStore

    return LedgerReader(LocalStore(directory))


# --------------------------------------------------------------------------- stages


def _neon(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    from inventory_game_coverage import neon_write_counters

    from cks_picks_cfb.season.archive.coverage_sources import assert_neon_identity
    from cks_picks_cfb.season.archive.inventory import (
        open_readonly_postgres_connection,
    )

    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RefusedError("DATABASE_URL is required for the neon stage")
    policy = _policy()
    with open_readonly_postgres_connection(url) as conn:
        assert_neon_identity(conn, "production")
        before = neon_write_counters(conn)
        with conn.cursor() as cur:
            result = read_neon_outcomes(cur, policy)
        conn.rollback()
        after = neon_write_counters(conn)
    _write_json(out / "neon-state.json", {"before": before, "after": after})
    sources = {
        name: {"rows": len(result[name]), "filter": text}
        for name, text in NEON_FILTERS.items()
    }
    empty = sorted(name for name, s in sources.items() if not s["rows"])
    _write_json(
        out / "neon-receipts.json", {"sources": sources, "empty_sources": empty}
    )
    return {
        "neon_sha256": _write_json(out / "neon.json", result),
        "rows": {name: s["rows"] for name, s in sources.items()},
        "empty_sources": empty,
    }


def _lake(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    from cks_picks_cfb.season.archive import coverage_lake as cl

    bucket = os.environ.get("CFB_R2_BUCKET", "").strip()
    if not bucket:
        raise RefusedError("CFB_R2_BUCKET is required for the lake stage")
    policy = _policy()
    catalog = _read_json(args.neon_file)["catalog.dataset_versions"]
    # Production bucket only: the Preview and source buckets are never authorized.
    reader = cl.LakeReader(
        cl.build_lake_client(os.environ), {"production": bucket}, policy.held
    )
    result = read_lake_outcomes(reader, bucket, policy, catalog)
    modified = result.pop("object_last_modified")
    summary = {
        "status": result["status"],
        "reason": result["reason"],
        "rows": len(result["rows"]),
        "skipped_versions": len(result["skipped_versions"]),
        "catalog_row": result["catalog_row"],
    }
    _write_json(
        out / "lake-receipts.json",
        summary | {"object_last_modified": None if modified is None else str(modified)},
    )
    return summary | {"lake_sha256": _write_json(out / "lake.json", result)}


def _ledger_events(directory: Path) -> list[dict[str, Any]]:
    return [
        {k: v for k, v in event.items() if k != "ledger_position"}
        for entry in _reader(directory).read()
        for event in entry.events
    ]


def _verify_stage(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    checks = verify_against_ledger(load_population(), _ledger_events(args.ledger_dir))
    doc = {"population_sha256": CONFIG_SHA256, "checks": checks}
    return {"population_check_sha256": _write_json(out / "population-check.json", doc)}


def _require_population_check(path: Path) -> None:
    if _read_json(path).get("population_sha256") != CONFIG_SHA256:
        raise RefusedError("--population-check is for a different pinned population")


def _assemble(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    population = load_population()
    events = _ledger_events(args.ledger_dir)
    verify_against_ledger(population, events)
    assembly = assemble(
        population, _read_json(args.neon_file), _read_json(args.lake_file), events
    )
    # Assembly order is ledger order: re-sorting would break correction chains.
    stream = b"".join(e.to_canonical_bytes() for e in assembly.events)
    digest = _write(out / "events.jsonl", stream)
    coverage = _write_json(out / "coverage.json", assembly.coverage)
    plan = plan_append(
        args.ledger_dir,
        assembly.events,
        out / "plan-ledger",
        expected_head=EXPECTED_HEAD,
        expected_seq=EXPECTED_SEQ,
    )
    _write_json(out / "plan.json", plan)
    return {
        "events": len(assembly.events),
        "events_by_type": plan["events_by_type"],
        "events_sha256": digest,
        "coverage_sha256": coverage,
        "new_head": plan["new_head"],
        "total_bytes": plan["total_bytes"],
        "headroom": plan["headroom"],
    }


def _sizes(conn: Any) -> dict[str, Any]:
    row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
    sizes = {"database_bytes": int(row[0]), "history": measure_history_size(conn)}
    conn.rollback()
    return sizes


def _rows(conn: Any, query: str) -> list[dict[str, Any]]:
    cursor = conn.execute(query)
    names = [column.name for column in cursor.description]
    rows = [dict(zip(names, raw, strict=True)) for raw in cursor.fetchall()]
    conn.rollback()
    return rows


def _existing_view_counts(conn: Any) -> dict[str, Any]:
    """Whether the 0031 views alone give one current row per logical key."""
    return {
        view: _rows(
            conn,
            "SELECT COALESCE(sum(n), 0)::int AS rows,"
            " count(*)::int AS distinct_logical_keys,"
            " COALESCE(sum(n) FILTER (WHERE contents > 1), 0)::int"
            " AS rows_in_conflicted_keys FROM (SELECT count(*) AS n,"
            " count(DISTINCT payload ->> 'content_digest') AS contents"
            f" FROM history.{view} GROUP BY logical_key) k",  # noqa: S608
        )[0]
        for view in ("result", "grade")
    }


def _draft_view_counts(conn: Any) -> dict[str, Any]:
    counts: dict[str, Any] = {
        view: _rows(
            conn,
            "SELECT count(*)::int AS rows,"
            " count(*) FILTER (WHERE conflicted)::int AS conflicted,"
            " count(*) FILTER (WHERE chain_length > 1)::int AS corrected"
            f" FROM history.{view}",  # noqa: S608
        )[0]
        for view in ("result_record", "grade_record")
    }
    counts["game_result_current"] = _rows(
        conn,
        "SELECT count(*)::int AS rows,"
        " count(*) FILTER (WHERE conflicted)::int AS conflicted"
        " FROM history.game_result_current",
    )[0]
    counts["outcome_conflict"] = _rows(
        conn,
        "SELECT kind, count(*)::int AS rows FROM history.outcome_conflict"
        " GROUP BY kind ORDER BY kind",
    )
    counts["outcome_coverage"] = _rows(
        conn, "SELECT * FROM history.outcome_coverage ORDER BY season, season_type"
    )
    return counts


def _project(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster

    original, planned = _reader(args.ledger_dir), _reader(args.planned_dir)
    with DisposablePgCluster() as cluster:
        first = cluster.create_database("history")
        second = cluster.create_database("rebuild")
        with cluster.connect(second, user="cks_owner") as conn:
            HistoryProjector(conn).load(planned)
            rebuilt = content_hash(conn)
            conn.rollback()
        with cluster.connect(first, user="cks_owner") as conn:
            HistoryProjector(conn).load(original)
            before = _sizes(conn)
            appended = HistoryProjector(conn).load(planned).loaded
            after = _sizes(conn)
            digest = content_hash(conn)
            conn.rollback()
            report = reconcile(conn, planned)
            conn.rollback()
            if digest != rebuilt:
                raise RefusedError("independent rebuild hash differs")
            if not report.in_sync or report.pending_seqs:
                raise RefusedError(
                    "projection does not reconcile with the staged ledger"
                )
            existing = _existing_view_counts(conn)
            conn.execute(DRAFT_SQL.read_text(encoding="utf-8"))
            conn.commit()
            doc = {
                "events_by_type": report.neon_counts,
                "appended_manifests": list(appended),
                "content_hash": digest,
                "rebuild_hash": rebuilt,
                "head": list(report.neon_head),
                "sizes_original": before,
                "sizes_appended": after,
                "sizes_with_draft_views": _sizes(conn),
                "views_0031": existing,
                "views_draft_0032": _draft_view_counts(conn),
            }
    return {
        "projection_sha256": _write_json(out / "projection.json", doc),
        "events": sum(doc["events_by_type"].values()),
        "content_hash": doc["content_hash"],
        "database_bytes": doc["sizes_appended"]["database_bytes"],
    }


def _compare(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    passes = (args.first.resolve(), args.second.resolve())
    if passes[0] == passes[1]:
        raise RefusedError("--first and --second must differ")
    digests = {
        name: [sha256_hex((root / name).read_bytes()) for root in passes]
        for name in COMPARED
    }
    states = [
        state[moment]
        for state in (_read_json(root / "neon-state.json") for root in passes)
        for moment in ("before", "after")
    ]
    differences = [name for name, pair in digests.items() if pair[0] != pair[1]]
    if len({s["database_size_bytes"] for s in states}) > 1:
        differences.append("database_size_bytes")
    tables = sorted(set().union(*(s["tables"] for s in states)))
    differences += [
        f"write_counters:{table}"
        for table in tables
        if any(s["tables"].get(table) != states[0]["tables"].get(table) for s in states)
    ]
    doc = {"files": digests, "differences": differences}
    _write_json(out / "determinism.json", doc)
    return {
        "identical": not differences,
        "differences": differences,
        "sha256": {name: pair[0] for name, pair in digests.items()},
    }


_STAGES = {
    "verify": _verify_stage,
    "neon": _neon,
    "lake": _lake,
    "assemble": _assemble,
    "project": _project,
    "compare": _compare,
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--reviewed-commit", help="neon/lake: the reviewed HEAD SHA")
    p.add_argument("--neon-file", type=Path, help="lake/assemble: neon.json")
    p.add_argument("--lake-file", type=Path, help="assemble: lake.json")
    p.add_argument(
        "--ledger-dir", type=Path, help="verify/assemble/project: downloaded ledger"
    )
    p.add_argument("--population-check", type=Path, help="neon/lake: verify output")
    p.add_argument("--planned-dir", type=Path, help="project: <out>/plan-ledger")
    p.add_argument("--first", type=Path, help="compare: first pass directory")
    p.add_argument("--second", type=Path, help="compare: second pass directory")
    return p


def _run(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    if missing := [a for a in STAGE_ARGS[args.stage] if getattr(args, a) is None]:
        names = ", ".join("--" + a.replace("_", "-") for a in missing)
        raise RefusedError(f"stage {args.stage} requires {names}")
    if "reviewed_commit" in STAGE_ARGS[args.stage]:
        require_reviewed_commit(args.reviewed_commit)
    if "population_check" in STAGE_ARGS[args.stage]:
        _require_population_check(args.population_check)
    if present := [n for n in STAGE_OUTPUTS[args.stage] if (out / n).exists()]:
        raise RefusedError(f"refusing to overwrite existing outputs: {present}")
    return _STAGES[args.stage](args, out)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scope = os.environ.get(SCOPE_ENV_VAR)
    # The database and lake stages must run scoped, so .env is never loaded silently.
    required = args.stage in ("neon", "lake")
    if scope != STAGE_SCOPE[args.stage] and (required or scope is not None):
        print(
            f"stage {args.stage} requires scope {STAGE_SCOPE[args.stage]}",
            file=sys.stderr,
        )
        return 2
    if foreign := foreign_credentials(args.stage, os.environ):
        print(
            f"refusing stage {args.stage} with foreign variables: {foreign}",
            file=sys.stderr,
        )
        return 2
    umask, disabled = os.umask(0o077), logging.root.manager.disable
    logging.disable(logging.CRITICAL)  # library messages could carry values
    out: Path | None = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out = prepare_out_dir(args.out_dir)
            summary = _run(args, out)
    except RefusedError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except BaseException as exc:  # noqa: BLE001 - never echo a message or a value
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        print(
            f"{type(exc).__name__} at {frame.filename}:{frame.lineno}", file=sys.stderr
        )
        if out is not None:
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
            with os.fdopen(os.open(out / "error.log", flags, 0o600), "w") as log:
                traceback.print_exception(exc, file=log)
        return 1
    finally:
        logging.disable(disabled)
        os.umask(umask)
    print(json.dumps({"stage": args.stage, **summary}, sort_keys=True))
    return 1 if summary.get("identical") is False else 0


if __name__ == "__main__":
    sys.exit(main())
