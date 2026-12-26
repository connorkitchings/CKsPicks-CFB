"""Shared loader for appended ledger manifests and its proof.

Run through an entry point that binds one :class:`Target`:
``history_preview_outcomes.py`` or ``history_production_outcomes.py``. Without
``--increment`` the baseline, object set and counts are those of the completed Track O
load (manifests 7 and 8, constants). With ``--increment NAME`` they come from the
committed ``conf/history/increments/NAME.json``, which must be built and reviewed. The
database target, serving digest and active release stay the entry point's constants;
no environment variable changes any of these. Each stage is its own process under ``run_scoped.py --scope``:

1. ``--stage download`` (``archive-read``): read-only fetch into ``<out>/ledger``.
2. ``--stage check`` (``offline``): the download is exactly the pinned objects, both
   heads verify from genesis, and disposable PostgreSQL reproduces both hashes.
3. ``--stage preflight`` (``history-read``): read only; records the target digest.
4. ``--stage load`` (``history-read``): repeats the preflight checks, records the load
   intent, then appends the missing manifests.
5. ``--stage verify`` (``history-read``): read only; every stored row against the ledger.
6. ``--stage repeat`` (``history-read``): loads again and requires zero additions.

``history-read`` stages need ``DATABASE_URL`` to be the target's pipeline-role URL on
its pinned host and database, over TLS.

A load records ``load-intent.json`` (head, event count and database size) before the
first insert, and ``load-attempt-<n>.json`` for every attempt. A failed or interrupted
load leaves no ``loaded.json``; rerunning ``load`` resumes from the verified prefix and
reports additions and growth against the original intent. That also covers an
interruption after the last commit: the rerun adds nothing and writes the receipt.
No receipt is ever overwritten.

Every stage except ``check`` requires ``--reviewed-commit`` equal to a clean HEAD.
``--out-dir`` is a mode 0700 directory outside every worktree. Output carries counts,
sizes, digests and labels only. On an unexpected error ``<out>/error.log`` gets
exception types and code locations, never messages or values.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import logging
import os
import sys
import tempfile
import traceback
import warnings
from collections import Counter
from collections.abc import Callable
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
    prepare_out_dir,
    require_reviewed_commit,
)
from history_preview import serving_digest, state
from psycopg.conninfo import conninfo_to_dict

from cks_picks_cfb.db.migrations import MigrationError
from cks_picks_cfb.db.production_history import history_version
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.increment import (
    Increment,
    IncrementError,
    load_increment,
    require_ready,
)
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

TRACK_L = ROOT / "docs/plans/2026-12-23/evidence/track-l-g2"
MARGIN = production.CAPACITY_MARGIN
STAGE_SCOPE = {
    "download": "archive-read",
    "check": "offline",
    "preflight": "history-read",
    "load": "history-read",
    "verify": "history-read",
    "repeat": "history-read",
}
STAGE_OUTPUTS = {  # receipts take the target's prefix; the ledger directory does not
    "download": "ledger",
    "check": "check.json",
    "preflight": "preflight.json",
    "load": "loaded.json",
    "verify": "verified.json",
    "repeat": "repeat.json",
}
STAGE_REQUIRES = {  # receipts of earlier stages
    "preflight": ("check.json",),
    "load": ("preflight.json",),
    "verify": ("preflight.json", "loaded.json"),
    "repeat": ("preflight.json", "verified.json"),
}


@dataclass(frozen=True)
class Expected:
    """Sequence-6 baseline, sequence-8 target and everything the database must show."""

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
    active_release: str | None = None  # Production only


@dataclass(frozen=True)
class Target:
    """What differs between the Preview and Production loads."""

    name: str
    role: str
    prefix: str  # receipt file names
    check_url: Callable[[str, Any], str]  # digest of the pinned target, or refuse
    check_schema: Callable[[Any, Expected], dict[str, Any]]  # read only


def pinned(serving: str) -> Expected:
    """The approved chain; ``serving`` is the target's committed metadata digest."""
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
        serving_digest=serving,
        growth_bytes=15_600_000,
        ceiling_bytes=2_147_483_648,
    )


def from_increment(target_expected: Expected, increment: Increment) -> Expected:
    """``target_expected`` (serving digest, release, ceiling) with the increment's chain."""
    ready = require_ready(increment)
    baseline = {k: dict(v) for k, v in ready.base_objects.items()}
    added = {
        o["key"]: {"size": o["size"], "sha256": o["sha256"]} for o in ready.objects
    }
    return dataclasses.replace(
        target_expected,
        baseline_objects=baseline,
        objects=baseline | added,
        baseline_head=(ready.base_seq, ready.base_head),
        baseline_events=ready.base_events,
        baseline_hash=ready.base_hash,
        head=(ready.head_seq, ready.head_sha256),
        events=ready.events,
        hash=ready.content_hash,
        added_by_type=dict(ready.added_by_type),
        distinctions={k: dict(v) for k, v in ready.distinctions.items()},
        events_by_type=dict(ready.events_by_type),
        growth_bytes=ready.growth_bytes,
    )


def require(ok: object, message: str) -> None:
    if not ok:
        raise RefusedError(message)


# --------------------------------------------------------------------------- receipts


def _write_receipt(path: Path, doc: Any) -> None:
    """Create-only and atomic: ``path`` is either absent or complete (mode 0600)."""
    text = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write((text + "\n").encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)  # refuses to overwrite
    finally:
        os.unlink(temporary)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# --------------------------------------------------------------------------- ledger


def local_ledger(out: Path, expected: Expected) -> tuple[dict, list[Any]]:
    """``<out>/ledger`` read once: the verified objects and their manifests.

    Everything later, inserts included, uses these bytes; disk is not read again.
    """
    directory = out / "ledger"
    require(
        not any(p.is_symlink() for p in directory.rglob("*")), "ledger contains a link"
    )
    objects = load_dir(directory)
    require(set(objects) == set(expected.objects), "ledger object set differs")
    require(
        all(
            len(raw) == expected.objects[key]["size"]
            and hashlib.sha256(raw).hexdigest() == expected.objects[key]["sha256"]
            for key, raw in objects.items()
        ),
        "ledger object differs",
    )
    reader = LedgerReader(DictStore(objects))
    head = reader.report()
    require(
        not any(
            (
                head.uncommitted,
                head.abandoned,
                head.orphan_segments,
                head.stranded_finals,
                head.unexpected_keys,
            )
        ),
        "unexpected ledger state",
    )
    entries = list(reader.read())
    require(
        (head.head_seq, head.head_sha256) == expected.head
        and len(_rows(entries)) == expected.events
        and ordered_hash((r[0], r[5], r[7]) for r in _rows(entries)) == expected.hash,
        "ledger head, event count or hash differs",
    )
    verify_chain(objects)  # genesis replay over the full target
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
    return objects, entries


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


def target_digest(target: Target, url: str, environ: Any) -> str:
    """The pinned target's digest, or refuse before connecting. Never echoes the URL."""
    digest = target.check_url(url, environ)
    require(
        urlsplit(url).username == target.role
        and conninfo_to_dict(url).get("user") == target.role,
        f"DATABASE_URL is not the {target.role} login",
    )
    return digest


def connect(url: str, *, read_only: bool) -> Any:
    return production.connect(url, read_only=read_only)


def inspect(
    conn: Any, entries: list[Any], expected: Expected, target: Target
) -> dict[str, Any]:
    """Every database gate, read only. Raises on the first failure."""
    status = state(conn, target.role)
    require(status["history"], "history schema is missing")
    require(not status["database_create"], "role holds database CREATE")
    require(
        not production.migration_problems(status) and not status["pending"],
        "unexpected migration state",
    )
    with conn.transaction():
        version = history_version(conn)
        limit = production.neon_limit(conn)
        schema_facts = target.check_schema(conn, expected)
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
        "history_version": version,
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
            # compare_stored covers the prefix
            f"verified_in_{target.name.lower()}": True,
        },
        **schema_facts,
    }


def content_hash_read_only(conn: Any) -> str:
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        return content_hash(conn)


def _require_target_state(
    found: dict[str, Any], expected: Expected, target: Target
) -> None:
    require(
        (tuple(found["head"]), found["events"], found["hash"])
        == (expected.head, expected.events, expected.hash),
        f"{target.name} head, event count or hash differs from the target",
    )


# --------------------------------------------------------------------------- stages


def _download(args, out: Path, expected: Expected, target: Target) -> dict[str, Any]:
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


def _check(args, out: Path, expected: Expected, target: Target) -> dict[str, Any]:
    from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster

    objects, entries = local_ledger(out, expected)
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
            counts = _distinctions(
                conn, corrections_allowed="correction" in expected.added_by_type
            )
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
    _write_receipt(out / (target.prefix + STAGE_OUTPUTS["check"]), doc)
    return doc


def _load(
    args,
    out: Path,
    found: dict[str, Any],
    project: Callable[[], tuple[dict[str, Any], list[int]]],
    target: Target,
    digest: str,
) -> dict[str, Any]:
    """Load from the verified prefix, reporting against the original load intent."""
    path = out / f"{target.prefix}load-intent.json"
    start = {
        "target_digest": digest,
        "reviewed_commit": args.reviewed_commit,
        "head": found["head"],
        "events": found["events"],
        "database_bytes": found["database_bytes"],
    }
    if not path.exists():
        _write_receipt(path, start)
    intent = _read_json(path)
    require(
        intent["target_digest"] == digest and intent["events"] <= found["events"],
        "target or stored head differs from the load intent",
    )
    attempt = len(list(out.glob(f"{target.prefix}load-attempt-*.json"))) + 1
    _write_receipt(out / f"{target.prefix}load-attempt-{attempt}.json", start)
    after, loaded = project()
    head_seq = intent["head"][0]
    return after | {
        "attempt": attempt,
        "manifests_loaded": list(range(head_seq + 1, after["head"][0] + 1)),
        "manifests_loaded_this_attempt": loaded,
        "events_added": after["events"] - intent["events"],
        "head_before": intent["head"],
        "database_bytes_before": intent["database_bytes"],
        "database_growth_bytes": after["database_bytes"] - intent["database_bytes"],
        "serving_unchanged": True,
    }


def _neon(args, out: Path, expected: Expected, target: Target) -> dict[str, Any]:
    """The four database stages share identity, ledger and gate checks."""
    stage = args.stage
    url = os.environ.get("DATABASE_URL", "")
    digest = target_digest(target, url, os.environ)
    if stage != "preflight":
        receipt = _read_json(out / f"{target.prefix}preflight.json")
        require(
            receipt["target_digest"] == digest, "database target differs from preflight"
        )
    objects, entries = local_ledger(out, expected)
    reader = LedgerReader(DictStore(objects))
    with connect(url, read_only=stage not in ("load", "repeat")) as conn:
        found = inspect(conn, entries, expected, target)

        def project() -> tuple[dict[str, Any], list[int]]:
            loaded = list(HistoryProjector(conn).load(reader).loaded)
            after = inspect(conn, entries, expected, target)
            _require_target_state(after, expected, target)
            return after, loaded

        if stage == "load":
            found = _load(args, out, found, project, target, digest)
        elif stage == "repeat":
            _require_target_state(found, expected, target)
            after, loaded = project()
            added = after["events"] - found["events"]
            require(not loaded and not added, "repeat load added manifests")
            found = after | {
                "manifests_loaded": loaded,
                "events_added": added,
                "serving_unchanged": True,
            }
        elif stage == "verify":
            _require_target_state(found, expected, target)
            conn.autocommit = False  # its statements then run READ ONLY
            counts = _distinctions(
                conn, corrections_allowed="correction" in expected.added_by_type
            )
            conn.autocommit = True
            require(counts == expected.distinctions, "provenance counts differ")
            loaded_receipt = _read_json(out / f"{target.prefix}loaded.json")
            before_bytes = loaded_receipt["database_bytes_before"]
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
    _write_receipt(out / (target.prefix + STAGE_OUTPUTS[stage]), found)
    return {k: v for k, v in found.items() if k != "target_digest"}


def build_parser(target: Target) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=f"{target.name} load of the Track O outcome manifests"
    )
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--reviewed-commit", help="all but check: the reviewed HEAD SHA")
    p.add_argument("--increment", help="name under conf/history/increments/")
    return p


def _run(args, out: Path, expected: Expected, target: Target) -> dict[str, Any]:
    if args.stage != "check":
        require(args.reviewed_commit, "--reviewed-commit is required")
        require_reviewed_commit(args.reviewed_commit)
    output = STAGE_OUTPUTS[args.stage]
    if args.stage != "download":
        output = target.prefix + output
    require(
        not (out / output).exists(), f"refusing to overwrite existing outputs: {output}"
    )
    missing = [
        target.prefix + n
        for n in STAGE_REQUIRES.get(args.stage, ())
        if not (out / (target.prefix + n)).is_file()
    ]
    require(not missing, f"earlier stage receipts missing: {missing}")
    stages = {"download": _download, "check": _check}
    return stages.get(args.stage, _neon)(args, out, expected, target)


def _log_error(path: Path, exc: BaseException | None) -> None:
    """Exception types and code locations only: messages and values may hold secrets."""
    lines: list[str] = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        lines.append(type(exc).__name__)
        lines += [
            f"  {frame.f_code.co_filename}:{number} {frame.f_code.co_name}"
            for frame, number in traceback.walk_tb(exc.__traceback__)
        ]
        exc = exc.__cause__ or exc.__context__
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    with os.fdopen(os.open(path, flags, 0o600), "w") as log:
        log.write("\n".join(lines) + "\n")


def main(
    target: Target, argv: list[str] | None, expected: Callable[[], Expected]
) -> int:
    args = build_parser(target).parse_args(argv)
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
            chain = expected()
            if args.increment:
                chain = from_increment(chain, load_increment(args.increment))
            summary = _run(args, out, chain, target)
    except (
        RefusedError,
        AppendStoppedError,
        IncrementError,
        MigrationError,
        SystemExit,
    ) as exc:
        # SystemExit: the shared helpers' fixed gate messages.
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except BaseException as exc:  # noqa: BLE001 - never echo a message or a value
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        print(
            f"{type(exc).__name__} at {frame.filename}:{frame.lineno}", file=sys.stderr
        )
        if out is not None:
            _log_error(out / "error.log", exc)
        return 1
    finally:
        logging.disable(disabled)
        os.umask(umask)
    print(json.dumps({"stage": args.stage, **summary}, sort_keys=True))
    return 0
