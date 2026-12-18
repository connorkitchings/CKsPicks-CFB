"""Phase E true-path rehearsal: isolation, synthetic outcomes and one test per branch.

The branch tests run the `small` scale of `scripts/research/phase_e_rehearsal.py`
(a seeded quarter of the FBS-vs-FBS rows) through `declare`, `score`, `report` and
`export` inside a temporary lab. They read the real pregame structure from the
canonical lab (read only) and are skipped when it is not mounted. The `full` scale
is command-line only and is never collected here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from scripts.research import phase_e_distributions as runner
from scripts.research import phase_e_rehearsal as rehearsal

CANONICAL_ROOT = Path(
    os.environ.get("CFB_LAB_LOCAL_ROOT") or Path.home() / "cfb_ratings_lab_v6"
).expanduser()
needs_lab = pytest.mark.skipif(
    not (CANONICAL_ROOT / "output" / runner.RUNS).is_dir(),
    reason="the canonical ratings lab (pregame structure) is not mounted",
)
CASES = {case.number: case for case in rehearsal.CASES}


def listing(*roots: Path) -> dict[str, str]:
    return {
        str(root): rehearsal.tree_listing(root) for root in roots
    }  # path -> {file: sha256}


# ------------------------------------------------------------------ isolation (no data)
@pytest.fixture
def fake_canonical(tmp_path):
    """A stand-in canonical lab, ledger and declaration, with content to protect."""
    lab = tmp_path / "canonical_lab"
    ledger_dir = lab / "output" / "ratings-lab" / "v1" / "ledger" / "protocol"
    ledger_dir.mkdir(parents=True)
    (ledger_dir / "000001.json").write_text('{"look": 1}')
    (lab / "output" / "ratings-lab" / "v1" / "runs").mkdir(parents=True)
    (lab / "output" / "ratings-lab" / "v1" / "runs" / "stage.json").write_text("{}")
    config = tmp_path / "conf" / "phase_e_distributions.json"
    config.parent.mkdir()
    canonical = rehearsal.Canonical(
        labs=(lab.resolve(),),
        config=config.resolve(),
        ledgers=((lab / "output" / "ratings-lab" / "v1" / "ledger").resolve(),),
    )
    return canonical, lab, config


def test_a_write_to_the_canonical_lab_is_refused_and_nothing_changes(
    fake_canonical, tmp_path
):
    canonical, lab, config = fake_canonical
    before = rehearsal.tree_listing(lab)
    attempts = []

    def attempt(action):
        with pytest.raises(rehearsal.CanonicalWriteRefusedError):
            action()
        attempts.append(action)

    # the canonical output store, a store inside it, the ledger and the declaration
    attempt(lambda: rehearsal.RehearsalStore(lab / "output", "x", canonical))
    attempt(
        lambda: rehearsal.RehearsalStore(
            lab / "output" / "ratings-lab" / "v1" / "ledger", "x", canonical
        )
    )
    attempt(lambda: canonical.refuse(config))
    attempt(lambda: canonical.refuse(lab))
    # a symlink from a harmless-looking lab into the canonical ledger
    isolated = tmp_path / "isolated"
    (isolated / "output" / "ratings-lab" / "v1").mkdir(parents=True)
    (isolated / "output" / "ratings-lab" / "v1" / "ledger").symlink_to(
        lab / "output" / "ratings-lab" / "v1" / "ledger"
    )
    store = rehearsal.RehearsalStore(isolated / "output", "x", canonical)
    attempt(
        lambda: store.create_once("ratings-lab/v1/ledger/protocol/000002.json", b"x")
    )
    attempt(
        lambda: store.create_once("ratings-lab/v1/ledger/protocol/000001.json", b"y")
    )

    assert len(attempts) == 6
    assert rehearsal.tree_listing(lab) == before
    assert not config.exists()


def test_a_write_outside_the_canonical_lab_is_allowed(fake_canonical, tmp_path):
    canonical, _, _ = fake_canonical
    store = rehearsal.RehearsalStore(tmp_path / "lab" / "output", "x", canonical)

    store.create_once("ratings-lab/v1/runs/a.json", b"{}")

    assert (
        tmp_path / "lab" / "output" / "ratings-lab/v1/runs/a.json"
    ).read_bytes() == b"{}"


def test_the_command_line_refuses_a_store_inside_the_canonical_lab(
    fake_canonical, capsys
):
    canonical, lab, _ = fake_canonical
    before = rehearsal.tree_listing(lab)

    with pytest.raises(rehearsal.CanonicalWriteRefusedError):
        rehearsal.main(
            [
                "--store",
                str(lab / "output"),
                "--scale",
                "small",
                "--source-root",
                str(lab),
            ]
        )
    with pytest.raises(rehearsal.CanonicalWriteRefusedError):
        rehearsal.main(
            ["--store", str(lab), "--scale", "small", "--source-root", str(lab)]
        )

    assert rehearsal.tree_listing(lab) == before


@needs_lab
def test_the_real_canonical_lab_ledger_and_declaration_are_protected():
    canonical = rehearsal.Canonical.of(CANONICAL_ROOT)
    ledger_dir = CANONICAL_ROOT / "output" / runner.RUNS.split("/runs")[0] / "ledger"
    before = rehearsal.tree_listing(ledger_dir)
    config_existed = runner.CONFIG.exists()

    for target in (
        CANONICAL_ROOT,
        CANONICAL_ROOT / "output",
        ledger_dir,
        ledger_dir / "offseason_2027_v1" / "000012.json",
        runner.CONFIG,
    ):
        with pytest.raises(rehearsal.CanonicalWriteRefusedError):
            canonical.refuse(target)
    with pytest.raises(rehearsal.CanonicalWriteRefusedError):
        rehearsal.RehearsalStore(CANONICAL_ROOT / "output", "x", canonical)

    assert rehearsal.tree_listing(ledger_dir) == before
    assert runner.CONFIG.exists() == config_existed


def test_the_rehearsal_never_builds_the_production_environment():
    source = Path(rehearsal.__file__).read_text()

    assert "Environment.real" not in source.replace("`Environment.real()`", "")
    assert "_local_storage" not in source.replace("benchmarks._local_storage", "")


# ------------------------------------------------------------------ synthetic world
@pytest.fixture(scope="module")
def world(tmp_path_factory):
    if not (CANONICAL_ROOT / "output" / runner.RUNS).is_dir():
        pytest.skip("the canonical ratings lab is not mounted")
    canonical = rehearsal.Canonical.of(CANONICAL_ROOT)
    root = tmp_path_factory.mktemp("world")
    for pin in runner.PHASE_D_STAGES.values():
        rehearsal.read_only_stage_copy(CANONICAL_ROOT, pin["key"], root)
    storage = rehearsal.open_storage(
        root, f"local:{(CANONICAL_ROOT / 'output').resolve()}", canonical
    )
    real = runner.load_context(CANONICAL_ROOT, storage)
    v5 = {n: runner._v5_frame(CANONICAL_ROOT, n) for n in ("v5_early", "v5_headline")}
    scenario = CASES[5].scenario
    return real, v5, rehearsal.synthetic_world(real, v5, scenario)


@needs_lab
def test_the_synthetic_world_keeps_the_real_structure_and_replaces_every_outcome(world):
    real, v5, synthetic = world
    ctx = synthetic.ctx

    assert len(ctx.parent) == 3483 and len(ctx.outcomes) == 3483
    assert ctx.parent.population.value_counts().to_dict() == {
        "fbs_fbs": 2998,
        "fbs_fcs": 485,
    }
    pd_equal = lambda a, b: np.array_equal(a.to_numpy(), b.to_numpy())  # noqa: E731
    assert pd_equal(ctx.parent.mu_margin, real.parent.mu_margin)  # real means kept
    assert pd_equal(ctx.parent.home_completed_games, real.parent.home_completed_games)
    assert not pd_equal(ctx.outcomes.actual_home, real.outcomes.actual_home)
    kept = ctx.outcomes.merge(
        real.outcomes, on=["season", "game_id"], suffixes=("", "_r")
    )
    assert (
        (kept.actual_home == kept.actual_home_r)
        & (kept.actual_away == kept.actual_away_r)
    ).mean() < 0.01
    assert synthetic.outcomes_sha256 != next(
        c["sha256"]
        for c in real.stages["parent"][1]["children"]
        if c["key"].endswith("/outcomes.parquet")
    )


@needs_lab
def test_the_world_is_internally_consistent_and_reads_no_2026(world):
    checks = world[2].consistency

    assert checks["passed"] is True
    assert checks["evidence_residual_gap_to_synthetic_points"] == 0
    assert checks["overtime_status_matches_final_margin"] is True
    assert checks["no_tied_final_margin"] is True
    assert checks["max_variance_gap"] <= 1e-9
    assert max(checks["max_season_read"].values()) == 2025
    assert set(checks["rolling_variances"]) == {"2022", "2023", "2024", "2025"}
    assert checks["rolling_variances"]["2022"]["pool_seasons"] == [2018, 2019, 2021]
    assert checks["rolling_variances"]["2025"]["pool_seasons"] == [
        2018,
        2019,
        2021,
        2022,
        2023,
        2024,
    ]


@needs_lab
def test_the_world_is_deterministic_in_the_seed(world):
    real, v5, first = world

    again = rehearsal.synthetic_world(real, v5, CASES[5].scenario)
    other = rehearsal.synthetic_world(real, v5, CASES[5].scenario, seed=1)

    assert again.outcomes_sha256 == first.outcomes_sha256
    assert other.outcomes_sha256 != first.outcomes_sha256


@needs_lab
def test_the_guard_refuses_real_outcome_frames(world):
    real, v5, synthetic = world
    frames = {
        "outcomes": real.outcomes,
        "early": real.early,
        "headline": real.headline,
        "v5_early": v5["v5_early"],
        "v5_headline": v5["v5_headline"],
    }

    rehearsal.assert_synthetic_frames(synthetic.ctx, synthetic.v5, synthetic, frames)
    import dataclasses

    with pytest.raises(AssertionError, match="not the synthetic outcome frame"):
        rehearsal.assert_synthetic_frames(real, synthetic.v5, synthetic, frames)
    leaked = dataclasses.replace(synthetic.ctx, outcomes=real.outcomes)
    leaked_world = dataclasses.replace(
        synthetic, outcomes_sha256=rehearsal.outcomes_hash(real.outcomes)
    )
    with pytest.raises(AssertionError, match="look real"):
        rehearsal.assert_synthetic_frames(leaked, synthetic.v5, leaked_world, frames)


# ------------------------------------------------------------------ the ten cases (small)
@pytest.fixture(scope="module")
def session(tmp_path_factory):
    if not (CANONICAL_ROOT / "output" / runner.RUNS).is_dir():
        pytest.skip("the canonical ratings lab is not mounted")
    store = tmp_path_factory.mktemp("store")
    return rehearsal.Session(
        store, "small", CANONICAL_ROOT, rehearsal.Canonical.of(CANONICAL_ROOT)
    )


def receipt(session, number):
    return rehearsal.case_receipt(session, CASES[number])


@needs_lab
@pytest.mark.parametrize("number", [1, 2, 3, 4, 5, 6])
def test_each_scenario_realizes_its_intended_branch_in_the_real_decision_path(
    session, number
):
    result = receipt(session, number)

    assert result["branch_realized"] is True, result["realized_branch"]
    assert result["report_reproduced"] is True
    assert result["synthetic_world"]["lab"]["passed"] is True
    assert result["synthetic_world"]["world"]["passed"] is True
    assert result["export"]["validation"]["passed"] is True
    assert len(result["output_sha256"]) == len(runner.OUTPUT_NAMES)


@needs_lab
def test_case_1_names_v5_as_standing_and_writes_the_disposition(session):
    result = receipt(session, 1)

    assert result["realized"]["finalists"] == []
    assert result["realized"]["advancing"] == []
    assert result["export"]["disposition"] == "V5 stands"
    assert result["export"]["finalists"] == []


@needs_lab
def test_case_2_advances_only_the_simple_benchmark(session):
    assert receipt(session, 2)["realized"]["finalists"] == ["A"]


@needs_lab
def test_case_3_advances_b_through_a_variable_scale_and_not_d(session):
    realized = receipt(session, 3)["realized"]

    assert "B" in realized["finalists"] and "D" not in realized["advancing"]
    assert realized["pooled_scale_status"] == "discriminating"
    assert (
        realized["lower_bounds"]["B>A"] > 0 and realized["lower_bounds"]["B>B_perm"] > 0
    )


@needs_lab
def test_case_4_advances_d_when_b_fails(session):
    realized = receipt(session, 4)["realized"]

    assert "D" in realized["finalists"] and "B" not in realized["advancing"]
    assert "LB(B>A) <= 0" in realized["arm_reasons"]["B"]
    assert all(
        realized["lower_bounds"][k] > 0
        for k in ("D>A_unitbin", "D>B_unitbin", "D>D_plc")
    )


@needs_lab
def test_case_5_has_two_finalists_b_and_d(session):
    realized = receipt(session, 5)["realized"]

    assert sorted(realized["finalists"]) == ["B", "D"]
    assert len(realized["finalists"]) == 2 and realized["advancing"] == ["A", "B", "D"]


@needs_lab
def test_case_6_labels_the_non_discriminating_scale_and_never_gates_d_on_it(session):
    realized = receipt(session, 6)["realized"]

    assert realized["pooled_scale_status"] == "non_discriminating"
    assert "non-discriminating control" in realized["d_perm_status"]
    assert "D" in realized["finalists"]  # D_perm never enters D's advancement


@needs_lab
@pytest.mark.parametrize("index", range(1, len(rehearsal.FAULT_VARIANTS) + 1))
def test_case_7_each_failure_propagates_along_the_dependency_map(session, index):
    variant = rehearsal.integrity_variant(session, CASES[7], index)

    assert variant["matched"] is True, variant["checks"]
    assert variant["observed_invalidated"] == variant["expected_invalidated"]
    if variant["variant"] in ("non_integer_margin", "invalid_v5_forecast"):
        assert variant["finalists"] == [] and variant["disposition"] == "V5 stands"


@needs_lab
def test_case_7_expected_invalidations_follow_the_contract_text():
    """The expectations in the table are the contract's dependency map, written out."""
    expected = {
        "non_integer_margin": {"A", "B", "D"},  # outcomes: shared
        "invalid_v5_forecast": {"A", "B", "D"},  # V5: shared
        "convergence:D_plc": {"D"},  # control of D
        "nonfinite:B_perm": {"B"},  # control of B
        "convergence:A_unitbin": {"D"},  # comparator of D
        "nonfinite:A": {"A", "B"},  # B depends on A
        "convergence:D": {"D"},
        "convergence:D_noKey": set(),  # reported only, blocks nothing
        "construction:D_plc": {"D"},
    }

    table = {
        (k if isinstance(k, str) else k.label): v
        for k, v, _ in rehearsal.FAULT_VARIANTS
    }

    assert table == expected


@needs_lab
def test_case_8_a_second_score_is_refused_and_registers_nothing(session):
    result = receipt(session, 8)

    assert result["branch_realized"] is True
    assert result["duplicate_score"]["refused"] is True
    assert "second scoring look is refused" in result["duplicate_score"]["message"]
    assert result["duplicate_score"]["nothing_changed"] is True
    assert result["checks"]["ledger_still_has_twelve_looks"] is True


@needs_lab
def test_case_9_report_reproduces_every_output_hash_of_score(session):
    result = receipt(session, 9)

    assert result["branch_realized"] is True
    assert set(result["output_sha256"]) == set(runner.OUTPUT_NAMES)
    assert result["checks"]["every_output_hash_equal"] is True


@needs_lab
def test_case_10_validates_the_finalist_export_and_writes_the_disposition(session):
    result = receipt(session, 10)

    assert result["branch_realized"] is True
    assert result["export"]["validation"]["passed"] is True  # finalist export (case 5)
    assert set(result["validated_runs"]) == {"case-05", "case-01"}
    fields = result["export"]["validation"]["checks"]
    assert fields["parent_stage_sha256_is_pinned"] and fields["paired_rows_complete"]


# ------------------------------------------------------------------ determinism and runtime
@needs_lab
def test_case_receipts_are_byte_identical_between_runs_and_hold_no_wall_clock(
    session, tmp_path
):
    first = receipt(session, 1)
    second_session = rehearsal.Session(
        tmp_path / "second",
        "small",
        CANONICAL_ROOT,
        rehearsal.Canonical.of(CANONICAL_ROOT),
    )

    rehearsal.run_cases(second_session, [1])

    again = (tmp_path / "second" / "receipts" / "case-01.json").read_text()
    assert again == rehearsal.to_json(first)
    runtime = json.loads((tmp_path / "second" / "runtime.json").read_text())
    assert runtime["wall_seconds"]["case-01"]["score"] > 0
    for word in ("wall", "seconds", "runtime"):
        assert word not in again
