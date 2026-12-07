import io
import json
import subprocess
from datetime import UTC, datetime

import pytest
from botocore.exceptions import ClientError

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    R2LabStore,
    ReadOnlySource,
    ResearchStorage,
    sha256,
)
from cks_picks_cfb.ratings_lab.ledger import LedgerEntry, append, export_jsonl, read_all

PID = "offseason_2027_v1"


def _head() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ledger.REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


HEAD = _head()
HEAD_HASH = sha256(ledger.git_protocol_reader(HEAD))


def make_entry(look: int, **over) -> LedgerEntry:
    base = dict(
        run_id=f"run-{look}",
        commit=HEAD,
        protocol_hash=HEAD_HASH,
        family="fam",
        arm="arm",
        look_count=look,
        protocol_id=PID,
    )
    base.update(over)
    return LedgerEntry(**base)


class FakeClient:
    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def put_object(self, *, Bucket, Key, Body, IfNoneMatch):  # noqa: N803
        if Key in self.objects:
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objects[Key] = Body

    def get_object(self, *, Bucket, Key):  # noqa: N803
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key])}


def fake_r2() -> R2LabStore:
    store = object.__new__(R2LabStore)
    store.bucket, store.identity, store.client = "b", "r2:acct:b", FakeClient()
    return store


@pytest.fixture(params=["local", "r2"])
def storage(request, tmp_path):
    source = ReadOnlySource(LocalLabStore(tmp_path / "source"))
    output = LocalLabStore(tmp_path / "out") if request.param == "local" else fake_r2()
    return ResearchStorage(source=source, output=output)


def test_required_fields_read_from_protocol():
    assert ledger.required_fields() == [
        "run_id",
        "commit",
        "protocol_hash",
        "family",
        "arm",
        "look_count",
    ]


def test_sequential_appends_chain_and_export_round_trips(storage):
    for look in (1, 2, 3):
        append(storage, make_entry(look, metadata={"k": look}))
    entries = read_all(storage, PID)
    assert [e["look_count"] for e in entries] == [1, 2, 3]
    assert entries[0]["previous_entry_sha256"] is None
    key1 = f"ratings-lab/v1/ledger/{PID}/000001.json"
    assert entries[1]["previous_entry_sha256"] == sha256(storage.output.read(key1))
    assert set(ledger.required_fields()) <= set(entries[0])
    exported = export_jsonl(storage, PID)
    assert [json.loads(line) for line in exported.splitlines()] == entries


def test_read_all_empty_ledger(storage):
    assert read_all(storage, PID) == []


@pytest.mark.parametrize("bad_hash", ["", "0" * 64])
def test_missing_or_mismatched_protocol_hash_refused(storage, bad_hash):
    with pytest.raises(ValueError, match="protocol_hash"):
        append(storage, make_entry(1, protocol_hash=bad_hash))


def test_mismatched_protocol_id_refused(storage):
    with pytest.raises(ValueError, match="protocol_id"):
        append(storage, make_entry(1, protocol_id="other_v9"))


def test_stub_reader_mismatch_refused(storage):
    with pytest.raises(ValueError, match="protocol_hash"):
        append(storage, make_entry(1), protocol_reader=lambda c: b"protocol_id: x\n")


@pytest.mark.parametrize(
    "over",
    [
        {"run_id": ""},
        {"family": "  "},
        {"arm": ""},
        {"commit": "abc123"},
        {"commit": "G" * 40},
    ],
)
def test_invalid_fields_refused(storage, over):
    with pytest.raises(ValueError):
        append(storage, make_entry(1, **over))


@pytest.mark.parametrize("look", [0, 2, 5])
def test_first_look_must_be_one(storage, look):
    with pytest.raises(ValueError, match="look_count"):
        append(storage, make_entry(look))


def test_skip_repeat_and_decrease_refused(storage):
    append(storage, make_entry(1))
    append(storage, make_entry(2))
    for bad in (4, 2, 1):
        with pytest.raises(ValueError, match="look_count"):
            append(storage, make_entry(bad))
    assert len(read_all(storage, PID)) == 2


def test_tampered_earlier_entry_breaks_chain(storage):
    append(storage, make_entry(1))
    append(storage, make_entry(2))
    key = f"ratings-lab/v1/ledger/{PID}/000001.json"
    payload = json.loads(storage.output.read(key))
    payload["arm"] = "tampered"
    tampered = ledger.canonical_json(payload)
    if isinstance(storage.output, LocalLabStore):
        storage.output._path(key).write_bytes(tampered)
    else:
        storage.output.client.objects[key] = tampered
    with pytest.raises(ValueError, match="chain"):
        read_all(storage, PID)
    with pytest.raises(ValueError, match="chain"):
        append(storage, make_entry(3))


def test_concurrent_duplicate_write_raises(storage, monkeypatch):
    append(storage, make_entry(1))
    real_read_chain = ledger._read_chain

    def racing(st, pid):
        chain = real_read_chain(st, pid)
        # Another writer lands look 2 between our chain read and our write.
        monkeypatch.setattr(ledger, "_read_chain", real_read_chain)
        append(st, make_entry(2, run_id="other"))
        return chain

    monkeypatch.setattr(ledger, "_read_chain", racing)
    with pytest.raises(ValueError, match="immutable object conflict"):
        append(storage, make_entry(2))


def test_non_missing_read_error_propagates(storage):
    class BoomError(Exception):
        pass

    def broken(key):
        raise BoomError

    storage.output.read = broken
    with pytest.raises(BoomError):
        read_all(storage, PID)


def test_r2_non_404_client_error_propagates(tmp_path):
    store = fake_r2()

    def denied(**_):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")

    store.client.get_object = denied
    storage = ResearchStorage(
        source=ReadOnlySource(LocalLabStore(tmp_path / "s")), output=store
    )
    with pytest.raises(ClientError):
        read_all(storage, PID)


def test_recorded_at_is_utc(storage):
    fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    append(storage, make_entry(1), now=lambda: fixed)
    assert read_all(storage, PID)[0]["recorded_at"] == fixed.isoformat()
