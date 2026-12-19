"""E2 synthetic study: determinism, signal, calibration, oracle, declaration, budget."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from cks_picks_cfb.ratings_lab.artifacts import ReadOnlySource, ResearchStorage, sha256
from scripts.research import e2_feasibility as e2
from scripts.research import e2_synthetic as syn
from scripts.research import e2_synthetic_worker as core

RESAMPLES = 50
ORACLE = 5
REPO = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------ toy world
def toy_structure() -> core.StudyStructure:
    """40 games: 2018 and 2021 train, 2022 and 2023 headline, 5 weeks of 2 games."""
    rng = np.random.default_rng(1)
    cols: dict[str, list] = {
        k: [] for k in ("season", "week", "game", "home", "team", "opp")
    }
    game = 0
    for season in (2018, 2021, 2022, 2023):
        for week in range(1, 6):
            order = rng.permutation(8)
            for pair in range(2):
                a, b = order[2 * pair], order[2 * pair + 1]
                game += 1
                for team, opp, home in ((a, b, True), (b, a, False)):
                    for key, value in zip(
                        cols, (season, week, game, home, team, opp), strict=True
                    ):
                        cols[key].append(value)
    c = {k: np.array(v) for k, v in cols.items()}
    n = len(c["season"])
    inputs = rng.normal(size=(n, 5))
    inputs[rng.random((n, 5)) < 0.03] = np.nan
    plc_int = np.stack([inputs.copy() for _ in range(20)])
    plc_add = np.stack([inputs.copy() for _ in range(20)])
    for m in range(20):
        plc_int[m][:, 3:] = np.roll(inputs[:, 3:], m + 1, axis=0)
        plc_add[m] = np.roll(inputs, 3 * (m + 1), axis=0)
    return core.StudyStructure(
        season=c["season"],
        week=c["week"],
        game_id=c["game"],
        is_home=c["home"],
        inputs=inputs,
        blend=27 + rng.normal(0, 3, n),
        plc_int=plc_int,
        plc_add=plc_add,
        geo_week=c["season"] * 100 + c["week"],
        geo_game=c["game"],
        geo_offense=c["season"] * 100 + c["team"],
        geo_defense=c["season"] * 100 + c["opp"],
        resamples=RESAMPLES,
    )


@pytest.fixture(scope="module")
def structure() -> core.StudyStructure:
    return toy_structure()


@pytest.fixture(scope="module")
def calibration(structure) -> dict:
    return syn.build_calibration(structure, draws=4000)


def scenario(i=0.8, a=0.8, d="D3", e="gaussian") -> core.Scenario:
    return core.Scenario(i, a, d, e)


def simulate(structure, calibration, sc=None, replicate=1):
    return core.simulate_dataset(
        structure, calibration, sc or scenario(), replicate, oracle_draws=ORACLE
    )


# ------------------------------------------------------------------ seeds / grid
def test_seed_derivation_hashes_base_scenario_and_replicate():
    expected = int.from_bytes(
        hashlib.sha256(b"20260928|int0.8-add0-D3-gaussian|7").digest()[:8], "big"
    )
    assert core.seed_of(20260928, "int0.8-add0-D3-gaussian", 7) == expected
    assert core.seed_of(20260928, "a", 1) != core.seed_of(20260928, "a", 2)


def test_scenarios_enumerate_48_with_30_mandatory_and_18_optional():
    mandatory, optional = core.mandatory_scenarios(), core.optional_scenarios()
    assert len(core.all_scenarios()) == len({s.id for s in core.all_scenarios()}) == 48
    assert len(mandatory) == 30 and len(optional) == 18
    assert sum(s.datasets for s in mandatory) == 15_600
    assert sum(s.datasets for s in optional) == 3_600
    assert all(s.mandatory for s in mandatory) and not any(
        s.mandatory for s in optional
    )
    assert sum(s.interaction == 0 for s in mandatory) == 12
    assert all(s.error == "laplace" and s.interaction > 0 for s in optional)


def test_optional_scenarios_follow_the_fixed_order():
    order = [
        (s.interaction, s.dependence, s.additive) for s in core.optional_scenarios()
    ]
    assert order[:6] == [
        (0.8, "D3", 0.8),
        (0.8, "D3", 0.0),
        (0.8, "D2", 0.8),
        (0.8, "D2", 0.0),
        (0.8, "D1", 0.8),
        (0.8, "D1", 0.0),
    ]
    assert [o[0] for o in order[::6]] == [0.8, 0.4, 1.5]


def test_scenario_id_round_trips():
    for s in core.all_scenarios():
        assert core.Scenario.parse(s.id) == s


# ------------------------------------------------------------------ signal
def test_signal_coefficients_give_target_rms_over_headline_rows(structure):
    coefficients = core.signal_coefficients(
        structure.add_basis, structure.int_basis, structure.headline
    )
    h = structure.headline
    for target, c in coefficients["additive"].items():
        assert np.sqrt(np.mean((c * structure.add_basis[h]) ** 2)) == pytest.approx(
            float(target)
        )
    for target, c in coefficients["interaction"].items():
        assert np.sqrt(np.mean((c * structure.int_basis[h]) ** 2)) == pytest.approx(
            float(target)
        )
    assert coefficients["interaction"]["0"] == 0.0


def test_unavailable_input_contributes_nothing_to_the_signal():
    inputs = np.random.default_rng(3).normal(size=(60, 5))
    inputs[5] = np.nan
    add_basis, int_basis = core.signal_bases(inputs)
    assert add_basis[5] == 0.0 and int_basis[5] == 0.0


# ------------------------------------------------------------------ noise / calibration
def test_mae_tolerance_constant_is_the_contract_value():
    assert core.MAE_TOLERANCE == 0.005
    assert core.TARGET_MAE == 9.303
    assert core.CALIBRATION_DRAWS == 2_000_000


@pytest.mark.parametrize("error", core.ERRORS)
@pytest.mark.parametrize("dependence", core.DEPENDENCES)
def test_calibration_hits_the_mean_absolute_error_on_the_fixed_draw_set(
    error, dependence
):
    result = core.calibrate_setting(error, dependence, draws=20_000)
    assert result["achieved_mean_abs"] == pytest.approx(9.303, abs=0.005)
    assert result["seed"] == core.seed_of(
        20260928, "calibration", f"{error}-{dependence}"
    )


def test_calibrated_noise_has_the_target_mean_absolute_error_out_of_sample(structure):
    sigma = core.calibrate_setting("laplace", "D3", draws=100_000)["sigma"]
    rng = np.random.default_rng(99)
    draws = np.concatenate(
        [
            core.draw_noise(rng, structure.geometry, sigma, "D3", "laplace")
            for _ in range(600)
        ]
    )
    assert np.abs(draws).mean() == pytest.approx(9.303, abs=0.15)


@pytest.mark.parametrize("dependence", ["D2", "D3"])
def test_noise_parts_sum_to_the_total_variance(dependence):
    s = core.noise_scales(12.0, dependence)
    team = 2 * s.team**2 if dependence == "D3" else 0.0
    assert s.week**2 + s.game**2 + team + s.idiosyncratic**2 == pytest.approx(144.0)


def test_d2_shares_a_week_and_game_shock_between_the_rows_of_a_game(structure):
    sigma = 12.0
    rng = np.random.default_rng(5)
    geometry = structure.geometry
    first = np.flatnonzero(structure.arrays["is_home"])
    second = first + 1
    pairs = np.array(
        [
            core.draw_noise(rng, geometry, sigma, "D2", "gaussian")[[a, b]]
            for a in first[:1]
            for b in second[:1]
            for _ in range(4000)
        ]
    )
    assert np.corrcoef(pairs.T)[0, 1] == pytest.approx(0.3, abs=0.05)
    rng = np.random.default_rng(5)
    independent = np.array(
        [
            core.draw_noise(rng, geometry, sigma, "D1", "gaussian")[:2]
            for _ in range(4000)
        ]
    )
    assert abs(np.corrcoef(independent.T)[0, 1]) < 0.06


def test_too_small_sigma_is_refused():
    with pytest.raises(ValueError):
        core.noise_scales(1.0, "D3")


# ------------------------------------------------------------------ determinism
def test_same_seed_gives_identical_bytes_and_other_replicates_differ(
    structure, calibration
):
    a = simulate(structure, calibration)
    b = simulate(structure, calibration)
    c = simulate(structure, calibration, replicate=2)
    assert core.canonical_bytes(a) == core.canonical_bytes(b)
    assert core.canonical_bytes(a) != core.canonical_bytes(c)
    assert a[0]["synthetic"] is True and a[1]["synthetic"] is True


def job_for(tmp_path, structure, calibration, replicates=(1, 2), name="a.json"):
    structure.save(tmp_path / "structure.npz")
    (tmp_path / "calibration.json").write_text(json.dumps(calibration))
    return {
        "structure": str(tmp_path / "structure.npz"),
        "calibration": str(tmp_path / "calibration.json"),
        "scenario": scenario().id,
        "seed_key": None,
        "replicates": list(replicates),
        "oracle_draws": ORACLE,
        "resamples": RESAMPLES,
        "rss_limit_bytes": core.RSS_LIMIT_BYTES,
        "output": str(tmp_path / name),
    }


def test_a_separate_process_reproduces_the_records_byte_for_byte(
    tmp_path, structure, calibration
):
    job = job_for(tmp_path, structure, calibration)
    process = syn.spawn_worker(job)
    assert process.wait() == 0
    result = json.loads(Path(job["output"]).read_text())
    for replicate, record, oracle in zip(
        job["replicates"], result["replicates"], result["oracle"], strict=True
    ):
        expected = simulate(structure, calibration, replicate=replicate)
        assert core.canonical_bytes(record) == core.canonical_bytes(expected[0])
        assert core.canonical_bytes(oracle) == core.canonical_bytes(expected[1])


def test_finished_batches_are_skipped_on_restart(tmp_path, structure, calibration):
    work = syn.Work(tmp_path / "w")
    spawned: list[str] = []

    def fake_spawn(job):
        spawned.append(job["output"])
        out = Path(job["output"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.with_suffix(".meta.json").write_text(
            json.dumps({"process_cpu_seconds": 2.0})
        )
        out.write_text("{}")
        return FakeHandle(exits_after=0)

    jobs = syn.batch_jobs(
        work, work.root / "x", scenario(), range(1, 121), batch_size=50
    )
    assert [j["replicates"][0] for j in jobs] == [1, 51, 101]
    syn.execute(work, "study", jobs, spawn=fake_spawn, meter=FakeMeter())
    assert len(spawned) == 3
    Path(jobs[1]["output"]).unlink()
    spawned.clear()
    syn.execute(work, "study", jobs, spawn=fake_spawn, meter=FakeMeter())
    assert spawned == [jobs[1]["output"]]
    syn.execute(work, "study", jobs, spawn=fake_spawn, meter=FakeMeter())
    assert spawned == [jobs[1]["output"]]


def test_rerunning_a_batch_rewrites_identical_result_bytes(
    tmp_path, structure, calibration
):
    job = job_for(tmp_path, structure, calibration, name="r.json")
    core.run_batch(job, structure)
    first = Path(job["output"]).read_bytes()
    core.run_batch(job, structure)
    assert Path(job["output"]).read_bytes() == first


# ------------------------------------------------------------------ oracle
def test_oracle_gain_is_the_mean_over_fresh_draws_with_the_same_fitted_predictions(
    structure, calibration
):
    sc, replicate = scenario(0.0, 0.8, "D2", "laplace"), 3
    sigma = calibration["settings"][sc.setting]["sigma"]
    seed_parts = (sc.id, replicate)
    mean_eval = structure.arrays["blend"][structure.headline]
    r = np.random.default_rng(0).normal(0, 9, int(structure.train.sum()))
    preds = core.fit_predictions(structure, r)
    oracle = core.oracle_gains(structure, sc, sigma, mean_eval, preds, seed_parts, 8)
    gains = []
    for k in range(8):
        rng = np.random.default_rng(
            core.seed_of(20260928, *seed_parts, "oracle", k + 1)
        )
        y = mean_eval + core.draw_noise(
            rng, structure.geometry_eval, sigma, "D2", "laplace"
        )
        gains.append(np.mean(np.abs(y - preds["add"]) - np.abs(y - preds["int"])))
    assert oracle["theta"]["H_int"] == pytest.approx(np.mean(gains))
    assert oracle["mc_se"]["H_int"] == pytest.approx(np.std(gains, ddof=1) / np.sqrt(8))
    assert oracle["mc_se"]["H_int"] > 0 and oracle["n_draws"] == 8


def test_oracle_does_not_depend_on_the_replicates_own_outcome(structure, calibration):
    sc = scenario(0.0, 0.0, "D1", "gaussian")
    sigma = calibration["settings"][sc.setting]["sigma"]
    mean_eval = structure.arrays["blend"][structure.headline]
    preds = core.fit_predictions(structure, np.zeros(int(structure.train.sum())) + 1.0)
    a = core.oracle_gains(structure, sc, sigma, mean_eval, preds, (sc.id, 1), 4)
    b = core.oracle_gains(structure, sc, sigma, mean_eval, preds, (sc.id, 2), 4)
    assert a["theta"] != b["theta"]
    assert (
        a["theta"]
        == core.oracle_gains(structure, sc, sigma, mean_eval, preds, (sc.id, 1), 4)[
            "theta"
        ]
    )


# ------------------------------------------------------------------ declaration
BENCH_CPU, P95 = 40.0, 0.2


def test_projection_formula_adds_benchmark_to_scaled_p95_cost():
    assert syn.projection(100.0, 1000, 2.0) == 100.0 + 1020 * 2.0 * 1.25


def test_declaration_adds_every_optional_scenario_when_the_budget_allows():
    plan = syn.plan_declaration(BENCH_CPU, P95)
    assert plan["status"] == "declared"
    assert len(plan["executed"]) == 48 and plan["omitted_optional"] == []
    assert plan["datasets"] == 19_200


def test_declaration_takes_the_optional_prefix_that_fits():
    budget = 500.0
    plan = syn.plan_declaration(BENCH_CPU, 0.02, budget)
    optional = core.optional_scenarios()
    taken = len(plan["executed"]) - 30
    assert 0 < taken < 18
    assert plan["executed"][30:] == optional[:taken]
    assert plan["omitted_optional"] == optional[taken:]
    assert plan["projection_cpu_seconds"] <= budget
    assert syn.projection(BENCH_CPU, plan["datasets"] + 200, 0.02) > budget


def test_declaration_stops_when_the_mandatory_set_does_not_fit(tmp_path):
    assert syn.plan_declaration(BENCH_CPU, 20.0)["status"] == syn.STOP_MANDATORY
    work = syn.Work(tmp_path)
    syn.write_json(
        work.benchmark,
        {
            "benchmark_cpu_seconds": BENCH_CPU,
            "p95_cpu_seconds": 20.0,
            "median_cpu_seconds": 10.0,
            "datasets": 10,
            "stage": None,
        },
    )
    with pytest.raises(SystemExit, match="mandatory set does not fit"):
        syn.run_declare(None, work)
    assert json.loads(work.status.read_text())["status"] == syn.STOP_MANDATORY
    assert not work.declaration.exists()


def test_the_study_refuses_to_start_without_a_declaration(tmp_path):
    with pytest.raises(SystemExit, match="no declaration"):
        syn.run_study(None, syn.Work(tmp_path))


def test_the_declaration_file_is_create_once(tmp_path):
    path = tmp_path / "declaration.json"
    syn.create_once(path, b"{}")
    syn.create_once(path, b"{}")
    with pytest.raises(ValueError, match="immutable"):
        syn.create_once(path, b'{"x":1}')


# ------------------------------------------------------------------ threads
def test_worker_sets_thread_variables_before_importing_numpy():
    source = (REPO / "scripts/research/e2_synthetic_worker.py").read_text()
    assert source.index("os.environ[_variable]") < source.index("import numpy")
    assert set(core.THREAD_VARIABLES) == {
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    }


def test_fresh_process_reports_one_thread_per_pool():
    clean = {k: v for k, v in os.environ.items() if k not in core.THREAD_VARIABLES}
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; from scripts.research import e2_synthetic_worker as w; "
            "print(json.dumps(w.thread_report()))",
        ],
        cwd=REPO,
        env=clean,
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(out.stdout.splitlines()[-1])
    assert report["verified"] is True
    assert set(report["environment"].values()) == {"1"}
    assert all(p["num_threads"] == 1 for p in report["pools"])


# ------------------------------------------------------------------ budget stops
class FakeHandle:
    _next_pid = 1000

    def __init__(self, exits_after: int = 2, code: int = 0) -> None:
        FakeHandle._next_pid += 1
        self.pid = FakeHandle._next_pid
        self.polls, self.exits_after, self.code = 0, exits_after, code
        self.killed = False

    def poll(self):
        self.polls += 1
        return self.code if self.polls > self.exits_after else None

    def kill(self) -> None:
        self.killed = True


class FakeMeter:
    def __init__(self, cpu=lambda pids: 0.0, rss=lambda pid: 0) -> None:
        self.cpu, self.rss = cpu, rss

    def cpu_seconds(self, pids) -> float:
        return self.cpu(list(pids))

    def rss_bytes(self, pid: int) -> int:
        return self.rss(pid)


def jobs_n(n):
    return [{"output": f"job{i}"} for i in range(n)]


def pool(jobs, handles, meter, guard=None, prior=0.0, on_done=None):
    it = iter(handles)
    return syn.run_jobs(
        jobs,
        spawn=lambda job: next(it),
        meter=meter,
        guard=guard or syn.BudgetGuard(),
        prior_cpu_seconds=prior,
        sleep=lambda _: None,
        on_done=on_done,
    )


def test_guard_reports_cpu_at_the_ceiling_and_memory_above_three_gib():
    guard = syn.BudgetGuard()
    assert guard.cpu_ceiling_seconds == 48 * 3600
    assert guard.rss_ceiling_bytes == 3 * 1024**3
    assert guard.check(48 * 3600 - 1, [3 * 1024**3]) is None
    assert guard.check(48 * 3600, []) == "cpu"
    assert guard.check(0, [3 * 1024**3 + 1]) == "memory"


def test_reaching_48_cpu_hours_kills_every_worker_and_stops():
    handles = [FakeHandle(exits_after=50) for _ in range(3)]
    meter = FakeMeter(cpu=lambda pids: 10.0 * 3600 * len(pids))
    with pytest.raises(syn.BudgetExceededError) as stop:
        pool(jobs_n(3), handles, meter, prior=36 * 3600)
    assert stop.value.reason == "cpu" and all(h.killed for h in handles)


def test_a_worker_over_three_gib_stops_the_run():
    handles = [FakeHandle(exits_after=50) for _ in range(2)]
    meter = FakeMeter(rss=lambda pid: (3 * 1024**3 + 1) if pid == handles[1].pid else 1)
    with pytest.raises(syn.BudgetExceededError) as stop:
        pool(jobs_n(2), handles, meter)
    assert stop.value.reason == "memory" and all(h.killed for h in handles)


def test_a_worker_that_exits_on_its_own_memory_limit_is_a_memory_stop():
    handles = [FakeHandle(exits_after=1, code=core.EXIT_MEMORY)]
    with pytest.raises(syn.BudgetExceededError) as stop:
        pool(jobs_n(1), handles, FakeMeter())
    assert stop.value.reason == "memory"


def test_a_failing_worker_aborts_the_run():
    handles = [FakeHandle(exits_after=1, code=1), FakeHandle(exits_after=9)]
    with pytest.raises(syn.WorkerFailedError):
        pool(jobs_n(2), handles, FakeMeter())
    assert handles[1].killed


def test_at_most_four_workers_run_at_once_and_all_jobs_finish():
    handles = [FakeHandle(exits_after=2) for _ in range(9)]
    seen, done = [], []
    meter = FakeMeter(cpu=lambda pids: seen.append(len(pids)) or 0.0)
    pool(jobs_n(9), handles, meter, on_done=lambda job: done.append(job["output"]))
    assert max(seen) <= syn.MAX_WORKERS and len(done) == 9


# ------------------------------------------------------------------ summaries / receipts
def test_wilson_interval_matches_the_known_value_for_no_successes():
    low, high = syn.wilson(0, 10)
    assert low == 0.0 and high == pytest.approx(0.2775, abs=1e-3)


def test_scenario_summary_reports_rates_coverage_bias_and_f0_accuracy(
    structure, calibration
):
    sc = scenario(0.0, 0.0, "D1", "gaussian")
    runs = [simulate(structure, calibration, sc, k) for k in range(1, 7)]
    out = syn.summarize_scenario(sc, [r for r, _ in runs], [o for _, o in runs])
    assert out["synthetic"] is True and out["datasets"] == 6
    assert out["role"] == "joint_null"
    assert out["FWER_joint_null"]["n"] == 6
    h = out["oracle"]["H_int"]
    assert 0 <= h["coverage_of_expected_gain"]["p"] <= 1
    assert h["f0_approximation"]["f0"] == pytest.approx(0.0342, abs=1e-4)
    assert sum(v["k"] for v in out["dispositions"].values()) == 6
    assert out["H_int"]["P_L_gt_0"]["wilson95"][0] <= out["H_int"]["P_L_gt_0"]["p"]


def test_f0_constants_match_the_stated_densities():
    assert core.F0["gaussian"] == pytest.approx(0.0342, abs=1e-4)
    assert core.F0["laplace"] == pytest.approx(0.0538, abs=1e-4)


def test_receipt_asserts_no_real_outcome_file_was_opened(tmp_path):
    work = syn.Work(tmp_path)
    clean = SimpleNamespace(
        storage=SimpleNamespace(
            output=SimpleNamespace(log=[("read", "r/a/rows.parquet")])
        )
    )
    receipt = syn.no_real_outcome_receipt(clean, work)
    assert receipt["real_outcome_file_opened"] is False and receipt["synthetic"] is True
    leaked = SimpleNamespace(
        storage=SimpleNamespace(
            output=SimpleNamespace(log=[("read", "r/p/outcomes.parquet")])
        )
    )
    with pytest.raises(e2.StageAccessError):
        syn.no_real_outcome_receipt(leaked, work)


class MemoryStore:
    def __init__(self, identity: str = "memory-output") -> None:
        self.identity = identity
        self.data: dict[str, bytes] = {}

    def read(self, key):
        return self.data[key]

    def create_once(self, key, data):
        if self.data.setdefault(key, data) != data:
            raise ValueError(f"immutable object conflict: {key}")
        return sha256(data)


def memory_env():
    store = MemoryStore()
    source = ReadOnlySource(MemoryStore("memory-source"))
    return SimpleNamespace(storage=ResearchStorage(source=source, output=store))


def test_synthetic_stages_publish_under_the_synthetic_prefix_with_flagged_records():
    env = memory_env()
    stage = syn.publish_synthetic(
        env,
        "declaration",
        "c" * 40,
        {"declaration.json": {"synthetic": True, "n": 1}},
        {},
    )
    assert "e2-feasibility-synthetic-declaration-cccccccccccc" in stage.key
    with pytest.raises(e2.ExportRefusedError):
        syn.publish_synthetic(
            env, "declaration", "c" * 40, {"declaration.json": {"n": 1}}, {}
        )
    with pytest.raises(e2.ExportRefusedError):
        syn.publish_synthetic(
            env, "study", "c" * 40, {"outcomes.parquet": {"synthetic": True}}, {}
        )
