"""E2 synthetic supplement: pure analysis of F (fixed fold) and E (expanding window) records.

Everything here is a sampling statement under the synthetic model, not a posterior
about the real interaction or additive effect. Probabilities carry Wilson 95%
intervals, continuous quantities mean +/- Monte Carlo SE (SD / sqrt(n)). Four
uncertainties stay apart: the registered decision interval [L, R], the Monte Carlo
error of each replicate's oracle estimate, the Monte Carlo error of simulated rates,
and the spread of interval widths across scenarios.

The conditional oracle table scores the registered interval against the replicate's
`theta_rep`; the unconditional table scores it against the scenario-level
`Theta = mean(theta_rep)`. They are never merged.

Inputs are JSON-decoded records and oracles (see the supplement execution contract);
the module holds no state, performs no I/O and imports no other supplement module.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np

from scripts.research import e2_synthetic as syn

DELTA = 0.03
ALPHA = 0.05
PROCEDURES = ("F", "E")
NAMES = ("H_int", "H_add", "U")
KINDS = ("int_add", "add_blend")
SEASONS = ("2022", "2023", "2024", "2025")
METRICS = ("team", "margin", "total")
GATES = ("lower_bound", "holm", "placebo", "seasonal", "early_week")
HYPOTHESES = {
    "H_int": ("S_int", "S_int_conditions"),
    "H_add": ("S_add", "S_add_conditions"),
}
QUANTILE_KEYS = ("min", "p05", "p25", "median", "p75", "p95", "max")
QUANTILE_LEVELS = (0, 5, 25, 50, 75, 95, 100)
SENSITIVITY_ADDITIVE = 1.2
FITTED_SMALL = 0.25


# ------------------------------------------------------------------ small pure helpers
def quantile_row(values) -> dict:
    """{n, min, p05, p25, median, p75, p95, max} of the finite values."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return {"n": 0, **dict.fromkeys(QUANTILE_KEYS)}
    return {
        "n": int(v.size),
        **dict(
            zip(QUANTILE_KEYS, np.percentile(v, QUANTILE_LEVELS).tolist(), strict=True)
        ),
    }


def _floats(values) -> np.ndarray:
    return np.array(list(values), dtype=float)


def _bools(values) -> np.ndarray:
    return np.array([v is True for v in values], dtype=bool)


def _finite_median(values) -> float | None:
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if v.size else None


def _covers(low, high, point) -> np.ndarray:
    """[low, high] contains point; NaN anywhere counts as not covered."""
    return (low <= point) & (point <= high)


def _half_width(a: Mapping, name: str) -> np.ndarray:
    return (a[f"{name}_R"] - a[f"{name}_L"]) / 2


def _level_key(pattern: str, interaction: float) -> str:
    return f"{pattern}|{interaction:g}"


# ------------------------------------------------------------------ extraction (once per scenario)
def _stability_split(procs, hyp: str, stability: np.ndarray):
    """(n, 3) seasonal and early-week flags per metric from stability_detail.

    Without detail the recorded stability flag stands in for both parts, so the
    consistency check stability == seasonal and early cannot fail spuriously.
    """
    n = len(procs)
    seasonal = np.zeros((n, len(METRICS)), bool)
    early = np.zeros((n, len(METRICS)), bool)
    for i, p in enumerate(procs):
        detail = (p.get("stability_detail") or {}).get(hyp)
        if detail:
            seasonal[i] = [detail[m]["seasonal"] is True for m in METRICS]
            early[i] = [detail[m]["early"] is True for m in METRICS]
        else:
            seasonal[i] = early[i] = stability[i]
    return seasonal, early


def extract_procedure(procs: Sequence[Mapping], oracles: Sequence[Mapping]) -> dict:
    """Aligned numpy columns for one procedure of one scenario."""
    a: dict[str, np.ndarray] = {}
    for kind in KINDS:
        for key in ("pooled", *SEASONS):
            a[f"rms_{kind}_{key}"] = _floats(p["fitted_rms"][kind][key] for p in procs)
        a[f"early_{kind}"] = _floats(p["early_share"][kind] for p in procs)
    for name in NAMES:
        for field in ("gain", "L", "R"):
            a[f"{name}_{field}"] = _floats(
                p["comparisons"][name].get(field) for p in procs
            )
        a[f"theta_{name}"] = _floats(o["theta"][name] for o in oracles)
        a[f"mcse_{name}"] = _floats(o["mc_se"][name] for o in oracles)
    for hyp, (s_key, cond_key) in HYPOTHESES.items():
        a[s_key] = _bools(p[s_key] for p in procs)
        conditions = [p[cond_key] for p in procs]
        for gate in ("lower_bound", "holm", "placebo", "stability"):
            a[f"{hyp}_{gate}"] = _bools(c[gate] for c in conditions)
        a[f"{hyp}_seasonal"], a[f"{hyp}_early"] = _stability_split(
            procs, hyp, a[f"{hyp}_stability"]
        )
        a[f"holm_{hyp}"] = _floats(p["holm"].get(hyp) for p in procs)
    a["U"] = _bools(p["U"] for p in procs)
    a["disposition"] = np.array([str(p["disposition"]) for p in procs], dtype=object)
    a["additive_label"] = np.array(
        [str(p["additive_label"]) for p in procs], dtype=object
    )
    return a


def _scenario_data(scenario: Mapping, records, oracle_map) -> dict:
    """Paired, replicate-aligned F and E columns; ValueError if any pair is missing."""
    sid = scenario["scenario"]
    ordered = sorted(records, key=lambda r: r["replicate"])
    reps = [r["replicate"] for r in ordered]
    if not ordered:
        raise ValueError(f"scenario {sid}: no records")
    if len(set(reps)) != len(reps):
        raise ValueError(f"scenario {sid}: duplicate replicates")
    data = {}
    for proc in PROCEDURES:
        missing = [r["replicate"] for r in ordered if proc not in r]
        if missing:
            raise ValueError(
                f"scenario {sid}: replicates {missing[:5]} lack procedure {proc}"
            )
        oracles = []
        for rep in reps:
            o = oracle_map.get((sid, rep))
            if o is None or proc not in o:
                raise ValueError(
                    f"scenario {sid} replicate {rep}: oracle for {proc} missing"
                )
            oracles.append(o[proc])
        a = extract_procedure([r[proc] for r in ordered], oracles)
        n = len(ordered)
        a["null_H_int"] = np.full(n, float(scenario["interaction"]) == 0.0)
        a["null_H_add"] = np.full(n, float(scenario["additive"]) == 0.0)
        data[proc] = a
    return data


def _concat(parts: Sequence[dict]) -> dict:
    if len(parts) == 1:
        return parts[0]
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


# ------------------------------------------------------------------ table 1: fitted RMS
def fitted_rms_table(a: Mapping, comparators: Mapping) -> dict:
    out = {}
    for kind in KINDS:
        out[kind] = {
            "pooled": quantile_row(a[f"rms_{kind}_pooled"]),
            "by_season": {s: quantile_row(a[f"rms_{kind}_{s}"]) for s in SEASONS},
        }
    ia, ab = a["rms_int_add_pooled"], a["rms_add_blend_pooled"]
    out["int_add"]["P_pooled_le_comparator"] = syn.rate(
        ia <= comparators["int_add_pooled"]
    )
    out["int_add"]["P_pooled_le_0.25"] = syn.rate(ia <= FITTED_SMALL)
    out["int_add"]["P_2022_le_comparator"] = syn.rate(
        a["rms_int_add_2022"] <= comparators["int_add_2022"]
    )
    out["add_blend"]["P_pooled_ge_comparator"] = syn.rate(
        ab >= comparators["add_blend_pooled"]
    )
    return out


# ------------------------------------------------------------------ table 3: gate decomposition
def gate_decomposition(a: Mapping, hyp: str, delta: float = DELTA) -> dict:
    """Gate-by-gate view of one hypothesis (`H_int` or `H_add`); nothing is redefined."""
    s_key, _ = HYPOTHESES[hyp]
    seasonal_parts, early_parts = a[f"{hyp}_seasonal"], a[f"{hyp}_early"]
    seasonal, early = seasonal_parts.all(axis=1), early_parts.all(axis=1)
    stability = a[f"{hyp}_stability"]
    passes = np.column_stack(
        [
            a[f"{hyp}_lower_bound"],
            a[f"{hyp}_holm"],
            a[f"{hyp}_placebo"],
            seasonal,
            early,
        ]
    )
    n = passes.shape[0]
    fails = ~passes
    cumulative = np.logical_and.accumulate(passes, axis=1)
    sole = fails.sum(axis=1) == 1
    bits = (fails * (1 << np.arange(len(GATES)))).sum(axis=1)
    codes, counts = np.unique(bits, return_counts=True)
    joint = [
        {
            "pattern": "+".join(g for j, g in enumerate(GATES) if code >> j & 1)
            or "none",
            **syn.count_rate(int(k), n),
        }
        for code, k in sorted(
            zip(codes.tolist(), counts.tolist(), strict=True), key=lambda t: -t[1]
        )
    ]
    gain, low, high = a[f"{hyp}_gain"], a[f"{hyp}_L"], a[f"{hyp}_R"]
    unavailable = ~(np.isfinite(low) & np.isfinite(high))
    above, below = low > delta, high < delta
    unresolved = (low <= delta) & (delta <= high)
    labels = a["disposition"] if hyp == "H_int" else a["additive_label"]
    label_key = "dispositions" if hyp == "H_int" else "additive_labels"
    return {
        "datasets": n,
        "individual": {
            **{g: syn.rate(passes[:, j]) for j, g in enumerate(GATES)},
            "stability": syn.rate(stability),
            "seasonal_by_metric": {
                m: syn.rate(seasonal_parts[:, i]) for i, m in enumerate(METRICS)
            },
            "early_by_metric": {
                m: syn.rate(early_parts[:, i]) for i, m in enumerate(METRICS)
            },
        },
        "stability_mismatch": int((stability != (seasonal & early)).sum()),
        "cumulative": {g: syn.rate(cumulative[:, j]) for j, g in enumerate(GATES)},
        "sole_failing": {g: syn.rate(sole & fails[:, j]) for j, g in enumerate(GATES)},
        "joint_failure": joint,
        s_key: syn.rate(a[s_key]),
        "g_ge_delta": syn.rate(gain >= delta),
        "L_gt_delta": syn.rate(above),
        "R_lt_delta": syn.rate(below),
        "unresolved": syn.rate(unresolved),
        "interval_unavailable": int(unavailable.sum()),
        "U": syn.rate(a["U"]),
        label_key: {
            k: syn.count_rate(v, n) for k, v in sorted(Counter(labels.tolist()).items())
        },
    }


def nominal_holm_fwer(a: Mapping) -> dict:
    """P(any TRUE null is Holm-rejected) over datasets that have a true null."""
    rejected = np.zeros(len(a["U"]), bool)
    has_null = np.zeros(len(a["U"]), bool)
    for hyp in HYPOTHESES:
        rejected |= a[f"null_{hyp}"] & (a[f"holm_{hyp}"] < ALPHA)
        has_null |= a[f"null_{hyp}"]
    return syn.count_rate(int(rejected[has_null].sum()), int(has_null.sum()))


# ------------------------------------------------------------------ table 6: oracle tables
def oracle_conditional(a: Mapping) -> dict:
    """Registered interval against the replicate's own theta_rep."""
    out = {}
    for name in NAMES:
        gain, theta = a[f"{name}_gain"], a[f"theta_{name}"]
        out[name] = {
            "coverage_of_theta_rep": syn.rate(
                _covers(a[f"{name}_L"], a[f"{name}_R"], theta)
            ),
            "bias": syn.mean_se(gain - theta),
            "median_oracle_mc_se": _finite_median(a[f"mcse_{name}"]),
        }
    return out


def oracle_unconditional(a: Mapping) -> dict:
    """Rolling-procedure performance against the scenario-level Theta = mean(theta_rep)."""
    out = {}
    for name in NAMES:
        gain = a[f"{name}_gain"]
        finite = gain[np.isfinite(gain)]
        theta = syn.mean_se(a[f"theta_{name}"])
        big_theta = theta["mean"]
        bias_se = (
            float(finite.std(ddof=1) / np.sqrt(finite.size))
            if finite.size > 1
            else float("nan")
        )
        out[name] = {
            "Theta": theta,
            "ghat": {"quantiles": quantile_row(gain), "mean": syn.mean_se(gain)},
            "bias_vs_Theta": {
                "bias": float(finite.mean() - big_theta)
                if finite.size
                else float("nan"),
                "se": bias_se,
            },
            "coverage_of_Theta": syn.rate(
                _covers(a[f"{name}_L"], a[f"{name}_R"], big_theta)
            ),
        }
    return out


# ------------------------------------------------------------------ per-procedure and paired tables
def procedure_tables(a: Mapping, comparators: Mapping) -> dict:
    return {
        "datasets": int(len(a["U"])),
        "fitted_rms": fitted_rms_table(a, comparators),
        "gates": {hyp: gate_decomposition(a, hyp) for hyp in HYPOTHESES},
        "nominal_holm_fwer": nominal_holm_fwer(a),
        "early_share": {k: quantile_row(a[f"early_{k}"]) for k in KINDS},
        "interval_width": {n: quantile_row(_half_width(a, n)) for n in NAMES},
        "oracle_conditional": oracle_conditional(a),
        "oracle_unconditional": oracle_unconditional(a),
    }


def _discordance(f: np.ndarray, e: np.ndarray) -> dict:
    return {
        "F_only": int((f & ~e).sum()),
        "E_only": int((e & ~f).sum()),
        "both": int((f & e).sum()),
        "neither": int((~f & ~e).sum()),
    }


def paired_contrast(f: Mapping, e: Mapping) -> dict:
    """E minus F on matched datasets (columns are replicate-aligned)."""
    out: dict = {"datasets": int(len(f["U"]))}
    for kind in KINDS:
        out[f"fitted_rms_{kind}_pooled"] = syn.mean_se(
            e[f"rms_{kind}_pooled"] - f[f"rms_{kind}_pooled"]
        )
    for hyp in HYPOTHESES:
        out[f"realized_gain_{hyp}"] = syn.mean_se(e[f"{hyp}_gain"] - f[f"{hyp}_gain"])
        out[f"half_width_{hyp}"] = syn.mean_se(
            _half_width(e, hyp) - _half_width(f, hyp)
        )
    for s_key, _ in HYPOTHESES.values():
        out[f"support_{s_key}"] = {
            "rate_difference": syn.mean_se(e[s_key].astype(float) - f[s_key]),
            "discordant": _discordance(f[s_key], e[s_key]),
        }
    cond = {"coverage_of_theta_rep": {}, "bias": {}}
    for name in NAMES:
        cover = {
            p: _covers(a[f"{name}_L"], a[f"{name}_R"], a[f"theta_{name}"])
            for p, a in (("F", f), ("E", e))
        }
        bias = {
            p: a[f"{name}_gain"] - a[f"theta_{name}"] for p, a in (("F", f), ("E", e))
        }
        cond["coverage_of_theta_rep"][name] = {
            **{p: syn.rate(c) for p, c in cover.items()},
            "E_minus_F": syn.mean_se(cover["E"].astype(float) - cover["F"]),
        }
        cond["bias"][name] = {
            **{p: syn.mean_se(b) for p, b in bias.items()},
            "E_minus_F": syn.mean_se(bias["E"] - bias["F"]),
        }
    out["oracle_conditional"] = cond
    return out


def analyze_group(parts: Sequence[dict], comparators: Mapping) -> dict:
    """Every table for the datasets of one or more scenarios, per procedure and paired."""
    f, e = (_concat([p[proc] for p in parts]) for proc in PROCEDURES)
    return {
        "F": procedure_tables(f, comparators),
        "E": procedure_tables(e, comparators),
        "contrast": paired_contrast(f, e),
    }


# ------------------------------------------------------------------ run-level checks
def run_checks(records: Sequence[Mapping]) -> dict:
    folds = [
        fold
        for r in records
        for proc in PROCEDURES
        for fold in r[proc].get("folds") or []
    ]
    means = [fold["max_abs_training_column_mean"] for fold in folds]
    sds = [fold["min_training_sd"] for fold in folds]
    equal = sum(r["E"].get("fold_2022_equals_F") is True for r in records)
    return {
        "fold_2022_equals_F": syn.count_rate(equal, len(records)),
        "max_abs_training_column_mean": max(means) if means else None,
        "min_training_sd": min(sds) if sds else None,
        "folds_checked": len(folds),
        "non_ok_status": {
            proc: dict(
                Counter(
                    str(r[proc]["status"]) for r in records if r[proc]["status"] != "ok"
                )
            )
            for proc in PROCEDURES
        },
    }


# ------------------------------------------------------------------ public entry point
def build_summary(
    records: Sequence[Mapping],
    oracles: Sequence[Mapping],
    declaration: Mapping,
    extras: Mapping,
) -> dict:
    """{"summary": pooled tables, "scenario_summary": one entry per executed scenario}."""
    comparators = declaration["comparators"]
    oracle_map = {(o["scenario"], o["replicate"]): o for o in oracles}
    by_scenario: dict[str, list] = {}
    for r in records:
        by_scenario.setdefault(r["scenario"], []).append(r)
    for r in records:
        for proc in PROCEDURES:
            if proc not in r:
                raise ValueError(
                    f"scenario {r['scenario']} replicate {r['replicate']}: lacks {proc}"
                )

    scenario_summary, interaction_groups, additive_groups = [], {}, {}
    for scn in declaration["executed"]:
        data = _scenario_data(scn, by_scenario.get(scn["scenario"], []), oracle_map)
        sensitivity = float(scn["additive"]) == SENSITIVITY_ADDITIVE
        scenario_summary.append(
            {
                "synthetic": True,
                **{k: scn[k] for k in ("scenario", "block", "interaction", "additive")},
                **{k: scn[k] for k in ("dependence", "error", "pattern")},
                "datasets": int(len(data["F"]["U"])),
                "sensitivity": sensitivity,
                **analyze_group([data], comparators),
            }
        )
        level = _level_key(scn["pattern"], float(scn["interaction"]))
        interaction_groups.setdefault(level, []).append((scn, data))
        additive_groups.setdefault(f"{float(scn['additive']):g}", []).append(
            (scn, data)
        )

    def pooled(groups, extra):
        return {
            key: {
                "scenarios": len(members),
                **extra(key),
                **analyze_group([d for _, d in members], comparators),
            }
            for key, members in sorted(groups.items())
        }

    summary = {
        "synthetic": True,
        "delta": DELTA,
        "comparators": dict(comparators),
        "scenarios": len(scenario_summary),
        "omitted_optional": list(declaration.get("omitted_optional", [])),
        "datasets": {
            p: sum(s[p]["datasets"] for s in scenario_summary) for p in PROCEDURES
        },
        "checks": run_checks(records),
        "by_interaction_level": pooled(
            interaction_groups, lambda key: {"sensitivity": False}
        ),
        "by_additive_level": pooled(
            additive_groups,
            lambda key: {"sensitivity": float(key) == SENSITIVITY_ADDITIVE},
        ),
        "mechanism": dict(extras),
    }
    return syn.plain({"summary": summary, "scenario_summary": scenario_summary})


# ------------------------------------------------------------------ markdown rendering
def _f(x) -> str:
    if x is None:
        return "NA"
    if isinstance(x, bool) or isinstance(x, int):
        return str(x)
    return f"{x:.4g}"


def _p(r: Mapping) -> str:
    return _f(r["p"])


def _rate(r: Mapping) -> str:
    lo, hi = r["wilson95"]
    return f"{_f(r['p'])} [{_f(lo)}, {_f(hi)}]"


def _ms(r: Mapping) -> str:
    return f"{_f(r['mean'])} +/- {_f(r['se'])}"


def _table(headers: Sequence[str], rows: Sequence[Sequence]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _groups(summary: Mapping, family: str):
    """(label, group) rows; additive 1.2 is labeled sensitivity."""
    for key, g in summary[family].items():
        yield (f"{key} (sensitivity)" if g["sensitivity"] else key), g


def _quantile_cells(q: Mapping) -> list[str]:
    return [_f(q["n"]), *(_f(q[k]) for k in QUANTILE_KEYS)]


def render_markdown(summary: Mapping) -> str:
    """Compact GitHub tables mirroring the frozen analysis outputs 1 to 6."""
    interaction, additive = "by_interaction_level", "by_additive_level"
    comp = summary["comparators"]
    out = ["# E2 synthetic supplement analysis", ""]
    out.append(
        "Sampling statements under the synthetic model, not posteriors. Probabilities show "
        "Wilson 95% intervals; continuous quantities are mean +/- Monte Carlo SE. Additive 1.2 "
        "is a sensitivity scenario, not an estimate.\n"
    )
    out += [
        f"Datasets: F {_f(summary['datasets']['F'])}, E {_f(summary['datasets']['E'])}; "
        f"scenarios {_f(summary['scenarios'])}; delta {_f(summary['delta'])}.\n",
        "## 1. Fitted versus injected RMS\n",
    ]
    for title, family, kind, prob_key, comp_key in (
        (
            "1a. int_add by injected interaction level",
            interaction,
            "int_add",
            "P_pooled_le_comparator",
            "int_add_pooled",
        ),
        (
            "1b. add_blend by injected additive level",
            additive,
            "add_blend",
            "P_pooled_ge_comparator",
            "add_blend_pooled",
        ),
    ):
        rows = []
        for label, g in _groups(summary, family):
            for proc in PROCEDURES:
                t = g[proc]["fitted_rms"][kind]
                extra = (
                    [_rate(t["P_pooled_le_0.25"]), _rate(t["P_2022_le_comparator"])]
                    if kind == "int_add"
                    else ["NA", "NA"]
                )
                rows.append(
                    [
                        label,
                        proc,
                        *_quantile_cells(t["pooled"]),
                        _rate(t[prob_key]),
                        *extra,
                    ]
                )
        out += [
            f"### {title} (comparator {_f(comp[comp_key])})\n",
            _table(
                [
                    "level",
                    "proc",
                    "n",
                    *QUANTILE_KEYS,
                    "P vs comparator",
                    "P(<=0.25)",
                    "P(2022<=comparator)",
                ],
                rows,
            ),
        ]
    rows = [
        [
            label,
            proc,
            s,
            *_quantile_cells(g[proc]["fitted_rms"]["int_add"]["by_season"][s]),
        ]
        for label, g in _groups(summary, interaction)
        for proc in PROCEDURES
        for s in ("2022", "2025")
    ]
    out += [
        "### 1c. int_add by season (2022 fold only, and 2025)\n",
        _table(["level", "proc", "season", "n", *QUANTILE_KEYS], rows),
    ]

    out.append("## 2. Paired contrast E minus F (matched datasets)\n")
    for family, hyp, s_key in (
        (interaction, "H_int", "S_int"),
        (additive, "H_add", "S_add"),
    ):
        rows = []
        for label, g in _groups(summary, family):
            c = g["contrast"]
            d = c[f"support_{s_key}"]["discordant"]
            rows.append(
                [
                    label,
                    _f(c["datasets"]),
                    _ms(c["fitted_rms_int_add_pooled"]),
                    _ms(c["fitted_rms_add_blend_pooled"]),
                    _ms(c[f"realized_gain_{hyp}"]),
                    _ms(c[f"half_width_{hyp}"]),
                    _ms(c[f"support_{s_key}"]["rate_difference"]),
                    f"{d['F_only']}/{d['E_only']}/{d['both']}/{d['neither']}",
                    _ms(c["oracle_conditional"]["bias"][hyp]["E_minus_F"]),
                    _ms(
                        c["oracle_conditional"]["coverage_of_theta_rep"][hyp][
                            "E_minus_F"
                        ]
                    ),
                ]
            )
        out += [
            f"### 2 {hyp}\n",
            _table(
                [
                    "level",
                    "n",
                    "int_add RMS",
                    "add_blend RMS",
                    "gain",
                    "half width",
                    f"{s_key} rate diff",
                    "F-only/E-only/both/neither",
                    "bias",
                    "coverage",
                ],
                rows,
            ),
        ]

    out.append("## 3. Gate decomposition\n")
    for letter, family, hyp in (
        ("3a", interaction, "H_int"),
        ("3b", additive, "H_add"),
    ):
        s_key = HYPOTHESES[hyp][0]
        label_key = "dispositions" if hyp == "H_int" else "additive_labels"
        main, sole, joint, labels = [], [], [], []
        for label, g in _groups(summary, family):
            for proc in PROCEDURES:
                t = g[proc]["gates"][hyp]
                ind, cum = t["individual"], t["cumulative"]
                main.append(
                    [
                        label,
                        proc,
                        _f(t["datasets"]),
                        *(_p(ind[k]) for k in GATES),
                        _p(cum["early_week"]),
                        _rate(t[s_key]),
                        _p(t["g_ge_delta"]),
                        _p(t["L_gt_delta"]),
                        _p(t["R_lt_delta"]),
                        _p(t["unresolved"]),
                        _p(t["U"]),
                    ]
                )
                sole.append(
                    [
                        label,
                        proc,
                        *(_p(t["sole_failing"][k]) for k in GATES),
                        _f(t["stability_mismatch"]),
                    ]
                )
                joint.append(
                    [
                        label,
                        proc,
                        "; ".join(
                            f"{j['pattern']} {_p(j)}" for j in t["joint_failure"][:4]
                        ),
                    ]
                )
                labels.append(
                    [
                        label,
                        proc,
                        "; ".join(f"{k} {_p(v)}" for k, v in t[label_key].items()),
                    ]
                )
        out += [
            f"### {letter}. {hyp}: individual pass, cumulative pass, support, practical magnitude\n",
            _table(
                [
                    "level",
                    "proc",
                    "n",
                    *(f"{k}" for k in GATES),
                    "all five (cumulative)",
                    s_key,
                    "g>=delta",
                    "L>delta",
                    "R<delta",
                    "L<=delta<=R",
                    "U",
                ],
                main,
            ),
            f"### {letter}. {hyp}: sole failing gate\n",
            _table(["level", "proc", *GATES, "stability mismatch"], sole),
            f"### {letter}. {hyp}: joint failure patterns (top 4)\n",
            _table(["level", "proc", "patterns"], joint),
            f"### {letter}. {hyp}: {label_key}\n",
            _table(["level", "proc", label_key], labels),
        ]
    rows = [
        [label, proc, _rate(g[proc]["nominal_holm_fwer"])]
        for label, g in _groups(summary, interaction)
        for proc in PROCEDURES
    ]
    out += [
        "### 3c. Nominal Holm family-wise rejection (true nulls only, by interaction level)\n",
        _table(["level", "proc", "P(any true null Holm-rejected)"], rows),
    ]

    out.append("## 4. Mechanism diagnostics\n")
    rows = [
        [label, proc, kind, *_quantile_cells(g[proc]["early_share"][kind])]
        for label, g in _groups(summary, interaction)
        for proc in PROCEDURES
        for kind in KINDS
    ]
    out += [_table(["level", "proc", "fitted", "n", *QUANTILE_KEYS], rows)]
    out += [
        "```json",
        json.dumps(summary["mechanism"], sort_keys=True, indent=1),
        "```\n",
    ]

    out.append("## 5. Interval half-width (R - L) / 2\n")
    for family, hyp in ((interaction, "H_int"), (additive, "H_add")):
        rows = [
            [label, proc, *_quantile_cells(g[proc]["interval_width"][hyp])]
            for label, g in _groups(summary, family)
            for proc in PROCEDURES
        ]
        out += [f"### 5 {hyp}\n", _table(["level", "proc", "n", *QUANTILE_KEYS], rows)]

    out.append("## 6. Oracle tables\n")
    for family, hyp in ((interaction, "H_int"), (additive, "H_add")):
        cond, unc = [], []
        for label, g in _groups(summary, family):
            for proc in PROCEDURES:
                c = g[proc]["oracle_conditional"][hyp]
                cond.append(
                    [
                        label,
                        proc,
                        _rate(c["coverage_of_theta_rep"]),
                        _ms(c["bias"]),
                        _f(c["median_oracle_mc_se"]),
                    ]
                )
                u = g[proc]["oracle_unconditional"][hyp]
                unc.append(
                    [
                        label,
                        proc,
                        _ms(u["Theta"]),
                        _ms(u["ghat"]["mean"]),
                        f"{_f(u['bias_vs_Theta']['bias'])} +/- {_f(u['bias_vs_Theta']['se'])}",
                        _rate(u["coverage_of_Theta"]),
                        _f(u["ghat"]["quantiles"]["p05"]),
                        _f(u["ghat"]["quantiles"]["median"]),
                        _f(u["ghat"]["quantiles"]["p95"]),
                    ]
                )
        out += [
            f"### 6 {hyp}: conditional oracle (coverage of theta_rep)\n",
            _table(
                [
                    "level",
                    "proc",
                    "coverage",
                    "bias g - theta_rep",
                    "median oracle MC SE",
                ],
                cond,
            ),
            f"### 6 {hyp}: unconditional rolling procedure (coverage of Theta)\n",
            _table(
                [
                    "level",
                    "proc",
                    "Theta",
                    "mean g",
                    "bias vs Theta",
                    "coverage of Theta",
                    "g p05",
                    "g median",
                    "g p95",
                ],
                unc,
            ),
        ]

    chk = summary["checks"]
    out += [
        "## Checks\n",
        f"- E 2022 fold equals F: {_rate(chk['fold_2022_equals_F'])}",
        f"- max |training column mean|: {_f(chk['max_abs_training_column_mean'])}; min training SD: {_f(chk['min_training_sd'])}",
        f"- non-ok statuses: {json.dumps(chk['non_ok_status'], sort_keys=True)}",
    ]
    return "\n".join(out) + "\n"
