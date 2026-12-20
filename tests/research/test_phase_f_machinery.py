"""Phase F frozen fits, machinery receipt and synthetic rehearsal (behavior tests)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from scripts.research import phase_f_controls as controls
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
def world(lab, sources):
    prefix = fits.freeze(sources, lab)["prefix"]
    frozen = fits.load_frozen(lab, prefix)
    control_fits = controls.load_controls(lab, rehearsal.freeze_synthetic_controls(lab))
    spec = rehearsal.synthetic_spec()
    rows = rehearsal.synthetic_team_rows(WEEKS)
    team, games = machinery.forecast(spec, frozen, rows.drop(columns="truth"))
    declaration = machinery.build_declaration(spec, frozen, control_fits, team, games)
    env = rehearsal.make_environment(lab, prefix, rehearsal.synthetic_outcomes(rows))
    return env, spec, declaration, team, games, frozen


def run(world, text=machinery.AUTHORIZATION_TEXT):
    env, spec, declaration, team, games, _ = world
    return machinery.score(env, declaration, spec, team, games, text=text)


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
    _, _, _, team, games, _ = world
    assert not {"home_points", "away_points", "points", "truth"} & (
        set(team.columns) | set(games.columns)
    )
    home = team.loc[team.is_home].reset_index(drop=True)
    away = team.loc[~team.is_home].reset_index(drop=True)
    assert np.allclose(games.stack_margin, home["stack"] - away["stack"])
    assert np.allclose(games.stack_total, home["stack"] + away["stack"])


def test_forecast_rejects_outcome_columns_and_unverified_weeks(world):
    _, spec, _, _, _, frozen = world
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
    _, _, _, _, _, frozen = world
    subset = (8, 9, 10)
    spec = rehearsal.synthetic_spec(subset)
    rows = rehearsal.synthetic_team_rows(subset).drop(columns="truth")
    _, games = machinery.forecast(spec, frozen, rows)
    assert set(games.week) == set(subset)


def test_synthetic_rehearsal_passes_end_to_end(world):
    result = run(world)
    assert result["look_count"] == machinery.EXPECTED_LOOK
    assert result["outcome"] in {
        "confirmed_stack",
        "confirmed_blend",
        "partial_confirmation",
        "v5_retained_stack_descriptive",
        "unsuccessful",
    }
    # the planted truth equals the blend, so the blend must beat the noisy V5
    assert result["result"]["outcome"]["candidate_passes"]["blend"] == {
        "margin": True,
        "total": True,
    }
    assert machinery.verify_receipt(world[0], world[2])["outcome"] == result["outcome"]
    adoption = result["result"]["adoption"]
    assert adoption["control"] == "blend_pa_v5" and adoption["controls"] == "blend"
    assert adoption["stack"] == adoption["b"] == "reported_not_adoptable"


def test_repeat_evaluation_is_refused(world):
    run(world)
    with pytest.raises(machinery.RepeatEvaluationError):
        run(world)
    assert len(ledger.read_all(world[0].storage, rehearsal.PROTOCOL_ID)) == 14


def test_a_crash_after_the_outcome_access_still_blocks_a_rerun(world):
    env, spec, declaration, team, games, _ = world
    calls = []

    def explode(_spec):
        calls.append(1)
        raise RuntimeError("crash after the outcome loader was reached")

    crashing = rehearsal.make_environment(env.storage, env.frozen_prefix, None)
    crashing = type(crashing)(**{**crashing.__dict__, "outcome_loader": explode})
    with pytest.raises(RuntimeError):
        machinery.score(
            crashing, declaration, spec, team, games, text=machinery.AUTHORIZATION_TEXT
        )
    with pytest.raises(machinery.RepeatEvaluationError):
        run(world)
    assert calls == [1]


def test_wrong_authorization_text_is_refused_before_any_write(world):
    with pytest.raises(machinery.AuthorizationError):
        run(world, text="Authorized: score Phase F")
    assert len(ledger.read_all(world[0].storage, rehearsal.PROTOCOL_ID)) == 13


def test_declaration_drift_is_refused(world):
    env, spec, declaration, team, games, _ = world
    tampered = games.assign(stack_margin=games.stack_margin + 0.5)
    with pytest.raises(machinery.DeclarationError):
        machinery.score(
            env, declaration, spec, team, tampered, text=machinery.AUTHORIZATION_TEXT
        )
    other = machinery.PhaseFSpec(verified_weeks=WEEKS, early_week_max=9)
    with pytest.raises(machinery.DeclarationError):
        machinery.score(
            env, declaration, other, team, games, text=machinery.AUTHORIZATION_TEXT
        )
    swapped = {**declaration, "control_fits_manifest_sha256": "0" * 64}
    with pytest.raises(machinery.DeclarationError):
        machinery.score(
            env, swapped, spec, team, games, text=machinery.AUTHORIZATION_TEXT
        )


def test_the_real_environment_has_no_reachable_outcome_loader(world):
    default = machinery.PhaseFEnvironment(
        storage=world[0].storage,
        commit=lambda: rehearsal.REHEARSAL_COMMIT,
        protocol_reader=lambda _c: rehearsal.PROTOCOL_BYTES,
        protocol_id=lambda: rehearsal.PROTOCOL_ID,
        frozen_prefix=world[0].frozen_prefix,
        controls_prefix=world[0].controls_prefix,
    )
    with pytest.raises(PermissionError):
        default.outcome_loader(world[1])
    with pytest.raises(PermissionError):
        machinery.score(
            default,
            world[2],
            world[1],
            world[3],
            world[4],
            text=machinery.AUTHORIZATION_TEXT,
        )


def test_no_phase_f_module_references_a_2026_outcome_source():
    forbidden = ("final", "load_headline_targets", "load_training_targets")
    for name in ("phase_f_machinery", "phase_f_fits"):
        tree = ast.parse(Path(f"scripts/research/{name}.py").read_text())
        called = {
            n.func.attr
            if isinstance(n.func, ast.Attribute)
            else getattr(n.func, "id", "")
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
        }
        assert not called & set(forbidden[1:])


def test_early_week_gate_is_a_spec_input(world):
    env, _, _, _, _, frozen = world
    spec = rehearsal.synthetic_spec()
    rows = rehearsal.synthetic_team_rows(WEEKS)
    _, games = machinery.forecast(spec, frozen, rows.drop(columns="truth"))
    outcomes = rehearsal.synthetic_outcomes(rows)
    none = machinery.evaluate(spec, games, outcomes)
    assert none["gates"]["blend_margin"]["early_weeks_not_worse"] is None
    early = machinery.PhaseFSpec(
        verified_weeks=WEEKS, early_week_max=9, games_per_week=spec.games_per_week
    )
    assert machinery.evaluate(early, games, outcomes)["gates"]["blend_margin"][
        "early_weeks_not_worse"
    ] in (True, False)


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


def test_the_amendment_23_population_is_445_games():
    spec = machinery.population_spec()
    assert sum(spec.games_per_week) == 445
    assert spec.games_per_week == (59, 56, 56, 62, 67, 66, 69, 9, 1)
    assert spec.to_dict()["games_per_week"] == list(spec.games_per_week)


def test_a_week_with_the_wrong_game_count_is_refused(world):
    _, spec, _, _, _, frozen = world
    rows = rehearsal.synthetic_team_rows(WEEKS).drop(columns="truth")
    short = rows[rows.game_id != rows.game_id.iloc[0]]
    with pytest.raises(machinery.PhaseFError):
        machinery.forecast(spec, frozen, short)


def test_control_substituted_for_the_blend_clears_or_not_by_the_same_gate():
    # a clearing control blocks adoption of a confirmed blend; a failing control does not
    confirmed = {"label": "confirmed_blend"}
    blocked = machinery.adoption_decision(confirmed, {"margin": False, "total": True})
    assert blocked["amendment_16_blocks_adoption"] and not blocked["blend_adoptable"]
    open_ = machinery.adoption_decision(confirmed, {"margin": False, "total": False})
    assert not open_["amendment_16_blocks_adoption"] and open_["blend_adoptable"]
    stack = machinery.adoption_decision(
        {"label": "confirmed_stack"}, {"margin": False, "total": False}
    )
    assert not stack["blend_adoptable"] and stack["stack"] == "reported_not_adoptable"


def test_the_control_is_scored_on_its_own_forecast_and_in_the_substituted_family(world):
    env, spec, declaration, team, games, _ = world
    result = machinery.evaluate(spec, games, env.outcome_loader(spec))
    for t in machinery.POINT_TARGETS:
        assert result["gates"][f"blend_pa_v5_{t}"]["pooled_mae"]["blend_pa_v5"] > 0
        assert (
            result["hypotheses"][f"blend_pa_v5_{t}"]["p_holm"]
            >= result["hypotheses"][f"blend_pa_v5_{t}"]["p"]
        )
    assert result["adoption"]["control_clears_by_target"] == {
        t: result["gates"][f"blend_pa_v5_{t}"]["passes"]
        for t in machinery.POINT_TARGETS
    }


def test_control_points_apply_the_frozen_fit_to_aligned_placebo_rows(world):
    _, _, _, _, _, frozen = world
    rows = rehearsal.synthetic_team_rows(WEEKS).drop(columns=["truth", "p_a"])
    with pytest.raises(machinery.PhaseFError):
        machinery.with_control_points(rows, rows.iloc[::-1], {"p_a": {}})


def test_rehearsal_driver_reports_refusals(tmp_path):
    result = rehearsal.rehearse(tmp_path)
    assert result["declaration_verified"] and result["adoption"]["stack"]
    assert result["synthetic_only"] and result["ledger_looks_in_temporary_lab"] == 14
    assert set(result["refusals"]) == {"repeat_scoring", "wrong_authorization"}
    json.dumps(result)
    assert isinstance(pd.DataFrame(), pd.DataFrame)


def test_an_early_week_gate_needs_a_verified_early_week():
    with pytest.raises(machinery.PhaseFError):
        machinery.PhaseFSpec(verified_weeks=WEEKS, early_week_max=4)
