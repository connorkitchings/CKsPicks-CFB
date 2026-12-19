"""E2 decision rules: truth table against an independent oracle (contract section 14)."""

from __future__ import annotations

import itertools
import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_decisions as d
from cks_picks_cfb.ratings_lab.scoring import block_index_matrix

RESAMPLES = 300


# ------------------------------------------------------------ fixtures
def make_table(seasons=(2022, 2023), weeks=10, per_week=2, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    gid = 0
    for s in seasons:
        for w in range(1, weeks + 1):
            for _ in range(per_week):
                gid += 1
                for home in (True, False):
                    rows.append((s, w, gid, home, float(rng.integers(7, 45))))
    t = pd.DataFrame(rows, columns=["season", "week", "game_id", "is_home", "actual"])
    t["home_team"] = "H" + (t.game_id % 7).astype(str)
    t["away_team"] = "A" + (t.game_id % 5).astype(str)
    return t


def make_predictions(table, noise, seed):
    """Predictions whose absolute error is roughly `noise` for each arm."""
    rng = np.random.default_rng(seed)
    n = len(table)
    out = {}
    for arm, sd in noise.items():
        out[arm] = table["actual"].to_numpy() + rng.normal(0, sd, n)
    return out


def scenario(int_sd=1.0, add_sd=3.0, blend_sd=5.0, plc_sd=4.0, seed=3, m=4):
    table = make_table()
    preds = make_predictions(
        table, {"blend": blend_sd, "add": add_sd, "int": int_sd}, seed
    )
    rng = np.random.default_rng(seed + 100)
    actual = table["actual"].to_numpy()
    placebos = {
        k: actual + rng.normal(0, plc_sd, (m, len(table)))
        for k in ("int_plc", "add_plc")
    }
    return table, preds, placebos


def run(table, preds, placebos, **kw):
    return d.evaluate(table, preds, placebos, resamples=RESAMPLES, **kw)


# ------------------------------------------------------------ oracle
# Independent restatement of the section 9 table, keyed on (S_int, class, U).
ORACLE = {
    (
        True,
        "Above",
        True,
    ): "Interaction supported above delta and useful over the blend (research-only)",
    (
        True,
        "Above",
        False,
    ): "Incremental interaction evidence above delta. Not a forecasting improvement over the blend",
    (
        True,
        "Unresolved",
        True,
    ): "Supported above zero, magnitude unresolved; improves the blend",
    (
        True,
        "Unresolved",
        False,
    ): "Supported above zero, magnitude unresolved; does not improve the blend",
    (True, "Below", True): "Detected but below delta: practically negligible",
    (True, "Below", False): "Detected but below delta: practically negligible",
    (
        False,
        "Below",
        True,
    ): "Close: a practically meaningful interaction is ruled out this cycle",
    (
        False,
        "Below",
        False,
    ): "Close: a practically meaningful interaction is ruled out this cycle",
}


@pytest.mark.parametrize(
    "s_int,cls,u",
    list(
        itertools.product(
            [True, False],
            ["Above", "Unresolved", "Below", "unavailable"],
            [True, False],
        )
    ),
)
def test_interaction_grid_exhaustive_matches_oracle(s_int, cls, u):
    failed = ["holm", "placebo"]
    if s_int and cls == "unavailable":
        pytest.skip("S_int true cannot coexist with an unavailable class")
    got = d.interaction_disposition(s_int, cls, u, failed)
    if (s_int, cls, u) in ORACLE:
        assert got == ORACLE[(s_int, cls, u)]
    else:  # (False, Above|Unresolved|unavailable, any)
        assert got == "Inconclusive: defer (failed: holm, placebo)"


@pytest.mark.parametrize(
    "s_add,cls,label",
    [
        (True, "Above", "supported above delta"),
        (True, "Unresolved", "supported, unresolved"),
        (True, "Below", "supported, below delta"),
        (False, "Below", "ruled out"),
        (False, "Above", "inconclusive"),
        (False, "Unresolved", "inconclusive"),
    ],
)
def test_additive_label_grid(s_add, cls, label):
    assert d.additive_label(s_add, cls) == label


def test_class_partitions_every_random_interval():
    rng = np.random.default_rng(0)
    for _ in range(2000):
        lo, hi = np.sort(rng.normal(0.03, 0.05, 2))
        hits = [
            lo > 0.03,  # Above
            hi < 0.03,  # Below
            lo <= 0.03 <= hi,  # Unresolved
        ]
        assert sum(hits) == 1
        assert (
            d.classify(lo, hi, 0.03)
            == ["Above", "Below", "Unresolved"][hits.index(True)]
        )


# ------------------------------------------------------------ gains / sign
def test_gain_positive_when_challenger_has_lower_error():
    w = d.row_game_weights([1, 1, 2, 2])
    assert d.gains([5, 5, 5, 5], [3, 3, 4, 4], w) == pytest.approx(1.5)
    assert d.gains([3, 3], [5, 5], [1, 1]) < 0


def test_gain_weights_each_game_equally():
    # game 1 has two rows, game 2 has two rows; weights 1/2 each: mean of game means
    w = d.row_game_weights([1, 1, 2, 2])
    assert d.gains([10, 0, 4, 4], [0, 0, 0, 0], w) == pytest.approx((5 + 4) / 2)


def test_evaluate_gain_matches_direct_game_weighted_mean():
    table, preds, plc = scenario()
    ev = run(table, preds, plc)
    a = table["actual"].to_numpy()
    w = d.row_game_weights(table["game_id"])
    expect = d.gains(np.abs(a - preds["add"]), np.abs(a - preds["int"]), w)
    assert ev.comparisons["H_int"]["gain"] == pytest.approx(expect)
    assert ev.comparisons["H_int"]["gain"] > 0


# ------------------------------------------------------------ end to end
def test_clear_interaction_gets_supported_disposition_and_json_roundtrips():
    table, preds, plc = scenario()
    ev = run(table, preds, plc, delta=0.03)
    assert ev.status == "ok"
    assert ev.support["S_int"] and ev.support["S_add"] and ev.support["U"]
    assert ev.interaction_disposition == ORACLE[(True, "Above", True)]
    assert ev.record is None
    json.dumps(ev.to_dict())


def test_no_gain_arms_are_inconclusive_or_close_not_supported():
    table, preds, plc = scenario(int_sd=3.0, add_sd=3.0, blend_sd=3.0, plc_sd=3.0)
    ev = run(table, preds, plc)
    assert not ev.support["S_int"]
    assert ev.interaction_disposition.startswith(("Inconclusive", "Close"))


def test_additive_only_record_when_interaction_not_supported():
    table, preds, plc = scenario(int_sd=3.0, add_sd=3.0, blend_sd=6.0, plc_sd=6.0)
    ev = run(table, preds, plc)
    assert ev.support["S_add"] and not ev.support["S_int"]
    assert ev.record == "additive-only improvement; no interaction claim"


def test_inconclusive_names_the_failed_condition():
    # Placebo as good as int: placebo condition fails, H_int itself clearly positive.
    table, preds, plc = scenario(plc_sd=0.5)
    ev = run(table, preds, plc)
    assert ev.support["S_int_conditions"]["placebo"] is False
    assert "placebo" in ev.interaction_disposition
    assert ev.interaction_disposition.startswith("Inconclusive")


# ------------------------------------------------------------ Holm / unavailable
def test_holm_family_stays_fixed_with_unavailable_statistic_at_p_one():
    table, preds, plc = scenario()
    del preds["add"]
    ev = run(table, preds, plc, integrity={"add": "failed"})
    assert set(ev.holm) == set(d.FAMILY)
    assert ev.comparisons["H_add"]["p"] == 1.0 and ev.comparisons["H_int"]["p"] == 1.0
    assert ev.holm["H_add"] == 1.0 and ev.holm["H_int"] == 1.0


# ------------------------------------------------------------ integrity map
@pytest.mark.parametrize("item", sorted(d.INVALID_ITEMS))
def test_invalid_items_give_no_disposition(item):
    table, preds, plc = scenario()
    ev = run(table, preds, plc, integrity={item: "x"})
    assert ev.status == "invalid_evaluation"
    assert ev.interaction_disposition is None and ev.additive_label is None
    assert ev.comparisons == {}


def test_add_failure_makes_h_add_h_int_unavailable_but_u_and_placebo_computed():
    table, preds, plc = scenario()
    del preds["add"]
    ev = run(table, preds, plc, integrity=["add"])
    c = ev.comparisons
    assert not c["H_add"]["available"] and not c["H_int"]["available"]
    assert c["U"]["available"] and c["int_placebo"]["available"]
    assert not ev.support["S_int"] and ev.additive_label == "unavailable"
    assert "unavailable" in ev.interaction_disposition


def test_int_failure_makes_h_int_placebo_and_u_unavailable_h_add_evaluated():
    table, preds, plc = scenario()
    del preds["int"]
    ev = run(table, preds, plc, integrity=["int"])
    c = ev.comparisons
    assert not (
        c["H_int"]["available"] or c["int_placebo"]["available"] or c["U"]["available"]
    )
    assert c["H_add"]["available"]
    assert not ev.support["U"] and not ev.support["S_int"]


def test_int_plc_failure_blocks_s_int_only():
    table, preds, plc = scenario()
    ev = run(table, preds, plc, integrity=["int_plc"])
    assert not ev.comparisons["int_placebo"]["available"]
    assert not ev.support["S_int"] and ev.support["S_add"]
    assert ev.support["S_int_conditions"]["placebo"] is None


def test_add_plc_failure_blocks_s_add_only():
    table, preds, plc = scenario()
    ev = run(table, preds, plc, integrity=["add_plc"])
    assert not ev.support["S_add"] and ev.support["S_int"]


def _mcs_arms(mcs):
    return list(mcs["included"]) + [e["arm"] for e in mcs["eliminated"]]


def test_v5_failure_leaves_dispositions_unaffected_and_drops_v5_from_mcs():
    table, preds, plc = scenario()
    base = run(table, preds, plc)
    v5 = table["actual"].to_numpy() + 7.0
    ev = run(table, preds, plc, integrity=["v5"], v5=v5, with_spa_mcs=True)
    assert ev.interaction_disposition == base.interaction_disposition
    assert "v5" not in _mcs_arms(ev.also_reported["mcs"])
    ev2 = run(table, preds, plc, v5=v5, with_spa_mcs=True)
    mcs = ev2.also_reported["mcs"]
    assert "v5" in _mcs_arms(mcs)
    assert "pvalue_consistent" in ev2.also_reported["spa"]


def test_unknown_integrity_item_is_rejected():
    table, preds, plc = scenario()
    with pytest.raises(ValueError):
        run(table, preds, plc, integrity=["nonsense"])


# ------------------------------------------------------------ stability
def test_stability_season_boundary_exactly_minus_point_one_passes():
    # season 2022 mean = (early + s0)/2; choose early=s0=-0.10 -> mean -0.10 boundary
    games = d._Games(
        np.arange(2),
        np.arange(2),
        np.arange(2),
        np.array([2022, 2022]),
        np.array([9, 9]),
        np.ones(2),
        np.arange(2),
    )
    chal = {k: np.zeros(2) for k in d.STABILITY_METRICS}
    ok = {k: np.array([-0.10, -0.10]) for k in d.STABILITY_METRICS}
    bad = {k: np.array([-0.11, -0.11]) for k in d.STABILITY_METRICS}
    # no early weeks -> early gain NaN -> not passed; use a week<=4 game to isolate the season rule
    games_e = d._Games(
        np.arange(3),
        np.arange(3),
        np.arange(3),
        np.array([2022, 2022, 2023]),
        np.array([1, 9, 9]),
        np.ones(3),
        np.arange(3),
    )
    chal3 = {k: np.zeros(3) for k in d.STABILITY_METRICS}
    ok3 = {
        k: np.array([0.5, -0.30, 0.0]) for k in d.STABILITY_METRICS
    }  # 2022 mean = 0.10
    assert d._stability(games_e, ok3, chal3)["passed"] is True
    edge = {
        k: np.array([0.5, -0.70, 0.0]) for k in d.STABILITY_METRICS
    }  # 2022 mean = -0.10
    assert d._stability(games_e, edge, chal3)["passed"] is True
    worse = {k: np.array([0.5, -0.72, 0.0]) for k in d.STABILITY_METRICS}  # -0.11
    assert d._stability(games_e, worse, chal3)["passed"] is False
    assert d._stability(games, ok, chal)["passed"] is False  # NaN early weeks fails
    assert d._stability(games, bad, chal)["passed"] is False


def test_stability_fails_when_early_weeks_worse_or_any_metric_fails():
    games = d._Games(
        np.arange(3),
        np.arange(3),
        np.arange(3),
        np.array([2022, 2022, 2022]),
        np.array([1, 2, 9]),
        np.ones(3),
        np.arange(3),
    )
    chal = {k: np.zeros(3) for k in d.STABILITY_METRICS}
    early_bad = {k: np.array([-0.2, -0.1, 1.0]) for k in d.STABILITY_METRICS}
    assert d._stability(games, early_bad, chal)["passed"] is False
    one_metric = {k: np.array([0.2, 0.1, 1.0]) for k in d.STABILITY_METRICS}
    one_metric["margin"] = np.array([-0.2, -0.1, 1.0])
    out = d._stability(games, one_metric, chal)
    assert out["passed"] is False and out["metrics"]["team"]["passed"] is True


# ------------------------------------------------------------ determinism / index
def test_same_inputs_give_identical_output():
    table, preds, plc = scenario()
    a = run(table, preds, plc, with_spa_mcs=True).to_dict()
    b = run(table, preds, plc, with_spa_mcs=True).to_dict()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_one_shared_index_matrix_is_used_for_every_comparison(monkeypatch):
    table, preds, plc = scenario()
    seen = []
    real = d.block_bootstrap

    def spy(diff, blocks, index):
        seen.append(id(index))
        return real(diff, blocks, index)

    monkeypatch.setattr(d, "block_bootstrap", spy)
    built = []
    real_build = d.block_index_matrix
    monkeypatch.setattr(
        d, "block_index_matrix", lambda *a, **k: built.append(1) or real_build(*a, **k)
    )
    run(table, preds, plc)
    assert len(built) == 1 and len(seen) == 5 and len(set(seen)) == 1


def test_supplied_index_changes_nothing_when_equal_to_default():
    table, preds, plc = scenario()
    games = d._games(table)
    idx = block_index_matrix(games.season * 100 + games.week, RESAMPLES, d.DEFAULT_SEED)
    a = d.evaluate(table, preds, plc, index=idx).to_dict()
    b = run(table, preds, plc).to_dict()
    assert a == b


def test_dyadic_and_game_level_intervals_are_reported_not_decisive():
    table, preds, plc = scenario()
    c = run(table, preds, plc).comparisons["H_int"]
    assert len(c["game_level_ci95"]) == 2 and len(c["dyadic_ci95"]) == 2


def test_table_without_one_home_and_one_away_row_is_rejected():
    table, preds, plc = scenario()
    table.loc[0, "is_home"] = False
    with pytest.raises(ValueError):
        run(table, preds, plc)
