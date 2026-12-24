"""Behavior tests for the ledger writer and reader: manifests, finalization, integrity."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from cks_picks_cfb.season.archive import (
    ArchiveIntegrityError,
    ArchiveValidationError,
)
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    SERVING_EXPORTS_ARCHIVE_PREFIX,
)
from cks_picks_cfb.season.archive.serving_exports import _canonical_json
from cks_picks_cfb.season.history import (
    ConditionalCreateUnavailableError,
    HistoryValidationError,
    LedgerBudgetError,
    LedgerConfig,
    LedgerForkError,
    LedgerIntegrityError,
    LedgerPrefixError,
    LedgerReader,
    LedgerWriter,
)
from cks_picks_cfb.season.history.finalize import (
    ABANDONED,
    COMMITTED,
    PROBE_REL_PATH,
    build_final_bytes,
    parse_final,
)
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.segments import split_segments
from tests.season_history_fixtures import (
    Remote,
    attestation,
    batch,
    forecast,
    game,
    scan_for_secrets,
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def committed(remote: Remote, *batches: list[Any]) -> list[Any]:
    writer = remote.writer()
    return [writer.commit(events) for events in batches]


def all_events(remote: Remote) -> list[dict[str, Any]]:
    return [e for entry in remote.reader().read() for e in entry.events]


# ------------------------------------------------------------------ happy path


def test_commit_roundtrips_events_in_order_with_positions() -> None:
    remote = Remote()
    first, second = committed(remote, batch(2), batch(1, start=3))

    entries = list(remote.reader().read())

    assert [e.seq for e in entries] == [1, 2]
    assert [e.manifest_sha256 for e in entries] == [
        first.manifest_sha256,
        second.manifest_sha256,
    ]
    assert len(entries[0].events) == 6 and len(entries[1].events) == 3
    positions = [e["ledger_position"] for e in entries[0].events]
    assert positions == [(1, i) for i in range(6)]
    assert {"event_id", "event_type", "event_version", "logical_key", "payload"} <= set(
        entries[0].events[0]
    )
    assert remote.reader().report().head_seq == 2


def test_manifest_chain_links_previous_committed_manifest_bytes() -> None:
    remote = Remote()
    first, second = committed(remote, batch(1), batch(1, start=2))

    m1 = remote.bucket.objects[remote.key(manifest_rel_path(1))]
    m2 = json.loads(remote.bucket.objects[remote.key(manifest_rel_path(2))])
    m1_doc = json.loads(m1)

    assert m1_doc["prev"] is None and m1_doc["seq"] == 1
    assert m2["prev"] == sha(m1) == first.manifest_sha256
    assert m1_doc["event_counts"] == {
        "forecast_recorded": 1,
        "schedule_game": 1,
        "source_attestation": 1,
    }
    assert second.seq == 2


def test_as_of_seq_reads_the_earlier_committed_state() -> None:
    remote = Remote()
    committed(remote, batch(1), batch(1, start=2), batch(1, start=3))

    entries = list(remote.reader().read(as_of_seq=2))

    assert [e.seq for e in entries] == [1, 2]
    assert remote.reader().report(as_of_seq=1).head_seq == 1


def test_recommitting_the_same_events_is_idempotent() -> None:
    remote = Remote()
    events = batch(2)
    first = remote.writer().commit(events)
    before = remote.snapshot()

    again = remote.writer().commit(events)

    assert again.seq == first.seq and again.event_count == 0
    assert remote.snapshot() == before


def test_empty_commit_to_empty_ledger_is_refused() -> None:
    with pytest.raises(HistoryValidationError):
        Remote().writer().commit([])


def test_large_commit_splits_into_size_capped_segments() -> None:
    remote = Remote()
    events = batch(12)

    result = remote.writer(max_segment_bytes=1024).commit(events)

    manifest = json.loads(remote.bucket.objects[remote.key(manifest_rel_path(1))])
    assert len(manifest["segments"]) > 1
    assert all(s["size"] <= 1024 for s in manifest["segments"])
    assert result.segments_created == len(manifest["segments"])
    assert [e["event_id"] for e in all_events(remote)] == [e.event_id for e in events]


# ------------------------------------------------------------------ determinism


def test_same_events_produce_identical_bytes_and_independent_state_of_batching() -> (
    None
):
    events = batch(4)
    one, two = Remote(), Remote()
    one.writer().commit(events)
    two.writer().commit(events)
    assert one.snapshot() == two.snapshot()

    split = Remote()
    writer = split.writer()
    writer.commit(events[:5])
    writer.commit(events[5:])
    assert [e["event_id"] for e in all_events(split)] == [e.event_id for e in events]


def test_segment_bytes_are_deterministic_and_content_addressed() -> None:
    events = batch(3)
    a = split_segments(events, 4096)
    b = split_segments(events, 4096)
    assert [s.data for s in a] == [s.data for s in b]
    assert all(sha(s.data) == s.digest for s in a)


# ------------------------------------------------------------------ integrity


def test_tampered_segment_is_detected_on_read() -> None:
    remote = Remote()
    committed(remote, batch(1))
    seg_key = next(k for k in remote.bucket.objects if "/segments/" in k)
    remote.bucket.objects[seg_key] += b" "

    with pytest.raises(LedgerIntegrityError):
        list(remote.reader().read())


def test_missing_segment_of_a_committed_manifest_is_detected() -> None:
    remote = Remote()
    committed(remote, batch(1))
    seg_key = next(k for k in remote.bucket.objects if "/segments/" in k)
    del remote.bucket.objects[seg_key]

    with pytest.raises(LedgerIntegrityError):
        list(remote.reader().read())


def test_tampered_manifest_differs_from_committed_content() -> None:
    remote = Remote()
    committed(remote, batch(1))
    key = remote.key(manifest_rel_path(1))
    doc = json.loads(remote.bucket.objects[key])
    doc["event_counts"]["schedule_game"] = 9
    remote.bucket.objects[key] = _canonical_json(doc)

    with pytest.raises(LedgerForkError):
        list(remote.reader().read())


def test_broken_chain_is_detected() -> None:
    remote = Remote()
    committed(remote, batch(1), batch(1, start=2))
    key = remote.key(manifest_rel_path(2))
    forged = json.loads(remote.bucket.objects[key])
    forged["prev"] = "f" * 64
    raw = _canonical_json(forged)
    remote.bucket.objects[key] = raw
    remote.bucket.objects[remote.key(final_rel_path(2))] = build_final_bytes(
        2, COMMITTED, manifest_sha256=sha(raw)
    )

    with pytest.raises(LedgerIntegrityError, match="broken chain"):
        list(remote.reader().read())


def test_tampered_event_id_inside_a_segment_is_detected() -> None:
    remote = Remote()
    events = batch(1)
    segment = split_segments(events, 4096)[0]
    doc = events[0].to_dict()
    doc["event_id"] = "0" * 64
    forged = _canonical_json(doc) + b"".join(e.to_canonical_bytes() for e in events[1:])
    key = remote.key(f"ledger/segments/sha256/{sha(forged)}")
    remote.bucket.objects[key] = forged
    manifest = build_manifest_bytes(1, None, [segment])
    manifest = manifest.replace(segment.digest.encode(), sha(forged).encode()).replace(
        f'"size":{segment.size}'.encode(), f'"size":{len(forged)}'.encode()
    )
    remote.bucket.objects[remote.key(manifest_rel_path(1))] = manifest
    remote.bucket.objects[remote.key(final_rel_path(1))] = build_final_bytes(
        1, COMMITTED, manifest_sha256=sha(manifest)
    )

    with pytest.raises(LedgerIntegrityError):
        list(remote.reader().read())


def test_manifest_without_committed_final_is_uncommitted_and_ignored() -> None:
    remote = Remote()
    committed(remote, batch(1))
    segments = split_segments(batch(1, start=2), 4096)
    manifest = build_manifest_bytes(
        2, sha(remote.bucket.objects[remote.key(manifest_rel_path(1))]), segments
    )
    remote.bucket.objects[remote.key(manifest_rel_path(2))] = manifest

    report = remote.reader().report()

    assert report.head_seq == 1 and report.uncommitted == (2,)
    assert [e.seq for e in remote.reader().read()] == [1]


def test_abandoned_sequence_is_skipped_and_its_manifest_content_never_valid() -> None:
    remote = Remote()
    committed(remote, batch(1))
    head = sha(remote.bucket.objects[remote.key(manifest_rel_path(1))])
    # A fully valid manifest sits at sequence 2, but the sequence was abandoned.
    segments = split_segments(batch(1, start=2), 4096)
    remote.bucket.objects[remote.key(manifest_rel_path(2))] = build_manifest_bytes(
        2, head, segments
    )
    for s in segments:
        remote.bucket.objects[remote.key(f"ledger/segments/sha256/{s.digest}")] = s.data
    remote.bucket.objects[remote.key(final_rel_path(2))] = build_final_bytes(
        2, ABANDONED, reason="manifest_invalid"
    )

    assert [e.seq for e in remote.reader().read()] == [1]
    assert remote.reader().report().abandoned == (2,)

    # The next commit links past the gap and the abandoned content stays invalid.
    result = remote.writer().commit(batch(1, start=5))
    assert result.seq == 3
    entries = list(remote.reader().read())
    assert [e.seq for e in entries] == [1, 3]
    assert all(
        "1002" not in json.dumps(e["payload"]) for en in entries for e in en.events
    )
    assert (
        json.loads(remote.bucket.objects[remote.key(manifest_rel_path(3))])["prev"]
        == head
    )


def test_finalization_above_a_gap_is_stranded_and_blocks_the_writer() -> None:
    remote = Remote()
    committed(remote, batch(1))
    remote.bucket.objects[remote.key(final_rel_path(3))] = build_final_bytes(
        3, ABANDONED, reason="manifest_invalid"
    )

    assert remote.reader().report().stranded_finals == (3,)
    with pytest.raises(LedgerIntegrityError):
        remote.writer().commit(batch(1, start=2))


def test_final_record_must_match_its_sequence_and_be_well_formed() -> None:
    with pytest.raises(LedgerIntegrityError):
        parse_final(build_final_bytes(2, ABANDONED, reason="manifest_invalid"), 3)
    with pytest.raises(LedgerIntegrityError):
        build_final_bytes(1, ABANDONED, reason="because")
    with pytest.raises(LedgerIntegrityError):
        build_final_bytes(1, COMMITTED)


def test_writer_that_loses_the_manifest_key_to_other_content_raises_fork() -> None:
    remote = Remote()
    events = batch(1)
    foreign = build_manifest_bytes(1, None, split_segments(batch(1, start=9), 4096))

    def hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject" and kwargs["Key"].endswith("00000001.json"):
            remote.bucket.objects[kwargs["Key"]] = foreign

    with pytest.raises(LedgerForkError):
        remote.writer(hook=hook).commit(events)
    assert remote.key(final_rel_path(1)) not in remote.bucket.objects


def test_foreign_unfinalized_manifest_is_abandoned_by_the_next_writer() -> None:
    remote = Remote()
    foreign = build_manifest_bytes(1, None, split_segments(batch(1, start=9), 4096))
    remote.bucket.objects[remote.key(manifest_rel_path(1))] = foreign

    result = remote.writer().commit(batch(1))

    final = parse_final(remote.bucket.objects[remote.key(final_rel_path(1))], 1)
    assert final.decision == ABANDONED and final.reason == "segments_unverifiable"
    assert result.seq == 2
    assert remote.reader().report().abandoned == (1,)


# ------------------------------------------------------------------ write safety


def test_segment_collision_with_different_bytes_is_refused() -> None:
    remote = Remote()
    segment = split_segments(batch(1), 4096)[0]
    remote.bucket.objects[remote.key(f"ledger/segments/sha256/{segment.digest}")] = (
        b"x\n"
    )

    with pytest.raises(ArchiveIntegrityError):
        remote.writer().commit(batch(1))


def test_no_update_or_delete_surface_and_overwrites_are_refused() -> None:
    remote = Remote()
    committed(remote, batch(1))
    before = remote.snapshot()
    writer = remote.writer()

    public = {n for n in dir(writer) if not n.startswith("_")}
    assert public == {"commit", "preflight_locked", "recover", "report"}
    store = remote.writer_store()
    for rel in remote.ledger_keys():
        replacement = b"{}\n"
        with pytest.raises(ArchiveIntegrityError):
            store.put_raw_object_once(
                rel, replacement, sha(replacement), "application/json"
            )
    assert remote.snapshot() == before


def test_wrong_prefix_or_mode_is_refused() -> None:
    remote = Remote()
    from cks_picks_cfb.season.archive import R2ArchiveStoreWriter
    from tests.season_history_fixtures import configs
    from tests.test_season_archive_r2 import FakeR2Client

    for mode, prefix in (
        ("serving_exports", SERVING_EXPORTS_ARCHIVE_PREFIX),
        ("actions_artifacts", ACTIONS_ARTIFACTS_ARCHIVE_PREFIX),
    ):
        _, writer_cfg = configs(mode, prefix)
        store = R2ArchiveStoreWriter(writer_cfg, client=FakeR2Client(remote.bucket))
        with pytest.raises(LedgerPrefixError):
            LedgerWriter(store, LedgerConfig(max_ledger_bytes=1_000))
        with pytest.raises(LedgerPrefixError):
            LedgerReader(store)
    with pytest.raises(ArchiveValidationError):
        configs("game_history", "archives/game-history/other")


def test_size_budget_refuses_a_commit_before_any_write() -> None:
    remote = Remote()
    remote.writer(max_bytes=100_000).commit(batch(1))
    used = remote.reader().report().ledger_bytes
    before = remote.snapshot()

    with pytest.raises(LedgerBudgetError):
        remote.writer(max_bytes=used + 50).commit(batch(1, start=2))

    assert remote.snapshot() == before
    remote.writer(max_bytes=used + 100_000).commit(batch(1, start=2))


def test_size_budget_counts_orphans_and_ignores_reused_segments() -> None:
    remote = Remote()
    events = batch(1)
    fail = {"on": True}

    def hook(op: str, kwargs: dict[str, Any]) -> Any:
        if fail["on"] and op == "PutObject" and kwargs["Key"].endswith("00000001.json"):
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        remote.writer(hook=hook).commit(events)
    orphan_bytes = remote.reader().report().ledger_bytes
    assert orphan_bytes > 0

    fail["on"] = False
    # The retry only needs room for the manifest and final: segments are reused.
    remote.writer(max_bytes=orphan_bytes + 1_000).commit(events)


def test_orphan_segments_are_reported_then_reused_on_retry() -> None:
    remote = Remote()
    events = batch(1)
    fail = {"on": True}

    def hook(op: str, kwargs: dict[str, Any]) -> Any:
        if fail["on"] and op == "PutObject" and kwargs["Key"].endswith("00000001.json"):
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        remote.writer(hook=hook).commit(events)
    report = remote.reader().report()
    assert report.head_seq == 0 and len(report.orphan_segments) == 1

    fail["on"] = False
    result = remote.writer(hook=hook).commit(events)

    assert result.segments_created == 0 and result.segments_reused == 1
    assert remote.reader().report().orphan_segments == ()


def test_unexpected_keys_are_reported_not_trusted() -> None:
    remote = Remote()
    committed(remote, batch(1))
    remote.bucket.objects[remote.key("ledger/notes.txt")] = b"hi"

    assert remote.reader().report().unexpected_keys == ("ledger/notes.txt",)


# ------------------------------------------------------------ conditional create


@pytest.mark.parametrize("locked", [True, False])
def test_separate_conditional_and_lock_probes(locked: bool) -> None:
    from cks_picks_cfb.season.archive import R2ArchiveStoreReader, R2ArchiveStoreWriter
    from tests.season_history_fixtures import configs
    from tests.test_season_archive_r2 import FakeR2Client

    remote = Remote(locked=locked)
    reader, writer = configs("rehearsal", "rehearsal/n1b/step15-test")
    scratch_reader = R2ArchiveStoreReader(
        reader, client=FakeR2Client(remote.bucket, read_only=True)
    )
    scratch_writer = R2ArchiveStoreWriter(writer, client=FakeR2Client(remote.bucket))
    ledger = remote.writer()
    if locked:
        proof = ledger.preflight_locked(scratch_writer, scratch_reader)
        assert proof["observed_http_status"] == 412 and proof["locked"]
        assert ledger.commit(batch(1)).seq == 1
    else:
        with pytest.raises(ConditionalCreateUnavailableError):
            ledger.preflight_locked(scratch_writer, scratch_reader)
        assert remote.ledger_keys() == [PROBE_REL_PATH]


def test_lock_rejection_alone_cannot_prove_conditional_creation() -> None:
    remote = Remote(locked=True)
    with pytest.raises(ConditionalCreateUnavailableError):
        remote.writer().commit(batch(1))
    with pytest.raises(ConditionalCreateUnavailableError):
        remote.writer().recover()
    assert remote.ledger_keys() == [PROBE_REL_PATH]


def test_provider_that_ignores_if_none_match_fails_closed() -> None:
    remote = Remote(locked=False)

    def hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject" and kwargs["Key"].endswith(PROBE_REL_PATH):
            remote.bucket.objects[kwargs["Key"]] = kwargs["Body"]  # silently overwrite
            return {"ETag": '"x"'}

    with pytest.raises(ConditionalCreateUnavailableError):
        remote.writer(hook=hook).commit(batch(1))
    assert not any("segments" in k for k in remote.bucket.objects)


def test_client_without_conditional_create_support_fails_closed() -> None:
    remote = Remote()

    def hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            raise TypeError(
                "put_object() got an unexpected keyword argument 'IfNoneMatch'"
            )

    with pytest.raises(ConditionalCreateUnavailableError):
        remote.writer(hook=hook).commit(batch(1))
    assert remote.ledger_keys() == []


# ------------------------------------------------------------ conflicts and state


def test_divergent_forecasts_under_one_key_record_a_conflict_and_keep_both() -> None:
    remote = Remote()
    a, b = forecast(1, spread="-3.5"), forecast(1, spread="-4.0")
    assert a.payload["forecast_key"] == b.payload["forecast_key"]

    remote.writer().commit([a])
    remote.writer().commit([b])

    events = all_events(remote)
    types = [e["event_type"] for e in events]
    assert types.count("forecast_recorded") == 2 and types.count("conflict") == 1
    conflict = next(e for e in events if e["event_type"] == "conflict")
    assert conflict["payload"]["forecast_ids"] == sorted(
        [a.payload["forecast_id"], b.payload["forecast_id"]]
    )


def test_same_forecast_in_many_bundles_is_one_forecast_and_many_attestations() -> None:
    remote = Remote()
    fc = forecast(1)

    remote.writer().commit([fc, attestation(fc, "bundle-1")])
    remote.writer().commit([fc, attestation(fc, "bundle-2")])

    types = [e["event_type"] for e in all_events(remote)]
    assert types.count("forecast_recorded") == 1
    assert types.count("source_attestation") == 2


def test_invalid_correction_chain_rejects_the_whole_commit() -> None:
    remote = Remote()
    from cks_picks_cfb.season.history import build_correction

    base = game(1)
    remote.writer().commit([base])
    first = build_correction(
        head=base,
        reason_code="source_corrected",
        replacement=game(1, home="Other U").payload,
    )
    second_on_base = build_correction(
        head=base,
        reason_code="source_corrected",
        replacement=game(1, home="Third U").payload,
    )
    remote.writer().commit([first])
    before = remote.snapshot()

    with pytest.raises(HistoryValidationError):
        remote.writer().commit([second_on_base])

    assert remote.snapshot() == before


# ------------------------------------------------------------ hygiene


def test_events_and_manifests_contain_no_secrets_or_local_paths() -> None:
    remote = Remote()
    committed(remote, batch(3), batch(1, start=4))

    stored = {
        k: v
        for k, v in remote.bucket.objects.items()
        if k.startswith(remote.key("ledger"))
    }
    assert stored and scan_for_secrets(stored) == []
    assert scan_for_secrets({"k": b"/" + b"Users" + b"/someone/x"}) != []
    assert scan_for_secrets({"k": b"postgresql://user:pw@host/db"}) != []
    assert scan_for_secrets({"k": b"AKIAABCDEFGHIJKLMNOP"}) != []
