"""E2 synthetic supplement worker: grid, signals, expanding fits, determinism."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from scripts.research import e2_supplement_worker as sup
from scripts.research import e2_synthetic_worker as core

RESAMPLES = 30
ORACLE = 3
REPO = Path(__file__).resolve().parents[2]
SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)


# ------------------------------------------------------------------ toy world
def toy_structure() -> core.StudyStructure:
    """Seven seasons of 5 weeks x 2 games among 8 teams per season."""
    rng = np.random.default_rng(1)
    cols: dict[str, list] = {
        k: [] for k in ("season", "week", "game", "home", "team", "opp")
    }
    game = 0
    for season in SEASONS:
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
    return {
        "settings": {
            f"{e}-{d}": core.calibrate_setting(e, d, draws=4000)
            for e in core.ERRORS
            for d in core.DEPENDENCES
        },
        "signals": core.signal_coefficients(
            structure.add_basis, structure.int_basis, structure.headline
        ),
    }


@pytest.fixture(scope="module")
def signals(structure, calibration) -> sup.SignalTable:
    return sup.signal_table(structure, calibration)


def scenario(pattern="eq", i=0.8, a=0.8) -> sup.SupplementScenario:
    return sup.SupplementScenario("R", i, a, "D3", "gaussian", pattern)


@pytest.fixture(scope="module")
def both(structure, calibration, signals):
    return sup.simulate_supplement(
        structure, calibration, signals, scenario(), 1, oracle_draws=ORACLE
    )


# ------------------------------------------------------------------ seeds / grid
def test_seed_is_derived_from_supplement_key_or_override(
    structure, calibration, signals
):
    sc = scenario()
    record, _ = sup.simulate_supplement(
        structure, calibration, signals, sc, 4, oracle_draws=ORACLE, procedures=("F",)
    )
    assert record["seed"] == core.seed_of(core.SEED_BASE, "supplement|" + sc.id, 4)
    assert hashlib.sha256(f"{core.SEED_BASE}|supplement|{sc.id}|4".encode()).digest()[
        :8
    ] == record["seed"].to_bytes(8, "big")
    record, _ = sup.simulate_supplement(
        structure,
        calibration,
        signals,
        sc,
        4,
        seed_key="custom",
        oracle_draws=ORACLE,
        procedures=("F",),
    )
    assert record["seed"] == core.seed_of(core.SEED_BASE, "custom", 4)


def test_grid_sizes_order_and_unique_ids():
    mandatory, optional = sup.mandatory_scenarios(), sup.optional_scenarios()
    ids = [s.id for s in sup.all_scenarios()]
    assert len(ids) == len(set(ids)) == 102
    assert sum(s.datasets for s in mandatory) == 34_200
    assert sum(s.datasets for s in optional) == 1_200
    blocks = [s.block for s in mandatory]
    assert [b for b, _ in Counter(blocks).items()] == list("RWNHP")
    assert blocks == sorted(blocks, key="RWNHP".index)
    sizes = {b: sum(s.datasets for s in mandatory if s.block == b) for b in "RWNHP"}
    assert sizes == {"R": 11_400, "W": 10_800, "N": 3_000, "H": 1_800, "P": 7_200}
    assert mandatory[0].id == "int0-add0-D1-gaussian-eq"


def test_optional_scenarios_follow_the_fixed_order():
    order = [(s.interaction, s.additive) for s in sup.optional_scenarios()]
    assert order == [(0.8, 0.8), (0.8, 0), (0.4, 0.8), (0.4, 0), (1.5, 0.8), (1.5, 0)]
    assert all(
        (s.dependence, s.error, s.pattern) == ("D3", "laplace", "eq")
        for s in sup.optional_scenarios()
    )


def test_parse_round_trips_and_looks_up_the_block():
    for s in sup.all_scenarios():
        assert sup.SupplementScenario.parse(s.id) == s
    unknown = sup.SupplementScenario.parse("int0.3-add0-D1-gaussian-eq")
    assert unknown.block == "" and unknown.datasets == 0
    assert unknown.setting == "gaussian-D1"


# ------------------------------------------------------------------ signals
def test_signal_rms_equals_each_target_on_headline_rows(structure, signals):
    assert set(signals.int_bases) == set(sup.PATTERNS)
    for pattern, basis in signals.int_bases.items():
        for key, c in signals.coefficients["interaction"][pattern].items():
            rms = np.sqrt(np.mean((c * basis[structure.headline]) ** 2))
            assert rms == pytest.approx(float(key))
    for key, c in signals.coefficients["additive"].items():
        rms = np.sqrt(np.mean((c * signals.add_basis[structure.headline]) ** 2))
        assert rms == pytest.approx(float(key))
    assert signals.to_json() is signals.coefficients


def test_eq_pattern_and_additive_match_the_calibration_exactly(
    structure, calibration, signals
):
    assert signals.int_bases["eq"] is structure.int_basis
    assert (
        signals.coefficients["interaction"]["eq"]["0.8"]
        == (calibration["signals"]["interaction"]["0.8"])
    )
    assert (
        signals.coefficients["additive"]["0.8"]
        == (calibration["signals"]["additive"]["0.8"])
    )
    assert np.array_equal(sup.PATTERNS["eq"], core.U_INTERACTION)


def test_a_calibration_that_disagrees_is_rejected(structure, calibration):
    bad = copy.deepcopy(calibration)
    bad["signals"]["additive"]["0.8"] *= 1.0000001
    with pytest.raises(AssertionError):
        sup.signal_table(structure, bad)
    bad = copy.deepcopy(calibration)
    bad["signals"]["interaction"]["0.4"] += 1e-9
    with pytest.raises(AssertionError):
        sup.signal_table(structure, bad)


# ------------------------------------------------------------------ expanding fits
def test_first_expanding_fold_equals_the_fixed_fit_bitwise(structure, both):
    record, _ = both
    assert record["E"]["fold_2022_equals_F"] is True
    assert record["F"]["folds"] == []
    assert [f["season"] for f in record["E"]["folds"]] == [2022, 2023, 2024, 2025]


def test_expanding_2022_slice_is_bitwise_equal_to_core_for_every_arm(structure):
    rng = np.random.default_rng(5)
    y = structure.arrays["blend"] + rng.normal(0, 9, structure.n_rows)
    fixed = core.fit_predictions(
        structure, y[structure.train] - structure.arrays["blend"][structure.train]
    )
    expanding, _ = sup.expanding_predictions(structure, y)
    rows = structure.table["season"].to_numpy() == 2022
    for arm in sup.ARMS:
        assert np.array_equal(expanding[arm][..., rows], fixed[arm][..., rows])


def test_a_fold_never_trains_on_its_own_or_later_seasons(structure):
    rng = np.random.default_rng(6)
    blend = structure.arrays["blend"]
    y = blend + rng.normal(0, 9, structure.n_rows)
    base, folds = sup.expanding_predictions(structure, y)
    season = structure.arrays["season"]
    changed = np.where(season >= 2024, y + rng.normal(0, 30, y.size), y)
    moved, _ = sup.expanding_predictions(structure, changed)
    eval_season = structure.table["season"].to_numpy()
    early = eval_season <= 2024
    for arm in ("add", "int", "int_plc", "add_plc"):
        assert np.array_equal(base[arm][..., early], moved[arm][..., early])
        assert not np.array_equal(base[arm][..., ~early], moved[arm][..., ~early])
    per_season = int((season == 2018).sum())
    assert [f["n_train"] for f in folds] == [per_season * k for k in (3, 4, 5, 6)]


def test_fold_statistics_differ_between_folds(both):
    folds = both[0]["E"]["folds"]
    assert len({f["sigma2"] for f in folds}) == 4
    assert len({f["n_train"] for f in folds}) == 4
    assert all(f["min_training_sd"] > 0 for f in folds)
    assert all(f["max_abs_training_column_mean"] >= 0 for f in folds)


def test_record_diagnostics_are_complete_and_json_safe(both):
    record, oracle = both
    for proc in ("F", "E"):
        detail = record[proc]["stability_detail"]
        assert set(detail) == {"H_int", "H_add", "U"}
        cell = detail["H_int"]["team"]
        assert set(cell) == {"seasonal", "early", "min_season_gain", "early_gain"}
        assert set(record[proc]["fitted_rms"]["int_add"]) == {
            "pooled",
            "2022",
            "2023",
            "2024",
            "2025",
        }
        assert set(record[proc]["early_share"]) == {"int_add", "add_blend"}
        assert set(oracle[proc]) >= {"theta", "mc_se", "n_draws"}
    assert record["block"] == oracle["block"] == "R"
    core.canonical_bytes(record)
    core.canonical_bytes(oracle)


def test_only_requested_procedures_are_present(structure, calibration, signals):
    record, oracle = sup.simulate_supplement(
        structure, calibration, signals, scenario(), 2,
        oracle_draws=ORACLE, procedures=("E",),
    )  # fmt: skip
    assert "F" not in record and "F" not in oracle
    assert "fold_2022_equals_F" not in record["E"]


# ------------------------------------------------------------------ historical mode
def test_fixed_procedure_reproduces_the_original_simulation(
    structure, calibration, signals
):
    historical = sup.SupplementScenario("", 0.8, 0.0, "D3", "gaussian")
    record, oracle = sup.simulate_supplement(
        structure,
        calibration,
        signals,
        historical,
        3,
        seed_key="int0.8-add0-D3-gaussian",
        oracle_draws=ORACLE,
        procedures=("F",),
    )
    old_record, old_oracle = core.simulate_dataset(
        structure,
        calibration,
        core.Scenario(0.8, 0.0, "D3", "gaussian"),
        3,
        oracle_draws=ORACLE,
    )
    bookkeeping = {"synthetic", "scenario", "replicate", "seed"}
    assert record["seed"] == old_record["seed"]
    for key, value in old_record.items():
        if key not in bookkeeping:
            assert core.canonical_bytes(record["F"][key]) == core.canonical_bytes(
                value
            ), key
    for key, value in old_oracle.items():
        if key not in bookkeeping:
            assert core.canonical_bytes(oracle["F"][key]) == core.canonical_bytes(
                value
            ), key


def test_patterns_change_the_outcomes(structure, calibration, signals):
    a, _ = sup.simulate_supplement(
        structure, calibration, signals, scenario("eq"), 1,
        oracle_draws=ORACLE, procedures=("F",),
    )  # fmt: skip
    b, _ = sup.simulate_supplement(
        structure, calibration, signals, scenario("I1"), 1,
        oracle_draws=ORACLE, procedures=("F",),
    )  # fmt: skip
    assert core.canonical_bytes(a["F"]) != core.canonical_bytes(b["F"])


# ------------------------------------------------------------------ batch / process
def job_for(tmp_path, structure, calibration, name):
    structure.save(tmp_path / "structure.npz")
    (tmp_path / "calibration.json").write_text(json.dumps(calibration))
    return {
        "structure": str(tmp_path / "structure.npz"),
        "calibration": str(tmp_path / "calibration.json"),
        "scenario": scenario().id,
        "seed_key": None,
        "replicates": [1, 2],
        "oracle_draws": ORACLE,
        "resamples": RESAMPLES,
        "procedures": ["F", "E"],
        "rss_limit_bytes": core.RSS_LIMIT_BYTES,
        "output": str(tmp_path / name),
    }


def test_separate_processes_write_byte_identical_results(
    tmp_path, structure, calibration
):
    outputs = []
    for name in ("a.json", "b.json"):
        job = job_for(tmp_path, structure, calibration, name)
        job_path = tmp_path / f"job-{name}"
        job_path.write_text(json.dumps(job))
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.research.e2_supplement_worker",
                str(job_path),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        outputs.append(Path(job["output"]))
    assert outputs[0].read_bytes() == outputs[1].read_bytes()
    result = json.loads(outputs[0].read_text())
    assert result["structure_sha256"] == structure.sha256
    assert [r["replicate"] for r in result["replicates"]] == [1, 2]
    meta = json.loads(outputs[0].with_suffix(".meta.json").read_text())
    assert meta["threads"]["verified"] is True
    assert len(meta["cpu_seconds_per_dataset"]) == 2


def test_batch_matches_direct_simulation(tmp_path, structure, calibration, signals):
    job = job_for(tmp_path, structure, calibration, "c.json")
    sup.run_batch(job, structure)
    result = json.loads(Path(job["output"]).read_text())
    expected = sup.simulate_supplement(
        structure, calibration, signals, scenario(), 2, oracle_draws=ORACLE
    )
    assert core.canonical_bytes(result["replicates"][1]) == core.canonical_bytes(
        expected[0]
    )
    assert core.canonical_bytes(result["oracle"][1]) == core.canonical_bytes(
        expected[1]
    )


def test_worker_threads_are_verified_and_unverified_threads_fail_closed(
    tmp_path, structure, calibration, monkeypatch
):
    assert core.thread_report()["verified"] is True
    job = job_for(tmp_path, structure, calibration, "d.json")
    monkeypatch.setattr(core, "thread_report", lambda: {"verified": False})
    with pytest.raises(RuntimeError, match="threads"):
        sup.run_batch(job, structure)
    assert not Path(job["output"]).exists()


def test_memory_limit_stops_the_batch_before_the_result_file(
    tmp_path, structure, calibration
):
    job = job_for(tmp_path, structure, calibration, "e.json") | {"rss_limit_bytes": 1}
    job_path = tmp_path / "job-e.json"
    job_path.write_text(json.dumps(job))
    assert sup.main([str(job_path)]) == core.EXIT_MEMORY
    assert not Path(job["output"]).exists()
