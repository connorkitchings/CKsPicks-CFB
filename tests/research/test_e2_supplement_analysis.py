"""E2 supplement analysis: hand-built records, gate order, pairing, coverage, JSON safety."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest

from scripts.research import e2_supplement_analysis as sa
from scripts.research import e2_synthetic as syn

COMPARATORS = {
    "int_add_pooled": 0.157,
    "int_add_2022": 0.165,
    "add_blend_pooled": 1.208,
}
METRICS = ("team", "margin", "total")


def comparison(gain=0.05, low=0.02, high=0.08):
    return {
        "available": True,
        "gain": gain,
        "L": low,
        "R": high,
        "p": 0.01,
        "stability": True,
    }


def hyp_block(
    lb=True, holm=True, placebo=True, seasonal=(True,) * 3, early=(True,) * 3
):
    stab = all(seasonal) and all(early)
    detail = {
        m: {"seasonal": s, "early": e, "min_season_gain": 0.0, "early_gain": 0.0}
        for m, s, e in zip(METRICS, seasonal, early, strict=True)
    }
    cond = {"lower_bound": lb, "holm": holm, "placebo": placebo, "stability": stab}
    return cond, detail, lb and holm and placebo and stab


def proc(
    int_gates=None,
    add_gates=None,
    int_cmp=None,
    add_cmp=None,
    holm=(0.5, 0.5),
    rms=(0.1, 1.0),
    early=(0.3, 0.4),
    u=False,
):
    ic, idet, s_int = hyp_block(**(int_gates or {}))
    ac, adet, s_add = hyp_block(**(add_gates or {}))
    return {
        "status": "ok",
        "comparisons": {
            "H_int": int_cmp or comparison(),
            "H_add": add_cmp or comparison(),
            "U": comparison(),
            "int_placebo": comparison(),
            "add_placebo": comparison(),
        },
        "holm": {"H_int": holm[0], "H_add": holm[1]},
        "S_int": s_int,
        "S_add": s_add,
        "U": u,
        "S_int_conditions": ic,
        "S_add_conditions": ac,
        "classes": {"H_int": "Above", "H_add": "Above", "U": "Above"},
        "disposition": "Supported" if s_int else "Close",
        "additive_label": "AddOK" if s_add else "AddNo",
        "stability_detail": {"H_int": idet, "H_add": adet, "U": None},
        "fitted_rms": {
            "int_add": {k: rms[0] for k in ("pooled", "2022", "2023", "2024", "2025")},
            "add_blend": {
                k: rms[1] for k in ("pooled", "2022", "2023", "2024", "2025")
            },
        },
        "early_share": {"int_add": early[0], "add_blend": early[1]},
        "folds": [
            {
                "season": 2022,
                "n_train": 10,
                "sigma2": 1.0,
                "max_abs_training_column_mean": 1e-15,
                "min_training_sd": 0.5,
            }
        ],
    }


def record(scenario, replicate, f=None, e=None):
    e = e or proc()
    e["fold_2022_equals_F"] = True
    return {
        "synthetic": True,
        "scenario": scenario,
        "block": "R",
        "replicate": replicate,
        "seed": replicate,
        "F": f or proc(),
        "E": e,
    }


def oracle_entry(scenario, replicate, theta=0.05):
    one = {
        "n_draws": 100,
        "theta": dict.fromkeys(
            ("H_int", "H_add", "U", "int_placebo", "add_placebo"), theta
        ),
        "mc_se": dict.fromkeys(
            ("H_int", "H_add", "U", "int_placebo", "add_placebo"), 0.001
        ),
    }
    return {
        "synthetic": True,
        "scenario": scenario,
        "block": "R",
        "replicate": replicate,
        "F": deepcopy(one),
        "E": deepcopy(one),
    }


def scenario_decl(sid="s1", interaction=0.0, additive=0.0, pattern="eq"):
    return {
        "order": 1,
        "scenario": sid,
        "block": "R",
        "interaction": interaction,
        "additive": additive,
        "dependence": "D1",
        "error": "gaussian",
        "pattern": pattern,
        "datasets": 3,
        "mandatory": True,
    }


def declaration(*scenarios):
    return {
        "executed": list(scenarios),
        "omitted_optional": [],
        "comparators": COMPARATORS,
    }


def run(records, oracles, *scenarios):
    out = sa.build_summary(records, oracles, declaration(*scenarios), {"note": 1})
    return out["summary"], out["scenario_summary"]


def gates_of(records, scenario=None, procedure="F", hyp="H_int", **decl):
    sid = records[0]["scenario"]
    oracles = [oracle_entry(sid, r["replicate"]) for r in records]
    _, scen = run(records, oracles, scenario or scenario_decl(sid, **decl))
    return scen[0][procedure]["gates"][hyp]


def fixed_f(records_params):
    return [record("s1", i + 1, f=proc(**p)) for i, p in enumerate(records_params)]


def test_cumulative_gates_applied_in_declared_order():
    recs = fixed_f(
        [
            {},
            {"int_gates": {"lb": False}},
            {"int_gates": {"holm": False}},
            {"int_gates": {"placebo": False}},
            {"int_gates": {"seasonal": (True, False, True)}},
            {"int_gates": {"early": (True, True, False)}},
        ]
    )
    g = gates_of(recs)
    assert [g["cumulative"][k]["k"] for k in sa.GATES] == [5, 4, 3, 2, 1]
    assert g["individual"]["lower_bound"]["k"] == 5
    assert g["individual"]["seasonal"]["k"] == 5


def test_sole_failing_and_joint_failure_counts():
    recs = fixed_f(
        [
            {},
            {"int_gates": {"holm": False}},
            {"int_gates": {"holm": False, "seasonal": (False, True, True)}},
            {"int_gates": {"early": (True, False, True)}},
            {"int_gates": {"early": (True, False, True)}},
        ]
    )
    g = gates_of(recs)
    assert g["sole_failing"]["holm"]["k"] == 1
    assert g["sole_failing"]["early_week"]["k"] == 2
    assert g["sole_failing"]["seasonal"]["k"] == 0
    joint = {j["pattern"]: j["k"] for j in g["joint_failure"]}
    assert joint == {"none": 1, "holm": 1, "holm+seasonal": 1, "early_week": 2}
    assert g["joint_failure"][0]["k"] == 2 and g["joint_failure"][0]["n"] == 5


def test_none_condition_counts_as_failure():
    p = proc()
    p["S_int_conditions"]["placebo"] = None
    g = gates_of([record("s1", 1, f=p)])
    assert g["individual"]["placebo"]["k"] == 0
    assert g["sole_failing"]["placebo"]["k"] == 1


def test_seasonal_and_early_split_per_metric_and_consistent():
    recs = fixed_f(
        [
            {"int_gates": {"seasonal": (True, False, True)}},
            {"int_gates": {"early": (False, False, True)}},
            {},
        ]
    )
    g = gates_of(recs)["individual"]
    assert g["seasonal"]["k"] == 2 and g["early_week"]["k"] == 2
    assert g["seasonal_by_metric"]["margin"]["k"] == 2
    assert g["seasonal_by_metric"]["team"]["k"] == 3
    assert g["early_by_metric"]["team"]["k"] == 2
    assert g["early_by_metric"]["total"]["k"] == 3
    assert g["stability"]["k"] == 1
    assert gates_of(recs)["stability_mismatch"] == 0


def test_registered_support_equals_recorded_flag_not_redefined():
    p = proc()
    p["S_int"] = True  # recorded flag wins even though gates would fail
    p["S_int_conditions"]["holm"] = False
    g = gates_of([record("s1", 1, f=p), record("s1", 2)])
    assert g["S_int"]["k"] == 2
    assert g["cumulative"]["holm"]["k"] == 1


def test_delta_partition_counts():
    cmps = [
        comparison(0.05, 0.04, 0.06),  # L > delta
        comparison(0.01, -0.01, 0.02),  # R < delta
        comparison(0.03, 0.01, 0.05),  # unresolved, g == delta
        comparison(0.02, 0.03, 0.04),  # L == delta -> unresolved
        comparison(0.02, 0.01, 0.03),  # R == delta -> unresolved
    ]
    recs = fixed_f([{"int_cmp": c} for c in cmps])
    g = gates_of(recs)
    assert g["L_gt_delta"]["k"] == 1
    assert g["R_lt_delta"]["k"] == 1
    assert g["unresolved"]["k"] == 3
    assert g["g_ge_delta"]["k"] == 2
    assert 1 + 1 + 3 == g["datasets"] - g["interval_unavailable"]


def test_nominal_holm_fwer_uses_only_true_nulls():
    # interaction 0 (true null H_int); H_add Holm rejection must not count.
    recs = fixed_f(
        [
            {"holm": (0.01, 0.5)},
            {"holm": (0.5, 0.01)},
            {"holm": (0.04, 0.5)},
            {"holm": (0.5, 0.5)},
        ]
    )
    sid = "s1"
    oracles = [oracle_entry(sid, r["replicate"]) for r in recs]
    _, scen = run(recs, oracles, scenario_decl(sid, interaction=0.0, additive=0.8))
    fwer = scen[0]["F"]["nominal_holm_fwer"]
    assert (fwer["k"], fwer["n"]) == (2, 4)
    _, scen = run(recs, oracles, scenario_decl(sid, interaction=0.8, additive=0.8))
    none = scen[0]["F"]["nominal_holm_fwer"]
    assert (none["k"], none["n"]) == (0, 0) and none["p"] is None


def test_wilson_for_zero_events_matches_syn():
    recs = fixed_f([{"int_gates": {"lb": False}}] * 5)
    r = gates_of(recs)["individual"]["lower_bound"]
    assert r["k"] == 0 and r["wilson95"][0] == 0.0 and r["wilson95"][1] > 0
    assert r["wilson95"] == syn.wilson(0, 5)


def test_unconditional_coverage_is_of_big_theta_not_theta_rep():
    # theta_rep alternates 0.0 and 0.1 so Theta = 0.05; interval [0.04, 0.06] never
    # covers theta_rep but always covers Theta.
    recs = [
        record("s1", i, f=proc(int_cmp=comparison(0.05, 0.04, 0.06)))
        for i in (1, 2, 3, 4)
    ]
    oracles = [oracle_entry("s1", i, theta=0.0 if i % 2 else 0.1) for i in (1, 2, 3, 4)]
    _, scen = run(recs, oracles, scenario_decl())
    f = scen[0]["F"]
    assert f["oracle_conditional"]["H_int"]["coverage_of_theta_rep"]["k"] == 0
    unc = f["oracle_unconditional"]["H_int"]
    assert unc["coverage_of_Theta"]["k"] == 4
    assert unc["Theta"]["mean"] == pytest.approx(0.05)
    assert unc["bias_vs_Theta"]["bias"] == pytest.approx(0.0)
    assert f["oracle_conditional"]["H_int"]["bias"]["mean"] == pytest.approx(0.0)


def test_pairing_and_contrast_signs_and_discordance():
    recs = [
        record("s1", 1, f=proc(rms=(0.30, 1.0)), e=proc(rms=(0.20, 1.1))),
        record(
            "s1",
            2,
            f=proc(rms=(0.30, 1.0), int_gates={"holm": False}),
            e=proc(rms=(0.20, 1.1)),
        ),
    ]
    oracles = [oracle_entry("s1", i) for i in (1, 2)]
    _, scen = run(recs, oracles, scenario_decl())
    c = scen[0]["contrast"]
    assert c["fitted_rms_int_add_pooled"]["mean"] == pytest.approx(-0.10)
    assert c["fitted_rms_add_blend_pooled"]["mean"] == pytest.approx(0.10)
    assert c["support_S_int"]["discordant"] == {
        "F_only": 0,
        "E_only": 1,
        "both": 1,
        "neither": 0,
    }


def test_missing_pair_raises_value_error():
    recs = [record("s1", 1), record("s1", 2)]
    del recs[1]["E"]
    oracles = [oracle_entry("s1", i) for i in (1, 2)]
    with pytest.raises(ValueError):
        run(recs, oracles, scenario_decl())
    with pytest.raises(ValueError):
        run([record("s1", 1)], [], scenario_decl())


def test_fitted_rms_probabilities_use_comparators():
    recs = [
        record("s1", 1, f=proc(rms=(0.157, 1.3))),  # equals comparator: counts
        record("s1", 2, f=proc(rms=(0.20, 1.2))),
        record("s1", 3, f=proc(rms=(0.10, 1.208))),  # add_blend at comparator: counts
    ]
    oracles = [oracle_entry("s1", r["replicate"]) for r in recs]
    _, scen = run(recs, oracles, scenario_decl())
    t = scen[0]["F"]["fitted_rms"]
    assert t["int_add"]["P_pooled_le_comparator"]["k"] == 2
    assert t["int_add"]["P_pooled_le_0.25"]["k"] == 3
    assert t["int_add"]["P_2022_le_comparator"]["k"] == 2
    assert t["add_blend"]["P_pooled_ge_comparator"]["k"] == 2
    assert t["int_add"]["pooled"]["median"] == pytest.approx(0.157)


def make_two_scenarios():
    recs = [record("a", i, f=proc(), e=proc()) for i in (1, 2, 3)]
    recs += [record("b", i) for i in (1, 2)]
    oracles = [oracle_entry("a", i) for i in (1, 2, 3)] + [
        oracle_entry("b", i) for i in (1, 2)
    ]
    return (
        recs,
        oracles,
        [scenario_decl("a", 0.0, 0.0), scenario_decl("b", 0.8, 1.2, "I1")],
    )


def test_summary_layout_pooling_and_sensitivity_flag():
    recs, oracles, decls = make_two_scenarios()
    summary, scen = run(recs, oracles, *decls)
    assert [s["scenario"] for s in scen] == ["a", "b"]
    assert [s["sensitivity"] for s in scen] == [False, True]
    assert summary["datasets"] == {"F": 5, "E": 5}
    assert set(summary["by_interaction_level"]) == {"eq|0", "I1|0.8"}
    assert summary["by_additive_level"]["1.2"]["sensitivity"] is True
    assert summary["by_interaction_level"]["eq|0"]["F"]["datasets"] == 3
    assert summary["checks"]["fold_2022_equals_F"]["k"] == 5
    assert summary["checks"]["max_abs_training_column_mean"] == pytest.approx(1e-15)
    assert summary["mechanism"] == {"note": 1}


def test_render_markdown_has_separate_hypothesis_sections_and_sensitivity():
    recs, oracles, decls = make_two_scenarios()
    summary, _ = run(recs, oracles, *decls)
    text = sa.render_markdown(summary)
    assert isinstance(text, str)
    assert "H_int" in text and "H_add" in text
    assert "1.2 (sensitivity)" in text
    assert "## 3. Gate decomposition" in text


def test_output_is_json_safe_with_non_finite_inputs():
    p = proc(rms=(float("nan"), 1.0))
    p["comparisons"]["H_int"] = {"available": False, "gain": None, "L": None, "R": None}
    recs = [record("s1", 1, f=p), record("s1", 2)]
    oracles = [oracle_entry("s1", i) for i in (1, 2)]
    out = sa.build_summary(recs, oracles, declaration(scenario_decl()), {})
    json.dumps(out, allow_nan=False)
    assert (
        out["scenario_summary"][0]["F"]["gates"]["H_int"]["interval_unavailable"] == 1
    )
    json.dumps(sa.render_markdown(out["summary"]))
