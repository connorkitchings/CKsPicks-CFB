"""Phase F frozen fits, machinery receipt and synthetic rehearsal (behavior tests)."""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger, multiple_comparisons
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_rehearsal as rehearsal

WEEKS = rehearsal.SYNTHETIC_WEEKS


@pytest.fixture(scope="module")
def sources():
    return rehearsal.synthetic_fit_sources()


@pytest.fixture
def lab(tmp_path):
    storage = rehearsal.temporary_storage(tmp_path)
    rehearsal.seed_ledger(storage)
    return storage


@pytest.fixture
def world(tmp_path):
    return rehearsal.build_world(tmp_path)


def run(w, text=machinery.AUTHORIZATION_TEXT, *, env=None, games=None, decl=None):
    return machinery.score(
        env or w["env"],
        decl or w["declaration"],
        w["spec"],
        w["team"],
        w["games"] if games is None else games,
        text=text,
    )


def looks(w):
    return len(ledger.read_all(w["env"].storage, rehearsal.PROTOCOL_ID))


def marker_written(w):
    key = f"{machinery.PHASE_F_ROOT}/{machinery.run_id(w['declaration'])}/started.json"
    return machinery._exists(w["env"].storage, key)


def outcomes_of(w):
    return rehearsal.synthetic_outcomes(w["rows"])


# ------------------------------------------------------------------ frozen fits
def test_fit_hashes_reproduce_across_two_runs(sources, tmp_path):
    first = fits.compute_fits(sources)
    second = fits.compute_fits(sources)
    assert {k: v for k, v in first.items()} == {k: v for k, v in second.items()}
    storage = rehearsal.temporary_storage(tmp_path)
    fits.freeze(sources, storage)
    assert fits.verify(sources, storage)["reproduced"] is True


def test_freeze_refuses_to_overwrite(sources, lab):
    fits.freeze(sources, lab)
    with pytest.raises(fits.OverwriteRefusedError):
        fits.freeze(sources, lab)


def test_verify_detects_a_changed_fit(sources, lab):
    fits.freeze(sources, lab)
    changed = rehearsal.synthetic_fit_sources(seed=1)
    with pytest.raises(fits.FrozenFitError):
        fits.verify(changed, lab)


def test_tampered_fit_file_is_rejected_on_load(sources, lab):
    prefix = fits.freeze(sources, lab)["prefix"]
    path = Path(lab.output.root) / prefix / "b_scale.json"
    path.write_bytes(path.read_bytes().replace(b"b0", b"b9"))
    with pytest.raises(fits.FrozenFitError):
        fits.load_frozen(lab, prefix)


def test_a_2026_row_cannot_enter_any_fit(sources):
    structure = sources.structure()
    season = structure.arrays["season"].copy()
    season[-1] = 2026
    with pytest.raises(fits.FrozenFitError):
        fits.fit_stack_layer(
            season,
            structure.arrays["inputs"],
            structure.arrays["blend"],
            sources.outcome_vector(structure),
        )
    evidence = sources.evidence().copy()
    evidence.loc[evidence.index[-1], "season"] = 2026
    with pytest.raises(fits.FrozenFitError):
        fits.fit_b(evidence)
    rows = sources.f3a_rows().copy()
    rows.loc[rows.index[-1], "season"] = 2026
    with pytest.raises(fits.FrozenFitError):
        fits.fit_f3a(rows)


def test_a_failed_anchor_writes_nothing(sources, lab):
    bad = sources.__class__(
        **{**sources.__dict__, "anchors": lambda _: {"stack": {"passed": False}}}
    )
    with pytest.raises(fits.AnchorFailureError):
        fits.freeze(bad, lab)
    with pytest.raises(FileNotFoundError):
        lab.output.read(
            f"{fits.fits_prefix(rehearsal.REHEARSAL_COMMIT)}/{fits.MANIFEST}"
        )


# ------------------------------------------------------------------ machinery
def test_forecast_is_outcome_blind_and_respects_identities(world):
    team, games = world["team"], world["games"]
    assert not {"home_points", "away_points", "points", "truth"} & (
        set(team.columns) | set(games.columns)
    )
    home = team.loc[team.is_home].reset_index(drop=True)
    away = team.loc[~team.is_home].reset_index(drop=True)
    assert np.allclose(games.stack_margin, home["stack"] - away["stack"])
    assert np.allclose(games.stack_total, home["stack"] + away["stack"])


def test_forecast_rejects_outcome_columns_and_unverified_weeks(world):
    spec, frozen = world["spec"], world["frozen"]
    rows = rehearsal.synthetic_team_rows(WEEKS).drop(columns="truth")
    with pytest.raises(machinery.PhaseFError):
        machinery.forecast(spec, frozen, rows.assign(home_points=1.0))
    other = machinery.PhaseFSpec(verified_weeks=WEEKS[:-1], early_week_max=None)
    with pytest.raises(machinery.PhaseFError):
        machinery.forecast(other, frozen, rows)
    nan_rows = rows.copy()
    nan_rows.loc[0, "p_a"] = np.nan
    with pytest.raises(machinery.PhaseFError):
        machinery.forecast(rehearsal.synthetic_spec(), frozen, nan_rows)


def test_verified_weeks_are_an_input_not_a_constant(world):
    subset = (8, 9, 10)
    spec = rehearsal.synthetic_spec(subset)
    rows = rehearsal.synthetic_team_rows(subset).drop(columns="truth")
    _, games = machinery.forecast(spec, world["frozen"], rows)
    assert set(games.week) == set(subset)


def test_synthetic_rehearsal_passes_end_to_end(world):
    result = run(world)
    confirmation = result["result"]["scientific_confirmation"]
    assert result["look_count"] == machinery.EXPECTED_LOOK
    assert result["outcome"] == confirmation["label"]
    # the planted truth equals the blend, so the blend must beat the noisy V5
    assert confirmation["candidate_passes"]["blend"] == {"margin": True, "total": True}
    assert (
        machinery.verify_receipt(world["env"], world["declaration"])["outcome"]
        == result["outcome"]
    )
    eligibility = result["result"]["adoption_eligibility"]
    assert eligibility["control"] == "blend_pa_v5"
    assert not eligibility["stack"]["eligible"] and not eligibility["b"]["eligible"]
    assert result["result"]["operational_status"] == machinery.OPERATIONAL_STATUS
    assert {"outcome", "adoption"}.isdisjoint(result["result"])


def test_repeat_evaluation_is_refused(world):
    run(world)
    with pytest.raises(machinery.RepeatEvaluationError):
        run(world)
    assert looks(world) == 14


def test_a_crash_after_the_outcome_access_still_blocks_a_rerun(world):
    calls = []
    real_reader = world["env"].outcome_reader

    def explode_on_the_load(uri):
        if uri != world["env"].outcome_source.finals_uri:
            return real_reader(uri)  # the schedule pin carries identity only
        calls.append(uri)
        if len(calls) > 1:  # the first call is the key-only preflight
            raise RuntimeError("crash after the outcome loader was reached")
        return real_reader(uri)

    crashing = dataclasses.replace(world["env"], outcome_reader=explode_on_the_load)
    with pytest.raises(RuntimeError):
        run(world, env=crashing)
    with pytest.raises(machinery.RepeatEvaluationError):
        run(world)
    assert len(calls) == 2


def test_wrong_authorization_text_is_refused_before_any_write(world):
    with pytest.raises(machinery.AuthorizationError):
        run(world, text="Authorized: score Phase F")
    assert looks(world) == 13 and not marker_written(world)


def test_declaration_drift_is_refused_and_leaves_no_marker(world):
    tampered = world["games"].assign(stack_margin=world["games"].stack_margin + 0.5)
    with pytest.raises(machinery.DeclarationError):
        run(world, games=tampered)
    other = machinery.PhaseFSpec(verified_weeks=WEEKS, early_week_max=9)
    with pytest.raises(machinery.DeclarationError):
        machinery.score(
            world["env"],
            world["declaration"],
            other,
            world["team"],
            world["games"],
            text=machinery.AUTHORIZATION_TEXT,
        )
    assert looks(world) == 13 and not marker_written(world)


TAMPERS = {
    "rules_text": lambda d: {
        **d,
        "decision_rules": {**d["decision_rules"], "candidate_gate": "any pass"},
    },
    "outcome_table": lambda d: {
        **d,
        "decision_rules": {**d["decision_rules"], "outcome_table": []},
    },
    "spec": lambda d: {**d, "spec": {**d["spec"], "alpha": 0.2}},
    "frozen_manifest": lambda d: {**d, "frozen_fits_manifest_sha256": "0" * 64},
    "control_manifest": lambda d: {**d, "control_fits_manifest_sha256": "0" * 64},
    "forecast_hash": lambda d: {**d, "forecast_sha256": "0" * 64},
    "forecast_data": lambda d: {
        **d,
        "forecast_data_sha256": {k: "0" * 64 for k in d["forecast_data_sha256"]},
    },
    "machinery_hash": lambda d: {**d, "machinery_sha256": "0" * 64},
    "loader_hash": lambda d: {**d, "outcome_loader_sha256": "0" * 64},
    "protocol_hash": lambda d: {**d, "protocol_yaml_sha256": "0" * 64},
    "outcome_source": lambda d: {
        **d,
        "outcome_source": {**d["outcome_source"], "finals_sha256": "0" * 64},
    },
    "inputs_manifest": lambda d: {**d, "inputs_manifest_sha256": "0" * 64},
    "forecast_manifest": lambda d: {**d, "forecast_manifest_sha256": "0" * 64},
    "extra_field": lambda d: {**d, "note": "added"},
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_a_tampered_declaration_is_refused_without_a_marker(world, name):
    tampered = TAMPERS[name](world["declaration"])
    with pytest.raises(machinery.DeclarationError):
        run(world, decl=tampered)
    assert looks(world) == 13 and not marker_written(world)


@pytest.mark.parametrize(
    "path",
    [
        machinery.MACHINERY_PATH,
        machinery.OUTCOME_LOADER_PATH,
        machinery.PROTOCOL_YAML_PATH,
    ],
)
def test_a_changed_hashed_file_is_refused_without_a_marker(world, path):
    target = world["env"].repo_root / path
    target.write_text(target.read_text() + "# edited after the declaration\n")
    with pytest.raises(machinery.DeclarationError):
        run(world)
    assert looks(world) == 13 and not marker_written(world)


def test_a_different_outcome_source_or_missing_source_is_refused(world):
    env = world["env"]
    swapped = dataclasses.replace(
        env,
        outcome_source=dataclasses.replace(env.outcome_source, finals_uri="elsewhere"),
    )
    with pytest.raises(machinery.DeclarationError):
        run(world, env=swapped)
    with pytest.raises(machinery.DeclarationError):
        run(world, env=dataclasses.replace(env, outcome_source=None))
    assert looks(world) == 13 and not marker_written(world)


def test_the_default_outcome_reader_refuses_and_names_the_authorization(world):
    default = machinery.PhaseFEnvironment.__dataclass_fields__["outcome_reader"].default
    with pytest.raises(PermissionError, match="Authorized: score Phase F."):
        default("any-uri")
    real_like = dataclasses.replace(world["env"], outcome_reader=default)
    with pytest.raises(PermissionError):
        run(world, env=real_like)
    assert looks(world) == 13 and not marker_written(world)


def test_a_failing_key_preflight_spends_no_look(world):
    corrupt = dataclasses.replace(world["env"], outcome_reader=lambda _uri: b"junk")
    with pytest.raises(RuntimeError):
        run(world, env=corrupt)
    assert looks(world) == 13 and not marker_written(world)


def test_an_existing_started_marker_blocks_scoring(world):
    rid = machinery.run_id(world["declaration"])
    world["env"].storage.write(
        key=f"{machinery.PHASE_F_ROOT}/{rid}/started.json", data=b"{}"
    )
    with pytest.raises(machinery.RepeatEvaluationError):
        run(world)
    assert looks(world) == 13


def test_a_ledger_without_thirteen_looks_is_refused_without_a_marker(world):
    ledger.append(
        world["env"].storage,
        ledger.LedgerEntry(
            run_id="rehearsal-14",
            commit=rehearsal.REHEARSAL_COMMIT,
            protocol_hash=machinery.sha256(rehearsal.PROTOCOL_BYTES),
            family="unrelated_family",
            arm="rehearsal",
            look_count=14,
            protocol_id=rehearsal.PROTOCOL_ID,
        ),
        protocol_reader=lambda _c: rehearsal.PROTOCOL_BYTES,
    )
    with pytest.raises(machinery.PhaseFError):
        run(world)
    assert not marker_written(world)


def test_no_phase_f_module_references_a_2026_outcome_source():
    forbidden = ("load_headline_targets", "load_training_targets")
    for name in ("phase_f_machinery", "phase_f_fits"):
        tree = ast.parse(Path(f"scripts/research/{name}.py").read_text())
        called = {
            n.func.attr
            if isinstance(n.func, ast.Attribute)
            else getattr(n.func, "id", "")
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
        }
        assert not called & set(forbidden)


def test_early_week_gate_is_a_spec_input(world):
    spec = world["spec"]
    outcomes = outcomes_of(world)
    decl = world["declaration"]
    reg = world["env"].registration
    none = machinery.evaluate(spec, world["games"], outcomes, decl, registration=reg)
    assert none["gates"]["blend_margin"]["early_weeks_not_worse"] is None
    early = machinery.PhaseFSpec(
        verified_weeks=WEEKS, early_week_max=9, games_per_week=spec.games_per_week
    )
    result = machinery.evaluate(early, world["games"], outcomes, decl, registration=reg)
    assert result["gates"]["blend_margin"]["early_weeks_not_worse"] in (True, False)


def test_classification_table():
    allpass = {"margin": True, "total": True}
    nopass = {"margin": False, "total": False}
    one = {"margin": False, "total": True}
    c = machinery.classify
    assert c({"stack": allpass, "blend": allpass}, True)["label"] == "confirmed_stack"
    assert c({"stack": allpass, "blend": allpass}, False)["label"] == "confirmed_blend"
    # literal amendment 19: stack passes both targets, does not beat the blend, blend fails
    assert (
        c({"stack": allpass, "blend": nopass}, False)["label"]
        == "v5_retained_stack_descriptive"
    )
    assert (
        c({"stack": allpass, "blend": one}, False)["candidate_passes"]["blend"] == one
    )
    assert c({"stack": one, "blend": nopass}, False)["label"] == "partial_confirmation"
    assert c({"stack": nopass, "blend": nopass}, False)["label"] == "unsuccessful"
    assert "v5_stays_operational" not in c({"stack": allpass, "blend": allpass}, True)


def test_the_amendment_23_population_is_445_games():
    spec = machinery.population_spec()
    assert sum(spec.games_per_week) == 445
    assert spec.games_per_week == (59, 56, 56, 62, 67, 66, 69, 9, 1)
    assert spec.to_dict()["games_per_week"] == list(spec.games_per_week)


def test_a_week_with_the_wrong_game_count_is_refused(world):
    rows = rehearsal.synthetic_team_rows(WEEKS).drop(columns="truth")
    short = rows[rows.game_id != rows.game_id.iloc[0]]
    with pytest.raises(machinery.PhaseFError):
        machinery.forecast(world["spec"], world["frozen"], short)


def test_the_control_is_scored_on_its_own_forecast_and_in_the_substituted_family(world):
    result = machinery.evaluate(
        world["spec"],
        world["games"],
        outcomes_of(world),
        world["declaration"],
        registration=world["env"].registration,
    )
    for t in machinery.POINT_TARGETS:
        assert result["gates"][f"blend_pa_v5_{t}"]["pooled_mae"]["blend_pa_v5"] > 0
        hyp = result["hypotheses"][f"blend_pa_v5_{t}"]
        assert hyp["p_holm"] >= hyp["p"]
    assert result["adoption_eligibility"]["control_clears_by_target"] == {
        t: result["gates"][f"blend_pa_v5_{t}"]["passes"]
        for t in machinery.POINT_TARGETS
    }


def test_control_points_apply_the_frozen_fit_to_aligned_placebo_rows():
    rows = rehearsal.synthetic_team_rows(WEEKS).drop(columns=["truth", "p_a"])
    with pytest.raises(machinery.PhaseFError):
        machinery.with_control_points(rows, rows.iloc[::-1], {"p_a": {}})


def test_rehearsal_driver_reports_refusals(tmp_path):
    result = rehearsal.rehearse(tmp_path)
    assert result["declaration_verified"] and result["synthetic_only"]
    assert not result["adoption_eligibility"]["stack"]["eligible"]
    assert result["ledger_looks_after_refusals"] == 13
    assert result["ledger_looks_in_temporary_lab"] == 14
    assert set(result["refusals"]) == {
        "wrong_authorization",
        "declaration_drift",
        "refusing_outcome_reader",
        "repeat_scoring",
    }
    json.dumps(result)


def test_an_early_week_gate_needs_a_verified_early_week():
    with pytest.raises(machinery.PhaseFError):
        machinery.PhaseFSpec(verified_weeks=WEEKS, early_week_max=4)


# ------------------------------------------------------------------ adversarial scoring
CRAFT_WEEKS = (7, 8, 9, 10, 11, 12, 13, 14, 15)
PER_WEEK = 20
CRAFTED = machinery.Registration(CRAFT_WEEKS, (PER_WEEK,) * len(CRAFT_WEEKS))
V5_ERROR = 6.0


def crafted(arms: dict, seed: int = 0):
    """Games, outcomes and team ids where each arm's mean absolute error is dictated.

    `arms` maps an arm to (margin error, total error) added to V5's 6.0 baseline shape:
    every arm shares one per-game jitter so a paired difference is exactly the offset.
    """
    rng = np.random.default_rng(seed)
    n = PER_WEEK * len(CRAFT_WEEKS)
    home, away = rng.integers(14, 42, n), rng.integers(7, 35, n)
    actual = {
        "margin": (home - away).astype(float),
        "total": (home + away).astype(float),
    }
    sign = rng.choice([-1.0, 1.0], n)
    jitter = rng.uniform(0, 1, n)
    games = pd.DataFrame(
        {
            "season": 2026,
            "week": np.repeat(CRAFT_WEEKS, PER_WEEK),
            "game_id": 5_000_000 + np.arange(n),
            "population": "fbs_fbs",
            "g": 3.0,
            "v5_sigma": 17.9,
            "sigma_b": 17.0,
            "win_prob_b": 0.6,
            "win_prob_v5": 0.6,
        }
    )
    defaults = {"v5": (V5_ERROR, V5_ERROR)}
    for arm, (m_err, t_err) in {**defaults, **arms}.items():
        games[f"{arm}_margin"] = actual["margin"] + sign * (m_err + jitter)
        games[f"{arm}_total"] = actual["total"] + sign * (t_err + jitter)
    outcomes = pd.DataFrame(
        {
            "season": 2026,
            "game_id": games.game_id,
            "home_points": home,
            "away_points": away,
        }
    )
    declaration = {
        "teams_frame": [
            {
                "game_id": int(g),
                "week": int(w),
                "home_id": i % 25,
                "away_id": 100 + (i * 3) % 25,
                "home_team": f"H{i % 25}",
                "away_team": f"A{(i * 3) % 25}",
                "neutral_site": False,
            }
            for i, (g, w) in enumerate(zip(games.game_id, games.week, strict=True))
        ]
    }
    spec = machinery.PhaseFSpec(verified_weeks=CRAFT_WEEKS, early_week_max=None)
    return spec, games, outcomes, declaration


GOOD, BAD = (1.0, 1.0), (V5_ERROR, V5_ERROR)


def evaluate_arms(**arms):
    arms = {"stack": BAD, "blend": BAD, "blend_pa_v5": BAD, **arms}
    return machinery.evaluate(*crafted(arms), registration=CRAFTED)


def test_a_target_worse_than_the_tolerance_fails_both_targets_and_no_partial():
    worse = evaluate_arms(blend=(1.0, V5_ERROR + 0.11), stack=(1.0, V5_ERROR + 0.11))
    assert worse["scientific_confirmation"]["candidate_passes"]["blend"] == {
        "margin": False,
        "total": False,
    }
    assert worse["scientific_confirmation"]["label"] == "unsuccessful"
    # the same margin win with a total only 0.09 worse passes on margin alone: partial
    within = evaluate_arms(blend=(1.0, V5_ERROR + 0.09), stack=(1.0, V5_ERROR + 0.09))
    assert within["scientific_confirmation"]["candidate_passes"]["blend"] == {
        "margin": True,
        "total": False,
    }
    assert within["scientific_confirmation"]["label"] == "partial_confirmation"


def test_a_control_clearing_one_target_blocks_the_blend():
    result = evaluate_arms(blend=GOOD, blend_pa_v5=(1.0, V5_ERROR))
    assert result["scientific_confirmation"]["label"] == "confirmed_blend"
    eligibility = result["adoption_eligibility"]
    assert eligibility["control_clears_by_target"] == {"margin": True, "total": False}
    assert eligibility["amendment_16_blocks_adoption"] is True
    assert eligibility["blend"]["eligible"] is False
    assert "blocked" in eligibility["blend"]["reason"]


def test_a_control_worse_than_tolerance_on_the_other_target_clears_nothing():
    result = evaluate_arms(blend=GOOD, blend_pa_v5=(1.0, V5_ERROR + 0.2))
    assert result["adoption_eligibility"]["control_clears_by_target"] == {
        "margin": False,
        "total": False,
    }
    assert result["adoption_eligibility"]["blend"]["eligible"] is True


def test_a_confirmed_stack_with_a_passing_blend_leaves_nothing_adoptable():
    result = evaluate_arms(stack=(0.5, 0.5), blend=GOOD)
    assert result["scientific_confirmation"]["label"] == "confirmed_stack"
    assert result["scientific_confirmation"]["stack_beats_blend_team_score"] is True
    eligibility = result["adoption_eligibility"]
    assert not any(eligibility[c]["eligible"] for c in ("stack", "blend", "b"))
    assert result["operational_status"]["displaced"] is False
    assert result["operational_status"]["model"] == "operational_v5"


def test_the_stack_and_b_are_never_eligible_under_any_label():
    for label in (
        "confirmed_stack",
        "confirmed_blend",
        "v5_retained_stack_descriptive",
        "partial_confirmation",
        "unsuccessful",
    ):
        eligibility = machinery.adoption_eligibility(
            label, {"margin": False, "total": False}
        )
        assert not eligibility["stack"]["eligible"] and not eligibility["b"]["eligible"]
        assert "reported_not_adoptable" in eligibility["stack"]["reason"]
        assert eligibility["blend"]["eligible"] is (label == "confirmed_blend")


def test_b_fails_on_blend_mae_regression_even_within_the_season_limit():
    sound = evaluate_arms(blend=GOOD)["probability"]["mae_non_regression"]
    assert all(v["ok"] for v in sound.values())
    # worse than V5 by 0.05: inside the 0.10 season limit but not "not worse overall"
    slight = evaluate_arms(blend=(V5_ERROR + 0.05, V5_ERROR + 0.05))["probability"]
    assert not slight["mae_non_regression"]["margin"]["ok"]
    assert slight["b_passes"] is False
    assert "not evaluable" in slight["mae_non_regression"]["total"]["weeks_le_4"]
    # worse than the season limit
    large = evaluate_arms(blend=(V5_ERROR + 0.3, V5_ERROR))["probability"]
    assert not large["mae_non_regression"]["margin"]["ok"]
    assert large["mae_non_regression"]["total"]["ok"]


def test_sensitivity_reports_are_present_and_decide_nothing(monkeypatch):
    result = evaluate_arms(blend=GOOD)
    sens = result["sensitivity"]
    assert sens["decides_nothing"] is True
    assert (
        sens["block_bootstrap_blocks"] == 9 and "9 blocks" in sens["block_disclosure"]
    )
    assert set(sens["intervals"]) == {
        f"{a}_{t}"
        for a in ("stack", "blend", "blend_pa_v5")
        for t in machinery.POINT_TARGETS
    }
    for key, entry in sens["intervals"].items():
        lo, hi = entry["game_level_ci95"]
        assert lo <= entry["mean_gain"] <= hi
        assert ("team_clustered" in entry) == key.endswith("_total")
    for t in machinery.POINT_TARGETS:
        assert "statistic" in sens["spa_benchmark_v5"][t]
        assert set(sens["mcs_over_v5_and_arms"][t]["pvalues"]) == {
            "v5",
            "stack",
            "blend",
            "blend_pa_v5",
        }
    # garbage SPA and MCS output changes no label, gate or eligibility
    monkeypatch.setattr(multiple_comparisons, "spa", lambda *a, **k: {"junk": 1})
    monkeypatch.setattr(multiple_comparisons, "mcs", lambda *a, **k: {"junk": 1})
    again = evaluate_arms(blend=GOOD)
    for key in ("scientific_confirmation", "adoption_eligibility", "gates"):
        assert again[key] == result[key]


def test_evaluate_needs_team_ids_for_every_game():
    spec, games, outcomes, decl = crafted({"blend": GOOD})
    short = {"teams_frame": decl["teams_frame"][:-1]}
    with pytest.raises(machinery.PhaseFError):
        machinery.evaluate(spec, games, outcomes, short, registration=CRAFTED)
    nameless = {"teams_frame": [{"game_id": 1, "week": 7}]}
    with pytest.raises(machinery.PhaseFError):
        machinery.evaluate(spec, games, outcomes, nameless, registration=CRAFTED)
    with pytest.raises(machinery.PhaseFError):
        machinery.evaluate(spec, games, outcomes, {}, registration=CRAFTED)
