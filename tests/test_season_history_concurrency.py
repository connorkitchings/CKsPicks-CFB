"""Concurrent recovery versus abandonment, and writer races, on the race-capable fake R2.

The fake enforces ``IfNoneMatch="*"`` atomically under the bucket lock, so the loser of a
finalization race sees a 412 and must abort.
"""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest
from botocore.exceptions import ClientError

from cks_picks_cfb.season.history import (
    FinalizationLostError,
    LedgerForkError,
)
from cks_picks_cfb.season.history.finalize import ABANDONED, COMMITTED, parse_final
from cks_picks_cfb.season.history.manifest import final_rel_path
from tests.season_history_fixtures import Remote, batch

TIMEOUT = 10


def _no_such_key(op: str, kwargs: dict[str, Any]) -> Any:
    if op == "GetObject" and "/segments/" in kwargs["Key"]:
        raise ClientError(
            {
                "Error": {"Code": "NoSuchKey", "Message": "gone"},
                "ResponseMetadata": {"HTTPStatusCode": 404},
            },
            "GetObject",
        )


def _is_final_put(op: str, kwargs: dict[str, Any]) -> bool:
    return op == "PutObject" and kwargs["Key"].endswith(".final.json")


def _decision(remote: Remote, seq: int = 1) -> str:
    return parse_final(
        remote.bucket.objects[remote.key(final_rel_path(seq))], seq
    ).decision


def _run(fn: Any, out: dict[str, Any], name: str) -> threading.Thread:
    def target() -> None:
        try:
            out[name] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertions
            out[name] = ("err", exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


@pytest.mark.parametrize("round_no", range(25))
def test_recovery_and_stalled_commit_race_for_one_sequence(round_no: int) -> None:
    remote = Remote()
    barrier = threading.Barrier(2, timeout=TIMEOUT)
    manifest_written = threading.Event()

    def stalled(op: str, kwargs: dict[str, Any]) -> Any:
        if _is_final_put(op, kwargs):
            manifest_written.set()
            barrier.wait()

    def recoverer(op: str, kwargs: dict[str, Any]) -> Any:
        if _is_final_put(op, kwargs):
            barrier.wait()

    writer_a = remote.writer(hook=stalled)
    writer_b = remote.writer(hook=recoverer, reader_hook=_no_such_key)
    out: dict[str, Any] = {}
    thread_a = _run(lambda: writer_a.commit(batch(1)), out, "a")
    assert manifest_written.wait(TIMEOUT)
    thread_b = _run(writer_b.recover, out, "b")
    thread_a.join(TIMEOUT)
    thread_b.join(TIMEOUT)

    losers = [n for n, (kind, v) in out.items() if kind == "err"]
    assert len(losers) == 1
    assert isinstance(out[losers[0]][1], FinalizationLostError)
    decision = _decision(remote)
    assert out[losers[0]][1].winner == decision
    # Readers see exactly one decision.
    report = remote.reader().report()
    if decision == COMMITTED:
        assert (report.head_seq, report.abandoned) == (1, ())
        assert out["a"][0] == "ok"
    else:
        assert (report.head_seq, report.abandoned) == (0, (1,))
        assert out["b"] == ("ok", ABANDONED)
        assert list(remote.reader().read()) == []


def test_stalled_writer_finalizing_after_abandonment_loses_cleanly() -> None:
    remote = Remote()
    release = threading.Event()
    manifest_written = threading.Event()

    def stalled(op: str, kwargs: dict[str, Any]) -> Any:
        if _is_final_put(op, kwargs):
            manifest_written.set()
            assert release.wait(TIMEOUT)

    out: dict[str, Any] = {}
    thread = _run(lambda: remote.writer(hook=stalled).commit(batch(1)), out, "a")
    assert manifest_written.wait(TIMEOUT)

    decided = remote.writer(reader_hook=_no_such_key).recover()
    release.set()
    thread.join(TIMEOUT)

    assert decided == ABANDONED
    kind, error = out["a"]
    assert kind == "err" and isinstance(error, FinalizationLostError)
    assert error.winner == ABANDONED and error.seq == 1
    assert _decision(remote) == ABANDONED
    assert list(remote.reader().read()) == []
    # The ledger keeps working: the next commit uses sequence 2.
    assert remote.writer().commit(batch(1)).seq == 2


def test_recovery_commits_a_complete_manifest_and_the_stalled_writer_agrees() -> None:
    remote = Remote()
    release = threading.Event()
    manifest_written = threading.Event()

    def stalled(op: str, kwargs: dict[str, Any]) -> Any:
        if _is_final_put(op, kwargs):
            manifest_written.set()
            assert release.wait(TIMEOUT)

    out: dict[str, Any] = {}
    thread = _run(lambda: remote.writer(hook=stalled).commit(batch(1)), out, "a")
    assert manifest_written.wait(TIMEOUT)

    assert remote.writer().recover() == COMMITTED
    release.set()
    thread.join(TIMEOUT)

    assert out["a"][0] == "ok"  # identical COMMITTED bytes: verified existing
    assert _decision(remote) == COMMITTED
    assert [e.seq for e in remote.reader().read()] == [1]


def test_recovery_after_the_commit_finalized_has_nothing_to_do() -> None:
    remote = Remote()
    remote.writer().commit(batch(1))

    assert remote.writer().recover() is None


def test_recovery_is_refused_for_a_sequence_that_is_not_the_head_successor() -> None:
    remote = Remote()
    remote.writer().commit(batch(1))
    # A stray unfinalized manifest at sequence 3 (sequence 2 is empty) is never touched.
    from cks_picks_cfb.season.history.manifest import (
        build_manifest_bytes,
        manifest_rel_path,
    )
    from cks_picks_cfb.season.history.segments import split_segments

    remote.bucket.objects[remote.key(manifest_rel_path(3))] = build_manifest_bytes(
        3, "a" * 64, split_segments(batch(1, start=7), 4096)
    )

    assert remote.writer().recover() is None
    assert remote.key(final_rel_path(3)) not in remote.bucket.objects
    assert remote.reader().report().uncommitted == (3,)


def test_two_writers_racing_for_one_sequence_yield_one_manifest_and_a_fork_stop() -> (
    None
):
    remote = Remote()
    barrier = threading.Barrier(2, timeout=TIMEOUT)

    def meet(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject" and kwargs["Key"].endswith("00000001.json"):
            barrier.wait()

    out: dict[str, Any] = {}
    threads = [
        _run(lambda: remote.writer(hook=meet).commit(batch(1)), out, "a"),
        _run(lambda: remote.writer(hook=meet).commit(batch(1, start=5)), out, "b"),
    ]
    for thread in threads:
        thread.join(TIMEOUT)

    kinds = sorted(kind for kind, _ in out.values())
    assert kinds == ["err", "ok"]
    error = next(v for kind, v in out.values() if kind == "err")
    assert isinstance(error, LedgerForkError)
    entries = list(remote.reader().read())
    assert [e.seq for e in entries] == [1]
    winner = next(v for kind, v in out.values() if kind == "ok")
    assert entries[0].manifest_sha256 == winner.manifest_sha256
    manifest = json.loads(
        remote.bucket.objects[remote.key("ledger/manifests/00000001.json")]
    )
    assert manifest["seq"] == 1
