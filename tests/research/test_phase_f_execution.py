"""The one-time lifecycle: every state of contract section 3.5, by fault injection.

Synthetic world only; temporary labs, temporary git repositories and in-memory readers.
"""

from __future__ import annotations

import io
import json
import logging
import os
import pickle
import shutil
import signal
import subprocess
import sys
import time
import traceback
import warnings
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger, scoring
from cks_picks_cfb.ratings_lab.artifacts import LocalLabStore, sha256
from scripts.research import phase_f_binding as binding
from scripts.research import phase_f_cli as cli
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_rehearsal as rehearsal

REPO = rehearsal.REPO
TEXT = machinery.AUTHORIZATION_TEXT
SECRET = "SCORE-VALUE-99173"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    w = rehearsal.build_world(tmp_path_factory.mktemp("world"))
    rehearsal.commit_declaration(w)
    return w


@pytest.fixture
def w(built, tmp_path):
    """A private copy of the committed world."""
    root = tmp_path / "w"
    shutil.copytree(built["work"], root)
    old = built["sources"]
    sources = machinery.DeclarationSources(
        root / "repo",
        rehearsal.temporary_storage(root),
        old.frozen_prefix,
        old.controls_prefix,
        root / "forecasts",
        root / "inputs",
    )
    source = built["declaration"]["outcome_source"]
    reader = rehearsal.SyntheticPins(
        {
            source["finals_uri"]: built["finals"],
            source["schedule_uri"]: built["schedule"],
        }
    )
    return {
        **built,
        "work": root,
        "sources": sources,
        "reader": reader,
        "path": root / "repo" / "declaration.json",
    }


def run(w, **changes):
    kwargs = {"authorization": TEXT, "registration": w["registration"], **changes}
    return execution.score(
        w["path"], w["sources"], kwargs.pop("reader", w["reader"]), **kwargs
    )


def phase(w) -> Path:
    return w["sources"].storage.output.root / execution.ROOT


def files(w) -> set[str]:
    """Everything the lifecycle left, except the lock."""
    base = phase(w)
    return {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and p.name != "lock"
    }


def stages(w) -> list[str]:
    records = sorted(phase(w).glob("journal/*/*.json"))
    return [json.loads(p.read_bytes())["stage"] for p in records]


def looks(w) -> int:
    protocol_id = w["declaration"]["ledger"]["protocol_id"]
    return len(ledger.read_all(w["sources"].storage, protocol_id))


def rid(w) -> str:
    return machinery.run_id(w["declaration"])


def results(w) -> set[str]:
    directory = phase(w) / rid(w)
    return {p.name for p in directory.iterdir()} if directory.exists() else set()


def retrieval(w, number: int, kind: str) -> dict:
    return json.loads((phase(w) / f"retrievals/{number:06d}-{kind}.json").read_bytes())


def assert_spent(w, expected_looks: int):
    """A marker exists and a second invocation refuses before any read."""
    assert (phase(w) / rid(w) / "started.json").exists()
    assert looks(w) == expected_looks
    reader = rehearsal.SyntheticPins(w["reader"].blobs)
    before = files(w)
    with pytest.raises(machinery.RepeatEvaluationError):
        run(w, reader=reader)
    assert reader.calls == [] and files(w) == before and looks(w) == expected_looks


def boom(*_args, **_kwargs):
    raise ValueError(SECRET)


def break_later(w, monkeypatch, name, replacement):
    """A reader that patches `machinery.<name>` once reading starts: the preflight's
    numeric self-check calls `decide` and `report` too."""

    class Reader(rehearsal.SyntheticPins):
        def read_bytes(self, uri):
            monkeypatch.setattr(machinery, name, replacement)
            return super().read_bytes(uri)

    return {**w, "reader": Reader(w["reader"].blobs)}


class FailingStore(LocalLabStore):
    """Refuses to write any key with the given ending."""

    def __init__(self, root, ending):
        super().__init__(root)
        self.ending = ending

    def create_once(self, key, data):
        if key.endswith(self.ending):
            raise OSError(SECRET)
        return super().create_once(key, data)


def fail_writes(w, ending):
    old = w["sources"]
    storage = machinery.ResearchStorage(
        old.storage.source, FailingStore(old.storage.output.root, ending)
    )
    return {
        **w,
        "sources": machinery.DeclarationSources(
            old.repo_root,
            storage,
            old.frozen_prefix,
            old.controls_prefix,
            old.forecast_dir,
            old.inputs_dir,
        ),
    }


# ------------------------------------------------------------------ success
def test_one_scoring_persists_the_bundle_and_spends_look_14(w):
    emitted = []
    out = run(w, emit=lambda stage, digest: emitted.append((stage, digest)))
    assert out["run_id"] == rid(w) and looks(w) == 14
    assert results(w) == {*execution.RESULT_FILES, "started.json", "scoring.json"}
    assert w["reader"].calls == ["synthetic://finals", "synthetic://schedule"]
    assert stages(w) == [
        "preflight_passed",
        "inputs_verified",
        "marker_claimed",
        "ledger_appended",
        "outcomes_decoded",
        "comparison_starting",
        "decisions_persisted",
        "sensitivity_persisted",
        "receipt_persisted",
    ]
    for number, what in ((1, "finals"), (2, "schedule")):
        assert retrieval(w, number, "intent")["uri"] == f"synthetic://{what}"
        receipt = retrieval(w, number, "receipt")
        assert receipt["status"] == "ok"
        assert receipt["size"] == len(w[what])
        assert receipt["observed_sha256"] == sha256(w[what])
    entry = ledger.read_all(
        w["sources"].storage, w["declaration"]["ledger"]["protocol_id"]
    )[-1]
    assert (entry["family"], entry["arm"], entry["look_count"], entry["run_id"]) == (
        machinery.FAMILY,
        machinery.ARM,
        14,
        rid(w),
    )
    assert entry["metadata"] == {"declaration_sha256": sha256(w["path"].read_bytes())}
    # only stage names and hashes leave the lifecycle
    assert all(d is None or len(d) == 64 for _, d in emitted)
    assert set(out) == {"run_id", "receipt_sha256"}
    assert_spent(w, 14)


def test_the_stored_bundle_reproduces_the_registered_statistics(w):
    run(w)
    storage = w["sources"].storage
    receipt = execution.verify_receipt(storage, rid(w))
    base = phase(w) / rid(w)
    decisions = json.loads((base / "decisions.json").read_bytes())
    games = pd.read_parquet(io.BytesIO((base / "scored_games.parquet").read_bytes()))
    spec = receipt["spec"]
    blocks = (games.season * 100 + games.week).to_numpy()
    index = scoring.block_index_matrix(blocks, spec["replicates"], spec["seed"])
    actual = (games.home_points - games.away_points).to_numpy(float)
    v5 = np.abs(games.v5_margin.to_numpy(float) - actual)
    stack = np.abs(games.stack_margin.to_numpy(float) - actual)
    registered = decisions["hypotheses"]["stack_margin"]
    assert float((v5 - stack).mean()) == registered["gain"]
    assert (
        scoring.block_bootstrap(v5 - stack, blocks, index)["ci95"] == registered["ci95"]
    )
    pooled = decisions["gates"]["stack_margin"]["pooled_mae"]
    assert pooled == {"v5": float(v5.mean()), "stack": float(stack.mean())}
    assert len(games) == 9 * 59
    assert {"home_id", "away_id", "neutral_site", "home_team"} <= set(games)


def test_a_stored_file_that_differs_from_its_receipt_is_refused(w):
    run(w)
    target = phase(w) / rid(w) / "decisions.json"
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(machinery.PhaseFError, match="decisions.json"):
        execution.verify_receipt(w["sources"].storage, rid(w))


# ------------------------------------------------------------------ refusals
def assert_nothing(w, call, error):
    with pytest.raises(error):
        call()
    assert w["reader"].calls == [] and files(w) == set() and looks(w) == 13


@pytest.mark.parametrize("text", ["", "Authorized: score Phase F", "go"])
def test_wrong_authorization_is_refused_before_any_write(w, text):
    assert_nothing(w, lambda: run(w, authorization=text), machinery.AuthorizationError)
    assert not phase(w).exists()


def test_declaration_drift_leaves_no_marker_and_spends_no_look(w):
    (w["sources"].repo_root / "scripts/research/rehearsal_helper.py").write_text(
        "VALUE = 2\n"
    )
    rehearsal.commit_all(w["sources"].repo_root)
    assert_nothing(w, lambda: run(w), machinery.DeclarationError)


def test_a_ledger_without_13_looks_leaves_no_marker(w):
    ledger_dir = w["sources"].storage.output.root / "ratings-lab/v1/ledger"
    sorted(ledger_dir.rglob("*.json"))[-1].unlink()
    with pytest.raises(machinery.DeclarationError, match="look count"):
        run(w)
    assert w["reader"].calls == [] and files(w) == set() and looks(w) == 12


@pytest.mark.parametrize("name", ["started.json", "scoring.json"])
def test_an_existing_marker_blocks_scoring(w, name):
    marker = phase(w) / "phase-f-another" / name
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"{}")
    with pytest.raises(machinery.RepeatEvaluationError):
        run(w)
    assert w["reader"].calls == [] and looks(w) == 13


def test_a_held_lock_refuses_before_retrieval(w):
    with execution._locked(w["sources"].storage):
        assert_nothing(w, lambda: run(w), execution.LockedError)


# ------------------------------------------------------------------ after a retrieval
def assert_not_spent(w, call, *, stage, error):
    with pytest.raises(execution.AttemptError) as failure:
        call()
    assert (failure.value.stage, failure.value.error) == (stage, error)
    assert results(w) == set() and looks(w) == 13
    assert stages(w)[-1] == "failed"
    return failure.value


class Raising(rehearsal.SyntheticPins):
    def read_bytes(self, uri):
        self.calls.append(uri)
        raise OSError(SECRET)


def test_a_read_error_leaves_the_intent_and_a_failure_receipt(w):
    assert_not_spent(
        w, lambda: run(w, reader=Raising({})), stage="retrieval", error="OSError"
    )
    assert retrieval(w, 1, "intent")["uri"] == "synthetic://finals"
    assert retrieval(w, 1, "receipt")["status"] == "read_error"
    # nothing was spent, so a new run is possible and takes the next numbers
    run(w)
    assert retrieval(w, 2, "intent")["uri"] == "synthetic://finals"
    assert looks(w) == 14


def test_a_hash_mismatch_leaves_a_failure_receipt_and_stops_reading(w):
    w["reader"].blobs["synthetic://finals"] += b"x"
    assert_not_spent(w, lambda: run(w), stage="retrieval", error="PhaseFOutcomeError")
    assert retrieval(w, 1, "receipt")["status"] == "hash_mismatch"
    assert w["reader"].calls == ["synthetic://finals"]


@pytest.mark.parametrize(
    "name", ["check_finals_schema", "preflight_keys", "align_outcomes"]
)
def test_a_failing_input_check_spends_no_look(w, monkeypatch, name):
    monkeypatch.setattr(outcome_loader, name, boom)
    assert_not_spent(w, lambda: run(w), stage="input_checks", error="ValueError")
    assert len(w["reader"].calls) == 2
    assert retrieval(w, 2, "receipt")["status"] == "ok"


def test_a_failure_writing_the_marker_spends_no_look(w):
    broken = fail_writes(w, "started.json")
    assert_not_spent(broken, lambda: run(broken), stage="marker_claim", error="OSError")


def test_a_marker_appearing_after_preflight_stops_the_claim(w):
    class Rival(rehearsal.SyntheticPins):
        def read_bytes(self, uri):
            marker = phase(w) / rid(w) / "started.json"
            marker.parent.mkdir(exist_ok=True)
            marker.write_bytes(b"{}")
            return super().read_bytes(uri)

    with pytest.raises(execution.AttemptError) as failure:
        run(w, reader=Rival(w["reader"].blobs))
    assert failure.value.error == "RepeatEvaluationError"
    assert looks(w) == 13 and results(w) == {"started.json"}


def test_two_claims_never_write_identical_marker_bytes(w, built, tmp_path):
    """`create_once` accepts identical bytes, so the claim must differ every time."""
    other = tmp_path / "other"
    shutil.copytree(w["work"], other)
    run(w)
    second = {**w, "path": other / "repo" / "declaration.json"}
    old = w["sources"]
    second["sources"] = machinery.DeclarationSources(
        other / "repo",
        rehearsal.temporary_storage(other),
        old.frozen_prefix,
        old.controls_prefix,
        other / "forecasts",
        other / "inputs",
    )
    run(second, reader=rehearsal.SyntheticPins(w["reader"].blobs))
    first, again = (phase(x) / rid(w) / "started.json" for x in (w, second))
    assert first.read_bytes() != again.read_bytes()
    # and the two independent runs stored identical result bytes
    for name in execution.RESULT_FILES:
        assert (first.parent / name).read_bytes() == (again.parent / name).read_bytes()


def after_marker(w, *, stage, expected_looks, expected_results, error="ValueError"):
    with pytest.raises(execution.AttemptError) as failure:
        run(w)
    assert (failure.value.stage, failure.value.error) == (stage, error)
    assert results(w) == {"started.json", *expected_results}
    assert_spent(w, expected_looks)
    return failure.value


def test_a_failed_ledger_append_keeps_the_marker_and_adds_no_entry(w, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(ledger, "append", boom)
        with pytest.raises(execution.AttemptError, match="ledger_append"):
            run(w)
    assert results(w) == {"started.json"}
    assert_spent(w, 13)


def test_a_failure_before_comparison_records_no_comparison_start(w, monkeypatch):
    monkeypatch.setattr(outcome_loader, "load_outcomes", boom)
    after_marker(w, stage="decode", expected_looks=14, expected_results=())
    assert "comparison_starting" not in stages(w)


def test_a_failure_during_computation_is_consumed(w, monkeypatch):
    broken = break_later(w, monkeypatch, "decide", boom)
    after_marker(broken, stage="comparison", expected_looks=14, expected_results=())
    assert "comparison_starting" in stages(w)
    assert "decisions_persisted" not in stages(w)


def test_a_computed_result_that_cannot_be_stored_is_lost_and_consumed(w):
    broken = fail_writes(w, "decisions.json")
    after_marker(
        broken,
        stage="persist_decisions",
        expected_looks=14,
        expected_results=(),
        error="OSError",
    )
    assert "comparison_starting" in stages(broken)


def test_a_failing_report_cannot_lose_the_decisions(w, monkeypatch):
    broken = break_later(w, monkeypatch, "report", boom)
    after_marker(
        broken,
        stage="sensitivity",
        expected_looks=14,
        expected_results={"decisions.json", "scored_games.parquet"},
    )
    record = json.loads(
        next(phase(w).glob("journal/*/*-decisions_persisted.json")).read_bytes()
    )
    for name, digest in record["files"].items():
        assert sha256((phase(w) / rid(w) / name).read_bytes()) == digest


def test_a_failure_writing_the_receipt_keeps_every_result_file(w):
    broken = fail_writes(w, "scoring.json")
    after_marker(
        broken,
        stage="receipt",
        expected_looks=14,
        expected_results=set(execution.RESULT_FILES),
        error="OSError",
    )


@pytest.mark.parametrize("junk", [{"intervals": "junk"}, None, [float("nan")]])
def test_a_garbage_report_cannot_change_or_lose_the_decisions(w, monkeypatch, junk):
    broken = break_later(w, monkeypatch, "report", lambda _sample: junk)
    run(broken)
    base = phase(w) / rid(w)
    decisions = json.loads((base / "decisions.json").read_bytes())
    assert decisions["scientific_confirmation"]["label"]
    assert execution.verify_receipt(w["sources"].storage, rid(w))


def test_an_unstorable_report_keeps_the_decisions(w, monkeypatch):
    broken = break_later(w, monkeypatch, "report", lambda _sample: {"x": object()})
    after_marker(
        broken,
        stage="sensitivity",
        expected_looks=14,
        expected_results={"decisions.json", "scored_games.parquet"},
        error="TypeError",
    )


def test_the_lab_is_local_even_with_remote_lab_credentials(w, monkeypatch):
    for name in ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY"):
        monkeypatch.setenv(f"CFB_R2_LAB_{name}", "out")
        monkeypatch.setenv(f"CFB_R2_LAB_SOURCE_{name}", "in")
    old = w["sources"]
    storage = execution.lab_sources(
        old.repo_root, w["work"], old.forecast_dir, old.inputs_dir, w["registration"]
    ).storage
    assert type(storage.output) is LocalLabStore
    assert storage.output.root == (w["work"] / "output").resolve()


# ------------------------------------------------------------------ ledger before claim
def test_a_ledger_that_moves_during_the_reads_spends_nothing(w):
    class Rival(rehearsal.SyntheticPins):
        def read_bytes(self, uri):
            if uri == "synthetic://schedule":
                rehearsal.seed_ledger_look(w["sources"].storage, 14)
            return super().read_bytes(uri)

    with pytest.raises(execution.AttemptError) as failure:
        run(w, reader=Rival(w["reader"].blobs))
    assert failure.value.stage == "input_checks"
    assert failure.value.error == "DeclarationError"
    assert results(w) == set() and looks(w) == 14


def test_an_unwritable_ledger_directory_spends_nothing(w):
    protocol_id = w["declaration"]["ledger"]["protocol_id"]
    directory = w["sources"].storage.output.root / "ratings-lab/v1/ledger" / protocol_id
    directory.chmod(0o500)
    try:
        assert_not_spent(
            w, lambda: run(w), stage="input_checks", error="PermissionError"
        )
    finally:
        directory.chmod(0o700)


# ------------------------------------------------------------------ no values
def test_a_failure_after_a_retrieval_carries_no_message_or_values(
    w, monkeypatch, capsys
):
    def leak(*_args, **_kwargs):
        warnings.warn(SECRET, RuntimeWarning, stacklevel=1)
        raise ValueError(SECRET)

    broken = break_later(w, monkeypatch, "decide", leak)
    with pytest.raises(execution.AttemptError) as failure:
        run(broken)
    shown = "".join(traceback.format_exception(failure.value))
    assert SECRET not in shown
    assert failure.value.file == __file__ and failure.value.line > 0
    for path in phase(w).rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes()
    record = json.loads(next(phase(w).glob("journal/*/*-failed.json")).read_bytes())
    assert record["failed_stage"] == "comparison"
    assert record["warnings"] == [
        {
            "category": "RuntimeWarning",
            "file": __file__,
            "line": record["warnings"][0]["line"],
        }
    ]
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


def test_an_interrupt_while_recording_the_failure_shows_no_value(w, monkeypatch):
    broken = break_later(w, monkeypatch, "decide", boom)
    real = execution._Journal.record

    def record(self, name, **fields):
        if name == "failed":
            raise KeyboardInterrupt
        real(self, name, **fields)

    monkeypatch.setattr(execution._Journal, "record", record)
    with pytest.raises(execution.AttemptError) as failure:
        run(broken)
    assert SECRET not in "".join(traceback.format_exception(failure.value))


def test_a_failure_inside_a_library_also_names_the_repository_line(w, monkeypatch):
    def deep(*_args, **_kwargs):
        pd.DataFrame({"a": [1]})["absent"]

    broken = break_later(w, monkeypatch, "decide", deep)
    with pytest.raises(execution.AttemptError) as failure:
        run(broken)
    assert "pandas" in failure.value.file
    record = json.loads(next(phase(w).glob("journal/*/*-failed.json")).read_bytes())
    assert record["repo_file"] == "tests/research/test_phase_f_execution.py"
    assert record["repo_line"] > 0


def test_a_library_log_cannot_print_a_value(w, monkeypatch, caplog):
    real = machinery.decide

    def noisy(*args, **kwargs):
        logging.getLogger("library").critical(SECRET)
        return real(*args, **kwargs)

    run(break_later(w, monkeypatch, "decide", noisy))
    assert SECRET not in caplog.text
    assert logging.root.manager.disable == logging.NOTSET


@pytest.mark.parametrize("error", [BrokenPipeError, ValueError])
def test_a_closed_output_pipe_does_not_fail_a_claimed_attempt(w, monkeypatch, error):
    class Closed:
        def write(self, _text):
            raise error

        def flush(self):
            raise error

    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", Closed())
        run(w, emit=cli._emit)
    assert looks(w) == 14 and "scoring.json" in results(w)


# ------------------------------------------------------------------ processes
_CHILD = """
import os, pickle, signal, sys, time
from pathlib import Path
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery

mode, job = sys.argv[1], Path(sys.argv[2])
path, sources, reader, registration = pickle.loads(job.read_bytes())

def die(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGKILL)

class Dying:
    # kills in the computation, after the preflight's own self-check has run
    def __init__(self, inner):
        self.inner = inner
    def read_bytes(self, uri):
        machinery.decide = die
        return self.inner.read_bytes(uri)

class Waiting:
    def __init__(self, inner):
        self.inner = inner
    def read_bytes(self, uri):
        job.with_name("reading").touch()
        while not job.with_name("release").exists():
            time.sleep(0.05)
        return self.inner.read_bytes(uri)

if mode == "die_reading":
    reader.read_bytes = die
elif mode == "die_computing":
    reader = Dying(reader)
elif mode == "wait":
    reader = Waiting(reader)
execution.score(path, sources, reader, authorization=machinery.AUTHORIZATION_TEXT,
                registration=registration)
"""


def child(w, mode) -> subprocess.Popen:
    job = w["work"] / "job.pickle"
    job.write_bytes(
        pickle.dumps((w["path"], w["sources"], w["reader"], w["registration"]))
    )
    env = os.environ | {
        "PYTHONPATH": os.pathsep.join((str(REPO / "src"), str(REPO))),
        "PYTHON_DOTENV_DISABLED": "1",
    }
    return subprocess.Popen(
        [sys.executable, "-c", _CHILD, mode, str(job)],
        cwd=REPO,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def test_a_process_killed_while_reading_releases_the_lock_and_spends_nothing(w):
    process = child(w, "die_reading")
    _, err = process.communicate(timeout=120)
    assert process.returncode == -signal.SIGKILL, err.decode()
    assert retrieval(w, 1, "intent")["uri"] == "synthetic://finals"
    assert not (phase(w) / "retrievals/000001-receipt.json").exists()
    assert results(w) == set() and looks(w) == 13
    run(w)
    assert looks(w) == 14


def test_a_process_killed_while_computing_has_consumed_the_evaluation(w):
    process = child(w, "die_computing")
    _, err = process.communicate(timeout=120)
    assert process.returncode == -signal.SIGKILL, err.decode()
    assert stages(w)[-1] == "comparison_starting"
    assert results(w) == {"started.json"}
    assert_spent(w, 14)


def test_a_concurrent_process_is_refused_by_the_lock(w):
    process = child(w, "wait")
    try:
        deadline = time.monotonic() + 120
        while not (w["work"] / "reading").exists():
            assert process.poll() is None, process.communicate()[1].decode()
            assert time.monotonic() < deadline
            time.sleep(0.05)
        before = files(w)
        with pytest.raises(execution.LockedError):
            run(w)
        assert w["reader"].calls == [] and files(w) == before
    finally:
        (w["work"] / "release").touch()
        _, err = process.communicate(timeout=120)
    assert process.returncode == 0, err.decode()
    assert looks(w) == 14


# ------------------------------------------------------------------ declaration (E)
def declare(w, output, reader=None, **changes):
    kwargs = {
        "authorization": machinery.DECLARE_AUTHORIZATION_TEXT,
        "registration": w["registration"],
        **changes,
    }
    return execution.declare(w["sources"], reader or w["pins"], output, **kwargs)


def pins(w):
    return rehearsal.SyntheticPins(w["pins"].blobs)


def test_declaring_records_each_pin_read_and_writes_once(w):
    reader, output = pins(w), w["work"] / "declared.json"
    digest = declare(w, output, reader)
    assert output.read_bytes() == machinery.declaration_bytes(w["declaration"])
    assert digest == sha256(output.read_bytes())
    assert len(reader.calls) == 9
    for number, uri in enumerate(reader.calls, 1):
        assert retrieval(w, number, "intent")["uri"] == uri
        assert retrieval(w, number, "receipt")["status"] == "ok"
    with pytest.raises(machinery.DeclarationError, match="cannot be created"):
        declare(w, output, reader)
    assert len(reader.calls) == 9


def test_declaring_after_a_marker_reads_no_pin(w):
    marker = phase(w) / "phase-f-another" / "started.json"
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"{}")
    reader = pins(w)
    with pytest.raises(machinery.RepeatEvaluationError):
        declare(w, w["work"] / "d.json", reader)
    assert reader.calls == []


def test_declaring_refuses_before_any_read_or_write(w):
    reader = pins(w)
    for changes, error in (
        ({"authorization": TEXT}, machinery.AuthorizationError),
        ({"output": w["work"] / "absent" / "d.json"}, machinery.DeclarationError),
    ):
        output = changes.pop("output", w["work"] / "d.json")
        with pytest.raises(error):
            declare(w, output, reader, **changes)
    assert reader.calls == [] and files(w) == set()


def test_a_bad_pin_fails_the_declaration_without_values(w):
    reader = pins(w)
    reader.blobs = {uri: b"tampered" for uri in reader.blobs}
    with pytest.raises(execution.AttemptError, match="TeamsFrameError"):
        declare(w, w["work"] / "d.json", reader)
    assert retrieval(w, 1, "receipt")["status"] == "hash_mismatch"
    assert not (w["work"] / "d.json").exists()


# ------------------------------------------------------------------ lake reader, command
LAKE_ENV = {
    "CKS_CREDENTIAL_SCOPE": "lake-read",
    "CFB_R2_LAKE_READ_ACCOUNT_ID": "account",
    "CFB_R2_LAKE_READ_ACCESS_KEY": "access",
    "CFB_R2_LAKE_READ_SECRET_KEY": "secret",
    "CFB_R2_PREVIEW_BUCKET": "bucket",
}


@pytest.mark.parametrize(
    "change",
    [
        {"CKS_CREDENTIAL_SCOPE": "offline"},
        {"CKS_CREDENTIAL_SCOPE": None},
        {"CFB_R2_LAKE_READ_ACCOUNT_ID": None},
        {"CFB_R2_LAKE_READ_ACCESS_KEY": ""},
        {"CFB_R2_LAKE_READ_SECRET_KEY": None},
        {"CFB_R2_PREVIEW_BUCKET": None},
    ],
)
def test_the_lake_reader_needs_its_scope_and_every_value(change):
    env = {k: v for k, v in (LAKE_ENV | change).items() if v is not None}
    with pytest.raises(PermissionError):
        execution.LakeReader("CFB_R2_PREVIEW_BUCKET", env)


def test_the_lake_reader_reads_the_named_bucket_and_cannot_write(monkeypatch):
    seen = {}

    class Store:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def read(self, key):
            return key.encode()

    monkeypatch.setattr(execution, "R2LabStore", Store)
    reader = execution.LakeReader("CFB_R2_PREVIEW_BUCKET", LAKE_ENV)
    assert reader.read_bytes("lake/x") == b"lake/x"
    assert seen == {
        "bucket": "bucket",
        "account": "account",
        "access": "access",
        "secret": "secret",
    }
    assert not hasattr(reader, "create_once")
    with pytest.raises(PermissionError, match="bucket variable"):
        execution.LakeReader("CFB_R2_LAKE_READ_SECRET_KEY", LAKE_ENV)


def command(*args, flags=(), **env):
    clean = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
    clean["PYTHONPATH"] = os.pathsep.join((str(REPO / "src"), str(REPO)))
    return subprocess.run(
        [sys.executable, *flags, "-m", "scripts.research.phase_f_cli", *args],
        cwd=REPO,
        env=clean | env,
        capture_output=True,
        text=True,
    )


def test_the_command_refuses_an_unscoped_process():
    out = command("score", "--help", flags=("-X", "importtime"))
    assert out.returncode == 2 and "unscoped" in out.stderr and out.stdout == ""
    # refused before any project module was imported
    assert "scripts.research.phase_f_machinery" not in out.stderr


def test_the_command_refuses_a_credential_outside_its_scope():
    out = command(
        "score",
        "--help",
        CKS_CREDENTIAL_SCOPE="offline",
        PYTHON_DOTENV_DISABLED="1",
        CFB_R2_LAKE_READ_SECRET_KEY="synthetic",
    )
    assert out.returncode == 2 and "CFB_R2_LAKE_READ_SECRET_KEY" in out.stderr
    assert out.stdout == ""


def test_the_scoped_command_takes_nothing_scientific():
    env = {"CKS_CREDENTIAL_SCOPE": "offline", "PYTHON_DOTENV_DISABLED": "1"}
    out = command("score", "--help", **env)
    assert out.returncode == 0, out.stderr
    flags = {word.strip("[],") for word in out.stdout.split() if "--" in word}
    assert flags == {
        "--help",
        "--lab-root",
        "--forecast-dir",
        "--inputs-dir",
        "--declaration",
        "--bucket-var",
        "--authorization",
    }


def test_the_command_hands_score_its_arguments_and_prints_no_message(
    monkeypatch, capsys
):
    seen = {}

    def fake_score(declaration, sources, reader, *, authorization, emit):
        seen.update(declaration=declaration, sources=sources, reader=reader)
        seen["authorization"] = authorization
        emit("marker_claimed", "a" * 64)
        raise execution.AttemptError("decode", "ValueError", "f.py", 3)

    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "offline")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(cli, "require_scope", lambda: None)
    monkeypatch.setattr(execution, "lab_sources", lambda *paths: paths)
    monkeypatch.setattr(execution, "LakeReader", lambda name: f"reader:{name}")
    monkeypatch.setattr(execution, "score", fake_score)
    argv = "score --declaration d --lab-root l --forecast-dir f --inputs-dir i"
    assert cli.main([*argv.split(), "--bucket-var", "B", "--authorization", "t"]) == 1
    assert seen == {
        "declaration": "d",
        "sources": (cli.REPO, "l", "f", "i"),
        "reader": "reader:B",
        "authorization": "t",
    }
    captured = capsys.readouterr()
    assert captured.out == f"marker_claimed {'a' * 64}\n"
    assert captured.err == "failed: stage=decode type=ValueError at f.py:3\n"


def test_verify_checks_a_completed_run_against_its_receipt(w, capsys):
    run(w)
    cli._verify(str(w["path"]), w["sources"])
    assert capsys.readouterr().out == "receipt_verified\n"
    (phase(w) / rid(w) / "sensitivity.json").write_bytes(b"{}")
    with pytest.raises(machinery.PhaseFError, match="sensitivity"):
        cli._verify(str(w["path"]), w["sources"])


def test_verify_refuses_a_declaration_other_than_the_one_scored(w, tmp_path):
    run(w)
    other = tmp_path / "other.json"
    other.write_bytes(w["path"].read_bytes() + b"\n")  # same run id, other bytes
    with pytest.raises(machinery.PhaseFError, match="differs from the one scored"):
        cli._verify(str(other), w["sources"])


def test_the_command_closure_holds_every_scoring_module():
    closure = binding.import_closure(machinery.REGISTERED.command_module, REPO)
    assert {
        f"scripts/research/phase_f_{name}.py"
        for name in ("cli", "execution", "machinery", "outcomes", "teams_frame")
    } <= set(closure["code"]["files"])
    assert "src/cks_picks_cfb/ratings_lab/ledger.py" in closure["code"]["files"]
    assert closure["dependencies"]["distributions"]["boto3"] == metadata.version(
        "boto3"
    )
    # read at import, not imported as modules
    assert {"contracts/teams.py", "conf/research/offseason_2027/p3_reference.json"} <= (
        set(closure["code"]["files"])
    )


def test_frozen_fit_prefixes_come_from_the_registered_hashes(w):
    lab, old = w["work"], w["sources"]
    found = execution.lab_sources(
        old.repo_root, lab, old.forecast_dir, old.inputs_dir, w["registration"]
    )
    assert (found.frozen_prefix, found.controls_prefix) == (
        old.frozen_prefix,
        old.controls_prefix,
    )
    with pytest.raises(machinery.PhaseFError, match="0 frozen-fit"):
        execution.lab_sources(old.repo_root, lab, old.forecast_dir, old.inputs_dir)
