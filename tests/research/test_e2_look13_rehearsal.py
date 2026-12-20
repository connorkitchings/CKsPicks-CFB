"""E2 look 13 rehearsal: isolated lab, canonical-write guard, fault cases, receipts.

Toy structure only; the full-scale real-structure rehearsal is run by the orchestrator.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.research import e2_look13 as look13
from scripts.research import e2_look13_rehearsal as rh
from scripts.research import e2_supplement_worker as sw
from scripts.research import e2_synthetic_worker as core
from tests.research.test_e2_supplement_worker import toy_structure

SCENARIO = "int0-add0-D1-gaussian-eq"


@pytest.fixture(scope="module")
def structure():
    return toy_structure()


@pytest.fixture(scope="module")
def calibration(structure):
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


def make_spec(tmp_path: Path, structure, calibration, intended=None):
    ledger_dir = tmp_path / "canonical" / "ledger"
    ledger_dir.mkdir(parents=True)
    for i in range(1, 13):
        (ledger_dir / f"{i:06d}.json").write_text(f'{{"look": {i}}}')
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "protocol.yaml").write_text("protocol_id: canonical\n")
    supplement = tmp_path / "supplement"
    supplement.mkdir()
    work = tmp_path / "work"
    return rh.RehearsalSpec(
        work_dir=work,
        structure=structure,
        calibration=calibration,
        supplement_work_dir=supplement,
        scenario=sw.SupplementScenario.parse(SCENARIO),
        replicate=1,
        intended=intended or rh.DEFAULT_INTENDED,
        seed_entries=tuple(
            {
                "run_id": f"canonical-run-{i}",
                "commit": "a" * 40,
                "family": f"family-{i}",
                "arm": "arm",
            }
            for i in range(1, 13)
        ),
        canonical=rh.Canonical.of(tmp_path / "canonical", conf, allowed=(work,)),
        canonical_ledger_dir=ledger_dir,
        conf_dir=conf,
        pin_overrides={
            "STRUCTURE_CONTENT_SHA256": structure.sha256,
            "CALIBRATION_FILE_SHA256": rh.syn.file_sha256(
                _write_calibration(supplement, calibration)
            ),
        },
    )


def _write_calibration(directory: Path, calibration) -> Path:
    path = directory / "calibration.json"
    path.write_text(json.dumps(calibration))
    return path


@pytest.fixture(scope="module")
def canonical_config_before():
    """Canonical look 13 config bytes before the rehearsal runs (None if absent)."""
    return look13.CONFIG.read_bytes() if look13.CONFIG.exists() else None


@pytest.fixture(scope="module")
def rehearsal(tmp_path_factory, structure, calibration, canonical_config_before):
    tmp = tmp_path_factory.mktemp("rehearsal")
    spec = make_spec(tmp, structure, calibration)
    return spec, rh.rehearse(spec)


# ------------------------------------------------------------------ guard
def test_guard_refuses_canonical_paths_and_allows_the_work_dir(tmp_path):
    lab, conf, work = tmp_path / "lab", tmp_path / "conf", tmp_path / "lab" / "work"
    guard = rh.Canonical.of(lab, conf, allowed=(work,))
    for path in (lab / "output", conf / "x.yaml", look13.CONFIG):
        with pytest.raises(rh.CanonicalWriteRefusedError):
            guard.refuse(path)
    assert guard.refuse(work / "rehearsal" / "receipt.json")


def test_rehearsal_store_refuses_a_canonical_root_and_key(tmp_path):
    guard = rh.Canonical.of(tmp_path / "lab", tmp_path / "conf")
    with pytest.raises(rh.CanonicalWriteRefusedError):
        rh.RehearsalStore(tmp_path / "lab" / "output", guard)
    store = rh.RehearsalStore(tmp_path / "elsewhere", guard)
    assert store.create_once("ratings-lab/v1/x", b"1")


# ------------------------------------------------------------------ the rehearsal
def test_rehearsal_runs_the_pipeline_and_passes_every_case(rehearsal):
    _, receipt = rehearsal
    failed = [c for c in receipt["cases"] if not c["passed"]]
    assert failed == []
    assert receipt["run"]["rehearsal_ledger_looks"] == 13
    assert receipt["run"]["report_reproduced"] is True
    assert receipt["ok"] is True


def test_realized_branch_equals_the_intended_one(rehearsal):
    run = rehearsal[1]["run"]
    assert run["branch_matches_intended"] is True
    assert run["realized"] == run["intended"]


def test_pipeline_decision_equals_the_supplement_record(rehearsal):
    run = rehearsal[1]["run"]
    assert run["mismatched_fields"] == []
    assert run["pipeline_matches_supplement"] is True


def test_outcome_loaders_run_only_after_look_13_is_registered(rehearsal):
    run = rehearsal[1]["run"]
    assert [name for name, _ in run["loader_calls"]][:3] == [
        "training",
        "headline",
        "v5",
    ]
    assert run["loaders_after_registration"] is True
    assert run["first_fold_trains_on_every_training_row"] is True


def test_canonical_ledger_and_conf_are_unchanged(rehearsal):
    canonical = rehearsal[1]["canonical"]
    assert canonical["unchanged"] is True
    assert (
        canonical["before"]["ledger_looks"] == 12 == canonical["after"]["ledger_looks"]
    )
    assert (
        canonical["before"]["conf_listing_sha256"]
        == (canonical["after"]["conf_listing_sha256"])
    )


def test_rehearsal_receipt_is_written_to_the_work_dir(
    rehearsal, canonical_config_before
):
    spec, receipt = rehearsal
    path = spec.work_dir / "rehearsal" / "receipt.json"
    assert json.loads(path.read_text())["ok"] == receipt["ok"]
    assert (spec.work_dir / "rehearsal" / "runtime.json").exists()
    after = look13.CONFIG.read_bytes() if look13.CONFIG.exists() else None
    assert after == canonical_config_before


@pytest.mark.parametrize(
    "fragment",
    [
        "score_without_authorization_is_refused",
        "score_without_a_declaration_is_refused",
        "score_without_a_committed_declaration_is_refused",
        "score_with_a_thirteenth_look_already_present_is_refused",
        "preflight_with_eleven_looks_is_refused",
        "second_scoring_is_refused",
        "report_after_a_changed_input_is_refused",
        "report_after_tampering_with_an_output_is_refused",
        "declaration_drift_in_a_module_is_refused",
        "declaration_edited_after_commit_is_refused",
        "declaration_with_edited_constants_is_refused",
        "real_headline_loader_without_the_registered_look_is_refused",
        "real_v5_loader_without_the_registered_look_is_refused",
        "integrity_blend_rows_gives_no_disposition",
        "integrity_end_to_end_gives_no_disposition",
        "verify_stages_refuses_a_missing_stage",
        "verify_stages_refuses_an_extra_stage",
        "verify_stages_refuses_a_silently_skipped_stage",
        "verify_stages_refuses_a_stale_history_stage",
        "verify_stages_refuses_a_stale_measurements_stage",
        "verify_stages_refuses_a_pin_mismatch",
        "canonical_write_guard_refuses_conf",
    ],
)
def test_each_fault_case_is_refused_as_designed(rehearsal, fragment):
    cases = {c["case"]: c for c in rehearsal[1]["cases"]}
    assert cases[fragment]["passed"] is True


def test_every_invalid_integrity_item_is_covered(rehearsal):
    names = {c["case"] for c in rehearsal[1]["cases"]}
    for item in rh.e2_decisions.INVALID_ITEMS:
        assert f"integrity_{item}_gives_no_disposition" in names


def test_a_wrong_intended_branch_fails_the_receipt(tmp_path, structure, calibration):
    spec = make_spec(
        tmp_path, structure, calibration, intended={"S_int": True, "S_add": False}
    )
    receipt = rh.rehearse(spec)
    assert receipt["run"]["branch_matches_intended"] is False
    assert receipt["ok"] is False
    assert receipt["all_cases_passed"] is True


def test_receipt_bytes_are_deterministic(tmp_path, structure, calibration, rehearsal):
    spec = make_spec(tmp_path, structure, calibration)
    rh.rehearse(spec)
    first = (spec.work_dir / "rehearsal" / "receipt.json").read_bytes()
    reference = (rehearsal[0].work_dir / "rehearsal" / "receipt.json").read_bytes()
    assert first == reference


def test_command_line_parser_accepts_the_rehearse_command():
    args = rh.build_parser().parse_args(
        ["--lab-root", "L", "--work-dir", "W", "rehearse", "--intended-s-int", "true"]
    )
    assert (args.command, args.intended_s_int, args.intended_s_add) == (
        "rehearse",
        True,
        False,
    )
