"""Phase E runner: refusals, leakage tests, gate semantics and the look-12 order.

Every test runs on synthetic frames and a temporary lab root; none reads
`~/cfb_ratings_lab_v6`, and none writes the real declaration file.
"""

import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchArtifact,
    canonical_json,
    sha256,
)
from scripts.research import phase_d_selection as d
from scripts.research import phase_e_distributions as runner

COMMIT = "b" * 40
DISCRIMINATING = {"pooled": "discriminating", "2022": "discriminating"}
PROTOCOL = b"protocol_id: test_protocol\nledger:\n  fields: []\n"
PROTOCOL_ID = "test_protocol"
MODULE_PATH = "scripts/research/m.py"
MODULE_BYTES = b"module"
MODULES = {MODULE_PATH: sha256(MODULE_BYTES)}
REAL_CONFIG = runner.CONFIG
# The real declaration may legitimately exist once Phase E is declared; the tests
# only assert they leave it exactly as they found it (absent, or the same bytes).
REAL_CONFIG_AT_IMPORT = REAL_CONFIG.read_bytes() if REAL_CONFIG.exists() else None


# ------------------------------------------------------------------ isolation
@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """A temporary lab and a fixed module graph; the real CONFIG is never touched."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    lab = tmp_path / "lab"
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(lab))
    monkeypatch.setattr(runner, "_module_sha256", lambda: dict(MODULES))
    protocol = tmp_path / "protocol.yaml"
    protocol.write_bytes(PROTOCOL)
    monkeypatch.setattr(runner, "PROTOCOL_FILE", protocol)
    monkeypatch.setattr(d, "MIN_ACTIVE_ROWS", 30)


def storage():
    return runner.benchmarks._local_storage()


@pytest.fixture
def env(tmp_path):
    """A fake environment: temporary lab, fake git and a clean commit; no real loaders."""
    config_path = tmp_path / "config.json"

    def git_show(spec):
        path = spec.split(":", 1)[1]
        if path == runner.CONFIG_IN_REPO:
            return config_path.read_bytes()
        if path == MODULE_PATH:
            return MODULE_BYTES
        raise AssertionError(f"unexpected git show {path}")

    def refuse(*args):
        raise AssertionError("the test environment reads no pinned evidence")

    return runner.Environment(
        storage=storage(),
        config_path=config_path,
        commit=lambda: COMMIT,
        git_show=git_show,
        protocol_reader=lambda commit: PROTOCOL,
        load_context=refuse,
        v5_frame=refuse,
        input_pins=lambda root: runner.input_pins(root),  # late-bound: tests patch it
        protocol_id=lambda: PROTOCOL_ID,
    )


# ------------------------------------------------------------------ synthetic frames
def make_term_rows(seasons, seed=3, weeks=6, slots=4):
    """Team rows with `ppp` terms; the correction is 3 per standardized unit."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in seasons:
        for week in range(1, weeks + 1):
            for slot in range(slots):
                r0 = rng.normal(27, 5, 2)
                for i, side in enumerate(("home", "away")):
                    w_o = 0.6 if rng.random() < 0.9 else 0.0
                    w_d = 0.6 if rng.random() < 0.9 else 0.0
                    x_o, x_d = rng.normal(0, 1, 2)
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + slot,
                            "population": "fbs_fbs",
                            "role": side,
                            "r0": r0[i],
                            "actual": r0[i]
                            + 3 * w_o * x_o
                            + 3 * w_d * x_d
                            + rng.normal(0, 2),
                            "w_ppp_offense": w_o,
                            "x_ppp_offense": x_o if w_o else np.nan,
                            "w_ppp_defense": w_d,
                            "x_ppp_defense": x_d if w_d else np.nan,
                        }
                    )
    return pd.DataFrame(rows)


def make_evidence(seasons=(2018, 2019, 2021), n=150, seed=1, verified_ot=True):
    """FBS-vs-FBS evidence games with integer margins, OT and quarantined games."""
    rng = np.random.default_rng(seed)
    parts = []
    for season in seasons:
        mu = rng.normal(5, 12, n)
        g = rng.integers(0, 12, n).astype(float)
        sigma = np.exp(2.75 + 0.3 / (1 + g))
        margin = np.round(mu + sigma * rng.standard_normal(n))
        margin[margin == 0] = 1.0
        status = np.full(n, "regulation", dtype=object)
        if verified_ot:
            ot = rng.random(n) < 0.08
            status[ot] = "verified_ot"
            margin[ot] = np.where(rng.random(ot.sum()) < 0.5, -1, 1) * rng.integers(
                1, 9, ot.sum()
            )
        status[rng.random(n) < 0.02] = "quarantined_ot"
        parts.append(
            pd.DataFrame(
                {
                    "season": season,
                    "week": 1 + np.arange(n) % 12,
                    "game_id": season * 1000 + np.arange(n),
                    "mu": mu,
                    "g": g,
                    "margin": margin,
                    "ot_status": status,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def season_rows(season, n=30, seed=5):
    rng = np.random.default_rng(seed + season)
    return pd.DataFrame(
        {
            "season": season,
            "mu": rng.normal(4, 11, n),
            "g": rng.integers(0, 12, n).astype(float),
            "sigma_a": 17.0,
        }
    )


# ------------------------------------------------------------------ the metric-key guard
@pytest.mark.parametrize(
    "key",
    [
        "crps_mean",
        "log_loss",
        "brier_score",
        "coverage",
        "mean_width",
        "recalibration_slope",
        "gain_over_v5",
        "ci_interval",
    ],
)
def test_a_candidate_metric_key_in_a_receipt_is_refused(key):
    receipt = {"leakage": {"folds": [{key: 0.1}]}}

    with pytest.raises(ValueError, match="forbidden candidate-metric key"):
        runner.publish_receipts(
            storage(), "verify-history", COMMIT, {"r.json": receipt}
        )


def test_structural_receipt_keys_are_accepted_and_written():
    receipt = {"coefficients_unchanged": True, "svd_max_abs_difference": 1e-15}

    stage, children = runner.publish_receipts(
        storage(), "verify-history", COMMIT, {"receipt.json": receipt}
    )

    assert stage.key == runner.stage_key("verify-history", COMMIT)
    assert [c.key.rsplit("/", 1)[-1] for c in children] == ["receipt.json"]


# ------------------------------------------------------------------ annual leakage
FOLDS = {2018: (2015, 2016, 2017), 2019: (2015, 2016, 2017, 2018)}


def leaky_fitter(rows, season, train):
    """Fits with the held-out season's own outcomes mixed into the last training season."""
    mixed = rows.copy()
    mixed.loc[mixed.season.eq(season), "season"] = train[-1]
    fold = d.fit_fold(mixed, season, train)
    return fold.beta, d.forecast_fold(rows, fold)[rows.season.eq(season)].to_numpy(
        float
    )


def test_annual_leakage_passes_the_frozen_fit_and_matches_an_svd_refit():
    rows = make_term_rows(range(2015, 2020))

    result = runner.annual_leakage(rows, FOLDS)

    assert result["passed"] is True
    for season in ("2018", "2019"):
        assert result[season]["coefficients_unchanged"]
        assert result[season]["forecasts_unchanged"]
        assert result[season]["svd_max_abs_difference"] <= 1e-9


def test_annual_leakage_detects_a_fit_that_uses_the_held_out_outcomes():
    rows = make_term_rows(range(2015, 2020))

    result = runner.annual_leakage(rows, FOLDS, fitter=leaky_fitter)

    assert result["passed"] is False
    assert result["2018"]["coefficients_unchanged"] is False


def test_the_poison_replaces_every_outcome_from_the_fold_season_on():
    rows = make_term_rows(range(2015, 2020))

    poisoned = runner.poison_outcomes(rows, 2018)

    early, late = rows.season.lt(2018), rows.season.ge(2018)
    assert poisoned.loc[early, "actual"].equals(rows.loc[early, "actual"])
    assert (poisoned.loc[late, "actual"] != rows.loc[late, "actual"]).all()


def test_origin_extension_changes_only_the_three_early_season_forecasts():
    everything = make_term_rows(range(2015, 2026))
    hist = everything.loc[everything.season.le(2021)].reset_index(drop=True)
    scored = everything.loc[everything.season.ge(2018)].reset_index(drop=True)

    result = runner.origin_extension_receipt(hist, scored)

    assert result["scored_forecasts_bitwise_equal"] is True
    assert result["seasons_with_new_f3a_forecasts"] == [2018, 2019, 2021]
    assert result["passed"] is True


def test_the_2022_fold_trains_on_three_seasons_and_matches_a_stored_column():
    scored = make_term_rows(range(2018, 2026))
    scored = scored.loc[~scored.season.eq(2020)].reset_index(drop=True)
    forecast, _ = d.refit_frozen(scored)
    stored = scored.assign(a=forecast)[["season", "game_id", "role", "a"]]

    good = runner.frozen_2022_receipt(scored, stored)
    bad = runner.frozen_2022_receipt(scored, stored.assign(a=stored.a + 1e-9))

    assert good["passed"] and good["training_seasons"] == [2018, 2019, 2021]
    assert bad["passed"] is False


# ------------------------------------------------------------------ weekly leakage
def make_games():
    rows, values = [], []
    gid = 0
    for season in (2018, 2019):
        start = pd.Timestamp(f"{season}-09-01 12:00", tz="UTC")
        for week in range(1, 6):
            cutoff = start + pd.Timedelta(days=7 * (week - 1))
            for slot in range(4):
                gid += 1
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": gid,
                        "kickoff_utc": cutoff + pd.Timedelta(hours=3 * slot),
                        "home_points": 20.0 + gid % 11,
                        "away_points": 17.0 + gid % 7,
                    }
                )
                values.append(
                    {"game_id": gid, "season": season, "value": 1.0 + gid % 5}
                )
            if week == 2:  # a week-2 game that finishes after week 3's cutoff
                gid += 1
                late = start + pd.Timedelta(days=14) - pd.Timedelta(hours=3)
                rows.append(
                    {
                        "season": season,
                        "week": 2,
                        "game_id": gid,
                        "kickoff_utc": late,
                        "home_points": 30.0,
                        "away_points": 10.0,
                    }
                )
                values.append({"game_id": gid, "season": season, "value": 9.0})
    return pd.DataFrame(rows), pd.DataFrame(values)


def generator(usable_rule):
    def generate(games, values):
        points, ppp = [], []
        for (season, week), part in games.groupby(["season", "week"]):
            cutoff = part.kickoff_utc.min()
            used = games.loc[usable_rule(games, season, week, cutoff)]
            ids = used.game_id
            points.append(
                {"season": season, "week": week, "mean_points": used.home_points.mean()}
            )
            ppp.append(
                {
                    "season": season,
                    "week": week,
                    "mean_value": values.loc[values.game_id.isin(ids), "value"].mean(),
                }
            )
        return {
            "r0": pd.DataFrame(points).set_index(["season", "week"]),
            "ppp": pd.DataFrame(ppp).set_index(["season", "week"]),
        }

    return generate


def clean_rule(games, season, week, cutoff):
    return games.season.lt(season) | (
        games.season.eq(season) & (games.kickoff_utc + runner.AVAILABILITY <= cutoff)
    )


def same_season_rule(games, season, week, cutoff):  # reads the whole season
    return games.season.le(season)


def earlier_week_rule(games, season, week, cutoff):  # ignores the six-hour delay
    return games.season.lt(season) | (games.season.eq(season) & games.week.lt(week))


TARGETS = ((2018, 3), (2019, 4))


def test_weekly_leakage_passes_a_generator_that_honors_the_cutoff():
    games, values = make_games()

    result = runner.weekly_leakage(games, values, generator(clean_rule), TARGETS)

    assert result["passed"] is True
    for key in ("2018-week-3", "2019-week-4"):
        assert result[key]["unavailable_poison_changes_nothing"]
        assert result[key]["available_poison_moves_the_target_week"]
        assert result[key]["partition_is_complete"]


@pytest.mark.parametrize("rule", [same_season_rule, earlier_week_rule])
def test_weekly_leakage_detects_a_generator_that_reads_unavailable_games(rule):
    games, values = make_games()

    result = runner.weekly_leakage(games, values, generator(rule), TARGETS)

    assert result["passed"] is False


def test_weekly_leakage_fails_a_generator_that_ignores_its_inputs():
    games, values = make_games()

    def constant(games, values):
        frame = pd.DataFrame(
            {"season": [2018, 2019], "week": [3, 4], "value": [1.0, 2.0]}
        ).set_index(["season", "week"])
        return {"r0": frame}

    result = runner.weekly_leakage(games, values, constant, TARGETS)

    assert result["2018-week-3"]["unavailable_poison_changes_nothing"] is True
    assert result["2018-week-3"]["available_poison_moves_the_target_week"] is False
    assert result["passed"] is False


def test_unavailable_games_are_later_seasons_and_games_finishing_after_the_cutoff():
    games, _ = make_games()

    blocked = runner.unavailable_game_ids(games, 2018, 3)

    cutoff = games.loc[games.season.eq(2018) & games.week.eq(3), "kickoff_utc"].min()
    ids = set(games.game_id)
    for row in games.itertuples():
        expected = row.season > 2018 or (
            row.season == 2018 and row.kickoff_utc + runner.AVAILABILITY > cutoff
        )
        assert (row.game_id in blocked) == expected
    assert blocked < ids


def test_poison_changes_only_the_named_games():
    games, values = make_games()
    hit = {int(games.game_id.iloc[0]), int(games.game_id.iloc[-1])}

    pg, pv = runner.poison_frames(games, values, hit)

    other = ~games.game_id.isin(hit)
    assert pg.loc[other].equals(games.loc[other])
    assert pv.loc[~values.game_id.isin(hit)].equals(
        values.loc[~values.game_id.isin(hit)]
    )
    assert (pg.loc[~other, "home_points"] != games.loc[~other, "home_points"]).all()
    assert (
        pv.loc[values.game_id.isin(hit), "value"]
        != values.loc[values.game_id.isin(hit), "value"]
    ).all()


# ------------------------------------------------------------------ determinism
def test_receipts_are_byte_identical_across_runs_and_labs(tmp_path, monkeypatch):
    first = runner.publish_receipts(
        storage(), "verify-parent", COMMIT, {"receipt.json": {"b": [1, 2], "a": 0.5}}
    )
    again = runner.publish_receipts(
        storage(), "verify-parent", COMMIT, {"receipt.json": {"a": 0.5, "b": [1, 2]}}
    )
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path / "other"))
    elsewhere = runner.publish_receipts(
        storage(), "verify-parent", COMMIT, {"receipt.json": {"a": 0.5, "b": [1, 2]}}
    )

    assert first[0].sha256 == again[0].sha256
    assert first[1][0].sha256 == elsewhere[1][0].sha256


def test_the_synthetic_receipts_are_deterministic_and_carry_no_path_or_time():
    one = canonical_json(runner.power_receipt(None))
    two = canonical_json(runner.power_receipt(None))
    offsets = canonical_json(runner.convention_offset())

    assert one == two
    assert offsets == canonical_json(runner.convention_offset())
    assert b"/Users" not in one + offsets
    assert b"recorded_at" not in one + offsets


# ------------------------------------------------------------------ power and convention receipts
def test_power_receipt_declares_three_scenarios_and_unknown_joint_power():
    receipt = runner.power_receipt(None)

    sim = receipt["advancement_simulation"]
    assert set(sim["scenarios"]) == set(runner.EFFECT_SCENARIOS)
    assert len(sim["cells"]) == 3 * 9
    assert sim["psd_adjusted_cells"] == sum(c["psd_adjusted"] for c in sim["cells"])
    assert "Joint power is unknown" in sim["statement"]
    assert receipt["joint_power"] == "unknown"
    assert receipt["missing_inputs"] == ["no storage"]
    assert receipt["expected_crps_gain_sensitivity"] == {"inputs": "missing"}


def test_power_table_pins_the_contract_values():
    table = {
        (r["effect"], r["se"]): r["p_clear"]
        for r in runner.power_receipt(None)["single_comparison_table"]
    }

    assert table[(0.10, 0.029)] == pytest.approx(0.932, abs=1e-3)
    assert table[(0.10, 0.037)] == pytest.approx(0.771, abs=1e-3)
    assert table[(0.10, 0.046)] == pytest.approx(0.585, abs=1e-3)
    assert min(table[(0.19, s)] for s in (0.029, 0.037, 0.046)) > 0.98


def test_convention_offset_study_covers_the_fixed_grid():
    study = runner.convention_offset()["study"]

    assert len(study["grid"]) == 16
    assert study["max_abs_offset"] > 0


# ------------------------------------------------------------------ fits, OT and FCS
def test_every_d_variant_is_fitted_from_earlier_seasons_only():
    evidence = make_evidence((2018, 2019, 2021, 2022))

    models = runner.fit_fold_models(evidence.loc[evidence.season.lt(2022)], 2022)

    assert models.train_seasons == (2018, 2019, 2021)
    assert set(models.d_models) == {"D", "D_plc", "D_noKey"}
    assert models.blocked == {}
    assert models.ot_counts["verified_ot"] > 0
    assert models.d_models["D_plc"].key_magnitudes == pl.KEY_MAGNITUDES_PLACEBO
    assert models.d_models["D_noKey"].key_magnitudes == pl.KEY_MAGNITUDES_NOKEY


def test_a_fold_refuses_evidence_from_its_own_or_later_seasons():
    evidence = make_evidence((2018, 2019, 2021, 2022))

    with pytest.raises(ValueError, match="strictly earlier"):
        runner.fit_fold_models(evidence, 2022)


def test_a_fold_needs_three_earlier_seasons():
    evidence = make_evidence((2018, 2019))

    with pytest.raises(ValueError, match="fewer than three"):
        runner.fit_fold_models(evidence, 2022)


def test_a_missing_verified_overtime_sample_blocks_every_d_arm():
    evidence = make_evidence(verified_ot=False)

    models = runner.fit_fold_models(evidence, 2022)
    built = runner.construct_arms(models, season_rows(2022), strict=False)

    assert models.d_models == {}
    assert set(models.blocked) == {"D", "D_plc", "D_noKey"}
    assert all(v.startswith("missing_overtime_sample") for v in models.blocked.values())
    assert not {"D", "D_plc", "D_noKey", "D_perm"} & set(built.pmfs)
    assert set(built.failures) >= {"D", "D_plc", "D_noKey"}


def test_quarantined_games_leave_the_regulation_and_overtime_fits():
    evidence = make_evidence()
    clean = evidence.loc[evidence.ot_status.ne("quarantined_ot")]

    with_q = runner.fit_fold_models(evidence, 2022).d_models["D"]
    without_q = runner.fit_fold_models(clean, 2022).d_models["D"]

    np.testing.assert_array_equal(with_q.ot_magnitudes, without_q.ot_magnitudes)
    np.testing.assert_allclose(with_q.ot_probs, without_q.ot_probs)
    assert (evidence.ot_status == "quarantined_ot").sum() > 0


def test_constructed_arms_keep_every_point_forecast_and_every_pmf_valid():
    evidence = make_evidence()
    rows = season_rows(2022)
    models = runner.fit_fold_models(evidence, 2022)

    built = runner.construct_arms(models, rows)

    np.testing.assert_array_equal(built.gaussians["A"][0], rows.mu.to_numpy())
    np.testing.assert_array_equal(built.gaussians["B"][0], rows.mu.to_numpy())
    np.testing.assert_array_equal(built.gaussians["B_perm"][0], rows.mu.to_numpy())
    for name in ("D", "D_plc", "D_noKey", "D_perm"):
        structure = runner.pmf_structure(built.pmfs[name], rows.mu.to_numpy())
        assert structure["max_abs_mean_gap"] <= 1e-8
        assert structure["max_tie_mass"] == 0.0
    assert not built.failures


def test_the_shuffled_scale_keeps_each_games_own_mean():
    models = runner.fit_fold_models(make_evidence(), 2022)
    rows = season_rows(2022)

    built = runner.construct_arms(models, rows)

    sigma_b, sigma_perm = built.gaussians["B"][1], built.gaussians["B_perm"][1]
    np.testing.assert_allclose(np.sort(sigma_b), np.sort(sigma_perm))
    assert not np.array_equal(sigma_b, sigma_perm)


def make_fcs(reasons, terms=None, applied=0, populations=None):
    n = len(reasons)
    return SimpleNamespace(
        parent=pd.DataFrame(
            {
                "population": populations or ["fbs_fcs"] * n,
                "fcs_suppressed_reason": reasons,
                "fcs_mean_term": terms if terms is not None else [None] * n,
                "fcs_mean_term_applied": [applied] * n,
            }
        )
    )


def test_fcs_rows_are_suppressed_with_the_phase_d_reason(monkeypatch):
    monkeypatch.setattr(d, "POPULATIONS", {"fbs_fbs": 0, "fbs_fcs": 3})

    receipt = runner.fcs_receipt(make_fcs([d.FCS_REASON] * 3))

    assert receipt["passed"] is True
    assert receipt["fcs_probability_rows"] == 0
    assert receipt["suppression_reason"] == d.FCS_REASON


@pytest.mark.parametrize(
    "change",
    [
        {"reasons": [d.FCS_REASON, None, d.FCS_REASON]},
        {"reasons": [d.FCS_REASON] * 3, "terms": [1.0, 1.0, 1.0]},
        {"reasons": [d.FCS_REASON] * 3, "applied": 1},
    ],
)
def test_an_unsuppressed_or_manufactured_fcs_term_fails(monkeypatch, change):
    monkeypatch.setattr(d, "POPULATIONS", {"fbs_fbs": 0, "fbs_fcs": 3})

    assert runner.fcs_receipt(make_fcs(**change))["passed"] is False


def test_overtime_status_maps_verified_and_quarantined_games():
    facts = pd.DataFrame(
        {
            "status": ["verified", "verified", "quarantined"],
            "overtime": [False, True, pd.NA],
        }
    )

    assert runner.ot_status(facts).tolist() == [
        "regulation",
        "verified_ot",
        "quarantined_ot",
    ]


def test_completed_counts_are_uncapped_and_ties_do_not_count_each_other():
    kick = pd.Timestamp("2022-09-01 12:00", tz="UTC")
    rows = []
    for i in range(14):  # team 1 plays 14 games, one per week
        rows.append((1, 100 + i, 1, 50 + i, kick + pd.Timedelta(days=7 * i)))
    rows.append((1, 200, 2, 3, kick))  # a second game at team 1's first kickoff
    schedule = pd.DataFrame(
        rows, columns=["season", "game_id", "home_id", "away_id", "kickoff_utc"]
    )

    counts = runner.completed_counts(schedule).set_index("game_id")
    kicks = d._completed_before(schedule)

    assert counts.home_completed[113] == 13  # uncapped
    assert counts.home_completed[100] == 0 and counts.home_completed[200] == 0
    for row in schedule.itertuples():
        stamp = np.datetime64(row.kickoff_utc.value, "ns")
        for side in ("home", "away"):
            expected = np.searchsorted(
                kicks[row.season, getattr(row, f"{side}_id")], stamp
            )
            assert counts.loc[row.game_id, f"{side}_completed"] == expected


# ------------------------------------------------------------------ the readiness gate
def good_folds(**change):
    evidence = make_evidence()
    models = runner.fit_fold_models(evidence, 2022)
    record, _ = runner.fold_receipt(models, season_rows(2022))
    record = {**record, **change}
    return {
        "folds": {"2022": record},
        "pooled_scale_cv": record["scale_cv"],
        "pooled_scale_control_discriminating": True,
    }


def ok_receipts():
    receipts = {n: {"passed": True} for n in runner.REQUIRED_STAGES}
    receipts["freeze-comparators"]["comparators"] = {"operational_v5": {"pinned": True}}
    return receipts


def gate(*, pins=None, receipts=None, folds=None, stale=(), fcs=None, clean=True):
    return runner.readiness_gate(
        pins=pins or {n: {"key": n, "sha256": "x"} for n in runner.REQUIRED_STAGES},
        receipts=receipts or ok_receipts(),
        folds=folds or good_folds(),
        parent_clean=clean,
        fcs=fcs or {"passed": True, "suppression_reason": d.FCS_REASON},
        stale=list(stale),
    )


def test_a_ready_gate_records_executed_and_passed_for_every_entry():
    result = gate()

    assert result["failures"] == []
    assert result["ready"] is True
    assert all(
        e["executed"] is True and e["passed"] is True
        for e in result["entries"].values()
    )


def test_a_stage_that_never_ran_is_not_executed_and_blocks_the_gate():
    pins = {n: {"key": n, "sha256": "x"} for n in runner.REQUIRED_STAGES}
    pins["verify-history"] = None
    receipts = {
        n: {"passed": True} for n in runner.REQUIRED_STAGES if n != "verify-history"
    }

    result = gate(pins=pins, receipts=receipts)

    entry = result["entries"]["stage_verify_history"]
    assert entry["executed"] is False and entry["passed"] is None
    assert result["entries"]["stages_pinned"]["passed"] is False
    assert result["ready"] is False


def test_a_stage_that_ran_and_failed_is_executed_but_not_passed():
    receipts = ok_receipts()
    receipts["verify-parent"] = {"passed": False}

    result = gate(receipts=receipts)

    entry = result["entries"]["stage_verify_parent"]
    assert entry["executed"] is True and entry["passed"] is False
    assert "stage_verify_parent" in result["failures"]


def test_a_missing_comparator_blocks_the_gate():
    receipts = ok_receipts()
    receipts["freeze-comparators"] = {"passed": True, "comparators": {}}

    result = gate(receipts=receipts)

    assert result["entries"]["comparator_pinned"]["executed"] is False
    assert result["ready"] is False


def test_a_stale_module_hash_blocks_the_gate():
    result = gate(stale=["verify-history: scripts/research/m.py"])

    assert result["entries"]["modules_current"]["passed"] is False
    assert result["ready"] is False


def test_a_fold_without_a_verified_overtime_sample_blocks_the_gate():
    evidence = make_evidence(verified_ot=False)
    models = runner.fit_fold_models(evidence, 2022)
    record, _ = runner.fold_receipt(models, season_rows(2022))
    folds = {
        "folds": {"2022": record},
        "pooled_scale_cv": 0.1,
        "pooled_scale_control_discriminating": True,
    }

    result = gate(folds=folds)

    assert result["entries"]["overtime_sample_per_fold"]["passed"] is False
    assert result["entries"]["fold_fits"]["passed"] is False
    assert result["ready"] is False


def test_a_pmf_construction_failure_blocks_the_gate():
    folds = good_folds(failures={"D": "DistributionError: tilt failed"})

    assert gate(folds=folds)["entries"]["pmf_construction"]["passed"] is False


def test_unsuppressed_fcs_or_outcome_columns_block_the_gate():
    assert gate(fcs={"passed": False, "suppression_reason": "x"})["ready"] is False
    assert gate(clean=False)["ready"] is False


@pytest.mark.parametrize(
    ("cv", "discriminating"), [(0.0, False), (0.02, False), (0.04, True), (0.15, True)]
)
def test_the_scale_control_flag_sits_at_tau(cv, discriminating):
    sigma = 17.0 * (1 + cv * np.array([-1.0, 1.0] * 50))

    assert pl.scale_control_discriminating(sigma) is discriminating


# ------------------------------------------------------------------ lab fixtures and refusals
def publish_lab(
    *,
    ready=True,
    comparator=True,
    pin_missing=None,
    phase_d_changed=False,
    stage_passes=True,
    entries=None,
    with_gate=True,
):
    """Five verification stages and a preflight stage over the temporary lab."""
    store = storage()
    pins = {}
    for name in runner.REQUIRED_STAGES:
        receipt = {"passed": stage_passes}
        if name == "freeze-comparators":
            receipt["comparators"] = {"operational_v5": {"pinned": comparator}}
        if name == "verify-parent":
            receipt["means"] = {"means_sha256": "0" * 64}
        if name == "power":
            receipt["joint_power"] = "unknown"
            receipt["advancement_simulation"] = {"statement": "Joint power is unknown."}
        stage, _ = runner.publish_receipts(
            store, name, COMMIT, {"receipt.json": receipt}, guard=False
        )
        pins[name] = {"key": stage.key, "sha256": stage.sha256}
    if pin_missing:
        pins[pin_missing] = None
    phase_d = {n: dict(p) for n, p in runner.PHASE_D_STAGES.items()}
    if phase_d_changed:
        phase_d["parent"]["sha256"] = "0" * 64
    gate_entries = entries or {
        "fits": {"executed": True, "passed": True, "detail": None}
    }
    gate_payload = {
        "entries": gate_entries,
        "ready": ready,
        "failures": [] if ready else ["fits"],
    }
    receipts = (
        {"readiness_gate.json": gate_payload} if with_gate else {"other.json": {}}
    )
    stage, _ = runner.publish_receipts(
        store,
        "preflight",
        COMMIT,
        receipts,
        {"stages": pins, "phase_d_stages": phase_d, "input_sha256": {"f": "0" * 64}},
    )
    return stage


def preflight_payload(stage=None):
    key = runner.stage_key("preflight", COMMIT)
    return storage().stage_at(key)[1]


def test_a_ready_set_of_stages_is_accepted(env):
    publish_lab()

    receipts = runner.verify_receipts(env, preflight_payload())

    assert set(receipts) == set(runner.REQUIRED_STAGES)


@pytest.mark.parametrize(
    ("lab", "message"),
    [
        ({"with_gate": False}, "Readiness gate is missing"),
        ({"ready": False}, "not ready"),
        (
            {"entries": {"fits": {"executed": True, "passed": False, "detail": None}}},
            "executed but not passed",
        ),
        (
            {"entries": {"fits": {"executed": False, "passed": None, "detail": None}}},
            "executed but not passed",
        ),
        ({"pin_missing": "freeze-comparators"}, "Unpinned stages"),
        ({"phase_d_changed": True}, "Unpinned stages"),
        ({"comparator": False}, "Missing comparator"),
        ({"stage_passes": False}, "did not pass"),
    ],
)
def test_verify_receipts_refuses_every_unready_state(lab, message, env):
    publish_lab(**lab)

    with pytest.raises(ValueError, match=message):
        runner.verify_receipts(env, preflight_payload())


def test_a_stale_import_graph_hash_is_refused(monkeypatch, env):
    publish_lab()
    monkeypatch.setattr(runner, "_module_sha256", lambda: {MODULE_PATH: "1" * 64})

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(env, preflight_payload())


def test_a_module_that_differs_from_head_is_refused(env):
    publish_lab()
    real = env.git_show

    def git_show(spec):
        return b"edited" if spec.endswith(MODULE_PATH) else real(spec)

    edited = replace(env, git_show=git_show)

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(edited, preflight_payload())


def test_declare_refuses_without_authorization_and_writes_nothing(env):
    publish_lab()

    with pytest.raises(PermissionError, match="--authorized"):
        runner.declare(env, runner.stage_key("preflight", COMMIT))
    with pytest.raises(PermissionError):
        runner.declare(env, runner.stage_key("preflight", COMMIT), authorized=False)

    assert not env.config_path.exists()


def test_the_command_line_refuses_declare_without_the_flag(env):
    with pytest.raises(SystemExit) as stop:
        runner.main(["declare"])

    assert stop.value.code == 2
    assert not env.config_path.exists()


def test_declare_with_a_ready_gate_pins_stages_modules_and_the_adoption_status(env):
    publish_lab()

    config = runner.declare(env, runner.stage_key("preflight", COMMIT), authorized=True)

    written = json.loads(env.config_path.read_text())
    assert written == config
    assert config["family"] == runner.FAMILY and config["expected_look"] == 12
    assert set(config["stages"]) == set(runner.REQUIRED_STAGES)
    assert config["modules"] == MODULES
    assert config["parent_adoption_status"] == "blocked_by_amendment_16"
    assert config["parent"] == runner.PHASE_D_STAGES["parent"]


@pytest.mark.parametrize(
    "lab",
    [
        {"ready": False},
        {"comparator": False},
        {"pin_missing": "power"},
        {"stage_passes": False},
    ],
)
def test_declare_refuses_a_failed_gate_before_writing(lab, env):
    publish_lab(**lab)

    with pytest.raises(ValueError):
        runner.declare(env, runner.stage_key("preflight", COMMIT), authorized=True)

    assert not env.config_path.exists()


def seed_ledger(count, family="other"):
    store = storage()
    for i in range(count):
        ledger.append(
            store,
            ledger.LedgerEntry(
                run_id=f"seed-{family}-{i}",
                commit="a" * 40,
                protocol_hash=sha256(PROTOCOL),
                family=family,
                arm="x",
                look_count=len(ledger.read_all(store, PROTOCOL_ID)) + 1,
                protocol_id=PROTOCOL_ID,
            ),
            protocol_reader=lambda commit: PROTOCOL,
        )
    return store


def declared_config(env, **lab):
    stage = publish_lab(**lab)
    payload = preflight_payload()
    config = runner.build_config(
        {"key": stage.key, "sha256": stage.sha256}, payload["metadata"]
    )
    env.config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def looks():
    return ledger.read_all(storage(), PROTOCOL_ID)


@pytest.mark.parametrize("command", ["score", "report", "export"])
def test_commands_refuse_without_a_declaration(command, env):
    seed_ledger(11)

    with pytest.raises(RuntimeError, match="declaration has not been written"):
        if command == "export":
            runner.export(env, Path("."))
        else:
            runner.run(env, Path("."), report=command == "report")

    assert len(looks()) == 11


@pytest.mark.parametrize(
    ("lab", "message"),
    [
        ({"ready": False}, "not ready"),
        (
            {"entries": {"fits": {"executed": True, "passed": False, "detail": None}}},
            "executed but not passed",
        ),
        ({"pin_missing": "verify-history"}, "Unpinned stages"),
        ({"comparator": False}, "Missing comparator"),
    ],
)
@pytest.mark.parametrize("command", ["score", "report", "export"])
def test_commands_refuse_a_blocked_gate_and_register_no_look(
    command, lab, message, env
):
    seed_ledger(11)
    declared_config(env, **lab)

    with pytest.raises(ValueError, match=message):
        if command == "export":
            runner.export(env, Path("."))
        else:
            runner.run(env, Path("."), report=command == "report")

    assert len(looks()) == 11


@pytest.mark.parametrize("command", ["score", "report", "export"])
def test_commands_refuse_a_stale_module_hash_and_register_no_look(
    command, monkeypatch, env
):
    seed_ledger(11)
    declared_config(
        env,
    )
    monkeypatch.setattr(runner, "_module_sha256", lambda: {MODULE_PATH: "1" * 64})

    with pytest.raises(ValueError, match="Stale dependencies|differs"):
        if command == "export":
            runner.export(env, Path("."))
        else:
            runner.run(env, Path("."), report=command == "report")

    assert len(looks()) == 11


def test_the_config_must_equal_the_preflight_stage(env):
    seed_ledger(11)
    config = declared_config(
        env,
    )
    config["seeds"] = {"bootstrap": 1, "replicates": 2}
    env.config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")

    with pytest.raises(ValueError, match="differs from the preflight stage"):
        runner.run(env, Path("."), report=False)

    assert len(looks()) == 11


# ------------------------------------------------------------------ the look
class StoppedError(Exception):
    pass


@pytest.fixture
def registered(monkeypatch, env):
    """A declared lab whose pre-look verification and scoring are replaced."""
    seed_ledger(11)
    declared_config(
        env,
    )
    seen = {}
    monkeypatch.setattr(runner, "verify_before_look", lambda *a, **k: SimpleNamespace())

    def compute(env, ctx, root):
        seen["looks_when_scoring_started"] = looks()
        raise StoppedError

    monkeypatch.setattr(runner, "compute_scoring", compute)
    return seen


def test_look_12_is_registered_before_any_candidate_statistic(registered, env):
    with pytest.raises(StoppedError):
        runner.run(env, Path("."), report=False)

    before = registered["looks_when_scoring_started"]
    assert len(before) == 12
    assert before[-1]["family"] == runner.FAMILY
    assert before[-1]["look_count"] == 12 and before[-1]["arm"] == runner.ARM
    assert before[-1]["run_id"] == f"phase-e-distributions-{COMMIT[:12]}"


def test_an_interrupted_run_resumes_under_the_same_look(registered, env):
    for _ in range(2):
        with pytest.raises(StoppedError):
            runner.run(env, Path("."), report=False)

    assert len(looks()) == 12
    assert [e["family"] for e in looks()].count(runner.FAMILY) == 1


def test_report_registers_no_look_and_needs_a_completed_scoring(registered, env):
    with pytest.raises(ValueError, match="no registered look"):
        runner.report(env, Path("."))
    assert len(looks()) == 11

    with pytest.raises(StoppedError):
        runner.score(env, Path("."))
    with pytest.raises(ValueError, match="no completed scoring stage"):
        runner.report(env, Path("."))
    assert len(looks()) == 12


@pytest.mark.parametrize("earlier", [10, 12])
def test_the_ledger_must_hold_exactly_eleven_looks_beforehand(
    monkeypatch, earlier, env
):
    seed_ledger(earlier)
    declared_config(
        env,
    )
    monkeypatch.setattr(runner, "verify_before_look", lambda *a, **k: SimpleNamespace())
    monkeypatch.setattr(
        runner, "compute_scoring", lambda *a, **k: pytest.fail("scored")
    )

    with pytest.raises(ValueError, match="Expected 11 earlier ledger looks"):
        runner.run(env, Path("."), report=False)

    assert len(looks()) == earlier


def test_a_changed_commit_refuses_to_resume_the_registered_look(registered, env):
    with pytest.raises(StoppedError):
        runner.run(env, Path("."), report=False)
    moved = replace(env, commit=lambda: "c" * 40)

    with pytest.raises(ValueError, match="differs|not committed|Module SHA"):
        runner.run(moved, Path("."), report=False)

    assert len(looks()) == 12


def test_a_second_family_look_is_refused(monkeypatch, env):
    seed_ledger(11)
    declared_config(
        env,
    )
    store = storage()
    config = runner.load_config(env)
    runner.register_look(env, config, report=False)
    ledger.append(
        store,
        ledger.LedgerEntry(
            run_id="again",
            commit="a" * 40,
            protocol_hash=sha256(PROTOCOL),
            family=runner.FAMILY,
            arm=runner.ARM,
            look_count=13,
            protocol_id=PROTOCOL_ID,
        ),
        protocol_reader=lambda commit: PROTOCOL,
    )

    with pytest.raises(ValueError, match="expected exactly one"):
        runner.register_look(env, config, report=False)


def stub_parent_stage(monkeypatch):
    """The Phase D parent stage is pinned by SHA and absent from a temporary lab."""
    real = runner.benchmarks.load_stage
    parent = runner.PHASE_D_STAGES["parent"]

    def load_stage(store, key, expected=None):
        if key == parent["key"]:
            return SimpleNamespace(key=key, sha256=parent["sha256"]), {}
        return real(store, key, expected)

    monkeypatch.setattr(runner.benchmarks, "load_stage", load_stage)


def complete_look(env, decision, metrics=None, folds=None, forecast=None):
    """A registered look whose scoring stage holds the given decision and metrics."""
    store = storage()
    entry = runner.register_look(env, runner.load_config(env), report=False)
    prefix = entry["metadata"]["output_prefix"]
    named = [
        ("decision.json", canonical_json(decision)),
        ("metrics.json", canonical_json(metrics or {})),
        ("folds.json", canonical_json(folds or {})),
    ]
    if forecast is not None:
        named.append(("forecast_rows.parquet", runner.benchmarks._parquet(forecast)))
    children = [store.write(key=f"{prefix}{n}", data=data) for n, data in named]
    store.publish_stage(
        stage="scoring", identity=entry["run_id"], children=children, metadata={}
    )
    return entry


@pytest.fixture
def declared(monkeypatch, env):
    """A declared lab at ledger count 11 with the parent stage stubbed."""
    monkeypatch.setattr(runner, "input_pins", lambda root: {"f": "0" * 64})
    stub_parent_stage(monkeypatch)
    seed_ledger(11)
    declared_config(env)
    return env


def test_export_refuses_without_a_registered_look_and_before_the_look_completes(
    declared,
):
    with pytest.raises(ValueError, match="export needs exactly one"):
        runner.export(declared, Path("."))

    runner.register_look(declared, runner.load_config(declared), report=False)
    with pytest.raises(ValueError, match="not complete"):
        runner.export(declared, Path("."))


def stage_children(stage_key):
    _, payload = storage().stage_at(stage_key)
    return {
        c["key"].rsplit("/", 1)[-1]: json.loads(
            storage().read_output(ResearchArtifact(**c))
        )
        for c in payload["children"]
        if c["key"].endswith(".json")
    }


COMMON_FIELDS = {
    "parent",
    "power_declaration",
    "exposure_statement",
    "parent_adoption_status",
    "look",
    "scoring_stage",
}


def test_export_without_a_finalist_writes_the_v5_stands_disposition(declared):
    complete_look(
        declared,
        {
            "finalists": [],
            "arms": {"A": {"advances": False, "reason": "not V5-eligible"}},
            "notes": [],
            "integrity": {"failed": {"A": "x"}, "invalidated_claims": {"A": ["A"]}},
        },
    )

    result = runner.export(declared, Path("."))

    assert result["disposition"] == "V5 stands" and result["finalists"] == []
    assert result["stage_key"].endswith("/disposition.json")
    handoff = stage_children(result["stage_key"])["handoff.json"]
    assert handoff["disposition"] == "V5 stands"
    assert COMMON_FIELDS <= set(handoff)
    assert handoff["parent_adoption_status"] == "blocked_by_amendment_16"
    assert handoff["power_declaration"]["joint_power"] == "unknown"
    assert handoff["exposure_statement"] == runner.EXPOSURE_STATEMENT
    assert handoff["integrity"]["failed"] == {"A": "x"}


def test_a_finalist_export_carries_the_same_common_fields(declared):
    forecast = pd.DataFrame(
        {
            "season": [2022],
            "week": [1],
            "game_id": [1],
            "home_team_id": [1],
            "away_team_id": [2],
            "mu": [3.0],
            "mu_total": [50.0],
            "g": [0.0],
            **{
                f"{arm}_{kind}": [0.5]
                for arm in ("V5", "A")
                for kind in ("win_prob", "lower", "upper")
            },
        }
    )
    complete_look(
        declared,
        {"finalists": ["A"], "arms": {}, "notes": []},
        {
            "comparisons": {"A>V5": {"mean": 0.2}},
            "v5_gates": {"A": {"eligible": True}},
            "amendment_16_controls_clearing_v5_gates": [],
            "scale_control": {},
        },
        {
            "2022": {
                "scale_a": 17.0,
                "scale": {},
                "d_models": {},
                "training_seasons": [2018],
            }
        },
        forecast,
    )

    result = runner.export(declared, Path("."))

    assert result["disposition"] == "finalists" and result["finalists"] == ["A"]
    handoff = stage_children(result["stage_key"])["handoff.json"]
    assert COMMON_FIELDS <= set(handoff)
    assert handoff["finalists"][0]["arm"] == "A"


# ------------------------------------------------------------------ scoring pieces
def scores_for(table, **sigmas):
    y = table.y.to_numpy(float)
    out = {"V5": runner.gaussian_scores(table.v5_mu, 18.0, y)}
    out["A"] = runner.gaussian_scores(table.mu, sigmas.get("A", 17.0), y)
    out["B"] = runner.gaussian_scores(table.mu, sigmas.get("B", 16.5), y)
    out["B_perm"] = runner.gaussian_scores(table.mu, sigmas.get("B_perm", 17.0), y)
    for name, sigma in (
        ("A_unitbin", 17.0),
        ("B_unitbin", 16.5),
        ("D", 16.5),
        ("D_plc", 16.5),
        ("D_noKey", 16.5),
        ("D_perm", 17.0),
        ("V5_unitbin", 18.0),
    ):
        center = table.v5_mu if name == "V5_unitbin" else table.mu
        out[name] = runner.pmf_scores(
            [pl.rounded_gaussian_pmf(m, sigma) for m in center], y
        )
    return out


def make_table(n_per_week=12, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for season in (2022, 2023, 2024, 2025):
        for week in range(1, 9):
            for slot in range(n_per_week):
                mu = rng.normal(5, 12)
                y = np.round(mu + rng.normal(0, 16.5))
                y = 1.0 if y == 0 else y
                total = 55 + rng.normal(0, 14)
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": season * 10000 + week * 100 + slot,
                        "home_team": slot,
                        "away_team": 50 + (slot + week) % 12,
                        "y": y,
                        "y_total": total,
                        "mu": mu,
                        "mu_total": 55.0,
                        "v5_mu": mu + rng.normal(0, 3),
                        "v5_total": 55.0 + rng.normal(0, 3),
                    }
                )
    return pd.DataFrame(rows)


def test_evaluate_arms_reports_every_comparison_gate_and_a_decision():
    table = make_table()

    result = runner.evaluate_arms(table, scores_for(table), scale_status=DISCRIMINATING)

    assert {"A>V5", "B>A", "B>B_perm", "D>A_unitbin", "D>B_unitbin", "D>D_plc"} <= set(
        result["comparisons"]
    )
    assert set(result["v5_gates"]) == {"A", "B", "D", "B_perm", "D_perm"}
    assert set(result["decision"]["arms"]) == {"A", "B", "D", "E"}
    assert "deferred" in result["decision"]["arms"]["E"]["reason"]
    assert len(result["decision"]["finalists"]) <= 2
    assert result["parent_adoption_status"] == "blocked_by_amendment_16"
    assert result["exploratory"] is True
    json.dumps(result, default=float)  # serializable apart from numpy scalars


def test_the_registered_d_comparison_uses_integer_crps_against_the_analytic_v5_crps():
    table = make_table()
    scores = scores_for(table)

    result = runner.evaluate_arms(table, scores, scale_status=DISCRIMINATING)

    expected = float((scores["V5"].crps - scores["D"].crps).mean())
    assert result["comparisons"]["D>V5"]["mean"] == pytest.approx(expected)
    unit = float((scores["V5_unitbin"].crps - scores["D"].crps).mean())
    assert result["comparisons"]["D>V5_unitbin"]["mean"] == pytest.approx(unit)


def test_a_tied_scored_game_is_refused():
    table = make_table().assign(y=lambda f: f.y.where(f.index != 0, 0.0))

    with pytest.raises(ValueError, match="tied"):
        runner.evaluate_arms(
            table, scores_for(make_table()), scale_status=DISCRIMINATING
        )


def test_mae_gates_flag_a_season_or_early_week_regression():
    table = make_table()
    good = table.assign(v5_mu=table.mu + 5.0, v5_total=table.mu_total + 5.0)
    bad = table.assign(
        v5_mu=table.y, v5_total=table.y_total
    )  # V5 is perfect, so every arm is worse

    assert runner.mae_gates(good)["margin"]["ok"] is True
    assert runner.mae_gates(bad)["margin"]["ok"] is False
    assert runner.mae_gates(bad)["total"]["ok"] is False


def test_means_hash_ignores_row_order_and_detects_a_changed_mean():
    parent = pd.DataFrame(
        {
            "season": [2022, 2022, 2023],
            "week": [1, 1, 2],
            "game_id": [3, 1, 2],
            "mu_margin": [1.0, 2.0, 3.0],
            "mu_total": [50.0, 51.0, 52.0],
        }
    )

    shuffled = parent.sample(frac=1.0, random_state=1)
    changed = parent.assign(mu_total=parent.mu_total + 1e-12)

    assert runner.means_hash(parent) == runner.means_hash(shuffled)
    assert runner.means_hash(parent) != runner.means_hash(changed)


def test_v5_prequential_check_flags_a_file_trained_on_its_own_season():
    def frame(season, trained, count):
        rows = []
        for target in ("margin", "total"):
            rows.append(
                {
                    "season": season,
                    "target": target,
                    "training_seasons": trained,
                    "calibration_count": count,
                    "variance": 300.0,
                }
            )
        return pd.DataFrame(rows * 3)

    good = runner.v5_prequential_receipt(
        frame(2018, "2015,2016,2017", 800), frame(2022, "2015,2018,2021", 2500)
    )
    leaked = runner.v5_prequential_receipt(
        frame(2018, "2015,2016,2018", 800), frame(2022, "2015,2018,2021", 2500)
    )

    assert good["passed"] is True
    assert leaked["passed"] is False and leaked["problems"] == [
        "2018/margin",
        "2018/total",
    ]


def test_stage_pins_name_the_phase_d_parent_scoring_history_and_preflight_stages():
    assert set(runner.PHASE_D_STAGES) == {"parent", "scoring", "history", "preflight"}
    assert runner.PHASE_D_STAGES["parent"]["key"].endswith(
        "phase-d-parent-70b2483344b4/parent.json"
    )
    assert runner.EXPECTED_LOOK == 12 and runner.FAMILY.endswith(
        "predictive_distributions"
    )


# ------------------------------------------------------------------ safeguards
def test_tests_use_a_temporary_lab_and_never_the_real_declaration(env):
    assert runner.benchmarks._local_storage().output.root.is_relative_to(
        Path(os.environ["CFB_LAB_LOCAL_ROOT"]).resolve()
    )
    assert "cfb_ratings_lab_v6" not in os.environ["CFB_LAB_LOCAL_ROOT"]
    assert env.config_path != REAL_CONFIG
    assert (
        REAL_CONFIG.read_bytes() if REAL_CONFIG.exists() else None
    ) == REAL_CONFIG_AT_IMPORT
    assert REAL_CONFIG.name == "phase_e_distributions.json"


# ------------------------------------------------------------------ the environment
def test_the_real_environment_wires_the_production_defaults(monkeypatch):
    monkeypatch.setattr(runner, "CONFIG", Path("/nonexistent/config.json"))

    real = runner.Environment.real()

    assert real.config_path == Path("/nonexistent/config.json")
    assert real.protocol_reader is runner.PROTOCOL_READER
    assert real.load_context is runner.load_context
    assert real.v5_frame is runner._v5_frame
    assert real.input_pins is runner.input_pins
    assert real.protocol_id is runner.protocol_id
    assert real.storage.output.root.is_relative_to(
        Path(os.environ["CFB_LAB_LOCAL_ROOT"]).resolve()
    )


def test_there_is_no_implicit_default_environment():
    with pytest.raises(TypeError):
        runner.Environment()  # every field must be injected explicitly


# ------------------------------------------------------------------ scale control wording
def scaled_rows_and_models(cv):
    models = runner.fit_fold_models(make_evidence(), 2022)
    rows = season_rows(2022, n=40)
    pattern = np.where(np.arange(len(rows)) % 3 == 0, 1.0, -1.0) * (
        np.arange(len(rows)) % 5 + 1
    )
    sigma = 17.0 * (1 + cv * pattern / pattern.std())
    stub = SimpleNamespace(sigma=lambda mu, g: sigma)
    return rows, replace(models, scale=stub), sigma


@pytest.mark.parametrize(
    ("cv", "status"),
    [
        (0.0, "constant"),
        (0.02, "non_discriminating"),
        (0.04, "discriminating"),
        (0.15, "discriminating"),
    ],
)
def test_the_scale_control_wording_follows_the_cv_at_runner_level(cv, status):
    rows, models, sigma = scaled_rows_and_models(cv)
    built = runner.construct_arms(models, rows)
    table = make_table()
    report = runner.scale_control_report({"2022": sigma})

    result = runner.evaluate_arms(table, scores_for(table), scale_status=report)

    assert report == {"pooled": status, "2022": status}
    assert pl.scale_control_status(built.gaussians["B"][1]) == status
    permuted_same = np.array_equal(
        built.gaussians["B_perm"][1], built.gaussians["B"][1]
    )
    d_same = all(
        np.array_equal(a.probs, b.probs)
        for a, b in zip(built.pmfs["D_perm"], built.pmfs["D"], strict=True)
    )
    assert permuted_same is d_same is (status == "constant")
    wording = result["scale_control"]["d_perm_status"]
    assert result["scale_control"]["status"] == report
    assert ("identical" in wording) is (status == "constant")
    assert "identical by construction" not in wording
    if status == "non_discriminating":
        assert "non-discriminating" in wording and "differs from D" in wording


# ------------------------------------------------------------------ evaluation reporting
def with_stage_column(table):
    return table.assign(g=np.arange(len(table)) % 8)


def test_paired_summaries_cover_crps_log_loss_and_brier_on_every_comparison():
    table = with_stage_column(make_table())

    scores = scores_for(table)

    result = runner.evaluate_arms(table, scores, scale_status=DISCRIMINATING)

    fields = {
        "per_game_sd",
        "game_level_se",
        "block_se",
        "mde_observed",
        "mde_projected",
        "block_ci95",
        "p_value",
    }
    assert set(result["comparisons"]) == {
        n
        for n, (simple, cx) in runner.COMPARISONS.items()
        if {simple, cx} <= set(scores)
    }
    for name, comparison in result["comparisons"].items():
        assert fields <= set(comparison), name
        for metric in ("log_loss", "brier"):
            assert fields <= set(comparison[metric]), (name, metric)
    unit = result["comparisons"]["B>A"]
    assert unit["mde_observed"] == pytest.approx(2.8016 * unit["block_se"], rel=1e-3)
    assert unit["mde_projected"] == pytest.approx(
        unit["mde_observed"] * np.sqrt(unit["n"] / runner.TARGET_GAMES)
    )


def test_stage_quartile_season_and_early_week_slices_partition_the_scored_games():
    table = with_stage_column(make_table())

    slices = runner.evaluate_arms(
        table, scores_for(table), scale_status=DISCRIMINATING
    )["slices"]

    stages = slices["completed_game_stages"]
    assert set(stages) == {"0-2", "3", "4+"}
    assert sum(s["n"] for s in stages.values()) == len(table)
    assert stages["3"]["n"] == int((table.g == 3).sum())
    assert slices["early_weeks_le_4"]["n"] == int(table.week.le(4).sum())
    assert set(slices["by_season"]) == {"2022", "2023", "2024", "2025"}
    quartiles = slices["predicted_gap_quartiles"]["quartiles"]
    assert sum(q["n"] for q in quartiles.values()) == len(table)
    assert quartiles["unassigned"]["n"] == int(table.season.eq(2022).sum())
    assert {"crps", "log_loss", "brier", "crps_gain_vs_v5"} <= set(stages["4+"]["A"])


def test_quartile_boundaries_use_strictly_earlier_seasons_only():
    table = make_table()
    poisoned = table.assign(mu=table.mu.where(table.season.lt(2024), 500.0))

    clean_cuts = runner.earlier_gap_boundaries(table)
    poisoned_cuts = runner.earlier_gap_boundaries(poisoned)

    assert 2022 not in clean_cuts
    assert clean_cuts[2023] == poisoned_cuts[2023]
    assert clean_cuts[2024] == poisoned_cuts[2024]
    assert clean_cuts[2025] != poisoned_cuts[2025]
    first = table.loc[table.season.eq(2022), "mu"].abs()
    assert clean_cuts[2023] == [float(q) for q in np.quantile(first, [0.25, 0.5, 0.75])]


def test_signed_key_margin_frequencies_compare_observed_with_predicted():
    table = make_table()
    scores = scores_for(table)

    report = runner.evaluate_arms(table, scores, scale_status=DISCRIMINATING)[
        "key_margins"
    ]

    y = table.y.to_numpy()
    assert report["observed"]["plus_3"] == pytest.approx(float((y == 3).mean()))
    assert report["observed"]["within_3"] == pytest.approx(float((abs(y) <= 3).mean()))
    assert set(report["predicted"]) >= {
        "D",
        "D_plc",
        "D_noKey",
        "A_unitbin",
        "B_unitbin",
    }
    assert "A" not in report["predicted"]  # analytic arms have no PMF
    gap = report["predicted_minus_observed"]["D"]["minus_7"]
    assert gap == pytest.approx(
        report["predicted"]["D"]["minus_7"] - report["observed"]["minus_7"]
    )


def test_reliability_and_interval_diagnostics_are_reported_per_arm():
    table = make_table()

    result = runner.evaluate_arms(table, scores_for(table), scale_status=DISCRIMINATING)

    for arm in ("V5", "A", "B", "D"):
        bins = result["reliability"][arm]
        assert sum(b["n"] for b in bins) == len(table)
        interval = result["intervals"][arm]
        assert interval["coverage"] + interval["below_rate"] + interval[
            "above_rate"
        ] == (pytest.approx(1.0))
        assert set(interval["coverage_by_season"]) == {"2022", "2023", "2024", "2025"}


def test_spa_and_mcs_run_on_the_shared_index_for_crps_and_win_log_loss():
    from cks_picks_cfb.ratings_lab import multiple_comparisons, scoring

    table = make_table()
    scores = scores_for(table)
    blocks, index = d.shared_index(table)

    result = runner.evaluate_arms(table, scores, scale_status=DISCRIMINATING)["spa_mcs"]

    assert result["reported_only"] is True
    expected = multiple_comparisons.spa(
        scores["V5"].crps,
        {a: scores[a].crps for a in ("A", "B", "D")},
        blocks,
        index,
    )
    assert result["crps"]["spa"]["statistic"] == pytest.approx(expected["statistic"])
    assert set(result["crps"]["spa"]["arms"]) == {"A", "B", "D"}
    assert set(result["crps"]["mcs"]["pvalues"]) == {"V5", "A", "B", "D"}
    assert result["crps"]["mcs_alpha"] == d.MCS_ALPHA
    home_win = (table.y.to_numpy() > 0).astype(float)
    loss = {a: scoring.log_loss(scores[a].win_prob, home_win) for a in scores}
    expected_ll = multiple_comparisons.spa(
        loss["V5"], {a: loss[a] for a in ("A", "B", "D")}, blocks, index
    )
    assert result["win_log_loss"]["spa"]["statistic"] == pytest.approx(
        expected_ll["statistic"]
    )


def test_the_dropped_rule_sensitivity_is_reported_and_decides_nothing():
    table = make_table()

    decision = runner.evaluate_arms(
        table, scores_for(table), scale_status=DISCRIMINATING
    )["decision"]

    dropped = decision["dropped_rule_sensitivity"]
    assert dropped["holm_family"] == "dropped" and dropped["reported_only"] is True
    assert set(dropped["arms"]) == {"A", "B", "D", "E"}
    assert set(decision["arms"]) == {"A", "B", "D", "E"}


def test_the_null_fwer_comparison_is_a_synthetic_diagnostic_in_the_power_receipt():
    receipt = runner.power_receipt(None)

    rows = receipt["null_fwer_comparison"]["rows"]
    assert len(rows) == 9
    assert {"fwer_fixed", "fwer_dropped"} <= set(rows[0])
    cells = receipt["advancement_simulation"]["cells"]
    assert {"p_B_dropped", "p_any_dropped"} <= set(cells[0])


def test_fbs_fcs_gets_point_mae_only_with_probabilities_suppressed():
    parent = pd.DataFrame(
        {
            "season": [2022, 2022, 2022],
            "week": [1, 1, 2],
            "game_id": [1, 2, 3],
            "population": ["fbs_fcs", "fbs_fcs", "fbs_fbs"],
            "mu_margin": [20.0, 30.0, 3.0],
            "mu_total": [60.0, 62.0, 50.0],
        }
    )
    outcomes = pd.DataFrame(
        {
            "season": [2022, 2022, 2022],
            "week": [1, 1, 2],
            "game_id": [1, 2, 3],
            "actual_home": [40, 31, 20],
            "actual_away": [10, 0, 17],
        }
    )
    v5 = pd.DataFrame(
        {
            "season": [2022, 2022],
            "game_id": [1, 2],
            "target": ["margin", "margin"],
            "prediction": [25.0, 25.0],
        }
    )
    stub = replace(
        runner.Environment(
            storage=None,
            config_path=Path("."),
            commit=lambda: COMMIT,
            git_show=lambda spec: b"",
            protocol_reader=lambda c: b"",
            load_context=lambda *a: None,
            v5_frame=lambda root, name: v5,
            input_pins=lambda root: {},
            protocol_id=lambda: PROTOCOL_ID,
        )
    )

    report = runner.fcs_point_report(
        stub, SimpleNamespace(parent=parent, outcomes=outcomes), Path(".")
    )

    assert report["games"] == 2
    assert report["probabilities"] == "suppressed"
    assert report["suppression_reason"] == d.FCS_REASON
    assert report["margin_mae"]["blend"] == pytest.approx((10 + 1) / 2)
    assert report["margin_mae"]["v5"] == pytest.approx((5 + 6) / 2)
    assert report["total_mae"]["v5"] is None and report["total_mae"]["v5_games"] == 0


# ------------------------------------------------------------------ integrity propagation
@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        ({"D_plc"}, {"D": ["D_plc"]}),
        ({"A_unitbin"}, {"D": ["A_unitbin"]}),
        ({"B_unitbin"}, {"D": ["B_unitbin"]}),
        ({"D"}, {"D": ["D"]}),
        ({"B"}, {"B": ["B"]}),
        ({"A"}, {"A": ["A"], "B": ["A"]}),
        ({"B_perm"}, {"B": ["B_perm"]}),
        ({"V5"}, {"A": ["V5"], "B": ["V5"], "D": ["V5"]}),
        (
            {"outcomes"},
            {"A": ["outcomes"], "B": ["outcomes"], "D": ["outcomes"]},
        ),
        ({"D_perm"}, {}),
        ({"D_noKey"}, {}),
        ({"V5_unitbin"}, {}),
        (set(), {}),
    ],
)
def test_a_failed_required_arm_invalidates_exactly_the_claims_that_depend_on_it(
    failed, expected
):
    assert runner.invalidated_claims(failed) == expected


def advancing_scores(table):
    """V5 is weak; A and the controls are wide, B and the D arms are well scaled."""
    y = table.y.to_numpy(float)
    sigma = {
        "A": 25.0,
        "B": 16.5,
        "B_perm": 25.0,
        "A_unitbin": 25.0,
        "B_unitbin": 25.0,
        "D": 16.5,
        "D_plc": 25.0,
        "D_noKey": 16.5,
        "D_perm": 25.0,
    }
    weak = table.mu + np.random.default_rng(1).normal(0, 6, len(table))
    table["v5_mu"] = weak
    out = {"V5": runner.gaussian_scores(weak, 30.0, y)}
    for arm in ("A", "B", "B_perm"):
        out[arm] = runner.gaussian_scores(table.mu, sigma[arm], y)
    for arm in ("A_unitbin", "B_unitbin", "D", "D_plc", "D_noKey", "D_perm"):
        out[arm] = runner.pmf_scores(
            [pl.rounded_gaussian_pmf(m, sigma[arm]) for m in table.mu], y
        )
    out["V5_unitbin"] = runner.pmf_scores(
        [pl.rounded_gaussian_pmf(m, 30.0) for m in weak], y
    )
    return out


@pytest.fixture(scope="module")
def case():
    """One scored table with its advancing scores, built once for the module."""
    table = make_table(n_per_week=40)
    return table, advancing_scores(table)


def evaluate_with(case, integrity=None, scores=None):
    table, built = case
    return runner.evaluate_arms(
        table, scores or built, scale_status=DISCRIMINATING, integrity=integrity
    )


def test_the_integrity_scenario_baseline_advances_b_and_d(case):
    baseline = evaluate_with(case)

    arms = baseline["decision"]["arms"]
    assert arms["B"]["advances"] and arms["D"]["advances"]
    assert set(baseline["decision"]["finalists"]) == {"B", "D"}
    assert baseline["integrity"]["invalidated_claims"] == {}


@pytest.mark.parametrize(
    ("failed", "invalid", "finalists"),
    [
        ("D_plc", {"D"}, {"B"}),  # an isolated control arm of D
        ("A_unitbin", {"D"}, {"B"}),
        ("B_unitbin", {"D"}, {"B"}),
        ("B_perm", {"B"}, {"D"}),  # the control of B
        ("A", {"A", "B"}, {"D"}),  # the comparator of B
        ("D", {"D"}, {"B"}),  # the arm itself
        ("V5", {"A", "B", "D"}, set()),  # shared
        ("outcomes", {"A", "B", "D"}, set()),  # shared
        ("D_perm", set(), {"B", "D"}),  # reported-only control
    ],
)
def test_integrity_failures_block_only_dependent_claims_and_keep_the_evidence(
    case, failed, invalid, finalists
):
    baseline = evaluate_with(case)

    result = evaluate_with(case, {failed: "scoring_convergence: forced"})

    assert set(result["integrity"]["invalidated_claims"]) == invalid
    assert set(result["decision"]["finalists"]) == finalists
    for claim in invalid:
        arm = result["decision"]["arms"][claim]
        assert arm["advances"] is False and "integrity_failure" in arm["reason"]
    for claim in {"A", "B", "D"} - invalid:
        assert result["decision"]["arms"][claim] == baseline["decision"]["arms"][claim]
    assert result["comparisons"] == baseline["comparisons"]  # nothing substituted
    assert result["integrity"]["failed"] == {failed: "scoring_convergence: forced"}


def test_non_finite_scores_are_an_integrity_failure_for_that_arm(case):
    _, built = case
    crps = built["D_plc"].crps.copy()
    crps[0] = np.nan
    scores = {**built, "D_plc": replace(built["D_plc"], crps=crps)}

    result = evaluate_with(case, scores=scores)

    assert result["integrity"]["failed"] == {"D_plc": "non_finite_scores"}
    assert set(result["integrity"]["invalidated_claims"]) == {"D"}
    assert not any("D_plc" in name for name in result["comparisons"])
    assert result["decision"]["arms"]["B"]["advances"] is True
    assert set(result["spa_mcs"]["crps"]["spa"]["arms"]) == {"A", "B", "D"}


def test_a_failed_arm_leaves_the_spa_and_mcs_sets(case):
    result = evaluate_with(case, {"D": "x"})

    assert set(result["spa_mcs"]["crps"]["spa"]["arms"]) == {"A", "B"}
    assert set(result["spa_mcs"]["crps"]["mcs"]["pvalues"]) == {"V5", "A", "B"}
    assert "unavailable" in evaluate_with(case, {"V5": "x"})["spa_mcs"]["crps"]


# ------------------------------------------------------------------ scoring-time convergence
def frozen_unit_bin(mu, sigma, half_width):
    build = pl.rounded_gaussian_builder(mu, sigma)
    return build, build(half_width)


def test_a_frozen_forecast_that_is_wide_enough_passes_and_is_never_rebuilt():
    build, frozen = frozen_unit_bin(3.0, 17.0, 200)

    summaries, failures = runner.scoring_time_convergence(
        {"A_unitbin": [build]}, {"A_unitbin": [frozen]}, np.array([12.0])
    )

    assert failures == {}
    assert summaries["A_unitbin"]["games_over_tolerance"] == 0
    assert len(frozen.support) == 401  # the frozen PMF object is untouched


def test_a_too_narrow_frozen_support_fails_the_arm_without_changing_the_forecast():
    build, frozen = frozen_unit_bin(3.0, 17.0, 12)
    before = (frozen.support.copy(), frozen.probs.copy())

    summaries, failures = runner.scoring_time_convergence(
        {"D": [build]}, {"D": [frozen]}, np.array([30.0])
    )

    assert "scoring_convergence" in failures["D"]
    assert summaries["D"]["games_over_tolerance"] == 1
    assert summaries["D"]["outcomes_outside_frozen_support"] == 1
    np.testing.assert_array_equal(frozen.support, before[0])
    np.testing.assert_array_equal(frozen.probs, before[1])


def test_the_scoring_tolerance_is_the_in_forecast_convergence_tolerance():
    assert runner.SCORING_CONVERGENCE_TOL == pl.CONVERGENCE_TOL == 1e-8


def test_built_arms_pass_the_scoring_time_check_on_real_constructions():
    models = runner.fit_fold_models(make_evidence(), 2022)
    rows = season_rows(2022, n=12)
    built = runner.construct_arms(models, rows)
    y = np.round(rows.mu.to_numpy() + 5.0)

    summaries, failures = runner.scoring_time_convergence(
        runner.arm_builders(models, rows, built), built.pmfs, y
    )

    assert failures == {}
    assert set(summaries) == set(runner.CONVERGENCE_ARMS) - {"V5_unitbin"}


# ------------------------------------------------------------------ score, report and runtime
def synthetic_scored_table(n=24, seed=11):
    rng = np.random.default_rng(seed)
    rows = []
    for season in runner.SCORED:
        for i in range(n):
            mu = rng.normal(4, 11)
            y = np.round(mu + rng.normal(0, 16))
            y = 1.0 if y == 0 else y
            total = 55 + rng.normal(0, 12)
            rows.append(
                {
                    "season": season,
                    "week": 1 + i % 8,
                    "game_id": season * 1000 + i,
                    "home_team_id": i % 10,
                    "away_team_id": 20 + (i + season) % 10,
                    "mu": mu,
                    "mu_total": 55.0,
                    "g": float(rng.integers(0, 12)),
                    "sigma_a": 17.0,
                    "actual_home": (total + y) / 2,
                    "actual_away": (total - y) / 2,
                    "y": y,
                    "y_total": total,
                    "v5_mu": mu + rng.normal(0, 3),
                    "v5_total": 55.0 + rng.normal(0, 3),
                    "v5_sigma": 18.0,
                }
            )
    return pd.DataFrame(rows).assign(
        home_team=lambda f: f.home_team_id, away_team=lambda f: f.away_team_id
    )


@pytest.fixture
def scorable(monkeypatch, env):
    """A declared lab whose evidence and scored rows are synthetic; everything else real."""
    evidence = make_evidence((2018, 2019, 2021, 2022, 2023, 2024), n=100)
    table = synthetic_scored_table()
    monkeypatch.setattr(runner, "evidence_table", lambda ctx: evidence)
    monkeypatch.setattr(runner, "scoring_table", lambda env, ctx, root: table)
    monkeypatch.setattr(runner, "fcs_point_report", lambda env, ctx, root: {"games": 0})
    monkeypatch.setattr(runner, "verify_before_look", lambda *a, **k: SimpleNamespace())
    seed_ledger(11)
    declared_config(env)
    return env


def scoring_children(result):
    _, payload = storage().stage_at(result["scoring_stage"]["key"])
    return {c["key"].rsplit("/", 1)[-1]: c["sha256"] for c in payload["children"]}


def test_score_returns_every_output_hash_and_report_reproduces_them(scorable):
    scored = runner.score(scorable, Path("."))

    assert set(scored["output_sha256"]) == set(runner.OUTPUT_NAMES)
    assert scoring_children(scored) == scored["output_sha256"]
    reported = runner.report(scorable, Path("."))
    assert reported["reproduced"] is True
    assert reported["output_sha256"] == scored["output_sha256"]
    assert reported["scoring_stage"] == scored["scoring_stage"]
    assert len(looks()) == 12


def test_a_second_score_is_refused_and_registers_nothing(scorable):
    runner.score(scorable, Path("."))

    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.score(scorable, Path("."))

    assert len(looks()) == 12


def test_report_refuses_outputs_that_do_not_reproduce(scorable, monkeypatch):
    runner.score(scorable, Path("."))
    real = runner.compute_scoring

    def drifted(*args):
        result = real(*args)
        result["folds"] = {**result["folds"], "drift": 1}
        return result

    monkeypatch.setattr(runner, "compute_scoring", drifted)

    with pytest.raises(ValueError, match="does not reproduce"):
        runner.report(scorable, Path("."))


def test_runtime_lives_in_its_own_file_outside_the_scientific_outputs(scorable):
    scored = runner.score(scorable, Path("."))

    names = set(scoring_children(scored))
    assert "runtime.json" not in names
    runtime = json.loads(storage().output.read(scored["runtime"]["key"]))
    assert runtime["command"] == "score" and runtime["wall_seconds"] >= 0
    for name in runner.OUTPUT_NAMES:
        if name.endswith(".json"):
            text = storage().output.read(
                next(
                    c["key"]
                    for c in storage().stage_at(scored["scoring_stage"]["key"])[1][
                        "children"
                    ]
                    if c["key"].endswith(name)
                )
            )
            assert b"wall_seconds" not in text and b"runtime" not in text
    assert "wall_seconds" not in scored["output_sha256"]


def test_scientific_outputs_are_byte_identical_between_repeated_runs(scorable):
    entry = {k: "x" for k in ("run_id", "commit", "protocol_hash", "family", "arm")} | {
        "look_count": 12
    }

    first = runner.serialize_outputs(
        runner.compute_scoring(scorable, None, None), entry
    )
    second = runner.serialize_outputs(
        runner.compute_scoring(scorable, None, None), entry
    )

    assert first == second
    metrics = json.loads(first["metrics.json"])
    assert metrics["ledger"]["look_count"] == 12
    assert set(metrics["ledger"]) == {
        "run_id",
        "commit",
        "protocol_hash",
        "family",
        "arm",
        "look_count",
    }
    assert b"wall_seconds" not in b"".join(first.values())
    assert {"spa_mcs", "null_fwer_comparison", "slices", "integrity"} <= set(metrics)


def test_a_convergence_failure_at_scoring_time_keeps_the_forecasts_and_blocks_d(
    scorable, monkeypatch
):
    clean = runner.compute_scoring(scorable, None, None)
    monkeypatch.setattr(runner, "SCORING_CONVERGENCE_TOL", -1.0)  # everything fails

    forced = runner.compute_scoring(scorable, None, None)

    integrity = forced["metrics"]["integrity"]
    assert set(integrity["failed"]) == set(runner.CONVERGENCE_ARMS)
    assert set(integrity["invalidated_claims"]) == {"D"}
    assert forced["metrics"]["decision"]["arms"]["D"]["advances"] is False
    pd.testing.assert_frame_equal(forced["forecast_rows"], clean["forecast_rows"])
    pd.testing.assert_frame_equal(forced["paired_scores"], clean["paired_scores"])
    assert forced["metrics"]["comparisons"] == clean["metrics"]["comparisons"]


def test_a_construction_failure_during_score_is_an_arm_integrity_failure(
    scorable, monkeypatch
):
    clean = runner.compute_scoring(scorable, None, None)
    real = pl.d_pmf

    def fails_for_the_placebo(model, mu, sigma):
        if tuple(model.key_magnitudes) == pl.KEY_MAGNITUDES_PLACEBO:
            raise pl.DistributionError("forced construction failure")
        return real(model, mu, sigma)

    monkeypatch.setattr(pl, "d_pmf", fails_for_the_placebo)

    forced = runner.compute_scoring(scorable, None, None)

    metrics = forced["metrics"]
    assert set(metrics["integrity"]["failed"]) == {"D_plc"}
    assert "forced construction failure" in metrics["integrity"]["failed"]["D_plc"]
    assert set(metrics["integrity"]["invalidated_claims"]) == {"D"}
    assert metrics["decision"]["arms"]["D"]["advances"] is False
    assert "integrity_failure" in metrics["decision"]["arms"]["D"]["reason"]
    assert not any("D_plc" in name for name in metrics["comparisons"])
    assert "D_plc_win_prob" not in forced["forecast_rows"]
    assert metrics["decision"]["arms"]["B"] == clean["metrics"]["decision"]["arms"]["B"]


def test_a_shared_outcome_failure_blocks_every_disposition_and_scores_nothing(
    scorable, monkeypatch
):
    table = synthetic_scored_table()
    table.loc[0, "y"] = np.nan
    monkeypatch.setattr(runner, "scoring_table", lambda env, ctx, root: table)

    result = runner.compute_scoring(scorable, None, None)

    metrics = result["metrics"]
    assert metrics["decision"]["finalists"] == []
    assert set(metrics["integrity"]["invalidated_claims"]) == {"A", "B", "D"}
    assert metrics["integrity"]["failed"] == {"outcomes": "non_finite_outcome"}
    assert all(not a["advances"] for a in metrics["decision"]["arms"].values())
    assert "comparisons" in metrics and metrics["comparisons"] == {}
