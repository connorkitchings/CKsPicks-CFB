#!/usr/bin/env python3
"""Preview-only load of ledger manifests 7 and 8 (Track O outcomes) and its proof.

The baseline, target, object set and counts are constants; no flag or environment
variable changes them. Each stage is its own process under ``run_scoped.py --scope``:

1. ``--stage download`` (``archive-read``): read-only fetch into ``<out>/ledger``.
2. ``--stage check`` (``offline``): the download is exactly the pinned objects, both
   heads verify from genesis, and disposable PostgreSQL reproduces both hashes.
3. ``--stage preflight`` (``history-read``): read only; records the target digest.
4. ``--stage load`` (``history-read``): repeats the preflight checks, then appends the
   missing manifests. A rerun resumes from a verified prefix.
5. ``--stage verify`` (``history-read``): read only; every stored row against the ledger.
6. ``--stage repeat`` (``history-read``): loads again and requires zero additions.

``history-read`` stages need ``DATABASE_URL`` to be the ``cks_preview_pipeline`` URL.
The Preview database is identified by the ``cks_preview_pipeline`` role, a serving and
activation digest equal to the committed Preview value and a target that is not
Production's. Later stages require the target that preflight recorded.
Every stage except
``check`` requires ``--reviewed-commit`` equal to a clean HEAD. ``--out-dir`` is a mode
0700 directory outside every worktree. Output carries counts, sizes, digests and labels
only; on an unexpected error the traceback goes to ``<out>/error.log``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import traceback
import warnings
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

import history_production as production
from history_outcomes_append import _distinctions, _write_tree, open_reader
from history_outcomes_dry_run import (
    RefusedError,
    _read_json,
    _write_json,
    prepare_out_dir,
    require_reviewed_commit,
)
from history_preview import serving_digest, state, target
from psycopg.conninfo import conninfo_to_dict

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.outcomes.append import (
    APPROVED,
    AppendStoppedError,
    DictStore,
    load_dir,
    verify_chain,
)
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    content_hash,
    measure_history_size,
    ordered_hash,
)

ROLE = "cks_preview_pipeline"
TRACK_L = ROOT / "docs/plans/2026-12-23/evidence/track-l-g2"
MARGIN = production.CAPACITY_MARGIN
TABLES = ("history.event", "history.manifest_head")
STAGE_SCOPE = {
    "download": "archive-read",
    "check": "offline",
    "preflight": "history-read",
    "load": "history-read",
    "verify": "history-read",
    "repeat": "history-read",
}
STAGE_OUTPUTS = {
    "download": ("ledger",),
    "check": ("check.json",),
    "preflight": ("preflight.json",),
    "load": ("loaded.json",),
    "verify": ("verified.json",),
    "repeat": ("repeat.json",),
}
STAGE_REQUIRES = {  # receipts of earlier stages
    "preflight": ("check.json",),
    "load": ("preflight.json",),
    "verify": ("preflight.json", "loaded.json"),
    "repeat": ("preflight.json", "verified.json"),
}


@dataclass(frozen=True)
class Expected:
    """Sequence-6 baseline, sequence-8 target and everything Preview must show."""

    baseline_objects: dict
    objects: dict  # the whole target ledger: key -> {size, sha256}
    baseline_head: tuple[int, str]
    baseline_events: int
    baseline_hash: str
    head: tuple[int, str]
    events: int
    hash: str
    added_by_type: dict
    distinctions: dict
    events_by_type: dict
    serving_digest: str
    growth_bytes: int
    ceiling_bytes: int


def pinned() -> Expected:
    baseline = _read_json(TRACK_L / "objects.json")
    added = {o.key: {"size": o.size, "sha256": o.sha256} for o in APPROVED.objects}
    objects = baseline | added
    for found, count, size in (
        (baseline, APPROVED.original_objects, APPROVED.original_bytes),
        (objects, 39, APPROVED.total_bytes),
    ):
        if (len(found), sum(o["size"] for o in found.values())) != (count, size):
            raise RefusedError("committed object record differs from the approval")
    return Expected(
        baseline_objects=baseline,
        objects=objects,
        baseline_head=(APPROVED.original_seq, APPROVED.original_head),
        baseline_events=91_567,
        baseline_hash="ddc04c142db6404d8bef23957f33050c2b6229b9ccc4a21c1c74d1fd01940c9d",
        head=(APPROVED.new_seq, APPROVED.new_head),
        events=APPROVED.total_events,
        hash=APPROVED.content_hash,
        added_by_type=dict(APPROVED.events_by_type),
        distinctions={
            "events_by_type_and_family": dict(APPROVED.events_by_type_and_family),
            "grades_by_grading_version": dict(APPROVED.grades_by_grading_version),
            "grades_by_publication_status": {
                "NOT_VERIFIED": 6234,
                "ORIGINAL_PUBLISHED": 2628,
            },
            "results_by_completion_basis": {
                "inferred_from_points": 1123,
                "source_stated": 1263,
            },
        },
        events_by_type={
            "activation_snapshot": 1,
            "catalog_snapshot": 3,
            "forecast_recorded": 26492,
            "grade_recorded": 8862,
            "market_snapshot_recorded": 9775,
            "result_recorded": 2386,
            "schedule_game": 1577,
            "source_attestation": 53719,
        },
        # Preview's serving and activation metadata, from the Track L preflight
        serving_digest=_read_json(TRACK_L / "preview-preflight.json")["pipeline"][
            "serving_digest"
        ],
        growth_bytes=15_600_000,
        ceiling_bytes=2_147_483_648,
    )


def require(ok: object, message: str) -> None:
    if not ok:
        raise RefusedError(message)


# --------------------------------------------------------------------------- ledger


def local_ledger(out: Path, expected: Expected) -> list[Any]:
    """The verified manifests of ``<out>/ledger``: pinned objects, both heads."""
    reader = production.check_ledger(
        out,
        production.Baseline(
            expected.objects, expected.head, expected.events, expected.hash
        ),
    )
    entries = list(reader.read())
    objects = load_dir(out / "ledger")
    _, report = verify_chain({k: objects[k] for k in expected.baseline_objects})
    seq = expected.baseline_head[0]
    rows = _rows(entries[:seq])
    require(
        (report.head_seq, report.head_sha256) == expected.baseline_head
        and len(rows) == expected.baseline_events
        and ordered_hash((r[0], r[5], r[7]) for r in rows) == expected.baseline_hash,
        "baseline head, event count or hash differs",
    )
    require(
        Counter(r[1] for r in _rows(entries)) == expected.events_by_type
        and Counter(r[1] for r in _rows(entries[seq:])) == expected.added_by_type,
        "event counts by type differ",
    )
    return entries


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True)


def _rows(entries: list[Any]) -> list[tuple[Any, ...]]:
    """What ``history.event`` must hold, in ledger order."""
    return [
        (
            e["event_id"],
            e["event_type"],
            e["event_version"],
            e["logical_key"],
            _canonical(e["payload"]),
            entry.seq,
            entry.manifest_sha256,
            e["ledger_position"][1],
        )
        for entry in entries
        for e in entry.events
    ]


def compare_stored(conn: Any, entries: list[Any]) -> tuple[int, str]:
    """Every header and event column against the ledger up to the stored head.

    Reads the two tables only, never the 0031 views or functions.
    """
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        headers = conn.execute(
            "SELECT seq, manifest_sha256, prev_sha256, event_count"
            " FROM history.manifest_head ORDER BY seq"
        ).fetchall()
        stored = [
            (*row[:4], _canonical(row[4]), *row[5:])
            for row in conn.execute(
                "SELECT event_id, event_type, event_version, logical_key, payload,"
                " manifest_seq, manifest_sha256, event_index FROM history.event"
                " ORDER BY manifest_seq, event_index"
            )
        ]
    covered = entries[: len(headers)]
    previous = [None, *(e.manifest_sha256 for e in covered)]
    require(
        headers
        and headers
        == [
            (e.seq, e.manifest_sha256, previous[i], len(e.events))
            for i, e in enumerate(covered)
        ],
        "stored manifest headers differ from the ledger",
    )
    wanted = _rows(covered)
    if stored != wanted:
        differing = sum(a != b for a, b in zip(stored, wanted))
        raise RefusedError(
            f"stored events differ from the ledger: {len(stored)} stored,"
            f" {len(wanted)} expected, {differing} mismatched"
        )
    return headers[-1][0], headers[-1][1]


# --------------------------------------------------------------------------- target


def preview_target(url: str, environ: Any) -> str:
    """The target digest, or refuse before connecting. Never echoes the URL."""
    require(not any(k.startswith("PG") for k in environ), "PG* variables must be unset")
    parsed = urlsplit(url)
    libpq = conninfo_to_dict(url)
    require(
        parsed.username == ROLE and libpq.get("user") == ROLE,
        f"DATABASE_URL is not the {ROLE} login",
    )
    require(
        str(libpq.get("host", "")).lower() == parsed.hostname
        and f"/{libpq.get('dbname', '')}" == parsed.path
        and not {"hostaddr", "service", "options"} & set(libpq),
        "ambiguous database URL",
    )
    digest = target(url)
    require(digest != guard.PRODUCTION_TARGET_DIGEST, "Production target refused")
    return digest


def connect(url: str, *, read_only: bool) -> Any:
    return production.connect(url, read_only=read_only)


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
            require(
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
        require(
            {"no_mutation", "no_truncate"} | second <= triggers,
            f"history trigger missing or disabled on {table}",
        )
    web = dict(
        conn.execute(
            "SELECT rolname, has_schema_privilege(rolname, 'history', 'USAGE')"
            " FROM pg_roles WHERE rolname LIKE 'cks%%web%%'"
        ).fetchall()
    )
    require("cks_web" in web, "role cks_web is missing")
    require(not any(web.values()), "a web role has history schema usage")


def inspect(conn: Any, entries: list[Any], expected: Expected) -> dict[str, Any]:
    """Every gate, read only. Raises on the first failure."""
    status = state(conn, ROLE)
    require(status["history"], "history schema is missing")
    require(not status["database_create"], "role holds database CREATE")
    require(
        not production.migration_problems(status) and not status["pending"],
        "unexpected migration state",
    )
    with conn.transaction():
        applied = conn.execute(
            "SELECT version FROM public.schema_migrations"
            " WHERE version IN ('0031', '0032')"
        ).fetchall()
        require(applied == [("0031",)], "0031 must be applied and 0032 absent")
        _privileges(conn)
        limit = production.neon_limit(conn)
    require(
        guard.history_fingerprint(conn) == guard.PINNED_FINGERPRINT,
        "history schema differs from 0031",
    )
    head = compare_stored(conn, entries)
    require(
        expected.baseline_head[0] <= head[0] <= expected.head[0],
        "stored head is outside the baseline-to-target range",
    )
    complete = head == expected.head
    size = production.cluster_bytes(conn)
    # capacity(complete=True) assumes no growth; apply this load's growth here.
    gate = production.capacity(size, limit, expected.ceiling_bytes, True)
    growth = 0 if complete else expected.growth_bytes
    room = gate["headroom_bytes"]
    gate.update(
        expected_growth_bytes=growth,
        projected_bytes=None if size is None else size + growth,
        passes=room is not None and room >= MARGIN * growth,
    )
    require(gate["passes"], "capacity gate failed, or size or limit unknown")
    digest = serving_digest(conn)
    require(digest == expected.serving_digest, "serving or activation metadata differs")
    events = sum(len(e.events) for e in entries[: head[0]])
    return {
        "role": status["role"],
        "database_create": status["database_create"],
        "pending": status["pending"],
        "changed": status["changed"],
        "extra": status["extra"],
        "migrations_0031_0032": [v for (v,) in applied],
        "database_bytes": status["bytes"],
        "capacity": gate,
        "serving_digest": digest,
        "head": list(head),
        "events": events,
        "hash": content_hash_read_only(conn),
        "baseline": {
            "head": list(expected.baseline_head),
            "events": expected.baseline_events,
            "hash": expected.baseline_hash,
            "verified_in_preview": True,  # compare_stored covers the prefix
        },
    }


def content_hash_read_only(conn: Any) -> str:
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        return content_hash(conn)


def _require_target_state(found: dict[str, Any], expected: Expected) -> None:
    require(
        (tuple(found["head"]), found["events"], found["hash"])
        == (expected.head, expected.events, expected.hash),
        "Preview head, event count or hash differs from the target",
    )


# --------------------------------------------------------------------------- stages


def _download(args, out: Path, expected: Expected) -> dict[str, Any]:
    with open_reader() as reader:
        live = {
            key: size
            for key, size in reader.list_objects_under_rel_prefix("ledger")
            if key != PROBE_REL_PATH
        }
        require(
            live == {k: v["size"] for k, v in expected.objects.items()},
            "live ledger keys or sizes differ from the pinned objects",
        )
        objects = {
            key: reader.read_raw_object(key, max_bytes=size)
            for key, size in live.items()
        }
    _write_tree(out / "ledger", objects)
    return {"objects": len(objects), "bytes": sum(map(len, objects.values()))}


def _check(args, out: Path, expected: Expected) -> dict[str, Any]:
    from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster

    entries = local_ledger(out, expected)
    objects = load_dir(out / "ledger")
    baseline = {k: objects[k] for k in expected.baseline_objects}
    full = LedgerReader(DictStore(objects))
    with DisposablePgCluster() as cluster:
        database = cluster.create_database("history")
        with cluster.connect(database, user="cks_owner", autocommit=True) as conn:
            projector = HistoryProjector(conn)
            projector.load(LedgerReader(DictStore(baseline)))
            require(
                content_hash_read_only(conn) == expected.baseline_hash,
                "rebuilt baseline hash differs",
            )
            added = projector.load(full).loaded
            require(
                compare_stored(conn, entries) == expected.head
                and content_hash_read_only(conn) == expected.hash,
                "rebuilt target head or hash differs",
            )
            require(not projector.load(full).loaded, "repeat load wrote rows")
            counts = _distinctions(conn)
    require(counts == expected.distinctions, "provenance counts differ")
    doc = {
        "objects": len(objects),
        "bytes": sum(map(len, objects.values())),
        "baseline_head": list(expected.baseline_head),
        "baseline_events": expected.baseline_events,
        "baseline_hash": expected.baseline_hash,
        "head": list(expected.head),
        "events": expected.events,
        "hash": expected.hash,
        "manifests_added": list(added),
        **counts,
    }
    _write_json(out / "check.json", doc)
    return doc


def _neon(args, out: Path, expected: Expected) -> dict[str, Any]:
    """The four database stages share identity, ledger and gate checks."""
    stage = args.stage
    url = os.environ.get("DATABASE_URL", "")
    digest = preview_target(url, os.environ)
    if stage != "preflight":
        receipt = _read_json(out / "preflight.json")
        require(
            receipt["target_digest"] == digest, "database target differs from preflight"
        )
    entries = local_ledger(out, expected)
    reader = LedgerReader(DictStore(load_dir(out / "ledger")))
    writes = stage in ("load", "repeat")
    with connect(url, read_only=not writes) as conn:
        found = inspect(conn, entries, expected)
        if writes:
            if stage == "repeat":
                _require_target_state(found, expected)
            projector = HistoryProjector(conn)
            loaded = projector.load(reader).loaded
            require(stage == "load" or not loaded, "repeat load added manifests")
            added = sum(len(entries[seq - 1].events) for seq in loaded)
            before = found
            found = inspect(conn, entries, expected)
            _require_target_state(found, expected)
            found |= {
                "manifests_loaded": list(loaded),
                "events_added": added,
                "serving_unchanged": True,
                "head_before": before["head"],
                "database_bytes_before": before["database_bytes"],
            }
        elif stage == "verify":
            _require_target_state(found, expected)
            conn.autocommit = False  # its statements then run READ ONLY
            counts = _distinctions(conn)
            conn.autocommit = True
            require(counts == expected.distinctions, "provenance counts differ")
            before_bytes = receipt["database_bytes"]
            found |= {
                **counts,
                "events_by_type": expected.events_by_type,  # every row was compared
                "database_bytes_before": before_bytes,
                "database_growth_bytes": found["database_bytes"] - before_bytes,
                "serving_unchanged": True,
            }
        with conn.transaction():
            found["history_sizes"] = measure_history_size(conn)
    found["target_digest"] = digest
    _write_json(out / STAGE_OUTPUTS[stage][0], found)
    return {k: v for k, v in found.items() if k != "target_digest"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--reviewed-commit", help="all but check: the reviewed HEAD SHA")
    return p


def _run(args, out: Path, expected: Expected) -> dict[str, Any]:
    if args.stage != "check":
        require(args.reviewed_commit, "--reviewed-commit is required")
        require_reviewed_commit(args.reviewed_commit)
    present = [n for n in STAGE_OUTPUTS[args.stage] if (out / n).exists()]
    require(not present, f"refusing to overwrite existing outputs: {present}")
    missing = [n for n in STAGE_REQUIRES.get(args.stage, ()) if not (out / n).is_file()]
    require(not missing, f"earlier stage receipts missing: {missing}")
    stages = {"download": _download, "check": _check}
    return stages.get(args.stage, _neon)(args, out, expected)


def main(argv: list[str] | None = None, expected: Expected | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.environ.get(SCOPE_ENV_VAR) != STAGE_SCOPE[args.stage]:
        print(
            f"stage {args.stage} requires scope {STAGE_SCOPE[args.stage]}",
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
            summary = _run(args, out, expected or pinned())
    except (RefusedError, AppendStoppedError, SystemExit) as exc:
        # SystemExit: the shared helpers' fixed gate messages.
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
