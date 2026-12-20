"""E2 supplement orchestrator: declaration rule, budget, reproducibility, acceptance."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab.artifacts import ReadOnlySource, ResearchStorage, sha256
from scripts.research import e2_feasibility as e2
from scripts.research import e2_supplement as sup
from scripts.research import e2_supplement_worker as sw
from scripts.research import e2_synthetic as syn
from scripts.research import e2_synthetic_worker as core

BENCH_CPU, P95 = 40.0, 0.2


# ------------------------------------------------------------------ fakes
class FakeHandle:
    _next_pid = 5000

    def __init__(self, exits_after: int = 1) -> None:
        FakeHandle._next_pid += 1
        self.pid = FakeHandle._next_pid
        self.polls, self.exits_after, self.killed = 0, exits_after, False

    def poll(self):
        self.polls += 1
        return 0 if self.polls > self.exits_after else None

    def kill(self) -> None:
        self.killed = True


class FakeMeter:
    def __init__(self, cpu=lambda pids: 0.0) -> None:
        self.cpu = cpu

    def cpu_seconds(self, pids) -> float:
        return self.cpu(list(pids))

    def rss_bytes(self, pid: int) -> int:
        return 1


class MemoryStore:
    def __init__(self, identity: str = "memory-output") -> None:
        self.identity, self.data = identity, {}

    def read(self, key):
        return self.data[key]

    def create_once(self, key, data):
        if self.data.setdefault(key, data) != data:
            raise ValueError(f"immutable object conflict: {key}")
        return sha256(data)


def memory_env():
    source = ReadOnlySource(MemoryStore("memory-source"))
    return SimpleNamespace(storage=ResearchStorage(source=source, output=MemoryStore()))


def fake_spawn_factory(spawned: list[str]):
    """A spawn that writes a finished batch (meta first, result last)."""

    def spawn(job):
        spawned.append(job["output"])
        out = Path(job["output"])
        out.parent.mkdir(parents=True, exist_ok=True)
        n = len(job["replicates"])
        out.with_suffix(".meta.json").write_text(
            json.dumps(
                {
                    "process_cpu_seconds": 2.0,
                    "cpu_seconds_per_dataset": [0.1] * n,
                    "peak_rss_bytes": 10,
                    "threads": {"verified": True, "environment": {}, "pools": []},
                }
            )
        )
        out.write_text(json.dumps({"replicates": [{}] * n, "oracle": [{}] * n}))
        return FakeHandle()

    return spawn


def prepared_work(tmp_path: Path) -> sup.Work:
    work = sup.Work(tmp_path / "w")
    work.root.mkdir(parents=True)
    syn.write_json(work.structure_report, {"content_sha256": "s" * 64})
    work.calibration.write_text("{}")
    syn.write_json(work.signals, {"coefficients": {}})
    syn.write_json(work.comparators, sup.COMPARATORS)
    syn.write_json(
        work.benchmark,
        {
            "stage": None,
            "benchmark_cpu_seconds": BENCH_CPU,
            "median_cpu_seconds": 0.1,
            "p95_cpu_seconds": P95,
            "datasets": 10,
        },
    )
    return work


# ------------------------------------------------------------------ declaration rule
def test_projection_counts_forty_reproducibility_datasets_at_p95_with_margin():
    assert sup.projection(100.0, 1000, 2.0) == 100.0 + 1040 * 2.0 * 1.25


def test_mandatory_set_is_34200_datasets_and_the_budget_is_16_hours():
    assert sum(s.datasets for s in sw.mandatory_scenarios()) == 34_200
    assert sup.BUDGET_CPU_SECONDS == 57_600


def test_declaration_takes_every_optional_scenario_when_the_budget_allows():
    plan = sup.plan_declaration(BENCH_CPU, P95)
    assert plan["status"] == "declared"
    assert len(plan["executed"]) == 102 and plan["omitted_optional"] == []
    assert plan["datasets"] == 35_400


def test_declaration_takes_the_optional_prefix_that_fits():
    # mandatory projection 8600; each optional scenario adds 50
    plan = sup.plan_declaration(BENCH_CPU, P95, budget=8700.0)
    optional = sw.optional_scenarios()
    assert plan["executed"][-2:] == optional[:2]
    assert plan["omitted_optional"] == optional[2:]
    assert plan["projection_cpu_seconds"] <= 8700.0
    assert sup.projection(BENCH_CPU, plan["datasets"] + 200, P95) > 8700.0


def test_declaration_stops_when_the_mandatory_set_does_not_fit(tmp_path):
    assert sup.plan_declaration(BENCH_CPU, 20.0)["status"] == sup.STOP_MANDATORY
    work = prepared_work(tmp_path)
    syn.write_json(
        work.benchmark, {**syn.read_json(work.benchmark), "p95_cpu_seconds": 20.0}
    )
    with pytest.raises(SystemExit, match="mandatory set does not fit"):
        sup.run_declare(None, work)
    assert syn.read_json(work.status)["status"] == sup.STOP_MANDATORY
    assert not work.declaration.exists()


@pytest.fixture
def declared(tmp_path, monkeypatch):
    monkeypatch.setattr(e2, "preflight", lambda env: {"commit": "c" * 40})
    work = prepared_work(tmp_path)
    return work, sup.run_declare(None, work, dry=True)


def test_declaration_lists_the_ordered_rows_and_pins(declared):
    _, result = declared
    rows = result["executed"]
    assert [r["order"] for r in rows] == list(range(1, 103))
    assert set(rows[0]) == {
        "order", "scenario", "block", "interaction", "additive",
        "dependence", "error", "pattern", "datasets", "mandatory",
    }  # fmt: skip
    assert [r["block"] for r in rows if not r["mandatory"]] == ["L"] * 6
    assert rows[0]["scenario"] == "int0-add0-D1-gaussian-eq"
    assert result["comparators"] == sup.COMPARATORS
    assert len(result["check2_scenarios"]) == 4
    assert result["declared_datasets"] == 35_400


def test_declaration_is_create_once(declared):
    work, first = declared
    assert (
        sup.run_declare(None, work, dry=True)["declaration_sha256"]
        == (first["declaration_sha256"])
    )
    syn.write_json(
        work.benchmark, {**syn.read_json(work.benchmark), "p95_cpu_seconds": 0.3}
    )
    with pytest.raises(ValueError, match="immutable"):
        sup.run_declare(None, work, dry=True)


def test_run_refuses_without_a_declaration(tmp_path):
    with pytest.raises(SystemExit, match="no declaration"):
        sup.run_study(None, sup.Work(tmp_path), dry=True)


def test_run_refuses_when_a_pinned_hash_changed_since_the_declaration(declared):
    work, _ = declared
    sup.load_declaration(None, work, dry=True)
    work.calibration.write_text('{"changed": true}')
    with pytest.raises(SystemExit, match="calibration_file_sha256 changed"):
        sup.load_declaration(None, work, dry=True)


# ------------------------------------------------------------------ budget and restart
def small_declaration(work: sup.Work, datasets: int = 120) -> None:
    declaration = {
        "executed": [{"scenario": "int0-add0-D1-gaussian-eq", "datasets": datasets}],
        "structure_content_sha256": "s" * 64,
        "calibration_file_sha256": syn.file_sha256(work.calibration),
        "signals_file_sha256": syn.file_sha256(work.signals),
    }
    syn.create_once(work.declaration, json.dumps(declaration).encode())


def test_guard_is_16_cpu_hours_and_3_gib():
    g = sup.guard()
    assert g.cpu_ceiling_seconds == 16 * 3600 and g.rss_ceiling_bytes == 3 * 1024**3
    assert g.check(16 * 3600 - 1, []) is None and g.check(16 * 3600, []) == "cpu"


def test_reaching_16_cpu_hours_stops_the_study_and_writes_status(tmp_path, monkeypatch):
    work = prepared_work(tmp_path)
    small_declaration(work)
    spawned: list[str] = []
    monkeypatch.setattr(sup, "spawn_worker", lambda job: FakeHandle(exits_after=50))
    monkeypatch.setattr(syn, "SystemMeter", lambda: FakeMeter(lambda pids: 17 * 3600.0))
    with pytest.raises(syn.BudgetExceededError):
        sup.run_study(None, work, dry=True)
    assert syn.read_json(work.status)["reason"] == "cpu" and not spawned


def test_prior_cpu_of_other_phases_counts_toward_the_ceiling(tmp_path, monkeypatch):
    work = prepared_work(tmp_path)
    small_declaration(work)
    syn.write_json(
        work.root / "benchmark" / "x.meta.json", {"process_cpu_seconds": 15.9 * 3600}
    )
    monkeypatch.setattr(sup, "spawn_worker", lambda job: FakeHandle(exits_after=50))
    monkeypatch.setattr(syn, "SystemMeter", lambda: FakeMeter(lambda pids: 0.2 * 3600))
    with pytest.raises(syn.BudgetExceededError):
        sup.run_study(None, work, dry=True)


def test_restart_skips_finished_batches_and_progress_reports_completion(
    tmp_path, monkeypatch, capsys
):
    work = prepared_work(tmp_path)
    small_declaration(work)
    spawned: list[str] = []
    monkeypatch.setattr(sup, "spawn_worker", fake_spawn_factory(spawned))
    monkeypatch.setattr(syn, "SystemMeter", lambda: FakeMeter())
    assert sup.run_study(None, work, dry=True)["datasets"] == 120
    assert len(spawned) == 3  # batches of 50, 50, 20
    progress = syn.read_json(work.progress)
    assert progress["done_datasets"] == progress["total_datasets"] == 120
    assert progress["percent"] == 100 and progress["done_scenarios"] == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) <= 4 and out[-1].startswith("100.0%")
    Path(spawned[1]).unlink()
    spawned.clear()
    sup.run_study(None, work, dry=True)
    assert spawned == [Path(spawned[0]).parent.joinpath("51-100.json").as_posix()]
    sup.run_study(None, work, dry=True)
    assert len(spawned) == 1


def test_progress_prints_once_per_milestone(tmp_path, capsys):
    work = sup.Work(tmp_path)
    jobs = [
        {"scenario": "s", "replicates": [1, 2], "output": str(tmp_path / f"{i}.json")}
        for i in range(8)
    ]
    callback = sup.make_progress(work, jobs)
    for job in jobs:
        Path(job["output"]).write_text("{}")
        callback(job)
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("%")[0] for line in lines] == ["25.0", "50.0", "75.0", "100.0"]


# ------------------------------------------------------------------ worker command
def test_spawn_worker_launches_the_supplement_worker_module(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        sup.subprocess,
        "Popen",
        lambda command, **kwargs: seen.update(command=command, **kwargs),
    )
    sup.spawn_worker({"output": str(tmp_path / "a.json")})
    assert seen["command"][:3] == [
        sys.executable,
        "-m",
        "scripts.research.e2_supplement_worker",
    ]
    assert seen["command"][3].endswith("a.job.json")
    assert seen["env"]["OMP_NUM_THREADS"] == "1"


def test_jobs_carry_procedures_and_the_seed_key(tmp_path):
    work = sup.Work(tmp_path)
    (job,) = sup.supplement_jobs(
        work,
        tmp_path,
        sup.BENCHMARK_SCENARIO,
        range(1, 4),
        seed_key=sup.BENCHMARK_SEED_KEY,
        procedures=("F",),
    )
    assert job["procedures"] == ["F"]
    assert job["seed_key"] == "supplement-benchmark|int0-add0-D3-gaussian-eq"
    assert sup.supplement_jobs(work, tmp_path, sup.BENCHMARK_SCENARIO, [1])[0][
        "procedures"
    ] == ["F", "E"]


def test_stage_names_use_the_supplement_prefix():
    for name in sup.STAGE_NAMES:
        assert sup.stage_name(name, "c" * 40) == (
            f"e2-feasibility-synthetic-supplement-{name}-cccccccccccc"
        )


def test_supplement_stages_publish_under_the_synthetic_allowlist():
    env = memory_env()
    stage = syn.publish_synthetic(
        env,
        "supplement-declaration",
        "c" * 40,
        {"declaration.json": {"synthetic": True}},
        {},
    )
    assert "e2-feasibility-synthetic-supplement-declaration-cccccccccccc" in stage.key


# ------------------------------------------------------------------ compare_records
def test_numbers_within_1e_12_match_and_2e_12_differ():
    assert sup.compare_records({"gain": 0.0}, {"gain": 1e-12}) == []
    (mismatch,) = sup.compare_records({"gain": 0.0}, {"gain": 2e-12})
    assert mismatch["kind"] == "number" and mismatch["path"] == "$.gain"


def test_a_label_difference_is_a_mismatch_however_small_the_numbers_are():
    a = {
        "status": "ok",
        "comparisons": {"H_int": {"available": True, "stability": True}},
    }
    b = {
        "status": "ok",
        "comparisons": {"H_int": {"available": True, "stability": False}},
    }
    (mismatch,) = sup.compare_records(a, b)
    assert mismatch["kind"] == "label" and mismatch["path"].endswith("stability")
    assert sup.compare_records({"x": True}, {"x": 1})  # bool is not a number


def test_a_missing_key_is_a_mismatch():
    assert sup.compare_records({"a": 1.0, "b": 2.0}, {"a": 1.0})[0]["kind"] == "missing"
    assert sup.compare_records([1.0, 2.0], [1.0])[0]["kind"] == "missing"


def test_max_abs_difference_and_check1_entry():
    a = {"g": [0.0, 1.0], "s": "ok"}
    b = {"g": [3e-13, 1.0 + 5e-13], "s": "ok"}
    assert sup.max_abs_difference(a, b) == pytest.approx(5e-13)
    entry = sup.compare_check1("replicates", "id", 3, a, b)
    assert (
        entry["identical"] and entry["mismatches"] == 0 and entry["synthetic"] is True
    )
    bad = sup.compare_check1("oracle", "id", 3, a, {**b, "s": "no"})
    assert not bad["identical"] and bad["label_mismatches"] == 1


def test_new_record_view_drops_the_supplement_only_keys():
    record = {
        "seed": 7,
        "block": "R",
        "F": {
            "status": "ok",
            "folds": [],
            "fitted_rms": {},
            "stability_detail": {},
            "early_share": {},
        },
        "E": {},
    }
    assert sup.new_record_view(record) == {"seed": 7, "status": "ok"}
    assert sup.original_view(
        {"synthetic": True, "scenario": "s", "replicate": 1, "seed": 7}
    ) == {"seed": 7}


def test_check2_detects_a_one_byte_difference():
    study = {"F": {"gain": 0.25}, "seed": 1}
    assert sup.compare_check2("replicates", "s", 1, study, dict(study))["identical"]
    changed = {"F": {"gain": 0.25 + 2**-54}, "seed": 1}
    assert changed != study
    entry = sup.compare_check2("replicates", "s", 1, study, changed)
    assert not entry["identical"] and entry["mismatches"] == 1
    assert entry["original_sha256"] != entry["rerun_sha256"]


def test_reproduction_audit_summarizes_both_checks():
    one = sup.compare_check1("replicates", "a", 1, {"x": 1.0}, {"x": 1.0})
    two = sup.compare_check2("oracle", "b", 1, {"x": 1}, {"x": 1})
    audit = sup.reproduction_audit([one, two], [{"phase": "reproduce"}])
    assert audit["check1"]["all_match"] and audit["check2"]["all_identical"]
    assert audit["ran_with_ledger_entries"] is True
    bad = sup.reproduction_audit(
        [sup.compare_check2("oracle", "b", 1, {"x": 1}, {"x": 2})], []
    )
    assert not bad["check2"]["all_identical"] and not bad["check1"]["all_match"]


# ------------------------------------------------------------------ pins
def fold_differences(**override) -> dict:
    found = {
        "int_minus_add": {
            "pooled": {"rms": sup.COMPARATORS["int_add_pooled"]},
            "by_season": {"2022": {"rms": sup.COMPARATORS["int_add_2022"]}},
        },
        "add_minus_blend": {"pooled": {"rms": sup.COMPARATORS["add_blend_pooled"]}},
    }
    return found | override


def test_the_frozen_comparators_pass_and_a_changed_digit_stops():
    assert sup.check_comparators(fold_differences()) == sup.COMPARATORS
    off = fold_differences(
        add_minus_blend={"pooled": {"rms": 1.2080871990532189}},
    )
    with pytest.raises(SystemExit, match="comparators"):
        sup.check_comparators(off)


def test_pin_check_stops_on_any_difference():
    sup.require_pin("structure", "a", "a")
    with pytest.raises(SystemExit, match="structure"):
        sup.require_pin("structure", "b", "a")
    assert len(sup.STRUCTURE_CONTENT_SHA256) == len(sup.CALIBRATION_FILE_SHA256) == 64


def test_calibration_accuracy_window_is_9303_plus_minus_0005():
    ok = {
        "settings": {
            "a": {"achieved_mean_abs": 9.307},
            "b": {"achieved_mean_abs": 9.299},
        }
    }
    assert sup.check_calibration_accuracy(ok) == {"a": 9.307, "b": 9.299}
    bad = {"settings": {"a": {"achieved_mean_abs": 9.3081}}}
    with pytest.raises(SystemExit, match="calibration"):
        sup.check_calibration_accuracy(bad)


# ------------------------------------------------------------------ structure extras
def test_input_state_mix_counts_states_by_headline_season_and_week_bucket():
    keys = {"season": [2021, 2022, 2022, 2022, 2023], "game_id": [1, 2, 3, 4, 5]}
    rows = pd.DataFrame({**keys, "team": list("abcde"), "week": [1, 1, 2, 9, 5]})
    inputs = pd.DataFrame(
        {
            **keys,
            "team": list("abcde"),
            "off_state": ["thin", "thin", "prior_only", "data_informed", "thin"],
        }
    )
    mix = sup.input_state_mix(inputs, rows)
    assert mix["off_state"]["2022"] == {
        "1": {"thin": 1},
        "2": {"prior_only": 1},
        "9+": {"data_informed": 1},
    }
    assert "2021" not in mix["off_state"] and mix["off_state"]["2023"]["5-8"] == {
        "thin": 1
    }
    assert [sup.week_bucket(w) for w in (1, 4, 5, 8, 9, 14)] == [
        "1",
        "4",
        "5-8",
        "5-8",
        "9+",
        "9+",
    ]


def test_early_signal_share_is_the_week_4_share_of_headline_signal_energy():
    structure = SimpleNamespace(
        arrays={"week": np.array([1, 5, 2, 6])},
        headline=np.array([True, True, True, False]),
    )
    table = sw.SignalTable(
        add_basis=np.array([1.0, 1.0, 1.0, 9.0]),
        int_bases={"eq": np.array([2.0, 0.0, 0.0, 9.0])},
        coefficients={
            "additive": {"0": 0.0, "0.8": 2.0},
            "interaction": {"eq": {"0": 0.0, "0.4": 1.0}},
        },
    )
    share = sup.early_signal_share(structure, table)
    assert share["additive"] == {"0.8": pytest.approx(2 / 3)}
    assert share["interaction"] == {"eq": {"0.4": 1.0}}


# ------------------------------------------------------------------ acceptance matrix
GOOD = {
    "receipt_flags": [False, False, False, False],
    "opened_files": ["rows.parquet"],
    "ledger_before": 12,
    "ledger_after": 12,
    "check1_comparisons": 40,
    "check1_label_mismatches": 0,
    "check1_max_abs_difference": 1e-13,
    "check2_comparisons": 40,
    "check2_all_identical": True,
    "datasets": 100,
    "fold_2022_equal": 100,
    "max_training_column_mean": 1e-15,
    "min_training_sd": 0.5,
    "calibration_mean_abs": {f"s{i}": 9.303 for i in range(6)},
    "cpu_hours": 15.9,
    "peak_rss_bytes": 2 * 1024**3,
    "threads_verified": True,
    "stale_stages": [],
    "diff_paths": [
        "scripts/research/e2_supplement.py",
        "tests/research/test_e2_supplement_worker.py",
        "docs/plans/2026-12-19/x.md",
        "session_logs/a.md",
    ],
    "contract_sha256": e2.CONTRACT_SHA256,
}
FAILING = {
    1: {"receipt_flags": [False, True]},
    2: {"ledger_after": 13},
    3: {"check1_max_abs_difference": 2e-12},
    4: {"check2_all_identical": False},
    5: {"fold_2022_equal": 99},
    6: {"min_training_sd": 0.0},
    7: {"calibration_mean_abs": {**GOOD["calibration_mean_abs"], "s0": 9.31}},
    8: {"cpu_hours": 16.01},
    9: {"stale_stages": ["synthetic-study"]},
    10: {"opened_files": ["rows.parquet", "outcomes.parquet"]},
    11: {"diff_paths": [*GOOD["diff_paths"], "scripts/research/e2_synthetic.py"]},
    12: {"contract_sha256": "0" * 64},
}


def test_a_passing_fact_set_passes_all_twelve_items_in_stable_order():
    matrix = sup.acceptance_matrix(GOOD)
    assert [m["item"] for m in matrix] == list(range(1, 13))
    assert all(m["passed"] for m in matrix)
    assert all(
        {"item", "name", "passed", "value", "threshold"} == set(m) for m in matrix
    )


@pytest.mark.parametrize("item", range(1, 13))
def test_each_item_fails_on_its_own_violation_only(item):
    matrix = sup.acceptance_matrix({**GOOD, **FAILING[item]})
    assert [m["item"] for m in matrix if not m["passed"]] == [item]


@pytest.mark.parametrize(
    "fact",
    [
        {"peak_rss_bytes": 3 * 1024**3 + 1},
        {"threads_verified": False},
        {"max_training_column_mean": 2e-12},
        {"check1_label_mismatches": 1},
        {"ledger_before": 11},
    ],
)
def test_secondary_conditions_of_an_item_also_fail_it(fact):
    assert not all(m["passed"] for m in sup.acceptance_matrix({**GOOD, **fact}))


def test_matrix_table_marks_pass_and_fail():
    table = sup.matrix_table(sup.acceptance_matrix({**GOOD, **FAILING[2]}))
    assert "| 2 | ledger holds 12 looks before and after | FAIL |" in table
    assert "| 1 | every receipt passes | PASS |" in table


def test_diff_scope_pattern_allows_only_supplement_files_docs_and_logs():
    allowed = [
        "scripts/research/e2_supplement_analysis.py",
        "docs/a/b.md",
        "session_logs/x",
    ]
    refused = [
        "scripts/research/e2_feasibility.py",
        "src/cks_picks_cfb/a.py",
        "tests/research/test_e2_synthetic.py",
    ]
    assert all(sup.ALLOWED_DIFF.fullmatch(p) for p in allowed)
    assert not any(sup.ALLOWED_DIFF.fullmatch(p) for p in refused)


def test_every_command_is_registered_and_the_parser_accepts_it():
    parser = sup.build_parser()
    for name in sup.HANDLERS:
        args = parser.parse_args(["--work-dir", "d", name, "--dry", "--workers", "2"])
        assert args.command == name and args.dry and args.workers == 2
    assert parser.parse_args(["--work-dir", "d", "benchmark"]).datasets == 10
    assert (
        parser.parse_args(["--work-dir", "d", "prepare"]).calibration_draws
        == core.CALIBRATION_DRAWS
    )
