"""E2 feasibility `summary`: the acceptance matrix (contract section 12) over the stages.

    uv run python -m scripts.research.e2_summary --stages stages.json \
        [--lab-root P] [--dry-run] [--markdown PATH]

`stages.json` maps a stage name to `{"key", "sha256"}` for the five real stages
(`measurements`, `reliability`, `derangements`, `fold-2022`, `history`) and the five
synthetic stages (`synthetic-benchmark`, `-declaration`, `-study`, `-reproduce`,
`-summary`). Every stage manifest and child is read through the verified
`SelectiveStageReader` (outcome files are path-refused); nothing here computes a
statistic from an outcome. The command verifies the preflight pins, each stage's
provenance and currency, evaluates acceptance items 1-15, writes the exposure receipt
and publishes `e2-feasibility-summary-<commit12>` (unless `--dry-run`).

Summary stage allowlist (its own: the `summary` kind has no entry in `ALLOWLIST_A`):
the administrative names of allowlist C that this stage uses, plus
`acceptance_matrix.json`, `stage_index.json`, `currency.json` and `exposure.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from cks_picks_cfb.ratings_lab import e2_measurements as e2m
from scripts.research import e2_feasibility as e2
from scripts.research import simple_benchmarks as benchmarks

REAL_KINDS = ("measurements", "reliability", "derangements", "fold-2022", "history")
SYNTHETIC_KINDS = (
    "synthetic-benchmark",
    "synthetic-declaration",
    "synthetic-study",
    "synthetic-reproduce",
    "synthetic-summary",
)
STAGE_KINDS = (*REAL_KINDS, *SYNTHETIC_KINDS)
MEASUREMENT_DERIVED = frozenset(REAL_KINDS)  # carry the clarification block
CURRENCY_KIND = {**{k: k for k in REAL_KINDS}, "synthetic-study": "synthetic"}

# JSON children read from each stage (the only ones requested).
READ_CHILDREN: dict[str, frozenset[str]] = {
    "measurements": frozenset(
        {
            "summary.json",
            "access.json",
            "play_checks.json",
            "play_shares.json",
            "expected_pass.json",
            "covered_share.json",
            "construction_reliability.json",
        }
    ),
    "reliability": frozenset(
        {
            "summary.json",
            "access.json",
            "acceptance_reliability.json",
            "construction_reliability.json",
        }
    ),
    "derangements": frozenset(
        {
            "summary.json",
            "access.json",
            "derangement_validity.json",
            "derangement_diagnostics.json",
            "kept_inputs_receipt.json",
        }
    ),
    "fold-2022": frozenset(
        {
            "summary.json",
            "access.json",
            "row_counts.json",
            "fold_parameters.json",
            "prediction_differences.json",
            "rho_diagnostic.json",
            "mean_contribution.json",
        }
    ),
    "history": frozenset(
        {
            "summary.json",
            "access.json",
            "history_reproduction.json",
            "leakage_receipts.json",
        }
    ),
    "synthetic-benchmark": frozenset({"no_real_outcome_receipt.json", "runtime.json"}),
    "synthetic-declaration": frozenset({"declaration.json"}),
    "synthetic-study": frozenset(
        {
            "declaration.json",
            "runtime.json",
            "scenario_summary.json",
            "no_real_outcome_receipt.json",
        }
    ),
    "synthetic-reproduce": frozenset(
        {"scenario_summary.json", "runtime.json", "no_real_outcome_receipt.json"}
    ),
    "synthetic-summary": frozenset(
        {"summary.json", "scenario_summary.json", "no_real_outcome_receipt.json"}
    ),
}

# The manifest is `<stage>.json`; `e2.STAGE_ARGUMENT["summary"]` would collide with the
# child `summary.json`, so this stage names its manifest `acceptance-summary.json`.
STAGE_ARGUMENT = "acceptance-summary"
SUMMARY_ALLOWLIST = frozenset(
    {
        "summary.json",
        "receipt.json",
        "inputs.json",
        "access.json",
        "clarifications.json",
        "currency.json",
        "acceptance_matrix.json",
        "stage_index.json",
        "exposure.json",
    }
)
assert SUMMARY_ALLOWLIST <= e2.ALLOWLIST_C | {
    "acceptance_matrix.json",
    "stage_index.json",
    "exposure.json",
}

# Contract section 12 thresholds.
AMBIGUOUS_SEASON_MAX = 0.03
AMBIGUOUS_POOLED_MAX = 0.02
GARBAGE_AGREEMENT_MIN = 0.999
SACK_DROPBACK_MIN = 1.0
COVERED_POOLED_FLOOR = 0.7
COVERED_BAND_FLOOR = 0.5
RELIABILITY_MIN_TEAM_SEASONS = 300
HISTORY_TOLERANCE = 1e-9
TRAINING_MEAN_TOLERANCE = 1e-12
ZERO_VARIANCE_SD = 1e-9
SYNTHETIC_BUDGET_HOURS = 48.0
EXPECTED_SCENARIOS = 48
EXPECTED_PLACEBO_FITS = 40
MODELED_SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)
FLAG_KEYS = re.compile(r"passed|unchanged|no_model_trains|control_cutoff_moves")


class SummaryError(RuntimeError):
    """The stages file or a stage is unusable; the summary cannot be built."""


# ------------------------------------------------------------------ reading
def read_stages(
    reader: e2.SelectiveStageReader, stages: Mapping[str, Mapping]
) -> tuple[dict[str, dict[str, object]], dict[str, dict]]:
    """JSON children and manifest metadata of every stage, through the reader."""
    if missing := [k for k in STAGE_KINDS if k not in stages]:
        raise SummaryError(f"stages file lacks {missing}")
    docs: dict[str, dict[str, object]] = {}
    manifests: dict[str, dict] = {}
    for kind in STAGE_KINDS:
        key, digest = stages[kind]["key"], stages[kind]["sha256"]
        pin = e2.StagePin(key, digest, READ_CHILDREN[kind])
        _, manifests[kind] = reader.manifest(key, digest)
        docs[kind] = {
            name.removesuffix(".json"): json.loads(reader.child(pin, name))
            for name in sorted(READ_CHILDREN[kind])
        }
    return docs, manifests


# ------------------------------------------------------------------ provenance
def stage_provenance(
    kind: str, key: str, manifest: Mapping, stages: Mapping, pre: Mapping
) -> dict:
    """Pin, status, clarification and upstream checks for one stage's metadata."""
    meta = manifest["metadata"]
    commit = str(meta.get("commit", ""))
    synthetic = kind.startswith("synthetic")
    modules = meta.get("module_sha256", {})
    checks = {
        "commit_in_stage_key": len(commit) == 40 and commit[:12] in key,
        "contract_pinned": meta.get("contract") == pre["contract"],
        "review_pinned": meta.get("review_pin") == pre["review_pin"],
        "module_hashes_recorded": set(e2.DEPENDENCY_MODULES) <= set(modules)
        and "missing" not in modules.values(),
        "status_ok": synthetic or meta.get("status") == "ok",
        "synthetic_flag": meta.get("synthetic") is True if synthetic else True,
        "upstream_matches_stages_file": all(
            stages.get(name, {}).get("sha256") == ref["sha256"]
            for name, ref in meta.get("upstream", {}).items()
            if name in stages
        ),
    }
    if kind in MEASUREMENT_DERIVED:
        block = meta.get("clarifications") or {}
        checks["clarification_block"] = block == pre["clarifications"] and bool(
            block.get("text")
        )
    return {
        "commit": commit,
        "stage_key": key,
        "stage_sha256": stages[kind]["sha256"],
        "checks": checks,
        "passed": all(checks.values()),
    }


# ------------------------------------------------------------------ exposure
def stage_exposure(kind: str, docs: Mapping[str, object]) -> dict:
    """What one stage's own access receipt asserts about outcome files and targets."""
    if kind.startswith("synthetic"):
        receipt = docs.get("no_real_outcome_receipt")
        if receipt is None:  # declaration stage: no storage access at all
            return {"outcome_file_opened": False, "receipt": "none"}
        return {
            "outcome_file_opened": bool(receipt["real_outcome_file_opened"]),
            "receipt": "no_real_outcome_receipt",
        }
    access = docs["access"]
    touched = {str(n) for n in access.get("storage_files_touched", [])}
    latest = access.get("latest_target_season")
    return {
        "outcome_file_opened": bool(access["prohibited_file_opened"])
        or bool(e2.PROHIBITED_CHILDREN & touched),
        "target_loader_below_2022": bool(access["target_seasons_below_first_headline"])
        and (latest is None or int(latest) < e2.FIRST_HEADLINE),
        "latest_target_season": latest,
        "receipt": "access",
    }


def guard_violations(docs: Mapping[str, Mapping[str, object]]) -> list[str]:
    """Real-stage JSON children that the E2 metric-key guard refuses."""
    refused = []
    for kind in REAL_KINDS:
        for name, value in docs[kind].items():
            try:
                e2.assert_e2_guard(value)
            except ValueError as exc:
                refused.append(f"{kind}/{name}: {exc}")
    return refused


def exposure_receipt(
    docs: Mapping[str, Mapping[str, object]],
    reader: e2.SelectiveStageReader,
    env: e2.Environment,
) -> dict:
    """Aggregate: no outcome file opened, no 2022+ target returned, guard clean."""
    per_stage = {kind: stage_exposure(kind, docs[kind]) for kind in STAGE_KINDS}
    log = getattr(env.storage.output, "log", [])
    touched = {key.rsplit("/", 1)[-1] for _, key in log}
    requested = {name for _, name in reader.requests}
    violations = guard_violations(docs)
    return {
        "per_stage": per_stage,
        "no_outcome_file_opened_by_any_stage": not any(
            s["outcome_file_opened"] for s in per_stage.values()
        ),
        "no_target_season_2022_plus_returned": all(
            s.get("target_loader_below_2022", True) for s in per_stage.values()
        ),
        "this_command_opened_no_outcome_file": not (
            e2.PROHIBITED_CHILDREN & (touched | requested)
        ),
        "guard_violations": violations,
        "guard_clean": not violations,
    }


# ------------------------------------------------------------------ acceptance
def _item(number: int, name: str, passed: bool, value, threshold, source: str) -> dict:
    return {
        "item": number,
        "name": name,
        "passed": bool(passed),
        "value": value,
        "threshold": threshold,
        "source": source,
    }


def _flags(value) -> Iterable[tuple[str, bool]]:
    """Every boolean leaf whose key names a pass/unchanged assertion."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(item, bool) and FLAG_KEYS.search(str(key)):
                yield str(key), item
            else:
                yield from _flags(item)
    elif isinstance(value, list):
        for item in value:
            yield from _flags(item)


def _by_season(mapping: Mapping) -> dict[int, object]:
    return {int(k): v for k, v in sorted(mapping.items(), key=lambda kv: int(kv[0]))}


def _all_true(mapping: Mapping) -> bool:
    return all(mapping.values()) and bool(mapping)


def item_receipts(
    docs: Mapping, provenance: Mapping, exposure: Mapping, pre: Mapping
) -> dict:
    real_ok = {k: docs[k]["summary"]["status"] == "ok" for k in REAL_KINDS}
    synthetic_ok = {
        k: provenance[k]["passed"]
        and not exposure["per_stage"][k]["outcome_file_opened"]
        for k in SYNTHETIC_KINDS
    }
    stage_ok = {
        k: provenance[k]["passed"] and (real_ok.get(k) or synthetic_ok.get(k))
        for k in STAGE_KINDS
    }
    return _item(
        1,
        "every receipt passes",
        _all_true(stage_ok) and exposure["guard_clean"],
        {"stage_receipt_ok": stage_ok, "guard_clean": exposure["guard_clean"]},
        "all stages ok, provenance verified, guard clean",
        "stage summaries, manifests and guard",
    )


def item_reruns(docs: Mapping) -> dict:
    rerun = {
        k: bool(docs[k]["summary"]["checks"].get("deterministic_rerun"))
        for k in ("measurements", "derangements", "fold-2022")
    }
    return _item(
        2,
        "real preflights run twice byte-identical",
        _all_true(rerun),
        {
            "deterministic_rerun": rerun,
            "single_run": ["reliability", "history"],
            "note": "reliability and history record no in-process second run; "
            "whether a second publication reproduced their stage SHA-256 is "
            "not recorded in the stages",
        },
        "deterministic_rerun true for measurements, derangements, fold-2022",
        "summary.json checks",
    )


def item_play_checks(docs: Mapping) -> list[dict]:
    shares = _by_season(docs["measurements"]["play_shares"]["seasons"])
    checks = docs["measurements"]["play_checks"]
    ambiguous = {s: r["ambiguous_share"] for s, r in shares.items()}
    garbage = {s: r["garbage_agreement_share"] for s, r in shares.items()}
    sacks = {s: r["sack_dropback_share"] for s, r in shares.items()}
    source = "measurements/play_checks.json, play_shares.json"
    return [
        _item(
            3,
            "ambiguous plays",
            max(ambiguous.values()) <= AMBIGUOUS_SEASON_MAX
            and checks["ambiguous_pooled_share"] <= AMBIGUOUS_POOLED_MAX
            and _all_true(checks["ambiguous_season_ok"])
            and checks["ambiguous_pooled_ok"],
            {
                "max_season_share": max(ambiguous.values()),
                "pooled_share": checks["ambiguous_pooled_share"],
            },
            {
                "per_season_max": AMBIGUOUS_SEASON_MAX,
                "pooled_max": AMBIGUOUS_POOLED_MAX,
            },
            source,
        ),
        _item(
            4,
            "garbage-flag agreement",
            min(garbage.values()) >= GARBAGE_AGREEMENT_MIN
            and _all_true(checks["garbage_agreement_ok"]),
            {"min_season_agreement": min(garbage.values())},
            {"per_season_min": GARBAGE_AGREEMENT_MIN},
            source,
        ),
        _item(
            5,
            "sacks have dropback = 1",
            min(sacks.values()) >= SACK_DROPBACK_MIN
            and _all_true(checks["sack_dropback_ok"]),
            {
                "min_season_share": min(sacks.values()),
                "n_sacks": sum(r["n_sacks"] for r in shares.values()),
            },
            {"min_share": SACK_DROPBACK_MIN},
            source,
        ),
    ]


def item_convergence(docs: Mapping) -> dict:
    models = docs["measurements"]["expected_pass"]["models"]
    return _item(
        6,
        "expected-pass convergence in every season",
        all(m["converged"] for m in models) and bool(models),
        {
            "seasons": [m["season"] for m in models],
            "max_n_iter": max(m["n_iter"] for m in models),
            "all_converged": all(m["converged"] for m in models),
        },
        "converged in every season",
        "measurements/expected_pass.json",
    )


def item_covered_share(docs: Mapping) -> dict:
    cs = docs["measurements"]["covered_share"]
    rows = cs["headline"]
    floored = [r for r in rows if r["floor"] is not None]
    pooled = [r for r in rows if r["scope"] == "pooled"]
    bands = [r for r in floored if r["scope"] != "pooled"]
    training = [r for s in cs["training_by_season"].values() for r in s]
    passed = (
        cs["floors"] == {"band": COVERED_BAND_FLOOR, "pooled": COVERED_POOLED_FLOOR}
        and len(pooled) == len(e2m.INPUTS)
        and all(r["covered_share"] >= r["floor"] for r in floored)
        and all(r["meets_floor"] for r in rows)
    )
    return _item(
        7,
        "covered-share floors",
        passed,
        {
            "min_pooled": min(r["covered_share"] for r in pooled),
            "min_floored_band": min(r["covered_share"] for r in bands),
            "training_floors_met": all(r["meets_floor"] for r in training),
        },
        {"pooled_min": COVERED_POOLED_FLOOR, "bands_2_3_up_min": COVERED_BAND_FLOOR},
        "measurements/covered_share.json",
    )


def construction_minimums(records: list[Mapping]) -> dict:
    """Minimum teams, pairs and r_S over the modeled seasons, with where they occur."""
    modeled = [r for r in records if r["season"] in MODELED_SEASONS]
    expected = {(s, c) for s in MODELED_SEASONS for c in e2m.COMPONENTS}
    low_teams = min(modeled, key=lambda r: r["n_team_seasons"])
    low_pairs = min(modeled, key=lambda r: r["n_pairs"])
    low_r = min(modeled, key=lambda r: r["r_s"])
    return {
        "complete": {(r["season"], r["input"]) for r in modeled} == expected,
        "min_team_seasons": [
            low_teams["n_team_seasons"],
            low_teams["season"],
            low_teams["input"],
        ],
        "min_pairs": [low_pairs["n_pairs"], low_pairs["season"], low_pairs["input"]],
        "min_r_s": [low_r["r_s"], low_r["season"], low_r["input"]],
        "non_standard_branches": sorted(
            f"{r['season']}/{r['input']}={r['branch']}"
            for r in modeled
            if r["branch"] != "standard"
        ),
        "per_season": {
            s: {
                "min_team_seasons": min(
                    r["n_team_seasons"] for r in modeled if r["season"] == s
                ),
                "min_pairs": min(r["n_pairs"] for r in modeled if r["season"] == s),
            }
            for s in MODELED_SEASONS
        },
    }


def item_reliability(docs: Mapping) -> dict:
    inputs = docs["reliability"]["acceptance_reliability"]["inputs"]
    cons = docs["measurements"]["construction_reliability"]
    minimums = construction_minimums(cons["construction"])
    same_copy = cons == docs["reliability"]["construction_reliability"]
    low = min(inputs, key=lambda k: inputs[k]["reliability_lower"])
    accept = all(
        inputs[k]["reliability_lower"] > 0
        and inputs[k]["n_team_seasons"] >= RELIABILITY_MIN_TEAM_SEASONS
        and not inputs[k]["stop"]
        for k in e2m.INPUTS
    ) and set(inputs) == set(e2m.INPUTS)
    construction = (
        minimums["complete"]
        and minimums["min_team_seasons"][0] >= e2m.MIN_TEAM_SEASONS
        and minimums["min_pairs"][0] >= e2m.MIN_LAMBDA_PAIRS
        and minimums["min_r_s"][0] > 0
    )
    return _item(
        8,
        "acceptance reliability and construction minimums",
        accept and construction and same_copy,
        {
            "lowest_lower_bound": [inputs[low]["reliability_lower"], low],
            "min_n_team_seasons": min(v["n_team_seasons"] for v in inputs.values()),
            "construction": minimums,
            "reliability_stage_copy_identical": same_copy,
        },
        {
            "lower_bound_gt": 0,
            "n_min": RELIABILITY_MIN_TEAM_SEASONS,
            "team_seasons_min": e2m.MIN_TEAM_SEASONS,
            "pairs_min": e2m.MIN_LAMBDA_PAIRS,
        },
        "reliability/acceptance_reliability.json, "
        "measurements/construction_reliability.json",
    )


def fold_fits(docs: Mapping) -> dict[str, Mapping]:
    params = docs["fold-2022"]["fold_parameters"]
    return {**params["arms"], **params["placebo_fits"]}


def item_zero_variance(docs: Mapping) -> dict:
    fits = fold_fits(docs)
    smallest = min(min(f["input_sds"]) for f in fits.values())
    checks = docs["fold-2022"]["summary"]["checks"]
    return _item(
        9,
        "no zero-variance column",
        smallest > ZERO_VARIANCE_SD and checks["no_zero_variance_column"],
        {"min_training_sd": smallest, "fits": len(fits)},
        {"sd_gt": ZERO_VARIANCE_SD},
        "fold-2022/fold_parameters.json",
    )


def item_history(docs: Mapping) -> dict:
    rep = docs["history"]["history_reproduction"]
    comparison = rep["forecast_comparison"]
    per_season = {
        s: max(c["max_abs_difference"] for c in r["columns"].values())
        for s, r in _by_season(comparison["by_season"]).items()
    }
    folds = rep["out_of_fold"]
    return _item(
        10,
        "earlier blend forecasts reproduce with out-of-fold provenance",
        max(per_season.values()) <= HISTORY_TOLERANCE
        and comparison["passed"]
        and folds["passed"]
        and folds["rows_trained_on_later_seasons"] == 0
        and sorted(per_season) == [2018, 2019, 2021],
        {
            "max_abs_difference_by_season": per_season,
            "max_abs_difference": max(per_season.values()),
            "rows": comparison["n_rows"],
            "rows_trained_on_later_seasons": folds["rows_trained_on_later_seasons"],
        },
        {"max_abs_difference": HISTORY_TOLERANCE},
        "history/history_reproduction.json",
    )


def item_leakage(docs: Mapping) -> dict:
    flags = list(_flags(docs["history"]["leakage_receipts"]))
    return _item(
        11,
        "leakage tests bitwise unchanged",
        bool(flags) and all(v for _, v in flags),
        {"assertions": len(flags), "false": [k for k, v in flags if not v]},
        "every assertion true",
        "history/leakage_receipts.json",
    )


def item_derangements(docs: Mapping) -> dict:
    validity = docs["derangements"]["derangement_validity"]
    kept = docs["derangements"]["kept_inputs_receipt"]
    summaries = {f: validity[f]["summary"] for f in ("int_plc", "add_plc")}
    return _item(
        12,
        "every derangement valid per section 8",
        all(s["all_valid"] and s["n_variants"] == 20 for s in summaries.values())
        and kept["all_bitwise_equal"],
        {
            "variants": {f: s["n_variants"] for f, s in summaries.items()},
            "invalid": {f: s["n_invalid"] for f, s in summaries.items()},
            "kept_inputs_bitwise_equal": kept["all_bitwise_equal"],
        },
        "20 valid int_plc and 20 valid add_plc",
        "derangements/derangement_validity.json, kept_inputs_receipt.json",
    )


def item_training_means(docs: Mapping) -> dict:
    fits = fold_fits(docs)
    largest = max(
        max(abs(m) for m in f["training_column_means"]) for f in fits.values()
    )
    reported = max(f["training_column_mean_abs_max"] for f in fits.values())
    return _item(
        13,
        "training column means within tolerance",
        len(fits) == 2 + EXPECTED_PLACEBO_FITS
        and largest <= TRAINING_MEAN_TOLERANCE
        and reported <= TRAINING_MEAN_TOLERANCE
        and docs["fold-2022"]["summary"]["checks"]["training_column_means_zero"],
        {
            "fits": len(fits),
            "max_abs_mean": largest,
            "max_reported_abs_mean": reported,
        },
        {"abs_mean_max": TRAINING_MEAN_TOLERANCE},
        "fold-2022/fold_parameters.json",
    )


def item_synthetic(docs: Mapping) -> dict:
    declaration = docs["synthetic-study"]["declaration"]
    scenarios = docs["synthetic-study"]["scenario_summary"]
    executed = declaration["executed"]
    done = {s["scenario"]: s["datasets"] for s in scenarios}
    planned = {e["scenario"]: e["datasets"] for e in executed}
    cpu_seconds = sum(
        docs[k]["runtime"]["children_cpu_seconds"]
        for k in ("synthetic-benchmark", "synthetic-study", "synthetic-reproduce")
    )
    budget_hours = declaration["rule"]["budget_cpu_seconds"] / 3600
    repro = docs["synthetic-reproduce"]["scenario_summary"][0]
    study_cpu_hours = docs["synthetic-study"]["runtime"]["worker_cpu_hours"]
    return _item(
        14,
        "synthetic study complete within budget, reproduction byte-identical",
        len(executed) == EXPECTED_SCENARIOS
        and done == planned
        and not declaration["omitted_optional"]
        and cpu_seconds / 3600 <= SYNTHETIC_BUDGET_HOURS
        and budget_hours == SYNTHETIC_BUDGET_HOURS
        and repro["all_identical"] is True,
        {
            "scenarios_declared": len(executed),
            "scenarios_completed": len(done),
            "datasets_completed": sum(done.values()),
            "omitted_optional": declaration["omitted_optional"],
            "cpu_hours_children_all_phases": cpu_seconds / 3600,
            "study_worker_cpu_hours": study_cpu_hours,
            "reproduction_all_identical": repro["all_identical"],
            "reproduction_comparisons": repro["comparisons"],
        },
        {"scenarios": EXPECTED_SCENARIOS, "cpu_hours_max": SYNTHETIC_BUDGET_HOURS},
        "synthetic-declaration/study/reproduce",
    )


def item_ledger(pre: Mapping) -> dict:
    return _item(
        15,
        "ledger holds 12 looks",
        pre["ledger_count"] == e2.EXPECTED_LOOKS,
        {"ledger_count": pre["ledger_count"]},
        {"looks": e2.EXPECTED_LOOKS},
        "preflight (ledger.read_all)",
    )


def acceptance_matrix(
    docs: Mapping, provenance: Mapping, exposure: Mapping, pre: Mapping
) -> list[dict]:
    """Contract section 12, items 1 to 15, each with value, threshold and source."""
    return [
        item_receipts(docs, provenance, exposure, pre),
        item_reruns(docs),
        *item_play_checks(docs),
        item_convergence(docs),
        item_covered_share(docs),
        item_reliability(docs),
        item_zero_variance(docs),
        item_history(docs),
        item_leakage(docs),
        item_derangements(docs),
        item_training_means(docs),
        item_synthetic(docs),
        item_ledger(pre),
    ]


# ------------------------------------------------------------------ markdown
def fmt(value) -> str:
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, float):
        return format(value, ".6g")
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(fmt(v) for v in value) + "]"
    return str(value)


def table(headers: list[str], rows: Iterable[Iterable]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(fmt(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _section(title: str, *parts: str) -> str:
    return f"\n## {title}\n\n" + "\n".join(parts)


def md_matrix(matrix: list[dict], summary: Mapping) -> str:
    rows = [
        (
            m["item"],
            m["name"],
            "PASS" if m["passed"] else "FAIL",
            json.dumps(m["value"], sort_keys=True),
            json.dumps(m["threshold"], sort_keys=True),
            m["source"],
        )
        for m in matrix
    ]
    return _section(
        f"Acceptance matrix (status: {summary['status']})",
        table(["#", "item", "result", "value", "threshold", "source"], rows),
    )


def md_construction(docs: Mapping) -> str:
    cons = docs["measurements"]["construction_reliability"]["construction"]
    rows = [
        (
            r["season"],
            r["input"],
            r["branch"],
            r["r_s"],
            r["m_bar_s"],
            r["k_s"],
            r["n_team_seasons"],
            r["n_pairs"],
            r["lambda_coef"],
        )
        for r in cons
    ]
    mins = construction_minimums(cons)
    per_s = [
        (s, v["min_team_seasons"], v["min_pairs"])
        for s, v in mins["per_season"].items()
    ]
    return _section(
        "Measurement construction (modeled seasons from 2018)",
        f"Minimum r_S {fmt(mins['min_r_s'])}; minimum team-seasons "
        f"{fmt(mins['min_team_seasons'])}; minimum pairs {fmt(mins['min_pairs'])}; "
        f"non-standard branches {fmt(mins['non_standard_branches'])}.\n",
        table(["S", "min team-seasons", "min pairs"], per_s),
        table(
            [
                "S",
                "component",
                "branch",
                "r_S",
                "m_bar_S",
                "k_S",
                "team-seasons",
                "pairs",
                "lambda_S",
            ],
            rows,
        ),
    )


def _coverage_table(rows: list[Mapping]) -> str:
    scopes = ["pooled", *e2m.BANDS]
    by = {(r["input"], r["scope"]): r for r in rows}
    return table(
        ["input", *scopes],
        [
            [
                i,
                *[
                    by[(i, s)]["covered_share"] if (i, s) in by else "n/a"
                    for s in scopes
                ],
            ]
            for i in e2m.INPUTS
        ],
    )


def md_coverage(docs: Mapping) -> str:
    cs = docs["measurements"]["covered_share"]
    parts = [
        f"Headline seasons {fmt(cs['headline_seasons'])}; floors {fmt(cs['floors'])}.\n"
    ]
    parts += [
        "Headline covered share (data_informed):\n",
        _coverage_table(cs["headline"]),
    ]
    for season, rows in _by_season(cs["training_by_season"]).items():
        parts += [f"Training season {season}:\n", _coverage_table(rows)]
    return _section("Coverage", *parts)


def md_reliability(docs: Mapping) -> str:
    inputs = docs["reliability"]["acceptance_reliability"]["inputs"]
    rows = [
        (
            k,
            v["correlation"],
            v["reliability_lower"],
            v["reliability_upper"],
            v["n_team_seasons"],
            v["status"],
        )
        for k, v in inputs.items()
    ]
    return _section(
        "Acceptance reliability",
        table(["input", "corr", "lower", "upper", "n team-seasons", "status"], rows),
    )


def md_play_tables(docs: Mapping) -> str:
    models = docs["measurements"]["expected_pass"]["models"]
    shares = _by_season(docs["measurements"]["play_shares"]["seasons"])
    return _section(
        "Expected-pass models and play shares",
        table(
            [
                "season",
                "train seasons",
                "n_train",
                "n_iter",
                "converged",
                "intercept",
                "calibration offset",
            ],
            [
                (
                    m["season"],
                    m["train_seasons"],
                    m["n_train"],
                    m["n_iter"],
                    m["converged"],
                    m["intercept"],
                    m["calibration_offset"],
                )
                for m in models
            ],
        ),
        table(
            [
                "season",
                "plays",
                "eligible",
                "ambiguous",
                "garbage agree",
                "sack dropback",
                "kneel",
                "spike",
                "scramble text",
            ],
            [
                (
                    s,
                    r["n_plays"],
                    r["n_eligible"],
                    r["ambiguous_share"],
                    r["garbage_agreement_share"],
                    r["sack_dropback_share"],
                    r["kneel_share"],
                    r["spike_share"],
                    r["scramble_text_share"],
                )
                for s, r in shares.items()
            ],
        ),
    )


def md_history(docs: Mapping, matrix: list[dict]) -> str:
    rep = docs["history"]["history_reproduction"]
    value = next(m for m in matrix if m["item"] == 10)["value"]
    rows = [
        (s, r["n_rows"], max(c["max_abs_difference"] for c in r["columns"].values()))
        for s, r in _by_season(rep["forecast_comparison"]["by_season"]).items()
    ]
    flags = list(_flags(docs["history"]["leakage_receipts"]))
    sections = {
        k: v["passed"]
        for k, v in docs["history"]["leakage_receipts"].items()
        if isinstance(v, Mapping) and "passed" in v
    }
    return _section(
        "History reproduction and leakage receipts",
        table(["season", "rows", "max abs difference"], rows),
        f"Overall max abs difference {fmt(value['max_abs_difference'])} over "
        f"{value['rows']} rows; rows trained on later seasons "
        f"{value['rows_trained_on_later_seasons']}; r0 replay "
        f"{fmt(rep['r0_replay'])}.\n",
        f"Leakage receipts: {len(flags)} assertions, all true: "
        f"{all(v for _, v in flags)}; sections {fmt(sections)}; profile-poison "
        f"cases {fmt(sorted(docs['history']['leakage_receipts']['profile_poison']))}.\n",
    )


def _spread(values: list[float]) -> list[float]:
    return [min(values), statistics.median(values), max(values)]


def md_derangements(docs: Mapping) -> str:
    diag = docs["derangements"]["derangement_diagnostics"]
    parts = [f"Non-identical team-weeks: {len(diag['non_identical_team_weeks'])}.\n"]
    rows = []
    for family, variants in diag["variants"].items():
        for column in (
            "week_merged_share_headline",
            "week_merged_share_training",
            "week_merged_share",
            "band_merged_share",
            "marginal_exact_row_share",
            "n_rows_without_donor",
        ):
            rows.append((family, column, *_spread([v[column] for v in variants])))
        for role in variants[0]["roles"]:
            rows.append(
                (
                    family,
                    f"{role}: mean_abs_games_played_diff",
                    *_spread(
                        [
                            v["roles"][role]["mean_abs_games_played_diff"]
                            for v in variants
                        ]
                    ),
                )
            )
            rows.append(
                (
                    family,
                    f"{role}: exact_band_match_share",
                    *_spread(
                        [v["roles"][role]["exact_band_match_share"] for v in variants]
                    ),
                )
            )
    parts.append(
        table(
            ["family", "diagnostic", "min over m", "median over m", "max over m"], rows
        )
    )
    ks_rows = []
    for family, variants in diag["variants"].items():
        for role in variants[0]["roles"]:
            first = variants[0]["roles"][role]["ks_distance_by_season"]
            for season in sorted(first, key=int):
                for column in first[season]:
                    ks_rows.append(
                        (
                            family,
                            role,
                            season,
                            column,
                            statistics.median(
                                v["roles"][role]["ks_distance_by_season"][season][
                                    column
                                ]
                                for v in variants
                            ),
                        )
                    )
    parts.append("KS distance, median over the 20 derangements:\n")
    parts.append(table(["family", "role", "season", "input", "median KS"], ks_rows))
    return _section("Derangement diagnostics", *parts)


def _quant_row(label: str, record: Mapping) -> list:
    q = record["quantiles"]
    return [label, record["n"], record["rms"], *[q[k] for k in sorted(q)]]


QUANTILE_HEADERS = ["p01", "p05", "p25", "p50", "p75", "p95", "p99"]


def md_fold(docs: Mapping) -> str:
    fold = docs["fold-2022"]
    params = fold["fold_parameters"]
    diffs = fold["prediction_differences"]
    parts = [
        f"Training rows {params['n_training_rows']} (seasons "
        f"{fmt(params['training_seasons'])}); prediction rows by season "
        f"{fmt(fold['row_counts']['prediction_rows_by_season'])}.\n"
    ]
    for arm, fit in params["arms"].items():
        parts.append(
            f"Arm {arm}: sigma2 {fmt(fit['training_sigma2'])}; target sd "
            f"{fmt(fit['training_target_sd'])}; fit_r2 {fmt(fit['fit_r2'])}; "
            f"max |training mean| {fmt(fit['training_column_mean_abs_max'])}; "
            f"beta {fmt(dict(zip(fit['input_names'], fit['beta'])))}; "
            f"gamma {fmt(fit['gamma'])}.\n"
        )
    placebo = params["placebo_fits"]
    parts.append(
        f"Placebo fits: {len(placebo)}; fit_r2 min/median/max "
        f"{fmt(_spread([f['fit_r2'] for f in placebo.values()]))}; max |training "
        f"mean| {fmt(max(f['training_column_mean_abs_max'] for f in placebo.values()))}.\n"
    )
    headers = ["scope", "n", "rms", *QUANTILE_HEADERS]
    for name in ("int_minus_add", "add_minus_blend"):
        rows = [_quant_row("pooled", diffs[name]["pooled"])]
        rows += [
            _quant_row(str(s), r)
            for s, r in _by_season(diffs[name]["by_season"]).items()
        ]
        parts += [f"Prediction difference {name}:\n", table(headers, rows)]
    for name in ("int_plc_minus_int", "add_plc_minus_add"):
        fits = diffs[name]
        pooled = [f["pooled"] for f in fits.values()]
        rows = [
            ["pooled rms over m", *_spread([p["rms"] for p in pooled])],
            *[
                [
                    f"{s} rms over m",
                    *_spread([f["by_season"][s]["rms"] for f in fits.values()]),
                ]
                for s in sorted(next(iter(fits.values()))["by_season"], key=int)
            ],
            *[
                [f"pooled {q} over m", *_spread([p["quantiles"][q] for p in pooled])]
                for q in QUANTILE_HEADERS
            ],
        ]
        parts += [
            f"Placebo difference {name} ({len(fits)} fits, min/median/max over m):\n",
            table(["statistic", "min", "median", "max"], rows),
        ]
    rho = fold["rho_diagnostic"]
    parts.append(
        "rho (home-row vs away-row int - add difference): "
        + fmt(
            {
                "pooled": rho["pooled"],
                **{str(s): v for s, v in _by_season(rho["by_season"]).items()},
            }
        )
        + "\n"
    )
    contrib = fold["mean_contribution"]
    parts.append(
        f"Mean contribution: add {fmt(contrib['add'])}; int {fmt(contrib['int'])}; "
        f"placebo totals min/median/max "
        f"{fmt(_spread([p['total'] for p in contrib['placebo_fits'].values()]))}.\n"
    )
    return _section("2022-fold diagnostics", *parts)


def _ci(record: Mapping) -> str:
    return f"{fmt(record['p'])} [{fmt(record['wilson95'][0])}, {fmt(record['wilson95'][1])}]"


def md_synthetic(docs: Mapping) -> str:
    summary = docs["synthetic-summary"]["summary"]
    scenarios = docs["synthetic-summary"]["scenario_summary"]
    null = [s for s in scenarios if s["interaction"] == 0]
    parts = [
        f"{summary['scenarios']} scenarios, {summary['datasets']} datasets; "
        f"resources {fmt(summary['resources'])}; reproducibility "
        f"{fmt(summary['reproducibility'])}; {summary['laplace_power']}.\n",
        "Size, no-interaction scenarios (additive 0 and 0.8):\n",
        table(
            [
                "scenario",
                "FWER joint null",
                "P(S_int)",
                "P(S_add)",
                "H_int false positive",
            ],
            [
                (
                    s["scenario"],
                    _ci(s["FWER_joint_null"]) if "FWER_joint_null" in s else "n/a",
                    _ci(s["P_S_int"]),
                    _ci(s["P_S_add"]),
                    _ci(s["block_interval_false_positive_H_int"]),
                )
                for s in null
            ],
        ),
    ]
    power = [s for s in scenarios if s["interaction"] != 0]
    parts += [
        "Power and oracle accuracy (non-null interaction scenarios):\n",
        table(
            [
                "scenario",
                "P(S_int)",
                "P(L>delta) H_int",
                "P(U)",
                "H_int bias mean [ci95]",
                "H_int coverage of expected gain",
                "H_int f(0) approx - theta",
                "H_int f(0) ratio of means",
            ],
            [
                (
                    s["scenario"],
                    _ci(s["P_S_int"]),
                    _ci(s["H_int"]["P_L_gt_delta"]),
                    _ci(s["P_U"]),
                    f"{fmt(s['oracle']['H_int']['bias']['mean'])} {fmt(s['oracle']['H_int']['bias']['ci95'])}",
                    _ci(s["oracle"]["H_int"]["coverage_of_expected_gain"]),
                    s["oracle"]["H_int"]["f0_approximation"]["approx_minus_theta"][
                        "mean"
                    ],
                    s["oracle"]["H_int"]["f0_approximation"]["ratio_of_means"],
                )
                for s in power
            ],
        ),
    ]
    return _section("Synthetic study", *parts)


def stage_table(index: Mapping, currency: Mapping) -> str:
    rows = [
        (
            k,
            v["commit"][:12],
            v["stage_sha256"],
            v["passed"],
            currency["stages"].get(CURRENCY_KIND.get(k, ""), {}).get("stale", "n/a"),
        )
        for k, v in index.items()
    ]
    return _section(
        "Stages and currency",
        table(["stage", "commit", "stage SHA-256", "provenance", "stale"], rows),
        f"Re-verify: {fmt(currency['reverify'])}.\n",
    )


def markdown_report(
    docs: Mapping,
    matrix: list[dict],
    summary: Mapping,
    index: Mapping,
    currency: Mapping,
) -> str:
    return (
        "# E2 feasibility summary tables\n"
        + md_matrix(matrix, summary)
        + stage_table(index, currency)
        + md_construction(docs)
        + md_coverage(docs)
        + md_reliability(docs)
        + md_play_tables(docs)
        + md_history(docs, matrix)
        + md_derangements(docs)
        + md_fold(docs)
        + md_synthetic(docs)
    )


# ------------------------------------------------------------------ publishing
def publish_summary(
    env: e2.Environment,
    commit: str,
    receipts: Mapping[str, object],
    metadata: Mapping[str, object],
):
    """Publish `e2-feasibility-summary-<commit12>` after this stage's own allowlist."""
    identity = e2.stage_identity("summary", commit)
    if unlisted := sorted(set(receipts) - SUMMARY_ALLOWLIST):
        raise e2.ExportRefusedError(
            f"summary: children not on the allowlist: {unlisted}"
        )
    for value in receipts.values():
        e2.assert_e2_guard(value)
    children = [
        env.storage.write(
            key=f"{e2.RUNS}/{identity}/{name}", data=e2._child_bytes(value)
        )
        for name, value in sorted(receipts.items())
    ]
    return env.storage.publish_stage(
        stage=STAGE_ARGUMENT,
        identity=identity,
        children=children,
        metadata=dict(metadata),
    )


# ------------------------------------------------------------------ command
def run_summary(
    env: e2.Environment,
    *,
    stages: Mapping[str, Mapping],
    markdown: str | None = None,
    dry_run: bool = False,
    **_unused,
) -> dict:
    """Evaluate the acceptance matrix; publish the summary stage unless `dry_run`."""
    if dry_run:  # nothing is published, so a dirty working tree is allowed
        head = lambda: benchmarks._git("rev-parse", "HEAD").decode().strip()  # noqa: E731
        env = replace(env, commit=head)
    pre = e2.preflight(env)
    reader = env.reader()
    docs, manifests = read_stages(reader, stages)
    provenance = {
        k: stage_provenance(k, stages[k]["key"], manifests[k], stages, pre)
        for k in STAGE_KINDS
    }
    currency = e2.verify_currency(
        reader,
        {
            CURRENCY_KIND[k]: (stages[k]["key"], stages[k]["sha256"])
            for k in CURRENCY_KIND
        },
    )
    exposure = exposure_receipt(docs, reader, env)
    matrix = acceptance_matrix(docs, provenance, exposure, pre)
    failed = [m["item"] for m in matrix if not m["passed"]]
    checks = {
        "acceptance_items_all_pass": not failed,
        "stages_current": not currency["reverify"],
        "no_outcome_exposure": exposure["no_outcome_file_opened_by_any_stage"]
        and exposure["no_target_season_2022_plus_returned"]
        and exposure["this_command_opened_no_outcome_file"],
    }
    first = next((name for name, ok in checks.items() if not ok), None)
    summary = {
        "status": "ok" if first is None else "stopped",
        "first_failure": first,
        "failed_items": failed,
        "checks": checks,
    }
    report = {**summary, "matrix": matrix, "currency": currency}
    if markdown:
        Path(markdown).write_text(
            markdown_report(docs, matrix, summary, provenance, currency)
        )
    if dry_run:
        return {**report, "published": False}
    index = {k: {**provenance[k]} for k in STAGE_KINDS}
    receipts = {
        "summary.json": summary,
        "acceptance_matrix.json": {"items": matrix},
        "stage_index.json": index,
        "currency.json": currency,
        "exposure.json": exposure,
        "receipt.json": pre,
        "clarifications.json": pre["clarifications"],
        "inputs.json": {k: dict(stages[k]) for k in STAGE_KINDS},
        "access.json": e2.access_receipt(env, reader),
    }
    metadata = {
        **e2.stage_metadata(
            env,
            pre,
            inputs={k: stages[k]["sha256"] for k in STAGE_KINDS},
            upstream={
                k: {"key": stages[k]["key"], "sha256": stages[k]["sha256"]}
                for k in STAGE_KINDS
            },
        ),
        "status": summary["status"],
        "first_failure": first,
    }
    stage = publish_summary(env, pre["commit"], receipts, metadata)
    return {
        **report,
        "published": True,
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
    }


# ------------------------------------------------------------------ command line
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument(
        "--stages", required=True, help="JSON map name -> {key, sha256}"
    )
    parser.add_argument("--markdown", help="write the acceptance and numeric tables")
    parser.add_argument("--dry-run", action="store_true", help="publish nothing")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.lab_root:
        os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    stages = json.loads(Path(args.stages).read_text())
    result = run_summary(
        e2.Environment.real(args.lab_root),
        stages=stages,
        markdown=args.markdown,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))
    if result["status"] != "ok":
        print(f"STOPPED: {result['first_failure']}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
