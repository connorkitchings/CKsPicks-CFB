"""Phase E runner: refusals, leakage tests, gate semantics and the look-12 order.

Every test runs on synthetic frames and a temporary lab root; none reads
`~/cfb_ratings_lab_v6`, and none writes the real declaration file.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from scripts.research import phase_d_selection as d
from scripts.research import phase_e_distributions as runner

COMMIT = "b" * 40
PROTOCOL = b"protocol_id: test_protocol\nledger:\n  fields: []\n"
PROTOCOL_ID = "test_protocol"
MODULE_PATH = "scripts/research/m.py"
MODULE_BYTES = b"module"
MODULES = {MODULE_PATH: sha256(MODULE_BYTES)}
REAL_CONFIG = runner.CONFIG


# ------------------------------------------------------------------ isolation
@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """A temporary lab, a temporary declaration, a fake git and a fixed module graph."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    lab = tmp_path / "lab"
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(lab))
    monkeypatch.setattr(runner, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(runner, "_module_sha256", lambda: dict(MODULES))
    protocol = tmp_path / "protocol.yaml"
    protocol.write_bytes(PROTOCOL)
    monkeypatch.setattr(runner, "PROTOCOL_FILE", protocol)
    monkeypatch.setattr(runner, "PROTOCOL_READER", lambda commit: PROTOCOL)
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: COMMIT)

    def git(*args):
        if args[0] == "show":
            path = args[1].split(":", 1)[1]
            if path == runner.CONFIG_IN_REPO:
                return runner.CONFIG.read_bytes()
            if path == MODULE_PATH:
                return MODULE_BYTES
            raise AssertionError(f"unexpected git show {path}")
        if args[:2] == ("rev-parse", "HEAD"):
            return COMMIT.encode()
        raise AssertionError(f"unexpected git {args}")

    monkeypatch.setattr(runner.benchmarks, "_git", git)
    monkeypatch.setattr(d, "MIN_ACTIVE_ROWS", 30)


def storage():
    return runner.benchmarks._local_storage()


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


def test_a_ready_set_of_stages_is_accepted():
    publish_lab()

    receipts = runner.verify_receipts(storage(), preflight_payload())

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
def test_verify_receipts_refuses_every_unready_state(lab, message):
    publish_lab(**lab)

    with pytest.raises(ValueError, match=message):
        runner.verify_receipts(storage(), preflight_payload())


def test_a_stale_import_graph_hash_is_refused(monkeypatch):
    publish_lab()
    monkeypatch.setattr(runner, "_module_sha256", lambda: {MODULE_PATH: "1" * 64})

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(storage(), preflight_payload())


def test_a_module_that_differs_from_head_is_refused(monkeypatch):
    publish_lab()
    real = runner.benchmarks._git

    def git(*args):
        return (
            b"edited"
            if args[0] == "show" and args[1].endswith(MODULE_PATH)
            else real(*args)
        )

    monkeypatch.setattr(runner.benchmarks, "_git", git)

    with pytest.raises(ValueError, match="Stale dependencies"):
        runner.verify_receipts(storage(), preflight_payload())


def test_declare_refuses_without_authorization_and_writes_nothing():
    publish_lab()

    with pytest.raises(PermissionError, match="--authorized"):
        runner.declare(runner.stage_key("preflight", COMMIT))
    with pytest.raises(PermissionError):
        runner.declare(runner.stage_key("preflight", COMMIT), authorized=False)

    assert not runner.CONFIG.exists()


def test_the_command_line_refuses_declare_without_the_flag():
    with pytest.raises(SystemExit) as stop:
        runner.main(["declare"])

    assert stop.value.code == 2
    assert not runner.CONFIG.exists()


def test_declare_with_a_ready_gate_pins_stages_modules_and_the_adoption_status():
    publish_lab()

    config = runner.declare(runner.stage_key("preflight", COMMIT), authorized=True)

    written = json.loads(runner.CONFIG.read_text())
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
def test_declare_refuses_a_failed_gate_before_writing(lab):
    publish_lab(**lab)

    with pytest.raises(ValueError):
        runner.declare(runner.stage_key("preflight", COMMIT), authorized=True)

    assert not runner.CONFIG.exists()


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


def declared_config(**lab):
    stage = publish_lab(**lab)
    payload = preflight_payload()
    config = runner.build_config(
        {"key": stage.key, "sha256": stage.sha256}, payload["metadata"]
    )
    runner.CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def looks():
    return ledger.read_all(storage(), PROTOCOL_ID)


@pytest.mark.parametrize("command", ["score", "report", "export"])
def test_commands_refuse_without_a_declaration(command):
    seed_ledger(11)

    with pytest.raises(RuntimeError, match="declaration has not been written"):
        if command == "export":
            runner.export(Path("."))
        else:
            runner.run(Path("."), report=command == "report")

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
def test_commands_refuse_a_blocked_gate_and_register_no_look(command, lab, message):
    seed_ledger(11)
    declared_config(**lab)

    with pytest.raises(ValueError, match=message):
        if command == "export":
            runner.export(Path("."))
        else:
            runner.run(Path("."), report=command == "report")

    assert len(looks()) == 11


@pytest.mark.parametrize("command", ["score", "report", "export"])
def test_commands_refuse_a_stale_module_hash_and_register_no_look(command, monkeypatch):
    seed_ledger(11)
    declared_config()
    monkeypatch.setattr(runner, "_module_sha256", lambda: {MODULE_PATH: "1" * 64})

    with pytest.raises(ValueError, match="Stale dependencies|differs"):
        if command == "export":
            runner.export(Path("."))
        else:
            runner.run(Path("."), report=command == "report")

    assert len(looks()) == 11


def test_the_config_must_equal_the_preflight_stage():
    seed_ledger(11)
    config = declared_config()
    config["seeds"] = {"bootstrap": 1, "replicates": 2}
    runner.CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")

    with pytest.raises(ValueError, match="differs from the preflight stage"):
        runner.run(Path("."), report=False)

    assert len(looks()) == 11


# ------------------------------------------------------------------ the look
class StoppedError(Exception):
    pass


@pytest.fixture
def registered(monkeypatch):
    """A declared lab whose pre-look verification and scoring are replaced."""
    seed_ledger(11)
    declared_config()
    seen = {}
    monkeypatch.setattr(runner, "verify_before_look", lambda *a, **k: SimpleNamespace())

    def compute(ctx, root):
        seen["looks_when_scoring_started"] = looks()
        raise StoppedError

    monkeypatch.setattr(runner, "compute_scoring", compute)
    return seen


def test_look_12_is_registered_before_any_candidate_statistic(registered):
    with pytest.raises(StoppedError):
        runner.run(Path("."), report=False)

    before = registered["looks_when_scoring_started"]
    assert len(before) == 12
    assert before[-1]["family"] == runner.FAMILY
    assert before[-1]["look_count"] == 12 and before[-1]["arm"] == runner.ARM
    assert before[-1]["run_id"] == f"phase-e-distributions-{COMMIT[:12]}"


def test_an_interrupted_run_resumes_under_the_same_look(registered):
    for _ in range(2):
        with pytest.raises(StoppedError):
            runner.run(Path("."), report=False)

    assert len(looks()) == 12
    assert [e["family"] for e in looks()].count(runner.FAMILY) == 1


def test_report_registers_no_look_and_needs_an_existing_one(registered):
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(Path("."), report=True)
    assert len(looks()) == 11

    with pytest.raises(StoppedError):
        runner.run(Path("."), report=False)
    with pytest.raises(StoppedError):
        runner.run(Path("."), report=True)
    assert len(looks()) == 12


@pytest.mark.parametrize("earlier", [10, 12])
def test_the_ledger_must_hold_exactly_eleven_looks_beforehand(monkeypatch, earlier):
    seed_ledger(earlier)
    declared_config()
    monkeypatch.setattr(runner, "verify_before_look", lambda *a, **k: SimpleNamespace())
    monkeypatch.setattr(
        runner, "compute_scoring", lambda *a, **k: pytest.fail("scored")
    )

    with pytest.raises(ValueError, match="Expected 11 earlier ledger looks"):
        runner.run(Path("."), report=False)

    assert len(looks()) == earlier


def test_a_changed_commit_refuses_to_resume_the_registered_look(
    registered, monkeypatch
):
    with pytest.raises(StoppedError):
        runner.run(Path("."), report=False)
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: "c" * 40)

    with pytest.raises(ValueError, match="differs|not committed|Module SHA"):
        runner.run(Path("."), report=False)

    assert len(looks()) == 12


def test_a_second_family_look_is_refused(monkeypatch):
    seed_ledger(11)
    declared_config()
    store = storage()
    config = runner.load_config()
    runner.register_look(store, COMMIT, config, report=False)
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
        runner.register_look(store, COMMIT, config, report=False)


def test_export_refuses_without_a_registered_look_and_without_a_finalist(monkeypatch):
    monkeypatch.setattr(runner, "input_pins", lambda root: {"f": "0" * 64})
    seed_ledger(11)
    declared_config()

    with pytest.raises(ValueError, match="export needs exactly one"):
        runner.export(Path("."))

    store = storage()
    runner.register_look(store, COMMIT, runner.load_config(), report=False)
    with pytest.raises(ValueError, match="not complete"):
        runner.export(Path("."))

    entry = looks()[-1]
    prefix = entry["metadata"]["output_prefix"]
    children = [
        store.write(key=f"{prefix}{name}", data=canonical_json(value))
        for name, value in (
            ("decision.json", {"finalists": []}),
            ("metrics.json", {}),
            ("folds.json", {}),
        )
    ]
    store.publish_stage(
        stage="scoring", identity=entry["run_id"], children=children, metadata={}
    )
    with pytest.raises(ValueError, match="No finalist"):
        runner.export(Path("."))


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

    result = runner.evaluate_arms(
        table, scores_for(table), scale_flags={"pooled": True, "2022": True}
    )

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

    result = runner.evaluate_arms(table, scores, scale_flags={"pooled": True})

    expected = float((scores["V5"].crps - scores["D"].crps).mean())
    assert result["comparisons"]["D>V5"]["mean"] == pytest.approx(expected)
    unit = float((scores["V5_unitbin"].crps - scores["D"].crps).mean())
    assert result["comparisons"]["D>V5_unitbin"]["mean"] == pytest.approx(unit)


def test_the_scale_control_is_labelled_not_applicable_when_non_discriminating():
    table = make_table()

    result = runner.evaluate_arms(
        table, scores_for(table), scale_flags={"pooled": False}
    )

    assert result["scale_control"]["d_perm_status"] == (
        "not applicable, identical by construction"
    )


def test_a_tied_scored_game_is_refused():
    table = make_table().assign(y=lambda f: f.y.where(f.index != 0, 0.0))

    with pytest.raises(ValueError, match="tied"):
        runner.evaluate_arms(
            table, scores_for(make_table()), scale_flags={"pooled": True}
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
def test_tests_use_a_temporary_lab_and_never_the_real_declaration():
    assert runner.benchmarks._local_storage().output.root.is_relative_to(
        Path(os.environ["CFB_LAB_LOCAL_ROOT"]).resolve()
    )
    assert "cfb_ratings_lab_v6" not in os.environ["CFB_LAB_LOCAL_ROOT"]
    assert runner.CONFIG != REAL_CONFIG
    assert not REAL_CONFIG.exists()
    assert REAL_CONFIG.name == "phase_e_distributions.json"
