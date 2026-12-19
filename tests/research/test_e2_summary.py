"""E2 `summary` command: acceptance matrix, currency, exposure and guard on toy stages."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_measurements as e2m
from cks_picks_cfb.ratings_lab.artifacts import (
    ReadOnlySource,
    ResearchStorage,
    canonical_json,
)
from scripts.research import e2_feasibility as e2
from scripts.research import e2_summary as summary

_COMMANDS = Path(__file__).with_name("test_e2_commands.py")
_spec = importlib.util.spec_from_file_location("toy_commands", _COMMANDS)
cmds = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cmds)

PREFLIGHT = cmds.FAKE_PREFLIGHT
SEASONS_ALL = (2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)
BANDS = ("0-1", "2-3", "4-5", "6-7", "8+")
QUANTILES = ("p01", "p05", "p25", "p50", "p75", "p95", "p99")
PLACEBOS = [f"{f}_{m:02d}" for f in ("add_plc", "int_plc") for m in range(1, 21)]
ZERO = {"passed": True}


# ------------------------------------------------------------------ toy documents
def ratio(p: float) -> dict:
    return {"k": 1, "n": 2, "p": p, "wilson95": [0.1, 0.9]}


def scenario(i: int) -> dict:
    null = i < 24
    gain = {"mean": 0.1, "se": 0.01, "ci95": [0.0, 0.2], "n": 5}
    oracle = {
        "bias": gain,
        "coverage_of_expected_gain": ratio(0.95),
        "f0_approximation": {"approx_minus_theta": gain, "ratio_of_means": 1.0},
    }
    return {
        "scenario": f"s{i}",
        "datasets": 5,
        "interaction": 0 if null else 1.5,
        "additive": 0.0,
        "P_S_int": ratio(0.01),
        "P_S_add": ratio(0.01),
        "P_U": ratio(0.5),
        "FWER_joint_null": ratio(0.01),
        "block_interval_false_positive_H_int": ratio(0.01),
        "H_int": {"P_L_gt_delta": ratio(0.5)},
        "oracle": {"H_int": oracle},
    }


def quantile_record(rms: float = 0.5) -> dict:
    return {"n": 4, "rms": rms, "quantiles": dict.fromkeys(QUANTILES, 0.1)}


def difference_family() -> dict:
    return {
        "pooled": quantile_record(),
        "by_season": {str(s): quantile_record() for s in (2022, 2023)},
    }


def fit_record(arm: str) -> dict:
    return {
        "arm": arm,
        "input_names": list(e2m.INPUTS),
        "input_sds": [0.1] * 5,
        "beta": [0.1] * 5,
        "gamma": [] if arm == "add" else [0.1] * 3,
        "fit_r2": 0.01,
        "training_sigma2": 100.0,
        "training_target_sd": 10.0,
        "training_column_means": [1e-16] * 8,
        "training_column_mean_abs_max": 1e-16,
    }


def variant() -> dict:
    role = {
        "mean_abs_games_played_diff": 0.2,
        "exact_band_match_share": 0.9,
        "ks_distance_by_season": {"2022": {"V_D": 0.01}},
    }
    return {
        "week_merged_share_headline": 0.01,
        "week_merged_share_training": 0.01,
        "week_merged_share": 0.01,
        "band_merged_share": 0.2,
        "marginal_exact_row_share": 0.99,
        "n_rows_without_donor": 0,
        "roles": {"defense": role},
    }


def construction() -> list[dict]:
    return [
        {
            "season": s,
            "input": c,
            "branch": "standard",
            "r_s": 0.5,
            "m_bar_s": 100.0,
            "k_s": 100.0,
            "n_team_seasons": 300,
            "n_pairs": 200,
            "lambda_coef": 0.5,
        }
        for s in summary.MODELED_SEASONS
        for c in e2m.COMPONENTS
    ]


def cover_rows() -> list[dict]:
    rows = []
    for name in e2m.INPUTS:
        for scope in ("pooled", *BANDS):
            floor = {"pooled": 0.7, "0-1": None}.get(scope, 0.5)
            rows.append(
                {
                    "input": name,
                    "scope": scope,
                    "floor": floor,
                    "covered_share": 0.0 if scope == "0-1" else 0.9,
                    "meets_floor": True,
                }
            )
    return rows


def real_access() -> dict:
    return {
        "prohibited_file_opened": False,
        "storage_files_touched": ["000001.json"],
        "latest_target_season": None,
        "target_seasons_below_first_headline": True,
    }


def ok_summary(**checks) -> dict:
    return {"status": "ok", "first_failure": None, "failure": None, "checks": checks}


def toy_documents() -> dict[str, dict[str, object]]:
    seasons = {
        str(s): {
            "ambiguous_share": 0.001,
            "garbage_agreement_share": 1.0,
            "sack_dropback_share": 1.0,
            "kneel_share": 0.0,
            "spike_share": 0.0,
            "scramble_text_share": 0.0,
            "n_plays": 10,
            "n_eligible": 9,
            "n_sacks": 2,
        }
        for s in SEASONS_ALL
    }
    flag = {s: True for s in map(str, SEASONS_ALL)}
    cons = {"construction": construction(), "reconstruction": {}}
    docs: dict[str, dict[str, object]] = {
        "measurements": {
            "summary": ok_summary(deterministic_rerun=True),
            "access": real_access(),
            "play_checks": {
                "ambiguous_pooled_ok": True,
                "ambiguous_pooled_share": 0.001,
                "ambiguous_season_ok": flag,
                "garbage_agreement_ok": flag,
                "sack_dropback_ok": flag,
            },
            "play_shares": {"seasons": seasons},
            "expected_pass": {
                "models": [
                    {
                        "season": s,
                        "converged": True,
                        "n_iter": 50,
                        "train_seasons": [2015],
                        "n_train": 9,
                        "intercept": 0.1,
                        "calibration_offset": 0.0,
                    }
                    for s in SEASONS_ALL[1:]
                ]
            },
            "covered_share": {
                "floors": {"band": 0.5, "pooled": 0.7},
                "headline_seasons": [2022],
                "headline": cover_rows(),
                "training_by_season": {"2018": cover_rows()},
            },
            "construction_reliability": cons,
        },
        "reliability": {
            "summary": ok_summary(),
            "access": real_access(),
            "acceptance_reliability": {
                "inputs": {
                    name: {
                        "correlation": 0.4,
                        "reliability_lower": 0.3,
                        "reliability_upper": 0.5,
                        "n_team_seasons": 500,
                        "status": "ok",
                        "stop": False,
                    }
                    for name in e2m.INPUTS
                }
            },
            "construction_reliability": copy.deepcopy(cons),
        },
        "derangements": {
            "summary": ok_summary(deterministic_rerun=True),
            "access": real_access(),
            "derangement_validity": {
                f: {"summary": {"all_valid": True, "n_variants": 20, "n_invalid": 0}}
                for f in ("int_plc", "add_plc")
            },
            "derangement_diagnostics": {
                "non_identical_team_weeks": [],
                "variants": {f: [variant()] * 20 for f in ("int_plc", "add_plc")},
            },
            "kept_inputs_receipt": {"all_bitwise_equal": True},
        },
        "fold-2022": {
            "summary": ok_summary(
                deterministic_rerun=True,
                no_zero_variance_column=True,
                training_column_means_zero=True,
            ),
            "access": real_access(),
            "row_counts": {"prediction_rows_by_season": {"2022": 4}},
            "fold_parameters": {
                "n_training_rows": 9,
                "training_seasons": [2018],
                "arms": {"add": fit_record("add"), "int": fit_record("int")},
                "placebo_fits": {n: fit_record("add") for n in PLACEBOS},
            },
            "prediction_differences": {
                "int_minus_add": difference_family(),
                "add_minus_blend": difference_family(),
                "int_plc_minus_int": {n: difference_family() for n in PLACEBOS},
                "add_plc_minus_add": {n: difference_family() for n in PLACEBOS},
            },
            "rho_diagnostic": {
                "pooled": {"n_games": 4, "rho": 0.0},
                "by_season": {"2022": {"n_games": 2, "rho": 0.0}},
            },
            "mean_contribution": {
                "add": {"total": 0.0},
                "int": {"total": 0.0},
                "placebo_fits": {n: {"total": 0.0} for n in PLACEBOS},
            },
        },
        "history": {
            "summary": ok_summary(),
            "access": real_access(),
            "history_reproduction": {
                "forecast_comparison": {
                    "passed": True,
                    "n_rows": 6,
                    "by_season": {
                        str(s): {
                            "n_rows": 2,
                            "columns": {"blend": {"max_abs_difference": 1e-14}},
                        }
                        for s in (2018, 2019, 2021)
                    },
                },
                "out_of_fold": {"passed": True, "rows_trained_on_later_seasons": 0},
                "r0_replay": {"passed": True},
            },
            "leakage_receipts": {
                "passed": True,
                "exclusion_2020": {"passed": True, "profiles_unchanged": True},
                "profile_poison": {"2018-week-8": {"passed": True}},
            },
        },
        "synthetic-benchmark": {
            "no_real_outcome_receipt": {"real_outcome_file_opened": False},
            "runtime": {"children_cpu_seconds": 10.0},
        },
        "synthetic-declaration": {"declaration": declaration()},
        "synthetic-study": {
            "declaration": declaration(),
            "runtime": {"children_cpu_seconds": 3600.0, "worker_cpu_hours": 0.9},
            "scenario_summary": [scenario(i) for i in range(48)],
            "no_real_outcome_receipt": {"real_outcome_file_opened": False},
        },
        "synthetic-reproduce": {
            "scenario_summary": [{"all_identical": True, "comparisons": 40}],
            "runtime": {"children_cpu_seconds": 5.0},
            "no_real_outcome_receipt": {"real_outcome_file_opened": False},
        },
        "synthetic-summary": {
            "summary": {
                "scenarios": 48,
                "datasets": 240,
                "resources": {"worker_cpu_hours": 0.9},
                "reproducibility": {"all_identical": True},
                "laplace_power": "available",
            },
            "scenario_summary": [scenario(i) for i in range(48)],
            "no_real_outcome_receipt": {"real_outcome_file_opened": False},
        },
    }
    return docs


def declaration() -> dict:
    return {
        "executed": [{"scenario": f"s{i}", "datasets": 5} for i in range(48)],
        "omitted_optional": [],
        "rule": {"budget_cpu_seconds": 48 * 3600.0},
    }


# ------------------------------------------------------------------ toy world
def make_env() -> e2.Environment:
    storage = ResearchStorage(
        source=ReadOnlySource(cmds.MemoryStore("mem:src")),
        output=e2.RecordingStore(cmds.MemoryStore("mem:out")),
    )
    return e2.Environment(
        storage=storage,
        lab_root=Path("."),
        commit=lambda: cmds.COMMIT,
        git_show=lambda spec: b"",
        read_repo_file=lambda path: b"",
        protocol_id=lambda: "p",
        schedule_loader=lambda root, reader: pd.DataFrame(),
        target_loader=lambda root: pd.DataFrame(),
        forecast_loader=lambda reader: pd.DataFrame(),
        play_loader=lambda root, season: (pd.DataFrame(), {}),
    )


def stage_metadata(kind: str, modules: dict | None = None) -> dict:
    meta = {
        "commit": cmds.COMMIT,
        "contract": PREFLIGHT["contract"],
        "review_pin": PREFLIGHT["review_pin"],
        "clarifications": PREFLIGHT["clarifications"],
        "module_sha256": modules or e2.module_hashes(e2.DEPENDENCY_MODULES),
        "upstream": {},
    }
    if kind.startswith("synthetic"):
        return {**meta, "synthetic": True}
    return {**meta, "status": "ok"}


def publish_toy(env, docs, overrides=None, modules=None) -> dict:
    """Publish each toy stage with its JSON children; returns the stages-file map."""
    stages = {}
    for kind, children in docs.items():
        identity = f"toy-{kind}-{cmds.COMMIT[:12]}"
        written = [
            env.storage.write(
                key=f"{e2.RUNS}/{identity}/{name}.json",
                data=canonical_json((overrides or {}).get((kind, name), value)),
            )
            for name, value in children.items()
        ]
        ref = env.storage.publish_stage(
            stage="toy",
            identity=identity,
            children=written,
            metadata=stage_metadata(kind, modules),
        )
        stages[kind] = {"key": ref.key, "sha256": ref.sha256}
    return stages


@pytest.fixture(autouse=True)
def fake_preflight(monkeypatch):
    monkeypatch.setattr(e2, "preflight", lambda env: PREFLIGHT)


def run(docs=None, *, modules=None, **options) -> tuple[dict, e2.Environment]:
    env = make_env()
    stages = publish_toy(env, docs or toy_documents(), modules=modules)
    return summary.run_summary(env, stages=stages, **options), env


def item(result: dict, number: int) -> dict:
    return next(m for m in result["matrix"] if m["item"] == number)


def mutate(path: tuple, value) -> dict:
    docs = toy_documents()
    target = docs
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return docs


# ------------------------------------------------------------------ acceptance matrix
def test_all_items_pass_and_the_summary_stage_is_published_under_its_identity():
    result, env = run()

    assert result["status"] == "ok"
    assert result["failed_items"] == []
    assert (
        result["stage_key"].split("/")[-2]
        == f"e2-feasibility-summary-{cmds.COMMIT[:12]}"
    )
    _, payload = env.reader().manifest(result["stage_key"], result["stage_sha256"])
    names = {c["key"].rsplit("/", 1)[-1] for c in payload["children"]}
    assert {
        "acceptance_matrix.json",
        "stage_index.json",
        "currency.json",
        "exposure.json",
    } <= names
    assert names <= summary.SUMMARY_ALLOWLIST


def test_dry_run_publishes_nothing_but_writes_the_markdown_tables(tmp_path):
    env = make_env()
    stages = publish_toy(env, toy_documents())
    before = set(env.storage.output._inner.data)

    result = summary.run_summary(
        env, stages=stages, dry_run=True, markdown=str(tmp_path / "t.md")
    )

    assert result["published"] is False
    assert set(env.storage.output._inner.data) == before
    text = (tmp_path / "t.md").read_text()
    assert "Acceptance matrix (status: ok)" in text
    assert "2022-fold diagnostics" in text


def test_ambiguous_share_above_the_season_cap_fails_item_three_and_stops():
    docs = toy_documents()
    docs["measurements"]["play_shares"]["seasons"]["2019"]["ambiguous_share"] = 0.031

    result, _ = run(docs)

    assert item(result, 3)["passed"] is False
    assert result["failed_items"] == [3]
    assert result["status"] == "stopped"
    assert result["first_failure"] == "acceptance_items_all_pass"


@pytest.mark.parametrize(
    ("number", "path", "value"),
    [
        (
            8,
            ("reliability", "acceptance_reliability", "inputs"),
            {
                n: {
                    "correlation": 0.0,
                    "reliability_lower": -0.01 if n == "V_D" else 0.3,
                    "reliability_upper": 0.5,
                    "n_team_seasons": 500,
                    "status": "ok",
                    "stop": False,
                }
                for n in e2m.INPUTS
            },
        ),
        (
            10,
            ("history", "history_reproduction", "out_of_fold"),
            {"passed": True, "rows_trained_on_later_seasons": 3},
        ),
        (
            12,
            ("derangements", "kept_inputs_receipt"),
            {"all_bitwise_equal": False},
        ),
        (
            14,
            ("synthetic-reproduce", "scenario_summary"),
            [{"all_identical": False, "comparisons": 40}],
        ),
    ],
)
def test_failed_acceptance_item_is_reported_with_its_value(number, path, value):
    result, _ = run(mutate(path, value))

    assert item(result, number)["passed"] is False
    assert number in result["failed_items"]
    assert item(result, number)["threshold"]


def test_construction_pairs_below_the_minimum_fail_item_eight():
    docs = toy_documents()
    for stage in ("measurements", "reliability"):
        docs[stage]["construction_reliability"]["construction"][3]["n_pairs"] = 99

    result, _ = run(docs)

    assert item(result, 8)["passed"] is False
    assert item(result, 8)["value"]["construction"]["min_pairs"][0] == 99


def test_a_training_mean_above_tolerance_fails_item_thirteen():
    docs = toy_documents()
    docs["fold-2022"]["fold_parameters"]["placebo_fits"]["int_plc_07"][
        "training_column_means"
    ][2] = 1e-11

    result, _ = run(docs)

    assert item(result, 13)["passed"] is False


def test_a_single_leakage_assertion_false_fails_item_eleven():
    docs = toy_documents()
    docs["history"]["leakage_receipts"]["exclusion_2020"]["profiles_unchanged"] = False

    result, _ = run(docs)

    assert item(result, 11)["passed"] is False
    assert item(result, 11)["value"]["false"] == ["profiles_unchanged"]


def test_stage_without_a_rerun_check_fails_item_two():
    docs = toy_documents()
    docs["derangements"]["summary"]["checks"] = {}

    result, _ = run(docs)

    assert item(result, 2)["passed"] is False
    assert "reliability" in item(result, 2)["value"]["single_run"]


def test_a_stopped_stage_summary_fails_the_receipt_item():
    docs = toy_documents()
    docs["history"]["summary"]["status"] = "stopped"

    result, _ = run(docs)

    assert item(result, 1)["passed"] is False


def test_ledger_count_other_than_twelve_fails_item_fifteen(monkeypatch):
    monkeypatch.setattr(e2, "preflight", lambda env: {**PREFLIGHT, "ledger_count": 11})

    result, _ = run()

    assert item(result, 15)["passed"] is False


def test_stages_file_missing_a_stage_is_refused():
    env = make_env()
    stages = publish_toy(env, toy_documents())
    del stages["history"]

    with pytest.raises(summary.SummaryError):
        summary.run_summary(env, stages=stages)


# ------------------------------------------------------------------ currency
def test_recorded_module_hash_that_differs_flags_the_stage_stale():
    modules = e2.module_hashes(e2.DEPENDENCY_MODULES)
    modules[e2.THIS_MODULE] = "0" * 64

    result, _ = run(modules=modules)

    assert result["currency"]["stages"]["measurements"]["stale"] is True
    assert (
        e2.THIS_MODULE
        in result["currency"]["stages"]["measurements"]["changed_modules"]
    )
    assert "fold-2022" in result["currency"]["reverify"]
    assert result["status"] == "stopped"
    assert result["first_failure"] == "stages_current"


def test_current_module_hashes_leave_every_stage_current():
    result, _ = run()

    assert result["currency"]["reverify"] == []


# ------------------------------------------------------------------ exposure and guard
def test_a_stage_that_opened_an_outcome_file_stops_the_summary():
    docs = toy_documents()
    docs["fold-2022"]["access"]["storage_files_touched"] = ["outcomes.parquet"]

    result, _ = run(docs)

    assert result["status"] == "stopped"
    assert result["checks"]["no_outcome_exposure"] is False


def test_a_target_season_from_2022_stops_the_summary():
    docs = toy_documents()
    docs["measurements"]["access"]["latest_target_season"] = 2022

    result, _ = run(docs)

    assert result["checks"]["no_outcome_exposure"] is False


def test_no_outcome_or_pair_file_is_requested_or_stored():
    result, env = run()

    names = {key.rsplit("/", 1)[-1] for _, key in env.storage.output.log}
    assert not e2.PROHIBITED_CHILDREN & names
    assert result["checks"]["no_outcome_exposure"] is True


def test_reader_refuses_outcome_children_before_any_storage_call():
    env = make_env()
    reader = env.reader()
    pin = e2.StagePin(
        "ratings-lab/v1/runs/x/x.json", "0" * 64, frozenset({"outcomes.parquet"})
    )

    with pytest.raises(e2.StageAccessError):
        reader.child(pin, "outcomes.parquet")

    assert env.storage.output.log == []


def test_only_declared_children_are_read_from_each_stage():
    env = make_env()
    stages = publish_toy(env, toy_documents())
    reader = env.reader()

    summary.read_stages(reader, stages)

    read = {name for _, name in reader.requests}
    assert read <= set().union(*summary.READ_CHILDREN.values())


def test_guard_violation_in_a_real_stage_child_is_reported_and_fails_item_one():
    docs = toy_documents()
    docs["history"]["leakage_receipts"]["interval_gain"] = {"x": 1}

    result, _ = run(docs)

    assert item(result, 1)["passed"] is False


def test_publish_refuses_a_child_name_off_the_summary_allowlist():
    env = make_env()

    with pytest.raises(e2.ExportRefusedError):
        summary.publish_summary(env, cmds.COMMIT, {"profiles.parquet": {"a": 1}}, {})


def test_publish_applies_the_metric_key_guard_to_every_child():
    env = make_env()

    with pytest.raises(ValueError, match="forbidden"):
        summary.publish_summary(
            env, cmds.COMMIT, {"acceptance_matrix.json": {"coverage": 1}}, {}
        )
    with pytest.raises(ValueError, match="forbidden"):
        summary.publish_summary(
            env, cmds.COMMIT, {"exposure.json": {"residual_x": 1}}, {}
        )


def test_stage_provenance_flags_a_missing_clarification_block():
    env = make_env()
    docs = toy_documents()
    stages = publish_toy(env, docs)
    _, manifest = env.reader().manifest(
        **{
            "key": stages["measurements"]["key"],
            "pinned_sha256": stages["measurements"]["sha256"],
        }
    )
    manifest = json.loads(json.dumps(manifest))
    manifest["metadata"]["clarifications"] = {}

    record = summary.stage_provenance(
        "measurements", stages["measurements"]["key"], manifest, stages, PREFLIGHT
    )

    assert record["passed"] is False
    assert record["checks"]["clarification_block"] is False
