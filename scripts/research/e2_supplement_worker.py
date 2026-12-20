"""E2 synthetic supplement: scenarios, signal table, expanding-window fit, batch worker.

Extends `e2_synthetic_worker` (imported as `core`, read-only) with the supplement
grid (interaction patterns, extra levels, an expanding-window procedure "E" next to
the frozen fixed-training procedure "F"). Launch as
`python -m scripts.research.e2_supplement_worker JOB.json`. No real outcome is
reachable from here: the module has no storage handle.
"""

from __future__ import annotations

import os

for _variable in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ[_variable] = "1"

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from collections.abc import Mapping  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from itertools import product  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

from cks_picks_cfb.ratings_lab import e2_decisions, e2_layer  # noqa: E402
from scripts.research import e2_synthetic_worker as core  # noqa: E402

INTERACTION_LEVELS = (0, 0.15, 0.25, 0.4, 0.8, 1.5)
ADDITIVE_LEVELS = (0, 0.8, 1.2)
PATTERNS: dict[str, np.ndarray] = {
    "eq": core.U_INTERACTION,
    "I1": np.array([1.0, 0.0, 0.0]),
    "I2": np.array([0.0, 1.0, 0.0]),
    "I3": np.array([0.0, 0.0, 1.0]),
    "mix": np.array([1.0, -1.0, 1.0]) / np.sqrt(3.0),
}
DEPENDENCES, ERRORS = core.DEPENDENCES, core.ERRORS
DATASETS = {"W": 300, "N": 500, "H": 300, "P": 300, "L": 200}
STABILITY_NAMES = ("H_int", "H_add", "U")
PROCEDURES = ("F", "E")
ARMS = ("blend", "add", "int", "int_plc", "add_plc")


# ------------------------------------------------------------------ scenarios
@dataclass(frozen=True)
class SupplementScenario:
    block: str
    interaction: float
    additive: float
    dependence: str
    error: str
    pattern: str = "eq"

    @property
    def id(self) -> str:
        return (
            f"int{self.interaction:g}-add{self.additive:g}"
            f"-{self.dependence}-{self.error}-{self.pattern}"
        )

    @property
    def setting(self) -> str:
        return f"{self.error}-{self.dependence}"

    @property
    def datasets(self) -> int:
        if self.block == "R":
            return 1000 if self.interaction == 0 else 300
        return DATASETS.get(self.block, 0)

    @classmethod
    def parse(cls, scenario_id: str) -> SupplementScenario:
        interaction, additive, dependence, error, pattern = scenario_id.split("-")
        known = {s.id: s.block for s in all_scenarios()}
        return cls(
            known.get(scenario_id, ""),
            float(interaction.removeprefix("int")),
            float(additive.removeprefix("add")),
            dependence,
            error,
            pattern,
        )


def mandatory_scenarios() -> list[SupplementScenario]:
    """Blocks R, W, N, H, P (34,200 datasets); factors nest in the listed order."""
    scen = SupplementScenario
    dep = DEPENDENCES
    return (
        [
            scen("R", i, a, d, "gaussian")
            for i, a, d in product((0, 0.4, 0.8, 1.5), (0, 0.8), dep)
        ]
        + [
            scen("W", i, a, d, e)
            for i, a, d, e in product((0.15, 0.25), (0, 0.8, 1.2), dep, ERRORS)
        ]
        + [scen("N", 0, 1.2, d, e) for d, e in product(dep, ERRORS)]
        + [
            scen("H", i, 1.2, d, "gaussian")
            for i, d in product((0.4, 0.8, 1.5), ("D2", "D3"))
        ]
        + [
            scen("P", i, a, "D2", "gaussian", p)
            for p, i, a in product(("I1", "I2", "I3", "mix"), (0.4, 0.8, 1.5), (0, 1.2))
        ]
    )


def optional_scenarios() -> list[SupplementScenario]:
    return [
        SupplementScenario("L", i, a, "D3", "laplace")
        for i, a in product((0.8, 0.4, 1.5), (0.8, 0))
    ]


def all_scenarios() -> list[SupplementScenario]:
    return mandatory_scenarios() + optional_scenarios()


# ------------------------------------------------------------------ signal table
@dataclass
class SignalTable:
    add_basis: np.ndarray
    int_bases: dict[str, np.ndarray]
    coefficients: dict

    def to_json(self) -> dict:
        return self.coefficients


def signal_table(structure: core.StudyStructure, calibration: Mapping) -> SignalTable:
    """Per-pattern signal bases and coefficients; eq and additive must match calibration."""
    inputs = structure.arrays["inputs"]
    params = e2_layer.fit_params(inputs)
    _, w = e2_layer.transform(params, inputs)
    bases = {"eq": structure.int_basis}
    with np.errstate(all="ignore"):
        for name, vector in PATTERNS.items():
            if name != "eq":
                bases[name] = w @ vector

    def solve(basis: np.ndarray, targets) -> dict:
        rms = float(np.sqrt(np.mean(basis[structure.headline] ** 2)))
        if rms <= 0:
            raise ValueError("signal basis has zero RMS on the headline rows")
        return {f"{t:g}": float(t / rms) for t in targets}

    coefficients = {
        "additive": solve(structure.add_basis, ADDITIVE_LEVELS),
        "interaction": {p: solve(b, INTERACTION_LEVELS) for p, b in bases.items()},
    }
    expected = calibration["signals"]
    for group, mine in (
        ("additive", coefficients["additive"]),
        ("interaction", coefficients["interaction"]["eq"]),
    ):
        for key, value in expected[group].items():
            if mine[key] != value:
                raise AssertionError(
                    f"{group} coefficient {key} disagrees with the calibration"
                )
    return SignalTable(structure.add_basis, bases, coefficients)


# ------------------------------------------------------------------ fitting
def _arm_fits(x_train, r, plc_int, plc_add, mask):
    """The 42 fits of one training set, in core.fit_predictions order."""
    fit_add = e2_layer.fit_fold(x_train, r, arm="add")
    fit_int = e2_layer.fit_fold(x_train, r, arm="int")
    variants = [
        (
            e2_layer.fit_fold(
                x_train, r, arm="int", interaction_inputs=plc_int[m][mask]
            ),
            e2_layer.fit_fold(plc_add[m][mask], r, arm="add"),
        )
        for m in range(core.N_VARIANTS)
    ]
    return fit_add, fit_int, variants


def expanding_predictions(
    s: core.StudyStructure, y: np.ndarray
) -> tuple[dict[str, np.ndarray], list[dict]]:
    """Expanding-window fits: each headline season trains on the base seasons plus earlier ones."""
    a = s.arrays
    season = a["season"]
    eval_season = s.table["season"].to_numpy()
    n_eval = len(s.blend_eval)
    out = {
        "blend": s.blend_eval,
        "add": np.empty(n_eval),
        "int": np.empty(n_eval),
        "int_plc": np.empty((core.N_VARIANTS, n_eval)),
        "add_plc": np.empty((core.N_VARIANTS, n_eval)),
    }
    folds = []
    for target in core.SEASONS_HEADLINE:
        mask = np.isin(season, core.SEASONS_TRAIN) | (
            np.isin(season, core.SEASONS_HEADLINE) & (season < target)
        )
        r = y[mask] - a["blend"][mask]
        fit_add, fit_int, variants = _arm_fits(
            a["inputs"][mask], r, a["plc_int"], a["plc_add"], mask
        )
        rows = eval_season == target
        out["add"][rows] = e2_layer.predict(fit_add, s.blend_eval, s.x_eval)[rows]
        out["int"][rows] = e2_layer.predict(fit_int, s.blend_eval, s.x_eval)[rows]
        fits = [fit_add, fit_int]
        for m, (f_int, f_add) in enumerate(variants):
            out["int_plc"][m, rows] = e2_layer.predict(
                f_int, s.blend_eval, s.x_eval, s.plc_int_eval[m]
            )[rows]
            out["add_plc"][m, rows] = e2_layer.predict(
                f_add, s.blend_eval, s.plc_add_eval[m]
            )[rows]
            fits += [f_int, f_add]
        folds.append(
            {
                "season": int(target),
                "n_train": int(mask.sum()),
                "sigma2": fit_add.ridge.sigma2,
                "max_abs_training_column_mean": max(
                    float(np.abs(f.training_column_means).max()) for f in fits
                ),
                "min_training_sd": min(float(f.params.sds.min()) for f in fits),
            }
        )
    return out, folds


# ------------------------------------------------------------------ one dataset
def _clean(value):
    """JSON-safe copy: numpy scalars converted, non-finite floats become None."""
    if isinstance(value, Mapping):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def _stability_detail(ev: e2_decisions.Evaluation) -> dict | None:
    if ev.status != "ok":
        return None
    detail = {}
    for name in STABILITY_NAMES:
        c = ev.comparisons.get(name)
        if not c or not c.get("available") or "stability" not in c:
            detail[name] = None
            continue
        detail[name] = {}
        for metric, m in c["stability"]["metrics"].items():
            gains = list(m["season_gain"].values())
            detail[name][metric] = {
                "seasonal": bool(
                    all(g >= -e2_decisions.SEASON_TOLERANCE for g in gains)
                ),
                "early": bool(m["early_weeks_gain"] >= 0),
                "min_season_gain": float(min(gains)),
                "early_gain": float(m["early_weeks_gain"]),
            }
    return detail


def _fitted_rms(s: core.StudyStructure, preds: Mapping) -> dict:
    season = s.table["season"].to_numpy()
    out = {}
    for label, (hi, lo) in {
        "int_add": ("int", "add"),
        "add_blend": ("add", "blend"),
    }.items():
        d2 = (preds[hi] - preds[lo]) ** 2
        out[label] = {"pooled": float(np.sqrt(d2.mean()))} | {
            str(t): float(np.sqrt(d2[season == t].mean()))
            for t in core.SEASONS_HEADLINE
        }
    return out


def _early_share(s: core.StudyStructure, preds: Mapping) -> dict:
    early = s.table["week"].to_numpy() <= e2_decisions.EARLY_WEEK_MAX
    out = {}
    for label, (hi, lo) in {
        "int_add": ("int", "add"),
        "add_blend": ("add", "blend"),
    }.items():
        d2 = (preds[hi] - preds[lo]) ** 2
        total = float(d2.sum())
        out[label] = float(d2[early].sum()) / total if total > 0 else None
    return out


def _procedure(s, y, procedure):
    if procedure == "F":
        preds = core.fit_predictions(s, y[s.train] - s.arrays["blend"][s.train])
        folds: list = []
    else:
        preds, folds = expanding_predictions(s, y)
    ev = e2_decisions.evaluate(
        s.table.assign(actual=y[s.headline]),
        {arm: preds[arm] for arm in ("blend", "add", "int")},
        {"int_plc": preds["int_plc"], "add_plc": preds["add_plc"]},
        index=s.index,
    )
    record = {
        **core._compact(ev),
        "stability_detail": _stability_detail(ev),
        "fitted_rms": _fitted_rms(s, preds),
        "early_share": _early_share(s, preds),
        "folds": folds,
    }
    return _clean(record), preds


def simulate_supplement(
    s: core.StudyStructure,
    calibration: Mapping,
    signals: SignalTable,
    scenario: SupplementScenario,
    replicate: int,
    *,
    seed_key: str | None = None,
    oracle_draws: int = core.ORACLE_DRAWS,
    procedures: tuple[str, ...] = PROCEDURES,
) -> tuple[dict, dict]:
    """(replicate record, oracle record) for one synthetic dataset; fully deterministic."""
    key = seed_key or "supplement|" + scenario.id
    seed = core.seed_of(core.SEED_BASE, key, replicate)
    sigma = calibration["settings"][scenario.setting]["sigma"]
    c_add = signals.coefficients["additive"][f"{scenario.additive:g}"]
    c_int = signals.coefficients["interaction"][scenario.pattern][
        f"{scenario.interaction:g}"
    ]
    mean = (
        s.arrays["blend"]
        + c_add * signals.add_basis
        + c_int * signals.int_bases[scenario.pattern]
    )
    rng = np.random.default_rng(seed)
    y = mean + core.draw_noise(
        rng, s.geometry, sigma, scenario.dependence, scenario.error
    )
    base = {
        "synthetic": True,
        "scenario": scenario.id,
        "block": scenario.block,
        "replicate": replicate,
    }
    record, oracle, all_preds = {**base, "seed": seed}, dict(base), {}
    for procedure in procedures:
        record[procedure], all_preds[procedure] = _procedure(s, y, procedure)
        oracle[procedure] = _clean(
            core.oracle_gains(
                s,
                scenario,
                sigma,
                mean[s.headline],
                all_preds[procedure],
                (key, replicate),
                oracle_draws,
            )
        )
    if "F" in all_preds and "E" in all_preds:
        first = s.table["season"].to_numpy() == core.SEASONS_HEADLINE[0]
        record["E"]["fold_2022_equals_F"] = all(
            np.array_equal(
                all_preds["E"][arm][..., first], all_preds["F"][arm][..., first]
            )
            for arm in ARMS
        )
    return record, oracle


# ------------------------------------------------------------------ batch entry
def run_batch(job: Mapping, structure: core.StudyStructure | None = None) -> dict:
    """Run `job["replicates"]` of one scenario; the result file is written LAST."""
    report = core.thread_report()
    if not report["verified"]:
        raise RuntimeError(f"worker threads are not limited to 1: {report}")
    started = time.process_time()
    calibration = json.loads(Path(job["calibration"]).read_text())
    if structure is None:
        structure = core.StudyStructure.load(
            Path(job["structure"]), resamples=job.get("resamples", core.RESAMPLES)
        )
    scenario = SupplementScenario.parse(job["scenario"])
    signals = signal_table(structure, calibration)
    rss_limit = job.get("rss_limit_bytes", core.RSS_LIMIT_BYTES)
    records, oracles, cpu = [], [], []
    for replicate in job["replicates"]:
        t0 = time.process_time()
        # Accelerate BLAS raises spurious floating-point flags; a genuinely
        # non-finite result is still rejected (canonical_bytes forbids NaN).
        with np.errstate(all="ignore"):
            record, oracle = simulate_supplement(
                structure,
                calibration,
                signals,
                scenario,
                replicate,
                seed_key=job.get("seed_key"),
                oracle_draws=job.get("oracle_draws", core.ORACLE_DRAWS),
                procedures=tuple(job.get("procedures", PROCEDURES)),
            )
        records.append(record)
        oracles.append(oracle)
        cpu.append(time.process_time() - t0)
        if core.peak_rss_bytes() > rss_limit:
            raise MemoryError(f"worker RSS {core.peak_rss_bytes()} exceeds the limit")
    output = Path(job["output"])
    meta = {
        "scenario": scenario.id,
        "replicates": list(job["replicates"]),
        "cpu_seconds_per_dataset": cpu,
        "process_cpu_seconds": time.process_time(),
        "batch_cpu_seconds": time.process_time() - started,
        "peak_rss_bytes": core.peak_rss_bytes(),
        "threads": report,
        "structure_sha256": structure.sha256,
        "pid": os.getpid(),
    }
    core._write_atomic(output.with_suffix(".meta.json"), core.canonical_bytes(meta))
    result = {
        "scenario": scenario.id,
        "replicates": records,
        "oracle": oracles,
        "structure_sha256": structure.sha256,
    }
    core._write_atomic(output, core.canonical_bytes(result))
    return meta


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    job = json.loads(Path(args[0]).read_text())
    try:
        run_batch(job)
    except MemoryError as exc:
        print(f"memory limit: {exc}", file=sys.stderr)
        return core.EXIT_MEMORY
    except RuntimeError as exc:
        print(f"worker failure: {exc}", file=sys.stderr)
        return core.EXIT_THREADS if "threads" in str(exc) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
