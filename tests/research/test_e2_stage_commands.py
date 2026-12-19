"""E2 `history`, `derangements` and `fold-2022` commands on a tiny synthetic world."""

from __future__ import annotations

import importlib.util
import io
import json
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_layer as layer
from cks_picks_cfb.ratings_lab import e2_measurements as e2m
from cks_picks_cfb.ratings_lab import e2_placebo as placebo
from scripts.research import e2_feasibility as e2
from scripts.research import e2_history as hist

_COMMANDS = Path(__file__).with_name("test_e2_commands.py")
_spec = importlib.util.spec_from_file_location("toy_commands", _COMMANDS)
cmds = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cmds)

SEASONS = (2015, 2016, 2017, 2018, 2019, 2021, 2022)
TOY_HEADLINE_ROWS = 2 * 8 * 9  # 8 games a week, 9 weeks, 2 rows each (season 2022)


PREFLIGHT = {
    **cmds.FAKE_PREFLIGHT,
    "verify_history_receipt": {"receipt_sha256": "2" * 64},
}


def apply_toy_parameters(mp: pytest.MonkeyPatch) -> None:
    mp.setattr(e2, "preflight", lambda env: PREFLIGHT)
    mp.setattr(e2, "BUILD_MINIMUMS", cmds.SMALL)
    mp.setattr(e2, "SEASONS_ALL", SEASONS)
    mp.setattr(e2, "SEASONS_HEADLINE", (2022,))
    mp.setattr(e2, "HEADLINE_ROW_COUNT", TOY_HEADLINE_ROWS)
    mp.setattr(e2m, "COVERAGE_FLOOR_POOLED", 0.0)
    mp.setattr(e2m, "COVERAGE_FLOOR_BAND", 0.0)


@pytest.fixture(autouse=True)
def toy_parameters(monkeypatch):
    apply_toy_parameters(monkeypatch)


@pytest.fixture(scope="module")
def world():
    return cmds.toy.make_world(seasons=SEASONS)


def make_env(world, store: dict | None = None, points=None) -> e2.Environment:
    env = cmds.make_env(world)
    games = world[1]
    targets = games.loc[
        games.season.isin(e2.SEASONS_TARGET_ALLOWED),
        ["season", "game_id", "home_points", "away_points"],
    ].reset_index(drop=True)
    if points is not None:
        targets = points(targets)
    if store:
        env.storage.output._inner.data.update(store)
    return replace(env, target_loader=lambda root: targets)


@pytest.fixture(scope="module")
def measured(world):
    """The published toy measurements stage and a copy of the store that holds it."""
    with pytest.MonkeyPatch.context() as mp:
        apply_toy_parameters(mp)
        env = make_env(world)
        result = e2.run_measurements(env, seasons=SEASONS)
        assert result["status"] == "ok"
        return result, dict(env.storage.output._inner.data)


def run_derangements(world, measured, **options):
    result, store = measured
    env = make_env(world, store)
    out = e2.run_derangements(
        env,
        measurements_key=result["stage_key"],
        measurements_sha256=result["stage_sha256"],
        **options,
    )
    return env, out


@pytest.fixture(scope="module")
def derangements(world, measured):
    with pytest.MonkeyPatch.context() as mp:
        apply_toy_parameters(mp)
        env, out = run_derangements(world, measured)
        assert out["status"] == "ok", out["first_failure"]
        return out, dict(env.storage.output._inner.data)


def run_fold(world, measured, derangements, *, points=None, **options):
    result, _ = measured
    stage, store = derangements
    env = make_env(world, store, points)
    out = e2.run_fold_2022(
        env,
        measurements_key=result["stage_key"],
        measurements_sha256=result["stage_sha256"],
        derangements_key=stage["stage_key"],
        derangements_sha256=stage["stage_sha256"],
        **options,
    )
    return env, out


# ------------------------------------------------------------------ derangements
def test_derangements_stage_holds_allowlisted_children_for_all_forty_variants(
    world, measured, derangements
):
    stage, store = derangements
    env = make_env(world, store)

    kept = cmds.children(env, stage)

    assert set(kept) <= e2.ALLOWLIST_A["derangements"] | e2.ALLOWLIST_C
    assert e2.ALLOWLIST_A["derangements"] <= set(kept)
    maps = pd.read_parquet(io.BytesIO(kept["donor_maps.parquet"]))
    assert maps.groupby("arm")["m"].nunique().to_dict() == {
        "add_plc": 20,
        "int_plc": 20,
    }
    assert set(maps.columns).isdisjoint(e2.OUTCOME_COLUMNS)
    validity = json.loads(kept["derangement_validity.json"])
    assert all(v["summary"]["all_valid"] for v in validity.values())
    assert set(validity["int_plc"]["by_m"][0]["week_merged_share"]) == {
        "training",
        "headline",
    }
    e2.assert_e2_guard(json.loads(kept["derangement_diagnostics.json"]))


def test_derangements_keep_every_non_deranged_input_bitwise_equal(
    world, measured, derangements
):
    stage, store = derangements
    kept = cmds.children(make_env(world, store), stage)

    receipt = json.loads(kept["kept_inputs_receipt.json"])

    assert receipt["all_bitwise_equal"] is True
    assert len(receipt["variants"]) == 40
    assert "not computed" in receipt["amendment16_record"]
    assert all(
        sum(v["values_changed"].values()) > 0 for v in receipt["variants"].values()
    )


def test_derangements_never_assign_a_team_or_its_true_opponent(
    world, measured, derangements
):
    stage, store = derangements
    kept = cmds.children(make_env(world, store), stage)
    maps = pd.read_parquet(io.BytesIO(kept["donor_maps.parquet"]))

    assert not (maps["donor_defense"] == maps["team"]).any()
    assert not (maps["donor_defense"] == maps["opponent"]).any()
    offense = maps.loc[maps["arm"] == "add_plc"]
    assert not (offense["donor_offense"] == offense["team"]).any()


def test_derangements_publish_identical_stage_bytes_on_a_second_run(
    world, measured, derangements
):
    _, out = run_derangements(world, measured)

    assert out["stage_sha256"] == derangements[0]["stage_sha256"]


def test_an_invalid_derangement_publishes_a_stopped_stage_with_the_evidence(
    world, measured, monkeypatch
):
    monkeypatch.setattr(placebo, "WEEK_MERGED_ROW_CAP", -1.0)

    env, out = run_derangements(world, measured)

    assert out["status"] == "stopped"
    assert out["first_failure"] == "failed check: every_derangement_valid"
    assert cmds.metadata(env, out)["status"] == "stopped"
    kept = cmds.children(env, out)
    assert {"derangement_validity.json", "donor_maps.parquet"} <= set(kept)
    validity = json.loads(kept["derangement_validity.json"])
    assert not validity["int_plc"]["summary"]["all_valid"]


def test_derangements_dry_run_publishes_nothing_and_verifies_the_rerun(world, measured):
    env, out = run_derangements(world, measured, dry_run=True, verify_rerun=True)

    assert out["dry_run"] is True
    assert out["checks"]["deterministic_rerun"] is True
    assert "donor_maps.parquet" in out["children"]
    assert not [k for op, k in env.storage.output.log if op == "write"]


def test_derangements_refuse_an_upstream_stage_that_is_not_status_ok(
    world, monkeypatch
):
    monkeypatch.setattr(
        e2, "BUILD_MINIMUMS", {"min_team_seasons": 10**6, "min_pairs": 10}
    )
    env = make_env(world)
    upstream = e2.run_measurements(env, seasons=SEASONS)

    with pytest.raises(e2.PreflightError, match="not status ok"):
        e2.run_derangements(
            env,
            measurements_key=upstream["stage_key"],
            measurements_sha256=upstream["stage_sha256"],
        )


# ------------------------------------------------------------------ fold-2022
def test_fold_stage_predicts_only_headline_rows_with_no_outcome_column(
    world, measured, derangements
):
    env, out = run_fold(world, measured, derangements)

    assert out["status"] == "ok", out["first_failure"]
    kept = cmds.children(env, out)
    assert set(kept) <= e2.ALLOWLIST_A["fold-2022"] | e2.ALLOWLIST_C
    predictions = pd.read_parquet(io.BytesIO(kept["predictions.parquet"]))
    assert list(predictions.columns) == [
        "season",
        "week",
        "game_id",
        "team",
        "is_home",
        "blend",
        "add",
        "int",
        *[f"int_plc_{m:02d}" for m in range(1, 21)],
        *[f"add_plc_{m:02d}" for m in range(1, 21)],
    ]
    assert len(predictions) == TOY_HEADLINE_ROWS
    assert set(predictions["season"]) == {2022}
    assert (
        predictions.drop(columns=["season", "week", "game_id", "team", "is_home"])
        .notna()
        .all()
        .all()
    )
    e2.assert_no_colocation(predictions.columns)
    assert set(predictions.columns).isdisjoint(e2.OUTCOME_COLUMNS)
    assert predictions["blend"].isin([24.0, 21.0]).all()


def test_fold_receipts_report_zero_training_means_and_pass_the_guard(
    world, measured, derangements
):
    env, out = run_fold(world, measured, derangements)
    kept = cmds.children(env, out)

    parameters = json.loads(kept["fold_parameters.json"])

    assert out["checks"]["training_column_means_zero"] is True
    assert (
        max(
            f["training_column_mean_abs_max"]
            for f in [
                *parameters["arms"].values(),
                *parameters["placebo_fits"].values(),
            ]
        )
        <= layer.TRAINING_MEAN_TOLERANCE
    )
    assert len(parameters["placebo_fits"]) == 40
    assert parameters["training_seasons"] == [2018, 2019, 2021]
    assert {"fit_r2", "beta", "gamma", "training_sigma2"} <= set(
        parameters["arms"]["int"]
    )
    for name, data in kept.items():
        if name.endswith(".json"):
            e2.assert_e2_guard(json.loads(data))
    differences = json.loads(kept["prediction_differences.json"])
    assert set(differences) == {
        "int_minus_add",
        "add_minus_blend",
        "int_plc_minus_int",
        "add_plc_minus_add",
    }
    assert json.loads(kept["rho_diagnostic.json"])["pooled"]["n_games"] == 72


def test_fold_access_receipt_shows_no_outcome_files_and_pre_2022_targets(
    world, measured, derangements
):
    env, out = run_fold(world, measured, derangements)
    access = json.loads(cmds.children(env, out)["access.json"])

    assert access["prohibited_file_opened"] is False
    assert access["target_seasons_below_first_headline"] is True
    assert access["latest_target_season"] == 2021
    assert not {"outcomes.parquet", "pairs.parquet"} & set(
        access["storage_files_touched"]
    )


def test_fold_drops_training_rows_without_a_final_score_and_counts_them(
    world, measured, derangements
):
    def lose_scores(targets: pd.DataFrame) -> pd.DataFrame:
        first = targets.index[targets["season"] == 2019][0]
        return targets.assign(
            home_points=targets["home_points"].where(targets.index != first)
        )

    env, out = run_fold(world, measured, derangements, points=lose_scores)
    counts = json.loads(cmds.children(env, out)["row_counts.json"])

    assert out["status"] == "ok"
    season = counts["training_rows_by_season"]["2019"]
    assert season["missing_actual_points"] == 1
    assert season["used"] == season["fbs_vs_fbs_rows"] - 1
    assert counts["fbs_vs_fcs_games_by_season"] == {"2022": 0}


def test_fold_refuses_a_target_loader_that_returns_headline_seasons(
    world, measured, derangements
):
    def leak(targets: pd.DataFrame) -> pd.DataFrame:
        return pd.concat([targets, targets.assign(season=2022)], ignore_index=True)

    with pytest.raises(ValueError, match="no season >= 2022"):
        run_fold(world, measured, derangements, points=leak)


def test_zero_variance_training_column_publishes_a_stopped_stage(
    world, measured, derangements, monkeypatch
):
    def constant(*args, **kwargs):
        raise layer.ZeroVariance("PROE_O", 0.0)

    monkeypatch.setattr(layer, "fit_fold", constant)

    env, out = run_fold(world, measured, derangements)

    assert out["status"] == "stopped"
    assert out["failure"]["type"] == "ZeroVariance"
    assert out["checks"]["no_zero_variance_column"] is False
    kept = cmds.children(env, out)
    assert "predictions.parquet" not in kept and "row_counts.json" in kept
    assert cmds.metadata(env, out)["status"] == "stopped"


def test_fold_publishes_identical_stage_bytes_on_a_second_run(
    world, measured, derangements
):
    _, first = run_fold(world, measured, derangements)
    _, second = run_fold(world, measured, derangements)

    assert first["stage_sha256"] == second["stage_sha256"]


def test_fold_dry_run_publishes_nothing_and_verifies_the_rerun(
    world, measured, derangements
):
    env, out = run_fold(world, measured, derangements, dry_run=True, verify_rerun=True)

    assert out["dry_run"] is True
    assert out["checks"]["deterministic_rerun"] is True
    assert not [k for op, k in env.storage.output.log if op == "write"]


def test_fold_records_both_upstream_stages(world, measured, derangements):
    env, out = run_fold(world, measured, derangements)

    upstream = cmds.metadata(env, out)["upstream"]

    assert upstream["measurements"]["sha256"] == measured[0]["stage_sha256"]
    assert upstream["derangements"]["sha256"] == derangements[0]["stage_sha256"]


def test_fold_refuses_a_stopped_derangements_stage(world, measured, monkeypatch):
    monkeypatch.setattr(placebo, "WEEK_MERGED_ROW_CAP", -1.0)
    env, stopped = run_derangements(world, measured)

    with pytest.raises(e2.PreflightError, match="derangements stage is not status ok"):
        e2.run_fold_2022(
            env,
            measurements_key=measured[0]["stage_key"],
            measurements_sha256=measured[0]["stage_sha256"],
            derangements_key=stopped["stage_key"],
            derangements_sha256=stopped["stage_sha256"],
        )


# ------------------------------------------------------------------ history
class FakeHistory:
    """Part 1 stand-in: the real Part 1 needs the lab; Part 2 (leakage) runs for real."""

    def __init__(self, monkeypatch, *, raises=None):
        real_run, real_leakage = hist.run_history, hist.leakage_receipts
        monkeypatch.setattr(
            hist,
            "verify_earlier_folds",
            lambda inputs: {"passed": True, "max_season_seen_in_scored_frames": 2021},
        )
        monkeypatch.setattr(
            hist,
            "run_history",
            lambda env, **kw: real_run(env, load=self.load, **kw),
        )
        monkeypatch.setattr(
            hist,
            "leakage_receipts",
            lambda inputs: real_leakage(
                inputs, ((2018, 3),), expected_pass_seasons=(2018, 2021)
            ),
        )
        self.raises = raises

    def load(self, env):
        if self.raises:
            raise self.raises
        return object()


def run_history(world, measured, **options):
    result, store = measured
    env = make_env(world, store)
    out = e2.run_history(
        env,
        measurements_key=result["stage_key"],
        measurements_sha256=result["stage_sha256"],
        **options,
    )
    return env, out


def test_history_stage_runs_the_leakage_receipts_on_the_clean_rebuild(
    world, measured, monkeypatch
):
    FakeHistory(monkeypatch)

    env, out = run_history(world, measured)

    assert out["status"] == "ok", out["first_failure"]
    assert out["checks"]["clean_rebuild_matches_measurements_stage"] is True
    kept = cmds.children(env, out)
    assert set(kept) <= e2.ALLOWLIST_A["history"] | e2.ALLOWLIST_C
    assert {"history_reproduction.json", "leakage_receipts.json"} <= set(kept)
    leakage = json.loads(kept["leakage_receipts.json"])
    assert leakage["passed"] is True
    assert leakage["layer_fold_parameters"]["passed"] is True
    meta = cmds.metadata(env, out)
    assert meta["upstream"]["measurements"]["sha256"] == measured[0]["stage_sha256"]
    assert set(meta["upstream"]["verify_history"]) == {"key", "sha256"}
    for name, data in kept.items():
        if name.endswith(".json"):
            e2.assert_e2_guard(json.loads(data))


def test_history_out_of_fold_provenance_failure_publishes_a_stopped_stage(
    world, measured, monkeypatch
):
    FakeHistory(monkeypatch, raises=hist.OutOfFoldError("fitted on its own season"))

    env, out = run_history(world, measured)

    assert out["status"] == "stopped"
    assert out["failure"]["type"] == "OutOfFoldError"
    kept = cmds.children(env, out)
    assert "row_counts.json" in kept and "history_reproduction.json" not in kept


def test_history_failed_reproduction_gate_stops_the_stage(world, measured, monkeypatch):
    FakeHistory(monkeypatch)
    monkeypatch.setattr(
        hist,
        "verify_earlier_folds",
        lambda inputs: {"passed": False, "max_season_seen_in_scored_frames": 2021},
    )

    _, out = run_history(world, measured)

    assert out["status"] == "stopped"
    assert out["first_failure"] == "failed check: earlier_folds_reproduce"


def test_history_dry_run_publishes_nothing(world, measured, monkeypatch):
    FakeHistory(monkeypatch)

    env, out = run_history(world, measured, dry_run=True)

    assert out["dry_run"] is True and out["status"] == "ok"
    assert not [k for op, k in env.storage.output.log if op == "write"]


# ------------------------------------------------------------------ command line
@pytest.mark.parametrize("command", ["history", "derangements", "fold-2022"])
def test_command_line_parses_the_upstream_stage_arguments(command):
    extra = (
        ["--derangements-key", "k", "--derangements-sha256", "s"]
        if command == "fold-2022"
        else []
    )

    args = e2.build_parser().parse_args(
        [command, "--measurements-key", "a", "--measurements-sha256", "b", *extra]
    )

    assert (args.measurements_key, args.measurements_sha256) == ("a", "b")
    assert args.dry_run is False and args.verify_rerun is False
    assert e2.HANDLERS[command].__name__ != "handler"


def test_donor_map_round_trip_preserves_every_assignment(world, measured):
    result, store = measured
    env = make_env(world, store)
    pin = e2._verified_stage(
        env.reader(),
        result["stage_key"],
        result["stage_sha256"],
        e2.MEASUREMENT_FRAMES,
        "measurements",
    )
    _, x, rows = e2.load_measurement_frames(env.reader(), pin)
    maps = placebo.derange_all(e2.placebo_structure(rows, x))

    rebuilt = e2.donor_maps_from_frame(e2.donor_map_frame(maps))

    for arm in maps:
        for original, back in zip(maps[arm], rebuilt[arm], strict=True):
            keyed = original.table.sort_values(e2.ROW_KEY).reset_index(drop=True)
            assert (
                back.table.sort_values(e2.ROW_KEY)
                .reset_index(drop=True)["donor_defense"]
                .equals(keyed["donor_defense"])
            )
            assert back.side == original.side and back.valid == original.valid
