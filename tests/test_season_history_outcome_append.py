"""The approved seven-object ledger append (synthetic ledger, fake R2 only)."""

import copy
import dataclasses
import importlib.util
import json
import os
import stat
from collections import Counter
from pathlib import Path

import pytest
from botocore.exceptions import ReadTimeoutError

from cks_picks_cfb.season.archive.errors import SeasonArchiveError
from cks_picks_cfb.season.archive.pg_disposable import (
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.events import (
    build_grade_recorded,
    build_result_recorded,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import (
    ABANDONED,
    COMMITTED,
    PROBE_REL_PATH,
    build_final_bytes,
)
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.outcomes import append as ap
from cks_picks_cfb.season.history.projection import ordered_hash
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments
from tests.season_history_fixtures import PREFIX, Remote, batch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ops/history_outcomes_append.py"
EVIDENCE = ROOT / "docs/plans/2026-12-24/evidence/track-o-g4a"
STOPS = (ap.AppendStoppedError, SeasonArchiveError)


def _outcomes():
    results = [
        build_result_recorded(
            season="2026",
            game_id=str(1000 + n),
            source_family="release",
            values={
                "home_points": "1",
                "away_points": "0",
                "completion_state": "completed",
            },
            evidence=[
                {"source_family": "release", "completion_basis": "source_stated"}
            ],
        )
        for n in (1, 2)
    ]
    grades = [
        build_grade_recorded(
            season="2026",
            game_id=str(1000 + n),
            target="spread",
            forecast_id=None,
            forecast_link="forecast_absent",
            unlinked_run_ref="run-a",
            grading_version="v1",
            market_snapshot_id=None,
            market_quote_id=None,
            values={"side": "home", "result": "win", "profit_units": "1"},
            evidence=[
                {"source_family": "legacy", "publication_status": "NOT_VERIFIED"}
            ],
        )
        for n in (1, 2)
    ]
    return results, grades


@dataclasses.dataclass
class Case:
    remote: Remote
    binding: ap.Binding
    original: dict
    bundle: dict

    @property
    def keys(self):
        return [o.key for o in self.binding.objects]


def _case(*, locked=True) -> Case:
    """Original seq 2 plus seven planned objects: results (1 segment), grades (2)."""
    remote = Remote()  # seeded unlocked: LedgerWriter's probe needs a plain 412
    writer = remote.writer()
    writer.commit(batch(2))
    head2 = writer.commit(batch(2, start=3))
    remote.bucket.locked_prefixes = (PREFIX,) if locked else ()
    original = {
        k: remote.bucket.objects[PREFIX + k]
        for k in remote.ledger_keys()
        if k != PROBE_REL_PATH
    }
    results, grades = _outcomes()
    bundle, head = {}, head2.manifest_sha256
    for seq, events, size in (
        (3, results, 4_000_000),
        (4, grades, len(grades[0].to_canonical_bytes()) + 1),
    ):
        segments = split_segments(events, size)
        manifest = build_manifest_bytes(seq, head, segments)
        head = sha256_hex(manifest)
        bundle |= {segment_rel_path(s.digest): s.data for s in segments}
        bundle[manifest_rel_path(seq)] = manifest
        bundle[final_rel_path(seq)] = build_final_bytes(
            seq, COMMITTED, manifest_sha256=head
        )
    assert len(bundle) == 7
    state, report = ap.verify_chain({**original, **bundle})
    ordered = [
        (event["event_id"], *event["ledger_position"])
        for entry in ap.LedgerReader(ap.DictStore({**original, **bundle})).read()
        for event in entry.events
    ]
    binding = ap.Binding(
        objects=tuple(
            ap.ApprovedObject(k, len(v), sha256_hex(v)) for k, v in bundle.items()
        ),
        original_seq=2,
        original_head=head2.manifest_sha256,
        original_bytes=sum(map(len, original.values())),
        original_objects=len(original),
        new_seq=4,
        new_head=head,
        total_bytes=report.ledger_bytes,
        events_by_type=(("grade_recorded", 2), ("result_recorded", 2)),
        events_sha256=sha256_hex(
            b"".join(e.to_canonical_bytes() for e in results + grades)
        ),
        total_events=state.event_count,
        content_hash=ordered_hash(ordered),
        events_by_type_and_family=(
            ("grade_recorded/legacy", 2),
            ("result_recorded/release", 2),
        ),
        grades_by_grading_version=(("v1", 2),),
    )
    return Case(remote, binding, original, bundle)


def _puts(log, hook=None):
    """Record every put_object key; then optionally run a fault hook."""

    def record(op, kwargs):
        if op == "PutObject":
            log.append(kwargs["Key"].removeprefix(PREFIX))
        return hook(op, kwargs) if hook else None

    return record


def _run(case, *, hook=None, reader_hook=None, receipts=None):
    log, receipts = [], {} if receipts is None else receipts
    result = ap.append_approved(
        case.binding,
        case.remote.reader_store(reader_hook),
        case.remote.writer_store(_puts(log, hook)),
        case.original,
        case.bundle,
        confirmed=set(receipts),
        record=receipts.__setitem__,
    )
    return result, log, receipts


def _assert_stops(case, *, hook=None, reader_hook=None, allowed_puts=0):
    log = []
    before = set(case.remote.bucket.objects)
    with pytest.raises(STOPS):
        ap.append_approved(
            case.binding,
            case.remote.reader_store(reader_hook),
            case.remote.writer_store(_puts(log, hook)),
            case.original,
            case.bundle,
            confirmed=set(),
            record=lambda *_: None,
        )
    assert len(log) == allowed_puts
    return before


def _finished(case):
    expected = {PREFIX + k: v for k, v in {**case.original, **case.bundle}.items()}
    stored = dict(case.remote.bucket.objects)
    stored.pop(PREFIX + PROBE_REL_PATH)
    return stored == expected


def _plant(case, key, data):
    case.remote.bucket.objects[PREFIX + key] = data


def test_approved_binding_equals_the_committed_evidence():
    plan = json.loads((EVIDENCE / "plan.json").read_bytes())
    totals = json.loads((EVIDENCE / "coverage.json").read_bytes())["totals"]
    projection = json.loads((EVIDENCE / "projection.json").read_bytes())
    digests = json.loads((EVIDENCE / "determinism.json").read_bytes())["files"]
    b = ap.APPROVED
    assert [(o.key, o.size, o.sha256) for o in b.objects] == [
        (o["key"], o["bytes"], o["sha256"]) for o in plan["objects"]
    ]
    assert (b.new_seq, b.new_head, b.total_bytes) == (
        plan["new_head_seq"],
        plan["new_head"],
        plan["total_bytes"],
    )
    assert b.original_bytes == plan["total_bytes"] - plan["new_bytes"]
    assert dict(b.events_by_type) == plan["events_by_type"]
    assert b.events_sha256 == digests["events.jsonl"][0]
    assert b.total_events == sum(projection["events_by_type"].values())
    assert b.content_hash == projection["content_hash"]
    assert dict(b.events_by_type_and_family) == totals["events_by_type_and_family"]
    assert dict(b.grades_by_grading_version) == totals["grades_by_grading_version"]


def test_happy_path_puts_only_the_seven_keys_and_rerun_sends_none():
    case = _case()
    result, log, receipts = _run(case)
    assert result == {"created": 7, "resumed_from": 0}
    # create then lock confirmation, object by object; no probe object, no other key
    assert log == [key for key in case.keys for _ in range(2)]
    assert [receipts[n]["outcome"] for n in range(1, 8)] == ["created"] * 7
    assert _finished(case)
    result, log, _ = _run(case, receipts=receipts)
    assert (result, log) == ({"created": 0, "resumed_from": 7}, [])


@pytest.mark.parametrize("boundary", range(7))
@pytest.mark.parametrize("fault", ["crash_after_create", "lost_response", "readback"])
def test_interruption_at_every_boundary_resumes_to_the_same_state(boundary, fault):
    case = _case()
    key = case.keys[boundary]
    puts = Counter()
    receipts = {}

    def hook(op, kwargs):
        full = kwargs.get("Key", "")
        if op != "PutObject" or full != PREFIX + key:
            return None
        puts[full] += 1
        if fault == "lost_response" and puts[full] == 1:
            case.remote.bucket.objects[full] = kwargs["Body"]
            raise ReadTimeoutError(endpoint_url="https://synthetic.invalid")
        if fault == "crash_after_create" and puts[full] == 2:  # the lock probe
            raise KeyboardInterrupt
        return None

    def reader_hook(op, kwargs):
        if fault == "readback" and op == "GetObject" and kwargs["Key"] == PREFIX + key:
            raise KeyboardInterrupt
        return None

    with pytest.raises((KeyboardInterrupt, *STOPS)):
        _run(case, hook=hook, reader_hook=reader_hook, receipts=receipts)
    assert PREFIX + key in case.remote.bucket.objects
    assert sorted(receipts) == list(range(1, boundary + 1))

    result, log, receipts = _run(case, receipts=receipts)
    assert result == {"created": 6 - boundary, "resumed_from": boundary + 1}
    assert log[0] == key  # the unconfirmed object is confirmed before any write
    assert sorted(receipts) == list(range(1, 8))
    assert _finished(case)
    assert _run(case, receipts=receipts)[1] == []


@pytest.mark.parametrize("written", range(7))
def test_failure_before_a_create_leaves_an_exact_prefix_to_resume(written):
    case = _case()

    def hook(op, kwargs):
        if op == "PutObject" and kwargs["Key"] == PREFIX + case.keys[written]:
            raise KeyboardInterrupt
        return None

    receipts = {}
    with pytest.raises(KeyboardInterrupt):
        _run(case, hook=hook, receipts=receipts)
    result, _, _ = _run(case, receipts=receipts)
    assert result == {"created": 7 - written, "resumed_from": written}
    assert _finished(case)


def test_unexpected_object_stops_without_writes():
    for key in ("ledger/manifests/00000009.json", "ledger/probe/other.json"):
        case = _case()
        _plant(case, key, b"x")
        _assert_stops(case)


def test_approved_object_out_of_order_stops_without_writes():
    case = _case()
    _plant(case, case.keys[1], case.bundle[case.keys[1]])
    _assert_stops(case)


@pytest.mark.parametrize("position", [0, 1, 2])
def test_divergent_bytes_at_an_approved_key_stop_without_writes(position):
    case = _case()
    for key in case.keys[:position]:
        _plant(case, key, case.bundle[key])
    data = case.bundle[case.keys[position]]
    _plant(case, case.keys[position], data[:-1] + b"?")
    _assert_stops(case)


def test_foreign_final_record_stops_without_writes():
    case = _case()
    for key in case.keys[:2]:
        _plant(case, key, case.bundle[key])
    _plant(
        case, case.keys[2], build_final_bytes(3, ABANDONED, reason="manifest_invalid")
    )
    _assert_stops(case)


@pytest.mark.parametrize("position", range(7))
@pytest.mark.parametrize("identical", [True, False])
def test_competing_writer_between_check_and_put_stops(position, identical):
    case = _case()
    key = case.keys[position]
    other = case.bundle[key] if identical else b"other"
    if not identical and key.endswith(".final.json"):
        other = build_final_bytes(
            int(key[-19:-11]), ABANDONED, reason="manifest_invalid"
        )
    seen = []

    def hook(op, kwargs):
        if op == "PutObject" and kwargs["Key"] == PREFIX + key and not seen:
            seen.append(1)
            case.remote.bucket.objects[PREFIX + key] = other
        return None

    log = []
    with pytest.raises(STOPS):
        ap.append_approved(
            case.binding,
            case.remote.reader_store(),
            case.remote.writer_store(_puts(log, hook)),
            case.original,
            case.bundle,
            confirmed=set(),
            record=lambda *_: None,
        )
    assert log[-1] == key and set(log) == set(case.keys[: position + 1])
    assert not any(
        PREFIX + k in case.remote.bucket.objects for k in case.keys[position + 1 :]
    )
    assert case.remote.bucket.objects[PREFIX + key] == other


def test_unlocked_bucket_stops_after_the_first_segment():
    case = _case(locked=False)
    _assert_stops(case, allowed_puts=2)
    assert [k for k in case.keys if PREFIX + k in case.remote.bucket.objects] == [
        case.keys[0]
    ]
    _assert_stops(case, allowed_puts=1)  # the rerun only re-probes


def test_wrong_original_head_stops_without_writes():
    case = _case()
    case.binding = dataclasses.replace(case.binding, original_head="0" * 64)
    _assert_stops(case)


def test_tampered_bundle_stops_without_writes():
    case = _case()
    key = case.keys[3]
    case.bundle[key] = case.bundle[key][:-1] + b" "
    _assert_stops(case)


@pytest.mark.parametrize("where", ["live", "local"])
def test_tampered_original_object_stops_without_writes(where):
    case = _case()
    key = next(k for k in case.original if "/segments/" in k)
    data = case.original[key][:-2] + b" \n"
    if where == "live":
        _plant(case, key, data)
    else:
        case.original = {**case.original, key: data}
    _assert_stops(case)


# --------------------------------------------------------------------------- CLI


@pytest.fixture
def script(monkeypatch):
    for name in list(os.environ):
        if name.startswith("CFB_R2_") or name.endswith("DATABASE_URL"):
            monkeypatch.delenv(name)
    monkeypatch.delenv("CKS_CREDENTIAL_SCOPE", raising=False)
    spec = importlib.util.spec_from_file_location("history_outcomes_append", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root, objects):
    for key, data in objects.items():
        (root / key).parent.mkdir(parents=True, exist_ok=True)
        (root / key).write_bytes(data)
    return root


def _g4a(case, root):
    """A synthetic retained G4a directory with matching committed evidence."""
    g4a, evidence = root / "g4a", root / "evidence"
    stream = b"".join(v for k, v in case.bundle.items() if "/segments/" in k)
    plan = {
        "objects": [
            {"key": o.key, "bytes": o.size, "sha256": o.sha256}
            for o in case.binding.objects
        ]
    }
    files = {"events.jsonl": stream, "plan.json": json.dumps(plan).encode()}
    determinism = json.dumps(
        {"differences": [], "files": {n: [sha256_hex(d)] * 2 for n, d in files.items()}}
    ).encode()
    _tree(g4a / "passA", files)
    _tree(g4a / "passB", files)
    _tree(g4a / "compare", {"determinism.json": determinism})
    _tree(g4a / "passA/plan-ledger", {**case.original, **case.bundle})
    _tree(g4a / "work-passA/ledger", case.original)
    _tree(evidence, {"determinism.json": determinism, "plan.json": files["plan.json"]})
    return g4a, evidence


@pytest.mark.parametrize(
    ("stage", "scope", "extra"),
    [
        ("append", None, {}),
        ("append", "archive-read", {}),
        ("rebuild", "offline", {"DATABASE_URL": "hush"}),
        ("readback", "archive-read", {"CFB_R2_ARCHIVE_WRITE_BUCKET": "hush"}),
    ],
)
def test_wrong_scope_or_foreign_credentials_are_refused(
    script, monkeypatch, capsys, tmp_path, stage, scope, extra
):
    if scope:
        monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", scope)
    for name, value in extra.items():
        monkeypatch.setenv(name, value)
    assert script.main(["--stage", stage, "--out-dir", str(tmp_path / "o")]) == 2
    assert "hush" not in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_stages_end_to_end(script, monkeypatch, capsys, tmp_path):
    case = _case()
    out = tmp_path / "out"
    monkeypatch.setattr(script, "APPROVED", case.binding)
    monkeypatch.setattr(script, "require_reviewed_commit", lambda _sha: None)
    log = []

    def reader():
        store = case.remote.reader_store()
        store._client.list_multipart_uploads = lambda **_: {"Uploads": []}
        return store

    monkeypatch.setattr(script, "open_reader", reader)
    monkeypatch.setattr(
        script, "open_writer", lambda: case.remote.writer_store(_puts(log))
    )

    def run(stage, *args):
        monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", script.STAGE_SCOPE[stage])
        code = script.main(
            ["--stage", stage, "--out-dir", str(out), "--reviewed-commit", "h", *args]
        )
        captured = capsys.readouterr()
        return code, json.loads(captured.out) if code == 0 else captured.err

    original = str(_tree(tmp_path / "original", case.original))

    g4a, evidence = _g4a(case, tmp_path)
    monkeypatch.setattr(script, "EVIDENCE", evidence)
    assert run("check", "--g4a-dir", str(g4a))[0] == 0
    assert stat.S_IMODE((out / "bundle" / case.keys[0]).stat().st_mode) == 0o600
    assert run("check", "--g4a-dir", str(g4a))[0] == 2  # never overwrite

    assert run("snapshot", "--label", "before")[0] == 0
    append = ("append", "--bundle", str(out / "bundle"), "--original", original)
    code, first = run(*append)
    assert (code, first["created"], first["put_requests"]) == (0, 7, 14)
    assert run("snapshot", "--label", "after")[0] == 0
    code, second = run(*append)
    assert (code, second["created"], second["put_requests"]) == (0, 0, 0)
    assert len(log) == 14 and (out / "append-final-2.json").exists()
    assert run("snapshot", "--label", "rerun")[0] == 0
    code, compared = run("compare-snapshots")
    assert code == 0 and compared["added"] == sorted(PREFIX + k for k in case.keys)

    code, readback = run("readback", "--original", original)
    assert (code, readback["objects"]) == (0, len(case.original) + 7)
    try:
        find_postgres_binaries()
    except PgBinaryNotFoundError:
        pytest.skip("PostgreSQL server binaries not found")
    code, rebuilt = run("rebuild", "--ledger-dir", str(out / "ledger"))
    assert (code, rebuilt["events"]) == (0, case.binding.total_events)
    assert rebuilt["repeat_load_added_manifests"] == 0
    assert rebuilt["grades_by_publication_status"] == {"NOT_VERIFIED": 2}
    assert rebuilt["results_by_completion_basis"] == {"source_stated": 2}


def _main(script, monkeypatch, capsys, out, stage, *args):
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", script.STAGE_SCOPE[stage])
    code = script.main(["--stage", stage, "--out-dir", str(out), *args])
    return code, capsys.readouterr().err


@pytest.fixture
def cli(script, monkeypatch):
    case = _case()
    monkeypatch.setattr(script, "APPROVED", case.binding)
    return script, case


def _open_fakes(script, monkeypatch, case):
    """Skip the commit gate and point the CLI at the fake bucket; returns the PUT log."""
    log = []
    monkeypatch.setattr(script, "require_reviewed_commit", lambda _sha: None)
    monkeypatch.setattr(script, "open_reader", case.remote.reader_store)
    monkeypatch.setattr(
        script, "open_writer", lambda: case.remote.writer_store(_puts(log))
    )
    return log


def _append_args(case, root):
    return [
        "--reviewed-commit",
        "h",
        "--bundle",
        str(_tree(root / "bundle-in", case.bundle)),
        "--original",
        str(_tree(root / "original", case.original)),
    ]


@pytest.mark.parametrize("stage", ["snapshot", "append", "readback"])
def test_r2_stages_require_the_reviewed_commit_before_opening_r2(
    cli, monkeypatch, capsys, tmp_path, stage
):
    script, _ = cli
    opened = []
    monkeypatch.setattr(script, "open_reader", lambda: opened.append("reader"))
    monkeypatch.setattr(script, "open_writer", lambda: opened.append("writer"))
    args = ["--reviewed-commit", "0" * 40, "--label", "before"]
    args += ["--bundle", str(tmp_path), "--original", str(tmp_path)]
    code, err = _main(script, monkeypatch, capsys, tmp_path / "o", stage, *args)
    assert (code, opened) == (2, [])
    assert "HEAD differs from --reviewed-commit" in err


def test_receipt_beyond_the_live_prefix_stops_with_no_put(
    cli, monkeypatch, capsys, tmp_path
):
    script, case = cli
    log = _open_fakes(script, monkeypatch, case)
    out, args = tmp_path / "o", _append_args(case, tmp_path)
    assert _main(script, monkeypatch, capsys, out, "append", *args)[0] == 0
    assert not list(out.glob("*.tmp"))
    del case.remote.bucket.objects[PREFIX + case.keys[-1]]
    log.clear()
    code, err = _main(script, monkeypatch, capsys, out, "append", *args)
    assert (code, log) == (2, [])
    assert "lock receipts [7] exceed the prefix of 6" in err
    assert PREFIX + case.keys[-1] not in case.remote.bucket.objects


def test_mismatched_lock_receipt_stops_with_no_put(cli, monkeypatch, capsys, tmp_path):
    script, case = cli
    log = _open_fakes(script, monkeypatch, case)
    out = tmp_path / "o"
    out.mkdir(mode=0o700)
    doc = {"key": case.keys[1], "sha256": "0" * 64, "lock": "locked"}
    (out / "lock-1.json").write_text(json.dumps(doc))
    args = _append_args(case, tmp_path)
    code, err = _main(script, monkeypatch, capsys, out, "append", *args)
    assert (code, log) == (2, [])
    assert "lock receipt 1 does not match" in err


def test_exception_messages_never_reach_stderr(cli, monkeypatch, capsys, tmp_path):
    script, case = cli
    _open_fakes(script, monkeypatch, case)

    def boom(*_args, **_kwargs):
        raise ValueError("SYNTHETIC-VALUE 42")

    monkeypatch.setattr(script, "append_approved", boom)
    out, args = tmp_path / "o", _append_args(case, tmp_path)
    code, err = _main(script, monkeypatch, capsys, out, "append", *args)
    assert code == 1 and "ValueError" in err and "SYNTHETIC-VALUE" not in err
    assert stat.S_IMODE((out / "error.log").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "fault",
    [
        "differences",
        "compare-record",
        "passB-digest",
        "passA-digest",
        "pass-plan",
        "committed-plan",
        "staged-original",
        "staged-extra",
    ],
)
def test_check_refuses_altered_material(cli, monkeypatch, capsys, tmp_path, fault):
    script, case = cli
    g4a, evidence = _g4a(case, tmp_path)
    monkeypatch.setattr(script, "EVIDENCE", evidence)
    staged = g4a / "passA/plan-ledger"
    if fault == "differences":
        path = evidence / "determinism.json"
        doc = json.loads(path.read_bytes()) | {"differences": ["x"]}
        path.write_text(json.dumps(doc))
        (g4a / "compare/determinism.json").write_text(json.dumps(doc))
    elif fault == "compare-record":
        (g4a / "compare/determinism.json").write_text("{}")
    elif fault.endswith("-digest"):
        (g4a / fault.split("-")[0] / "events.jsonl").write_bytes(b"x")
    elif fault == "pass-plan":
        # Digests still agree, so only the plan comparison can refuse.
        data = b"{}"
        for path in (g4a / "passA/plan.json", g4a / "passB/plan.json"):
            path.write_bytes(data)
        for path in (evidence / "determinism.json", g4a / "compare/determinism.json"):
            doc = json.loads(path.read_bytes())
            doc["files"]["plan.json"] = [sha256_hex(data)] * 2
            path.write_text(json.dumps(doc))
    elif fault == "committed-plan":
        path = evidence / "plan.json"
        plan = json.loads(path.read_bytes())
        plan["objects"][0]["bytes"] += 1
        path.write_text(json.dumps(plan))
    elif fault == "staged-original":
        key = next(iter(case.original))
        (staged / key).write_bytes(case.original[key][:-1] + b" ")
    else:
        _tree(staged, {"ledger/manifests/00000009.json": b"{}"})
    out = tmp_path / "o"
    code, err = _main(script, monkeypatch, capsys, out, "check", "--g4a-dir", str(g4a))
    assert code == 2 and err.startswith("refused: ")
    assert not (out / "bundle").exists()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"total_events": 1}, "total, head or content hash"),
        ({"new_head": "0" * 64}, "total, head or content hash"),
        ({"content_hash": "0" * 64}, "total, head or content hash"),
        ({"events_by_type_and_family": ()}, "events_by_type_and_family differs"),
        ({"grades_by_grading_version": (("v1", 3),)}, "grading_version differs"),
        ("repeat-load", "repeat load changed"),
    ],
)
def test_rebuild_refusals(cli, monkeypatch, capsys, tmp_path, change, message):
    try:
        find_postgres_binaries()
    except PgBinaryNotFoundError:
        pytest.skip("PostgreSQL server binaries not found")
    script, case = cli
    ledger = _tree(tmp_path / "ledger", {**case.original, **case.bundle})
    # The chain check would refuse first; disable it to reach the rebuild's own gates.
    monkeypatch.setattr(script, "_verify_ledger", lambda *_: None)
    if change == "repeat-load":
        calls = []

        class Repeating(script.HistoryProjector):
            def load(self, reader):
                result = super().load(reader)
                calls.append(1)
                if len(calls) == 2:
                    return dataclasses.replace(result, loaded=(9,))
                return result

        monkeypatch.setattr(script, "HistoryProjector", Repeating)
    else:
        monkeypatch.setattr(
            script, "APPROVED", dataclasses.replace(case.binding, **change)
        )
    out = tmp_path / "o"
    code, err = _main(
        script, monkeypatch, capsys, out, "rebuild", "--ledger-dir", str(ledger)
    )
    assert code == 2 and message in err
    assert not (out / "rebuild.json").exists()


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (None, None),
        ("extra", "approved objects"),
        ("missing", "approved objects"),
        ("size", "approved objects"),
        ("removed", "approved objects"),
        ("changed", "approved objects"),
        ("rerun-added", "rerun changed"),
        ("rerun-changed", "rerun changed"),
        ("multipart", "multipart"),
        ("multipart-unknown", "multipart"),
    ],
)
def test_compare_snapshots(cli, monkeypatch, capsys, tmp_path, fault, message):
    script, case = cli
    old = [{"key": "a", "size": 1, "etag": "x"}]
    new = [{"key": PREFIX + o.key, "size": o.size} for o in case.binding.objects]
    snapshots = {
        label: {
            "objects": copy.deepcopy(old if label == "before" else old + new),
            "multipart_uploads_bucket_wide": 0,
        }
        for label in ("before", "after", "rerun")
    }
    after, rerun = snapshots["after"]["objects"], snapshots["rerun"]["objects"]
    for objects in (after, rerun):
        if fault == "extra":
            objects.append({"key": "elsewhere", "size": 1})
        elif fault == "missing":
            objects.pop()
        elif fault == "size":
            objects[-1]["size"] += 1
        elif fault == "removed":
            objects.pop(0)
        elif fault == "changed":
            objects[0]["etag"] = "y"
    if fault == "rerun-added":
        rerun.append({"key": "n", "size": 1})
    elif fault == "rerun-changed":
        rerun[-1]["etag"] = "n"
    elif fault and fault.startswith("multipart"):
        snapshots["rerun"]["multipart_uploads_bucket_wide"] = (
            None if fault.endswith("unknown") else 1
        )
    out = tmp_path / "o"
    out.mkdir(mode=0o700)
    for label, doc in snapshots.items():
        (out / f"snapshot-{label}.json").write_text(json.dumps(doc))
    code, err = _main(script, monkeypatch, capsys, out, "compare-snapshots")
    assert code == (2 if fault else 0)
    assert not message or message in err
