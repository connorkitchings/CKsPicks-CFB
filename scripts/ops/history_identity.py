#!/usr/bin/env python3
"""Build and plan the 140 missing 2025 schedule identities (nothing is written to R2).

Each stage is its own process under ``run_scoped.py --scope``; ``CKS_CREDENTIAL_SCOPE``
is required. Dataset references come from ``history_dry_run.py --stage preview-refs``.

1. ``--stage ledger`` (``archive-read``): download exactly the increment's base objects
   into ``<out>/ledger``; writes ``ledger.json``.
2. ``--stage build`` (``lake-read``; ``--dataset-refs``): filters the references to the
   pinned 2025 version, reads that one object and writes ``events.jsonl`` and
   ``build.json``. Run twice, into two directories.
3. ``--stage plan`` (``offline``; ``--first --second --ledger-dir``): requires the two
   builds to be byte-identical, stages the appended ledger in ``<out>/plan-ledger`` and
   writes ``events.jsonl``, ``plan.json`` and ``increment-candidate.json`` (the increment
   with its digests filled, still ``unbuilt``: review it, copy it over
   ``conf/history/increments/<name>.json``, mark it ``reviewed`` and commit).

``ledger`` and ``build`` require ``--reviewed-commit`` equal to a clean HEAD.
``--out-dir`` must be a mode 0700 directory outside every worktree. Output carries
counts, digests and game ids only.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import traceback
import warnings
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from history_outcomes_append import _write_tree, open_reader
from history_outcomes_dry_run import (
    DATABASE_URL_VARS,
    RefusedError,
    _write,
    _write_json,
    prepare_out_dir,
    require_reviewed_commit,
)

from cks_picks_cfb.season.history import increment as increments
from cks_picks_cfb.season.history.adapters import EventStreamFile
from cks_picks_cfb.season.history.adapters.population import read_dataset_refs
from cks_picks_cfb.season.history.errors import (
    HistoryForbiddenReadError,
    HistoryValidationError,
)
from cks_picks_cfb.season.history.events import sha256_hex
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.identity import (
    build_identity_events,
    missing_games,
)
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.outcomes.append import (
    AppendStoppedError,
    DictStore,
    load_dir,
    verify_chain,
)
from cks_picks_cfb.season.history.outcomes.plan import plan_increment
from cks_picks_cfb.season.history.outcomes.population import (
    load_population,
    verify_against_ledger,
)

INCREMENT = "manifest-0009-schedule-identity"
STAGE_SCOPE = {"ledger": "archive-read", "build": "lake-read", "plan": "offline"}
STAGE_ARGS = {
    "ledger": ("reviewed_commit",),
    "build": ("reviewed_commit", "dataset_refs"),
    "plan": ("first", "second", "ledger_dir"),
}
STAGE_OUTPUTS = {
    "ledger": ("ledger", "ledger.json"),
    "build": ("events.jsonl", "build.json"),
    "plan": ("events.jsonl", "plan-ledger", "plan.json", "increment-candidate.json"),
}


def foreign_credentials(stage: str) -> list[str]:
    """Names of variables that do not belong in ``stage``'s process (names only)."""

    def foreign(name: str) -> bool:
        if name in DATABASE_URL_VARS:
            return True
        if stage == "build":
            return name.startswith("CFB_R2_ARCHIVE_")
        if stage == "ledger":
            return name.startswith("CFB_R2_ARCHIVE_WRITE_")
        return name.startswith("CFB_R2_")

    return sorted(k for k in os.environ if foreign(k))


def open_lake() -> tuple[Any, str]:
    """The Production lake reader (held keys refused) and its bucket."""
    from cks_picks_cfb.season.archive import coverage_lake as cl

    bucket = os.environ.get("CFB_R2_BUCKET", "").strip()
    if not bucket:
        raise RefusedError("CFB_R2_BUCKET is required for the build stage")
    client = cl.build_lake_client(os.environ)
    return cl.LakeReader(client, {"production": bucket}, cl.load_deny_set()), bucket


def _ledger(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    base = increments.load_increment(args.increment).base_objects
    with open_reader() as reader:
        live = {
            key: size
            for key, size in reader.list_objects_under_rel_prefix("ledger")
            if key != PROBE_REL_PATH
        }
        if live != {key: o["size"] for key, o in base.items()}:
            raise RefusedError("live ledger keys or sizes differ from the base objects")
        objects = {
            key: reader.read_raw_object(key, max_bytes=size)
            for key, size in live.items()
        }
    if differing := sorted(
        k for k, data in objects.items() if sha256_hex(data) != base[k]["sha256"]
    ):
        raise RefusedError(f"ledger objects differ from the base: {differing}")
    _write_tree(out / "ledger", objects)
    doc = {"objects": len(objects), "bytes": sum(map(len, objects.values()))}
    return {"ledger_sha256": _write_json(out / "ledger.json", doc), **doc}


def _build(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    reader, bucket = open_lake()
    events, receipts = build_identity_events(
        reader,
        read_dataset_refs(args.dataset_refs),
        bucket=bucket,
        population=load_population(),
    )
    stream = b"".join(e.to_canonical_bytes() for e in events)
    doc = receipts | {
        "objects_read": reader.accessed_object_uris(),
        "events_sha256": _write(out / "events.jsonl", stream),
    }
    return {"build_sha256": _write_json(out / "build.json", doc), **doc}


def ledger_state(directory: Path) -> tuple[list[dict[str, Any]], tuple[int, str]]:
    """Events and head of a ledger directory, verified from genesis."""
    objects = load_dir(directory)
    _, report = verify_chain(objects)
    events = [
        event
        for entry in LedgerReader(DictStore(objects)).read()
        for event in entry.events
    ]
    return events, (report.head_seq, report.head_sha256)


def _plan(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    first, second = args.first.resolve(), args.second.resolve()
    if first == second:
        raise RefusedError("--first and --second must differ")
    stream = (first / "events.jsonl").read_bytes()
    if stream != (second / "events.jsonl").read_bytes():
        raise RefusedError("the two builds differ")
    events = EventStreamFile(first / "events.jsonl").read()
    spec = increments.load_increment(args.increment)
    population = load_population()
    keys = [(int(e.payload["season"]), int(e.payload["game_id"])) for e in events]
    if (
        any(e.event_type != "schedule_game" for e in events)
        or len(keys) != len(set(keys))
        or set(keys) != spec.added_schedule_keys
        or set(keys) != set(missing_games(population))
    ):
        raise RefusedError("built events differ from the increment's schedule keys")

    entries, head = ledger_state(args.ledger_dir)
    before = verify_against_ledger(population, entries, increment=spec, head=head)
    plan = plan_increment(args.ledger_dir, events, out / "plan-ledger", spec)
    built = plan.pop("built")
    document = increments.INCREMENT_DIR / f"{args.increment}.json"
    candidate = json.loads(document.read_bytes()) | built
    entries, head = ledger_state(out / "plan-ledger")
    after = verify_against_ledger(
        population,
        entries,
        increment=increments.parse_increment(candidate),
        head=head,
    )
    _write(out / "events.jsonl", stream)
    _write(
        out / "increment-candidate.json",
        (json.dumps(candidate, sort_keys=True, indent=2) + "\n").encode("ascii"),
    )
    doc = plan | {"population_before": before, "population_after": after}
    return {
        "plan_sha256": _write_json(out / "plan.json", doc),
        "events_sha256": built["events_sha256"],
        "events_by_type": plan["events_by_type"],
        "head_seq": plan["new_head_seq"],
        "head": built["head_sha256"],
        "content_hash": built["content_hash"],
        "events": spec.events,
        "schedule_events": spec.events_by_type["schedule_game"],
        "total_bytes": built["total_bytes"],
        "new_objects": len(built["objects"]),
    }


_STAGES = {"ledger": _ledger, "build": _build, "plan": _plan}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", required=True, choices=sorted(STAGE_SCOPE))
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--increment", default=INCREMENT)
    p.add_argument("--reviewed-commit", help="ledger/build: the reviewed HEAD SHA")
    p.add_argument("--dataset-refs", type=Path, help="build: preview-refs output")
    p.add_argument("--first", type=Path, help="plan: first build directory")
    p.add_argument("--second", type=Path, help="plan: second build directory")
    p.add_argument("--ledger-dir", type=Path, help="plan: <ledger out>/ledger")
    return p


def _run(args: argparse.Namespace, out: Path) -> dict[str, Any]:
    if missing := [a for a in STAGE_ARGS[args.stage] if getattr(args, a) is None]:
        names = ", ".join("--" + a.replace("_", "-") for a in missing)
        raise RefusedError(f"stage {args.stage} requires {names}")
    if "reviewed_commit" in STAGE_ARGS[args.stage]:
        require_reviewed_commit(args.reviewed_commit)
    if present := [n for n in STAGE_OUTPUTS[args.stage] if (out / n).exists()]:
        raise RefusedError(f"refusing to overwrite existing outputs: {present}")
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
    except (
        RefusedError,
        AppendStoppedError,
        HistoryForbiddenReadError,
        HistoryValidationError,  # identity and increment refusals
    ) as exc:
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
