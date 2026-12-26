#!/usr/bin/env python3
"""Append of exactly the approved objects to the game-history ledger.

Without ``--increment`` this is the completed owner-approved (G4b) append, whose keys,
sizes, digests, heads and event stream are constants in ``outcomes/append.py``. With
``--increment NAME`` they come from the committed ``conf/history/increments/NAME.json``,
which must be built and reviewed or every stage refuses. No environment variable
changes either. For an increment, ``check`` takes ``--plan-dir`` (the output of
``history_identity.py --stage plan``, or its like) and ``--original`` in place of
``--g4a-dir``. Each stage is its
own process under ``run_scoped.py --scope``, and ``CKS_CREDENTIAL_SCOPE`` is required.

1. ``--stage check`` (``offline``; ``--g4a-dir``): verifies the retained G4a material
   against the committed evidence; writes ``bundle/`` and ``check.json``.
2. ``--stage snapshot --label before|after|rerun`` (``archive-read``): whole-bucket
   listing, ``snapshot-<label>.json``.
3. ``--stage append`` (``archive-write``; ``--bundle --original``): creates the missing
   suffix of the approved objects; writes ``lock-<k>.json`` and ``append-final-<n>.json``.
   Rerun with the same ``--out-dir`` so existing lock receipts are honoured.
4. ``--stage readback`` (``archive-read``; ``--original``): writes ``ledger/`` and
   ``readback.json``.
5. ``--stage rebuild`` (``offline``; ``--ledger-dir``): disposable PostgreSQL only;
   writes ``rebuild.json``.
6. ``--stage compare-snapshots`` (``offline``): writes ``snapshot-compare.json``.

Stages that touch R2 also require ``--reviewed-commit`` equal to a clean HEAD.
``--out-dir`` must be a mode 0700 directory outside every worktree. Stdout carries
counts, sizes, digests and keys only; on failure stderr carries the exception type and
location, and the traceback goes to ``<out>/error.log``.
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
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from history_outcomes_dry_run import (
    DATABASE_URL_VARS,
    RefusedError,
    _read_json,
    _write,
    _write_json,
    prepare_out_dir,
    require_reviewed_commit,
)

from cks_picks_cfb.season.archive.legacy_forecasts import (
    diff_bucket_snapshots,
    snapshot_archive_bucket,
)
from cks_picks_cfb.season.archive.r2_store import (
    GAME_HISTORY_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.history.events import sha256_hex
from cks_picks_cfb.season.history.increment import IncrementError, load_increment
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.outcomes.append import (
    APPROVED,
    AppendStoppedError,
    Binding,
    DictStore,
    append_approved,
    binding_from_increment,
    download,
    load_dir,
    verify_append,
)
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    content_hash,
    reconcile,
)

EVIDENCE = ROOT / "docs/plans/2026-12-24/evidence/track-o-g4a"
LABELS = ("before", "after", "rerun")
STAGE_SCOPE = {
    "check": "offline",
    "snapshot": "archive-read",
    "append": "archive-write",
    "readback": "archive-read",
    "rebuild": "offline",
    "compare-snapshots": "offline",
}
STAGE_ARGS = {
    "check": ("g4a_dir",),
    "snapshot": ("reviewed_commit", "label"),
    "append": ("reviewed_commit", "bundle", "original"),
    "readback": ("reviewed_commit", "original"),
    "rebuild": ("ledger_dir",),
    "compare-snapshots": (),
}
STAGE_OUTPUTS = {
    "check": ("bundle", "check.json"),
    "readback": ("ledger", "readback.json"),
    "rebuild": ("rebuild.json",),
    "compare-snapshots": ("snapshot-compare.json",),
}


def foreign_credentials(stage: str) -> list[str]:
    """Names of variables that do not belong in ``stage``'s process (names only)."""
    scope = STAGE_SCOPE[stage]

    def foreign(name: str) -> bool:
        if name in DATABASE_URL_VARS:
            return True
        if scope == "offline":
            return name.startswith("CFB_R2_")
        return scope == "archive-read" and name.startswith("CFB_R2_ARCHIVE_WRITE_")

    return sorted(k for k in os.environ if foreign(k))


def open_reader() -> R2ArchiveStoreReader:
    return R2ArchiveStoreReader(R2ArchiveConfig.reader_from_env(mode="game_history"))


def open_writer() -> R2ArchiveStoreWriter:
    config = R2ArchiveConfig.writer_from_env(mode="game_history")
    validate_reader_writer_pair(
        R2ArchiveConfig.reader_from_env(mode="game_history"), config
    )
    return R2ArchiveStoreWriter(config)


def _write_tree(root: Path, objects: dict[str, bytes]) -> None:
    root.mkdir(mode=0o700, exist_ok=False)
    for key, data in objects.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, data)


# --------------------------------------------------------------------------- stages


def _write_check(
    binding: Binding, out: Path, original: dict[str, bytes], bundle: dict[str, bytes]
) -> dict[str, Any]:
    _write_tree(out / "bundle", bundle)
    doc = {
        "objects": {o.key: o.sha256 for o in binding.objects},
        "original_head": binding.original_head,
        "new_head": binding.new_head,
        "events_sha256": binding.events_sha256,
    }
    return {"check_sha256": _write_json(out / "check.json", doc), **doc}


def _check_increment(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    binding = args.binding
    staged = load_dir(args.plan_dir / "plan-ledger")
    original = load_dir(args.original)
    keys = {o.key for o in binding.objects}
    if set(staged) != set(original) | keys:
        raise RefusedError("staged ledger is not the original plus the approved keys")
    if any(staged[key] != data for key, data in original.items()):
        raise RefusedError("staged ledger changes an original object")
    bundle = {o.key: staged[o.key] for o in binding.objects}
    verify_append(binding, original, bundle)
    return _write_check(binding, out, original, bundle)


def _check(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    if args.increment:
        return _check_increment(args, out)
    g4a = args.g4a_dir
    committed = _read_json(EVIDENCE / "determinism.json")
    if committed["differences"] or _read_json(g4a / "compare/determinism.json") != (
        committed
    ):
        raise RefusedError("retained determinism record differs from the evidence")
    for name, digests in committed["files"].items():
        for run in ("passA", "passB"):
            if sha256_hex((g4a / run / name).read_bytes()) != digests[0]:
                raise RefusedError(f"retained {run}/{name} differs from the evidence")
    plan = _read_json(EVIDENCE / "plan.json")
    if _read_json(g4a / "passA/plan.json") != plan or [
        (o["key"], o["bytes"], o["sha256"]) for o in plan["objects"]
    ] != [(o.key, o.size, o.sha256) for o in APPROVED.objects]:
        raise RefusedError("plan differs from the approved objects")

    staged = load_dir(g4a / "passA/plan-ledger")
    original = load_dir(g4a / "work-passA/ledger")
    keys = {o.key for o in APPROVED.objects}
    if set(staged) != set(original) | keys:
        raise RefusedError("staged ledger is not the original plus the approved keys")
    if any(staged[key] != data for key, data in original.items()):
        raise RefusedError("staged ledger changes an original object")
    bundle = {o.key: staged[o.key] for o in APPROVED.objects}
    verify_append(APPROVED, original, bundle)
    stream = b"".join(data for key, data in bundle.items() if "/segments/" in key)
    if stream != (g4a / "passA/events.jsonl").read_bytes():
        raise RefusedError("approved segments differ from events.jsonl")
    return _write_check(APPROVED, out, original, bundle)


def _snapshot(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    with open_reader() as reader:
        snapshot = snapshot_archive_bucket(reader, args.label)
    return {
        "snapshot_sha256": _write_json(out / f"snapshot-{args.label}.json", snapshot),
        "label": args.label,
        "objects": snapshot["object_count"],
        "under_game_history": snapshot["under_game_history"],
        "multipart_uploads": snapshot["multipart_uploads_bucket_wide"],
    }


def _append(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    binding = args.binding
    original, bundle = load_dir(args.original), load_dir(args.bundle)
    confirmed = set()
    for position, obj in enumerate(binding.objects, 1):
        path = out / f"lock-{position}.json"
        if path.exists():
            doc = _read_json(path)
            if (doc["key"], doc["sha256"], doc["lock"]) != (
                obj.key,
                obj.sha256,
                "locked",
            ):
                raise RefusedError(f"lock receipt {position} does not match")
            confirmed.add(position)

    def record(position: int, doc: dict[str, Any]) -> None:
        # Appear whole or not at all; link, unlike rename, never overwrites.
        temp = out / f"lock-{position}.tmp"
        temp.unlink(missing_ok=True)  # left by an interrupted write
        _write_json(temp, doc)
        os.link(temp, out / f"lock-{position}.json")
        temp.unlink()

    with open_reader() as reader, open_writer() as writer:

        def puts() -> int:
            requests = writer.metrics.snapshot()["requests_by_operation"]
            return requests.get("PutObject", 0)

        result = append_approved(
            binding,
            reader,
            writer,
            original,
            bundle,
            confirmed=confirmed,
            record=record,
        )
        result["put_requests"] = puts()
    run = 1
    while (out / f"append-final-{run}.json").exists():
        run += 1
    doc = result | {"head": binding.new_head, "objects": len(binding.objects)}
    return {"receipt_sha256": _write_json(out / f"append-final-{run}.json", doc), **doc}


def _readback(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    binding = args.binding
    with open_reader() as reader:
        live = download(binding, reader, load_dir(args.original))
    _write_tree(out / "ledger", live)
    _verify_ledger(binding, load_dir(out / "ledger"))  # again, from the bytes on disk
    doc = {
        "head_seq": binding.new_seq,
        "head": binding.new_head,
        "objects": len(live),
        "bytes": sum(map(len, live.values())),
        "created_objects": {o.key: o.sha256 for o in binding.objects},
    }
    return {"readback_sha256": _write_json(out / "readback.json", doc), **doc}


def _verify_ledger(binding: Binding, objects: dict[str, bytes]) -> None:
    """A complete ledger directory: the original objects plus exactly the approved ones."""
    new = {o.key for o in binding.objects}
    verify_append(
        binding,
        {k: v for k, v in objects.items() if k not in new},
        {k: v for k, v in objects.items() if k in new},
    )


def _label(evidence: list[dict[str, Any]], name: str) -> str:
    return "+".join(sorted({str(e.get(name)) for e in evidence}))


def _distinctions(
    conn: Any, *, corrections_allowed: bool = False
) -> dict[str, Counter[str]]:
    """Counts of provenance labels on the rebuilt outcome events; no values.

    An outcome correction refuses unless the increment being applied allows them.
    """
    counts: dict[str, Counter[str]] = {
        name: Counter()
        for name in (
            "events_by_type_and_family",
            "grades_by_grading_version",
            "grades_by_publication_status",
            "results_by_completion_basis",
        )
    }
    cursor = conn.execute(
        "SELECT event_type, payload FROM history.event WHERE event_type IN"
        " ('result_recorded', 'grade_recorded', 'correction')"
    )
    for kind, payload in cursor:
        if kind == "correction":
            outcome = payload["target_event_type"] in (
                "result_recorded",
                "grade_recorded",
            )
            if outcome and not corrections_allowed:
                raise RefusedError("unapproved outcome correction in the ledger")
            continue

        evidence = payload["evidence"]
        counts["events_by_type_and_family"][
            f"{kind}/{_label(evidence, 'source_family')}"
        ] += 1
        if kind == "grade_recorded":
            counts["grades_by_grading_version"][payload["grading_version"]] += 1
            counts["grades_by_publication_status"][
                _label(evidence, "publication_status")
            ] += 1
        else:
            counts["results_by_completion_basis"][
                _label(evidence, "completion_basis")
            ] += 1
    conn.rollback()
    return counts


def _rebuild(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster

    binding = args.binding
    objects = load_dir(args.ledger_dir)
    _verify_ledger(binding, objects)
    reader = LedgerReader(DictStore(objects))
    with DisposablePgCluster() as cluster:
        database = cluster.create_database("history")
        with cluster.connect(database, user="cks_owner") as conn:
            HistoryProjector(conn).load(reader)
            report = reconcile(conn, reader)
            conn.rollback()
            added = HistoryProjector(conn).load(reader).loaded
            again = reconcile(conn, reader)
            conn.rollback()
            digest = content_hash(conn)
            conn.rollback()
            counts = _distinctions(
                conn, corrections_allowed="correction" in dict(binding.events_by_type)
            )
    events = sum(report.neon_counts.values())
    if not report.in_sync or report.pending_seqs:
        raise RefusedError("projection does not reconcile with the ledger")
    if (events, report.neon_head, digest) != (
        binding.total_events,
        (binding.new_seq, binding.new_head),
        binding.content_hash,
    ):
        raise RefusedError("rebuilt total, head or content hash differs")
    if added or again.neon_counts != report.neon_counts or again.neon_hash != digest:
        raise RefusedError("repeat load changed the projection")
    for name in ("events_by_type_and_family", "grades_by_grading_version"):
        if tuple(sorted(counts[name].items())) != getattr(binding, name):
            raise RefusedError(f"{name} differs from the approved coverage totals")
    doc = {
        "events": events,
        "events_by_type": report.neon_counts,
        "head": list(report.neon_head),
        "content_hash": digest,
        "repeat_load_added_manifests": len(added),
        **counts,
    }
    return {"rebuild_sha256": _write_json(out / "rebuild.json", doc), **doc}


def _compare_snapshots(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    before, after, rerun = (_read_json(out / f"snapshot-{n}.json") for n in LABELS)
    delta = diff_bucket_snapshots(before, after)
    expected = {
        f"{GAME_HISTORY_ARCHIVE_PREFIX}/{o.key}": o.size for o in args.binding.objects
    }
    added = {
        o["key"]: o["size"] for o in after["objects"] if o["key"] in delta["added"]
    }
    repeat = diff_bucket_snapshots(after, rerun)
    problems = []
    if not delta["clean"] or added != expected:
        problems.append("before/after differ by more or less than the approved objects")
    if not repeat["clean"] or repeat["added"]:
        problems.append("rerun changed the bucket")
    if any(s["multipart_uploads_bucket_wide"] != 0 for s in (before, after, rerun)):
        problems.append("multipart uploads are not zero")
    doc = {
        "added": delta["added"],
        "removed": delta["removed"],
        "changed": delta["changed"],
        "rerun_identical": repeat["clean"] and not repeat["added"],
        "problems": problems,
    }
    _write_json(out / "snapshot-compare.json", doc)
    if problems:
        raise RefusedError("; ".join(problems))
    return doc


_STAGES = {
    "check": _check,
    "snapshot": _snapshot,
    "append": _append,
    "readback": _readback,
    "rebuild": _rebuild,
    "compare-snapshots": _compare_snapshots,
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--increment", help="name under conf/history/increments/")
    p.add_argument("--plan-dir", type=Path, help="check with --increment: plan output")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--reviewed-commit", help="R2 stages: the reviewed HEAD SHA")
    p.add_argument("--g4a-dir", type=Path, help="check: retained G4a directory")
    p.add_argument("--label", choices=LABELS, help="snapshot")
    p.add_argument("--bundle", type=Path, help="append: <out>/bundle from check")
    p.add_argument("--original", type=Path, help="append/readback: original ledger")
    p.add_argument("--ledger-dir", type=Path, help="rebuild: <out>/ledger")
    return p


def _run(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    required = STAGE_ARGS[args.stage]
    if args.increment and args.stage == "check":
        required = ("plan_dir", "original")
    if missing := [a for a in required if getattr(args, a) is None]:
        names = ", ".join("--" + a.replace("_", "-") for a in missing)
        raise RefusedError(f"stage {args.stage} requires {names}")
    if "reviewed_commit" in STAGE_ARGS[args.stage]:
        require_reviewed_commit(args.reviewed_commit)
    outputs = STAGE_OUTPUTS.get(args.stage, ())
    if args.stage == "snapshot":
        outputs = (f"snapshot-{args.label}.json",)
    if present := [n for n in outputs if (out / n).exists()]:
        raise RefusedError(f"refusing to overwrite existing outputs: {present}")
    args.binding = (
        binding_from_increment(load_increment(args.increment))
        if args.increment
        else APPROVED
    )
    return _STAGES[args.stage](args, out)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.environ.get(SCOPE_ENV_VAR) != STAGE_SCOPE[args.stage]:
        print(
            f"stage {args.stage} requires scope {STAGE_SCOPE[args.stage]}",
            file=sys.stderr,
        )
        return 2
    if foreign := foreign_credentials(args.stage):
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
    except (RefusedError, AppendStoppedError, IncrementError) as exc:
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
