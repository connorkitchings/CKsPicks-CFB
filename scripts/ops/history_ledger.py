#!/usr/bin/env python3
"""Track L preflight, create-only archive, verified readback and isolated recovery."""

import argparse
import hashlib
import json
import os
import secrets
import sys
import time
from collections import Counter
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

enforce_credential_scope()

# ruff: noqa: E402 -- isolate credentials before importing data modules

from cks_picks_cfb.season.archive.coverage_lake import load_deny_set
from cks_picks_cfb.season.archive.coverage_sources import list_bundle_ids
from cks_picks_cfb.season.archive.legacy_forecasts import (
    diff_bucket_snapshots,
    snapshot_archive_bucket,
    verify_export_restore,
)
from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster
from cks_picks_cfb.season.archive.r2_store import (
    GAME_HISTORY_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.archive.verifier import inspect_archive_bundle
from cks_picks_cfb.season.history.adapters import EventStreamFile, merge_streams
from cks_picks_cfb.season.history.adapters.legacy import legacy_events
from cks_picks_cfb.season.history.adapters.releases import read_export_csv
from cks_picks_cfb.season.history.catalog_restore import restore_catalog_snapshots
from cks_picks_cfb.season.history.events import forbidden_text_reasons, sha256_hex
from cks_picks_cfb.season.history.finalize import (
    COMMITTED,
    PROBE_REL_PATH,
    build_final_bytes,
)
from cks_picks_cfb.season.history.ledger import LedgerConfig, LedgerReader, LedgerWriter
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    ordered_hash,
    reconcile,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy
from cks_picks_cfb.season.history.replay import LedgerState
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments

EVIDENCE = ROOT / "docs/plans/2026-12-23/evidence"
BASELINE = EVIDENCE / "track-l-dry-run-remediated"
BUDGET = 167_772_160


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def write_json(path, data):
    raw = json.dumps(data, sort_keys=True, indent=2) + "\n"
    require(not forbidden_text_reasons(raw), "sensitive receipt content")
    path.write_text(raw)


def approved_plan(root):
    expected = json.loads((BASELINE / "determinism.json").read_bytes())[
        "event_streams_pass1"
    ]
    streams = {}
    for name, digest in expected.items():
        directory = "pre" if name.startswith("merged-") else name.split("-")[0]
        path = root / directory / name
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            "source digest changed",
        )
        streams[directory] = path
    events = merge_streams(
        *(EventStreamFile(streams[k]).read() for k in ("pre", "neon"))
    )
    baseline = json.loads((BASELINE / "measurements.json").read_bytes())
    require(
        Counter(e.event_type for e in events)
        == {k: v["count"] for k, v in baseline["events_by_type"].items()},
        "event counts changed",
    )
    state = LedgerState()
    state.apply_all(events)
    batches = [
        list(group) for _, group in groupby(events, key=lambda event: event.event_type)
    ]
    require(len(batches) == baseline["manifests"], "batch count changed")
    content = ordered_hash(
        (event.event_id, seq, i)
        for seq, batch in enumerate(batches, 1)
        for i, event in enumerate(batch)
    )
    require(
        content == baseline["rebuilds"][0]["content_hash"], "ordered content changed"
    )
    objects = {}
    head = None
    for seq, batch in enumerate(batches, 1):
        segments = split_segments(batch)
        for segment in segments:
            objects[segment_rel_path(segment.digest)] = segment.data
        manifest = build_manifest_bytes(seq, head, segments)
        head = sha256_hex(manifest)
        objects[manifest_rel_path(seq)] = manifest
        objects[final_rel_path(seq)] = build_final_bytes(
            seq, COMMITTED, manifest_sha256=head
        )
    size = sum(map(len, objects.values()))
    require(
        size == baseline["r2_ledger_bytes_total"] - baseline["r2_ledger_bytes"]["probe"]
        and size <= BUDGET,
        "unexpected ledger size",
    )
    return batches, objects


class LocalStore:
    """Read-only, credential-free transport for an independently downloaded ledger."""

    config = SimpleNamespace(mode="game_history", prefix=GAME_HISTORY_ARCHIVE_PREFIX)

    def __init__(self, root):
        self.root = root

    def list_objects_under_rel_prefix(self, prefix):
        return [
            (p.relative_to(self.root).as_posix(), p.stat().st_size)
            for p in (self.root / prefix).rglob("*")
            if p.is_file()
        ]

    def read_raw_object(self, rel_path, *, max_bytes):
        path = self.root / rel_path
        require(path.stat().st_size <= max_bytes, "oversized local object")
        return path.read_bytes()


def stage_objects(dest, objects):
    dest.mkdir(mode=0o700, exist_ok=False)
    for name, raw in objects.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)


def readback(reader, objects, dest):
    report = LedgerReader(reader).report()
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
    require(
        report.head_seq == 6 and report.ledger_bytes == sum(map(len, objects.values())),
        "ledger size or head differs",
    )
    copies = {}
    for key, raw in objects.items():
        data = reader.read_raw_object(key, max_bytes=len(raw))
        require(data == raw, "readback differs")
        copies[key] = data
    stage_objects(dest, copies)
    return {
        "head": report.head_sha256,
        "bytes": report.ledger_bytes,
        "objects": len(copies),
    }


def download_ledger(dest):
    """Fetch a complete archive using only R2, with no dry-run streams or cache."""
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="game_history")
    ) as reader:
        report = LedgerReader(reader).report()
        require(
            report.head_seq == 6
            and not any(
                (
                    report.orphan_segments,
                    report.uncommitted,
                    report.stranded_finals,
                    report.abandoned,
                    report.unexpected_keys,
                )
            ),
            "unverified ledger",
        )
        objects = {}
        for key, size in reader.list_objects_under_rel_prefix("ledger"):
            if key == PROBE_REL_PATH:
                continue
            require(
                key.startswith(("ledger/segments/sha256/", "ledger/manifests/"))
                and 0 < size <= 4 * 1024 * 1024,
                "unexpected object",
            )
            raw = reader.read_raw_object(key, max_bytes=size)
            require(len(raw) == size and key not in objects, "inconsistent listing")
            objects[key] = raw
        require(
            sum(map(len, objects.values())) == report.ledger_bytes <= BUDGET,
            "ledger budget or listing mismatch",
        )
        stage_objects(dest, objects)
        local = LedgerReader(LocalStore(dest)).report()
        require(local == report, "downloaded chain differs")
        return {
            "head": report.head_sha256,
            "objects": len(objects),
            "bytes": report.ledger_bytes,
        }


def inspect_sources(root):
    policy = HistoryReadPolicy(held=load_deny_set())
    with R2ArchiveStoreReader(
        R2ArchiveConfig.reader_from_env(mode="canonical")
    ) as reader:
        bundles = []
        for bid in list_bundle_ids(reader):
            policy.assert_key_allowed("bundles/" + bid)
            summary = inspect_archive_bundle(reader, bid)
            require(summary.registered, "archive bundle not registered")
            bundles.append(
                {
                    k: getattr(summary, k)
                    for k in (
                        "run_id",
                        "bundle_id",
                        "archive_manifest_sha256",
                        "registered",
                    )
                }
            )
    write_json(root / "bundles.json", bundles)
    return {"bundles": len(bundles)}


def recovery(root, directory):
    start = time.monotonic()
    reader = LedgerReader(LocalStore(directory))
    sources = root / "sources"
    policy = HistoryReadPolicy(held=load_deny_set())
    legacy = legacy_events(sources / "legacy", policy)
    runs = {
        e.payload["run_ref"]
        for e in legacy.events
        if e.event_type == "forecast_recorded"
    }

    def releases(table):
        rows, _ = read_export_csv(
            sources / "serving", policy, "production", ("release_id",), table=table
        )
        return {r["release_id"] for r in rows}

    bundles = [
        SimpleNamespace(**row)
        for row in json.loads((root / "bundles.json").read_bytes())
    ]
    pins = json.loads((EVIDENCE / "track-l-g2/bundle-exceptions.json").read_bytes())
    with DisposablePgCluster() as cluster:
        db = cluster.create_database("history")
        with cluster.connect(db, user="cks_owner") as conn:
            restore = verify_export_restore(sources / "legacy", conn)
            HistoryProjector(conn).load(reader)
            result = reconcile(conn, reader)
            require(
                result.in_sync
                and not result.pending_seqs
                and result.neon_head == result.r2_head,
                "projection drift",
            )
            require(sum(result.neon_counts.values()) == 91567, "wrong event count")
        catalog = restore_catalog_snapshots(
            cluster,
            db,
            reader,
            snapshot_label="2026-12-23",
            bundles=bundles,
            approved_bundle_only_pins=pins,
            preserved_run_ids=runs,
            exported_release_ids=releases("season_release_predictions"),
            pruned_release_ids=releases("season_releases"),
        )
    return {
        "catalog": catalog,
        "legacy": restore,
        "events": sum(result.neon_counts.values()),
        "hash": result.neon_hash,
        "head": result.r2_head,
        "seconds": round(time.monotonic() - start, 2),
    }


def write_live(root, batches, objects):
    """One initial write only. A mismatched or partial chain requires explicit review."""
    require(
        not (root / "before.json").exists(), "previous live attempt requires review"
    )
    require((root / "rehearsal.json").is_file(), "missing recovery rehearsal")
    trial = json.loads((root / "rehearsal.json").read_bytes())
    require(
        trial["hash"]
        == json.loads((BASELINE / "measurements.json").read_bytes())["rebuilds"][0][
            "content_hash"
        ]
        and trial["catalog"]["bundle_exceptions"] == 9,
        "recovery preflight failed",
    )
    require(
        trial["head"] == [6, sha256_hex(objects[manifest_rel_path(6)])]
        and trial["legacy"]["counts_equal"],
        "rehearsal head or legacy restore differs",
    )
    for key, data in objects.items():
        require((root / "plan" / key).read_bytes() == data, "planned object differs")
    prefix = "rehearsal/n1b/step15-" + secrets.token_hex(8)
    with (
        R2ArchiveStoreReader(
            R2ArchiveConfig.reader_from_env(mode="game_history")
        ) as reader,
        R2ArchiveStoreWriter(
            R2ArchiveConfig.writer_from_env(mode="game_history")
        ) as store,
    ):
        before = snapshot_archive_bucket(reader, "before")
        require(
            before["object_count"] == 460 and before["under_game_history"] == 7,
            "archive changed from Track P baseline",
        )
        require(
            before["multipart_uploads_bucket_wide"] == 0, "unexpected multipart uploads"
        )
        require(
            not reader.list_objects_under_rel_prefix("ledger"),
            "ledger prefix is not empty",
        )
        write_json(root / "before.json", before)
        writer = LedgerWriter(
            store, LedgerConfig(max_ledger_bytes=BUDGET), reader=reader
        )
        with (
            R2ArchiveStoreReader(
                R2ArchiveConfig.reader_from_env(mode="rehearsal", prefix=prefix)
            ) as scratch_reader,
            R2ArchiveStoreWriter(
                R2ArchiveConfig.writer_from_env(mode="rehearsal", prefix=prefix)
            ) as scratch_writer,
        ):
            proof = writer.preflight_locked(scratch_writer, scratch_reader)
        write_json(root / "proof.json", proof)
        expected_keys = {
            proof["key"],
            GAME_HISTORY_ARCHIVE_PREFIX + "/" + PROBE_REL_PATH,
        }

        def check_snapshot(snapshot):
            delta = diff_bucket_snapshots(before, snapshot)
            require(
                delta["clean"]
                and set(delta["added"]) == expected_keys
                and snapshot["multipart_uploads_bucket_wide"] == 0,
                "unexpected bucket changes",
            )
            return delta

        check_snapshot(snapshot_archive_bucket(reader, "probe"))
        for seq, batch in enumerate(batches, 1):
            committed = writer.commit(batch)
            require(
                committed.seq == seq
                and committed.event_count == len(batch)
                and committed.manifest_sha256
                == sha256_hex(objects[manifest_rel_path(seq)]),
                "unexpected committed batch",
            )
            verified = LedgerReader(reader).report()
            require(
                verified.head_seq == seq
                and verified.head_sha256 == committed.manifest_sha256
                and not any(
                    (
                        verified.uncommitted,
                        verified.stranded_finals,
                        verified.orphan_segments,
                        verified.abandoned,
                        verified.unexpected_keys,
                    )
                ),
                "batch readback failed",
            )
            write_json(
                root / f"commit-{seq}.json",
                {
                    "seq": seq,
                    "sha256": committed.manifest_sha256,
                    "events": committed.event_count,
                },
            )
        expected_keys.update(
            GAME_HISTORY_ARCHIVE_PREFIX + "/" + name for name in objects
        )
        after = snapshot_archive_bucket(reader, "after")
        delta = check_snapshot(after)
        write_json(root / "after.json", after)
        result = readback(reader, objects, root / "verified")
        for batch in batches:
            require(writer.commit(batch).event_count == 0, "rerun attempted new events")
        final = snapshot_archive_bucket(reader, "rerun")
        check_snapshot(final)
        require(final["objects"] == after["objects"], "rerun changed bucket")
        write_json(root / "rerun.json", final)
        receipt = {
            **result,
            "before": before["object_count"],
            "after": after["object_count"],
            "delta": delta,
            "proof": proof,
            "idempotent": True,
        }
        write_json(root / "write-receipt.json", receipt)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--inspect", action="store_true")
    modes.add_argument("--download", type=Path)
    modes.add_argument("--rebuild", type=Path)
    modes.add_argument("--confirm-ledger-write", action="store_true")
    modes.add_argument("--readback", type=Path)
    args = parser.parse_args()
    root = args.root
    scope = (
        "archive-write"
        if args.confirm_ledger_write
        else "archive-read"
        if args.inspect or args.readback or args.download
        else "offline"
    )
    require(os.environ.get(SCOPE_ENV_VAR) == scope, "wrong credential scope")
    if args.download:
        result = download_ledger(args.download)
    elif args.inspect:
        result = inspect_sources(root)
    elif args.rebuild:
        result = recovery(root, args.rebuild)
    else:
        batches, objects = approved_plan(root)
        if args.confirm_ledger_write:
            result = write_live(root, batches, objects)
        elif args.readback:
            with R2ArchiveStoreReader(
                R2ArchiveConfig.reader_from_env(mode="game_history")
            ) as reader:
                result = readback(reader, objects, args.readback)
        else:
            stage_objects(root / "plan", objects)
            result = {
                "bytes": sum(map(len, objects.values())),
                "objects": len(objects),
                "batches": [len(b) for b in batches],
                "head": sha256_hex(objects[manifest_rel_path(len(batches))]),
            }
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
