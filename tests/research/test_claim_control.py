"""Claim-matched control builder and validation logic (toy data only)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import claim_control as cc
from scripts.research import claim_control_validation as cv


def toy_structure(seed: int = 0, weeks: int = 4, per_week: int = 70) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = weeks * per_week
    return pd.DataFrame(
        {
            "season": 2025,
            "week": np.repeat(np.arange(1, weeks + 1), per_week),
            "game_id": np.arange(n) + 1000,
            "v5_margin": rng.normal(0, 12, n),
            "v5_total": rng.normal(55, 8, n),
        }
    )


def toy_forecasts(structure: pd.DataFrame, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    v5_h = (structure.v5_total + structure.v5_margin) / 2
    v5_a = (structure.v5_total - structure.v5_margin) / 2
    n = len(structure)
    frame = pd.DataFrame(
        {
            "week": structure.week,
            "game_id": structure.game_id,
            "v5_h": v5_h,
            "v5_a": v5_a,
        }
    )
    for name in ("blend", "add"):
        frame[f"{name}_h"] = v5_h + rng.normal(0.3, 1.5, n)
        frame[f"{name}_a"] = v5_a + rng.normal(-0.2, 1.5, n)
    return frame


class Tripwire(pd.DataFrame):
    """Records every column read; raises on any outcome-like column."""

    accessed: list = []

    @property
    def _constructor(self):
        return Tripwire

    def __getitem__(self, key):
        if isinstance(key, str):
            Tripwire.accessed.append(key)
        return super().__getitem__(key)


def test_builder_reads_only_allowlisted_columns():
    Tripwire.accessed = []
    frame = Tripwire(toy_structure())
    cc.build_donors(frame, variants=2)
    assert set(Tripwire.accessed) <= set(cc.STRUCTURE_COLUMNS)


@pytest.mark.parametrize("name", ["home_points", "margin_actual", "outcome", "loss_v5"])
def test_builder_refuses_outcome_like_columns(name):
    frame = toy_structure().assign(**{name: 1.0})
    with pytest.raises(cc.ClaimControlError, match="outcome-like"):
        cc.build_donors(frame, variants=2)


def test_donors_have_no_fixed_points_and_stay_in_cell():
    structure = toy_structure()
    donors = cc.build_donors(structure)
    cell = pd.Series(donors.stratum_id + "|" + donors.cell_id)
    idx = np.arange(len(structure))
    for m in range(donors.donor.shape[0]):
        assert (donors.donor[m] != idx).all()
        assert (cell.to_numpy()[donors.donor[m]] == cell.to_numpy()).all()
        assert sorted(donors.donor[m]) == list(idx)  # a bijection


def test_variants_differ_and_are_deterministic():
    structure = toy_structure()
    a, b = cc.build_donors(structure), cc.build_donors(structure)
    assert (a.donor == b.donor).all()
    assert not (a.donor[0] == a.donor[1]).all()


def test_home_and_away_move_together_and_identities_hold():
    structure = toy_structure()
    fc = toy_forecasts(structure)
    donors = cc.build_donors(structure)
    home = cc.control_forecast(fc.v5_h, fc.blend_h, donors.donor)
    away = cc.control_forecast(fc.v5_a, fc.blend_a, donors.donor)
    margin = cc.control_forecast(
        fc.v5_h - fc.v5_a, fc.blend_h - fc.blend_a, donors.donor
    )
    total = cc.control_forecast(
        fc.v5_h + fc.v5_a, fc.blend_h + fc.blend_a, donors.donor
    )
    np.testing.assert_allclose(home - away, margin)
    np.testing.assert_allclose(home + away, total)
    m, g = 3, 17
    d = donors.donor[m, g]
    np.testing.assert_allclose(home[m, g] - fc.v5_h[g], fc.blend_h[d] - fc.v5_h[d])
    np.testing.assert_allclose(away[m, g] - fc.v5_a[g], fc.blend_a[d] - fc.v5_a[d])


def test_identical_candidate_gives_identical_control():
    structure = toy_structure()
    v5 = structure.v5_total.to_numpy()
    donors = cc.build_donors(structure)
    np.testing.assert_allclose(
        cc.control_forecast(v5, v5, donors.donor),
        np.tile(v5, (cc.CONTROL_VARIANTS, 1)),
    )


def test_week_groups_merge_small_weeks_without_crossing_seasons():
    weeks = np.array([1] * 70 + [2] * 70 + [3] * 70 + [4] * 20 + [5] * 2)
    groups = cc.week_groups(weeks)
    assert groups == [(1,), (2,), (3, 4, 5)]
    with pytest.raises(cc.ClaimControlError):
        cc.week_groups(np.array([1] * 30 + [2] * 10), min_games=60)
    s = pd.concat(
        [
            toy_structure().assign(season=2024),
            toy_structure().assign(season=2025, game_id=lambda d: d.game_id + 99999),
        ]
    )
    donors = cc.build_donors(s)
    assert (s.season.to_numpy()[donors.donor[0]] == s.season.to_numpy()).all()


def test_small_cells_merge_and_are_reported():
    structure = toy_structure(weeks=2, per_week=14)
    donors = cc.build_donors(
        structure, variants=3, min_stratum_games=14, min_cell_games=4
    )
    assert donors.merged_cell_share > 0
    idx = np.arange(len(structure))
    assert (donors.donor != idx).all()
    sizes = pd.Series(donors.stratum_id + donors.cell_id).value_counts()
    assert sizes.min() >= 4


def test_default_variant_count_is_one_hundred():
    assert cc.build_donors(toy_structure()).donor.shape[0] == 100


def test_mean_loss_se_shrinks_with_variant_count_unlike_a_range():
    rng = np.random.default_rng(0)
    few, many = rng.normal(0, 0.1, 20), rng.normal(0, 0.1, 2000)
    assert cc.mean_loss_se([1.0, 1.5, 1.2]) == pytest.approx(
        np.std([1.0, 1.5, 1.2], ddof=1) / np.sqrt(3)
    )
    assert cc.mean_loss_se(many) < cc.mean_loss_se(few) / 3
    assert np.ptp(many) > np.ptp(few)  # the range grows with the count


# ------------------------------------------------------------- validation logic
def test_wilson_bounds_bracket_the_rate():
    lo, hi = cv.wilson_one_sided(50, 500)
    assert lo < 0.1 < hi
    assert cv.wilson_one_sided(0, 500)[0] == 0.0
    assert np.isnan(cv.wilson_one_sided(0, 0)[0])


def test_verdict_rules():
    holds = cv.judge("a", 0, 500, "le", 0.05)
    violated = cv.judge("b", 60, 500, "le", 0.05)
    unsupported = cv.judge("c", 50, 99, "ge", 0.8)
    undetermined = cv.judge("d", 20, 500, "le", 0.05)
    assert [j["status"] for j in (holds, violated, unsupported, undetermined)] == [
        "holds",
        "violated",
        "unsupported",
        "undetermined",
    ]
    assert cv.verdict([holds]) == "PASS"
    assert cv.verdict([holds, unsupported]) == "INCONCLUSIVE"
    assert cv.verdict([holds, undetermined]) == "INCONCLUSIVE"
    assert cv.verdict([holds, unsupported, violated]) == "FAIL"


def test_simulation_smoke_is_deterministic_and_outcome_free():
    frame = toy_forecasts(toy_structure(seed=3))
    kwargs = dict(
        replicates=3,
        boot_replicates=50,
        min_stratum_games=60,
        candidates={"blend": "blend"},
    )
    a = cv.simulate(frame, {"margin": 290.0, "total": 275.0}, **kwargs)
    b = cv.simulate(frame, {"margin": 290.0, "total": 275.0}, **kwargs)
    assert a == b
    assert set(a["cells"]) == {f"blend/{s}" for s in cv.SCENARIOS}
    assert "blend/S6" in a["cells"]
    assert all(c["replicates"] == 3 for c in a["cells"].values())


def test_s2_s3_are_sized_by_the_fixed_formula_and_s6_is_the_candidate():
    game = cv.Game(toy_forecasts(toy_structure(seed=3)), "blend")
    size = game.size_formula()
    rng = np.random.default_rng(0)
    for scenario in ("S2", "S3"):
        truth, cand = cv.scenario_increments(game, scenario, rng)
        np.testing.assert_allclose(truth, cand)
        for t, got in cv.to_targets(truth).items():
            rms = np.sqrt(np.mean(got**2))
            assert rms == pytest.approx(cv.SIZE_MULTIPLE * size[t]["increment_rms"])
    shift = cv.to_targets(cv.scenario_increments(game, "S2", rng)[0])
    assert np.unique(np.round(shift["margin"], 9)).size == 1  # a constant shift
    truth, cand = cv.scenario_increments(game, "S6", rng)
    np.testing.assert_allclose(truth, game.delta)
    np.testing.assert_allclose(cand, game.delta)


def test_clears_needs_both_targets_and_ignores_early_weeks():
    frame = toy_forecasts(toy_structure(seed=3, weeks=12))
    game = cv.Game(frame, "blend")
    index = cv.block_index_matrix(game.week, 200, cv.DEFAULT_SEED)
    good = np.full(len(game.week), 1.0)
    early = game.week <= 4
    bad_early = np.where(early, -0.05, 1.0)  # early weeks worse: no longer matters
    assert cv.clears({"margin": good, "total": good}, game, index)
    assert cv.clears({"margin": bad_early, "total": bad_early}, game, index)
    assert not cv.clears({"margin": good, "total": -good}, game, index)


def test_analytic_power_matches_the_folded_normal_and_rises_with_size():
    d = np.array([0.0, 2.0, 6.0])
    mean, var = cv._folded_gain_moments(d, 17.0)
    grid = np.random.default_rng(0).normal(0, 17.0, 400_000)
    for i, di in enumerate(d):
        gain = np.abs(grid + di) - np.abs(grid)
        assert mean[i] == pytest.approx(gain.mean(), abs=0.05)
        assert var[i] == pytest.approx(gain.var(), rel=0.03)
    game = cv.Game(toy_forecasts(toy_structure(seed=3)), "blend")
    power = cv.analytic_power(game, {"margin": 287.0, "total": 275.0})
    assert 0.0 < power["S2"]["joint_power"] <= 1.0
    assert power["S2"]["expected_support_of_500"] == pytest.approx(
        500 * power["S2"]["joint_power"]
    )


def test_loader_restricts_to_the_amendment_22_weeks(tmp_path, monkeypatch):
    rows = []
    for week in (6, 7, 15, 16):
        for gid in (1, 2):
            for home in (True, False):
                rows.append(
                    dict(
                        season=2025,
                        week=week,
                        game_id=week * 10 + gid,
                        is_home=home,
                        blend=1.0,
                        add=1.0,
                        v5=1.0,
                    )
                )
    import io

    buf = io.BytesIO()
    pd.DataFrame(rows).to_parquet(buf)
    var = b'{"seasons": {"2025": {"margin_outcome_variance": 1, "total_outcome_variance": 2}}}'

    class Store:
        def read(self, key):
            return buf.getvalue() if key == cv.PREDICTIONS_KEY else var

    monkeypatch.setattr(
        cv,
        "sha256",
        lambda b: cv.PREDICTIONS_SHA256 if b is not var else cv.VARIANCE_SHA256,
    )
    frame, _ = cv.load_inputs(Store())
    assert sorted(frame.week.unique()) == [7, 15]


def test_run_refuses_dirty_tree(monkeypatch, tmp_path):
    monkeypatch.setattr(cv, "_git", lambda *a: " M file")
    with pytest.raises(RuntimeError, match="dirty"):
        cv.run(tmp_path)
