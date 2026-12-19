"""E2 synthetic study: scientific core and batched subprocess worker (contract section 11).

This module is deliberately light: numpy, scipy, pandas and the pure `e2_*` modules,
no storage access and no real outcome of any kind. It holds

* the scenario grid and seed derivation,
* the noise model and its Monte Carlo scale calibration,
* the oracle signal (oracle standardization, used only to generate outcomes),
* `StudyStructure`: the real pregame structure (inputs, blend forecasts, derangement
  donor inputs, index matrix) loaded once per process,
* `simulate_dataset`: one synthetic dataset through the PRODUCTION code paths
  (`e2_layer.fit_fold` / `predict`, `e2_decisions.evaluate`) plus its oracle,
* the batch entry point `python -m scripts.research.e2_synthetic_worker JOB.json`.

Thread settings: the five variables below are set BEFORE numpy is imported, and the
worker verifies them with `threadpoolctl` before computing anything (fail closed).

Synthetic outcomes REPLACE every 2018-2025 target: nothing here can open a real
outcome file because nothing here has a storage handle.
"""

from __future__ import annotations

import os

THREAD_VARIABLES = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
for _variable in THREAD_VARIABLES:
    os.environ[_variable] = "1"

import hashlib  # noqa: E402
import json  # noqa: E402
import resource  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from collections.abc import Mapping  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.optimize import brentq  # noqa: E402
from threadpoolctl import threadpool_info  # noqa: E402

from cks_picks_cfb.ratings_lab import e2_decisions, e2_layer  # noqa: E402
from cks_picks_cfb.ratings_lab.scoring import (  # noqa: E402
    BlockIndex,
    block_index_matrix,
)

SEED_BASE = 20260928
TARGET_MAE = 9.303
MAE_TOLERANCE = 0.005
CALIBRATION_DRAWS = 2_000_000
ORACLE_DRAWS = 100
RESAMPLES = 2000
N_VARIANTS = 20
RSS_LIMIT_BYTES = 3 * 1024**3
SEASONS_TRAIN = (2018, 2019, 2021)
SEASONS_HEADLINE = (2022, 2023, 2024, 2025)
ADDITIVE_TARGETS = (0.0, 0.8)
INTERACTION_TARGETS = (0.0, 0.4, 0.8, 1.5)
DEPENDENCES = ("D1", "D2", "D3")
ERRORS = ("gaussian", "laplace")
WEEK_SD = 1.0
TEAM_SD = 1.0
GAME_SHARE = 0.3
U_MAIN = np.full(len(e2_layer.INPUTS), 1.0 / np.sqrt(len(e2_layer.INPUTS)))
U_INTERACTION = np.full(len(e2_layer.INTERACTIONS), 1.0 / np.sqrt(3.0))
MANDATORY_NULL_DATASETS = 1000
NON_NULL_DATASETS = 200
# density at 0 of a Gaussian / Laplace error with mean absolute error 9.303
F0 = {"gaussian": 1.0 / (np.pi * TARGET_MAE), "laplace": 1.0 / (2.0 * TARGET_MAE)}
COMPARISONS = ("H_int", "H_add", "U", "int_placebo", "add_placebo")
APPROXIMATED = ("H_int", "H_add", "U")
EXIT_THREADS, EXIT_MEMORY = 2, 3


# ------------------------------------------------------------------ seeds / scenarios
def seed_of(*parts: object) -> int:
    """SHA-256 of the `|`-joined parts, first 8 bytes (same convention as e2_placebo)."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big")


@dataclass(frozen=True)
class Scenario:
    interaction: float
    additive: float
    dependence: str
    error: str

    @property
    def id(self) -> str:
        return (
            f"int{self.interaction:g}-add{self.additive:g}"
            f"-{self.dependence}-{self.error}"
        )

    @property
    def setting(self) -> str:
        return f"{self.error}-{self.dependence}"

    @property
    def mandatory(self) -> bool:
        return self.interaction == 0 or self.error == "gaussian"

    @property
    def datasets(self) -> int:
        return MANDATORY_NULL_DATASETS if self.interaction == 0 else NON_NULL_DATASETS

    @property
    def role(self) -> str:
        if self.interaction > 0:
            return "interaction"
        return "additive_only" if self.additive > 0 else "joint_null"

    @classmethod
    def parse(cls, scenario_id: str) -> Scenario:
        interaction, additive, dependence, error = scenario_id.split("-")
        return cls(
            float(interaction.removeprefix("int")),
            float(additive.removeprefix("add")),
            dependence,
            error,
        )


def mandatory_scenarios() -> list[Scenario]:
    """All 12 no-interaction scenarios (1,000 datasets) then the 18 Gaussian non-null."""
    null = [
        Scenario(0.0, a, d, e)
        for e in ERRORS
        for d in DEPENDENCES
        for a in ADDITIVE_TARGETS
    ]
    non_null = [
        Scenario(i, a, d, "gaussian")
        for i in INTERACTION_TARGETS[1:]
        for d in DEPENDENCES
        for a in ADDITIVE_TARGETS
    ]
    return null + non_null


def optional_scenarios() -> list[Scenario]:
    """Laplace non-null, fixed order: interaction 0.8, 0.4, 1.5; D3, D2, D1; add 0.8, 0."""
    return [
        Scenario(i, a, d, "laplace")
        for i in (0.8, 0.4, 1.5)
        for d in ("D3", "D2", "D1")
        for a in (0.8, 0.0)
    ]


def all_scenarios() -> list[Scenario]:
    return mandatory_scenarios() + optional_scenarios()


# ------------------------------------------------------------------ noise model
@dataclass(frozen=True)
class NoiseGeometry:
    """Integer codes of the shared random effects of each row."""

    week: np.ndarray
    game: np.ndarray
    offense: np.ndarray  # team-season code of the row's team
    defense: np.ndarray  # team-season code of the row's opponent
    n_week: int
    n_game: int
    n_team: int

    @classmethod
    def from_codes(cls, week, game, offense, defense) -> NoiseGeometry:
        week_u, week_c = np.unique(week, return_inverse=True)
        game_u, game_c = np.unique(game, return_inverse=True)
        team_u, team_c = np.unique(
            np.concatenate([offense, defense]), return_inverse=True
        )
        n = len(week)
        return cls(
            week_c.astype(np.int64),
            game_c.astype(np.int64),
            team_c[:n].astype(np.int64),
            team_c[n:].astype(np.int64),
            len(week_u),
            len(game_u),
            len(team_u),
        )

    def subset(self, mask: np.ndarray) -> NoiseGeometry:
        return NoiseGeometry.from_codes(
            self.week[mask], self.game[mask], self.offense[mask], self.defense[mask]
        )

    @property
    def n_rows(self) -> int:
        return len(self.week)


@dataclass(frozen=True)
class NoiseScales:
    week: float
    game: float
    team: float
    idiosyncratic: float


def noise_scales(sigma: float, dependence: str) -> NoiseScales:
    """Standard deviations of the noise parts; they sum (in variance) to sigma^2."""
    if dependence == "D1":
        return NoiseScales(0.0, 0.0, 0.0, sigma)
    game_var = GAME_SHARE * sigma**2 - WEEK_SD**2
    team_var = 2 * TEAM_SD**2 if dependence == "D3" else 0.0
    idio_var = (1 - GAME_SHARE) * sigma**2 - team_var
    if game_var <= 0 or idio_var <= 0:
        raise ValueError(f"sigma={sigma} is too small for dependence {dependence}")
    return NoiseScales(
        WEEK_SD, float(np.sqrt(game_var)), TEAM_SD, float(np.sqrt(idio_var))
    )


def _unit_draws(rng: np.random.Generator, error: str, size: int) -> np.ndarray:
    """Unit-variance Gaussian or Laplace draws."""
    if error == "gaussian":
        return rng.standard_normal(size)
    if error == "laplace":
        return rng.laplace(0.0, 1.0 / np.sqrt(2.0), size)
    raise ValueError(f"unknown error family {error!r}")


def draw_noise(
    rng: np.random.Generator,
    geometry: NoiseGeometry,
    sigma: float,
    dependence: str,
    error: str,
) -> np.ndarray:
    """One noise vector; draw order is fixed: week, game, team off, team def, idio."""
    scales = noise_scales(sigma, dependence)
    if dependence == "D1":
        return scales.idiosyncratic * _unit_draws(rng, error, geometry.n_rows)
    eps = scales.week * rng.standard_normal(geometry.n_week)[geometry.week]
    eps += scales.game * _unit_draws(rng, error, geometry.n_game)[geometry.game]
    if dependence == "D3":
        eps += scales.team * rng.standard_normal(geometry.n_team)[geometry.offense]
        eps += scales.team * rng.standard_normal(geometry.n_team)[geometry.defense]
    eps += scales.idiosyncratic * _unit_draws(rng, error, geometry.n_rows)
    return eps


def calibrate_setting(
    error: str,
    dependence: str,
    *,
    draws: int = CALIBRATION_DRAWS,
    target: float = TARGET_MAE,
    tolerance: float = MAE_TOLERANCE,
) -> dict:
    """sigma with E|eps| = target on one fixed draw set (seeded by the setting)."""
    setting = f"{error}-{dependence}"
    seed = seed_of(SEED_BASE, "calibration", setting)
    rng = np.random.default_rng(seed)
    parts = {
        "week": rng.standard_normal(draws),
        "game": _unit_draws(rng, error, draws),
        "team": rng.standard_normal(draws) + rng.standard_normal(draws),
        "idio": _unit_draws(rng, error, draws),
    }

    def mean_abs(sigma: float) -> float:
        s = noise_scales(sigma, dependence)
        eps = s.idiosyncratic * parts["idio"]
        if dependence != "D1":
            eps = eps + s.week * parts["week"] + s.game * parts["game"]
            eps = eps + s.team * parts["team"]
        return float(np.abs(eps).mean())

    sigma = brentq(
        lambda x: mean_abs(x) - target, 3.0, 60.0, xtol=1e-12, rtol=1e-14, maxiter=200
    )
    achieved = mean_abs(sigma)
    if abs(achieved - target) > tolerance:
        raise RuntimeError(
            f"{setting}: achieved E|eps|={achieved:.6f} misses {target} by > {tolerance}"
        )
    return {
        "setting": setting,
        "sigma": float(sigma),
        "achieved_mean_abs": achieved,
        "target_mean_abs": target,
        "tolerance": tolerance,
        "draws": draws,
        "seed": seed,
    }


# ------------------------------------------------------------------ oracle signal
def signal_bases(inputs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unit-coefficient signals u_M.z(M) and u_I.I^c with the ORACLE standardization.

    Uses the e2_layer rule on all rows (mean imputation: z = 0, interaction 0 for an
    unavailable input). Oracle only: fitted models use their own fold transformations.
    """
    params = e2_layer.fit_params(inputs)
    x, w = e2_layer.transform(params, inputs)
    with np.errstate(all="ignore"):  # spurious Accelerate matmul flags
        return x @ U_MAIN, w @ U_INTERACTION


def signal_coefficients(
    add_basis: np.ndarray, int_basis: np.ndarray, headline: np.ndarray
) -> dict:
    """c per target so that the RMS of the added signal over headline rows is the target."""

    def solve(basis: np.ndarray, targets) -> dict:
        rms = float(np.sqrt(np.mean(basis[headline] ** 2)))
        if rms <= 0:
            raise ValueError("signal basis has zero RMS on the headline rows")
        return {f"{t:g}": float(t / rms) for t in targets}

    return {
        "additive": solve(add_basis, ADDITIVE_TARGETS),
        "interaction": solve(int_basis, INTERACTION_TARGETS),
    }


# ------------------------------------------------------------------ study structure
def _digest(arrays: Mapping[str, np.ndarray]) -> str:
    h = hashlib.sha256()
    for name in sorted(arrays):
        a = np.ascontiguousarray(arrays[name])
        h.update(f"{name}|{a.dtype}|{a.shape}".encode())
        h.update(a.tobytes())
    return h.hexdigest()


class StudyStructure:
    """Real pregame structure shared by every dataset (arrays in row order).

    `plc_int` / `plc_add` hold, for each of the 20 variants, the full (n, 5) raw input
    matrix with the donor values substituted (defense inputs only for `int_plc`,
    offense and defense inputs for `add_plc`); they are the `interaction_inputs` /
    `train_inputs` that `e2_layer.fit_fold` expects.
    """

    ARRAYS = (
        "season",
        "week",
        "game_id",
        "is_home",
        "inputs",
        "blend",
        "plc_int",
        "plc_add",
        "geo_week",
        "geo_game",
        "geo_offense",
        "geo_defense",
    )

    def __init__(
        self,
        *,
        season,
        week,
        game_id,
        is_home,
        inputs,
        blend,
        plc_int,
        plc_add,
        geo_week,
        geo_game,
        geo_offense,
        geo_defense,
        resamples: int = RESAMPLES,
    ) -> None:
        self.arrays = {
            "season": np.asarray(season, np.int64),
            "week": np.asarray(week, np.int64),
            "game_id": np.asarray(game_id, np.int64),
            "is_home": np.asarray(is_home, bool),
            "inputs": np.asarray(inputs, float),
            "blend": np.asarray(blend, float),
            "plc_int": np.asarray(plc_int, float),
            "plc_add": np.asarray(plc_add, float),
            "geo_week": np.asarray(geo_week, np.int64),
            "geo_game": np.asarray(geo_game, np.int64),
            "geo_offense": np.asarray(geo_offense, np.int64),
            "geo_defense": np.asarray(geo_defense, np.int64),
        }
        a = self.arrays
        n = len(a["season"])
        if a["inputs"].shape != (n, 5) or len(a["blend"]) != n:
            raise ValueError("structure arrays disagree in length")
        if a["plc_int"].shape != (N_VARIANTS, n, 5) or a["plc_add"].shape != (
            N_VARIANTS,
            n,
            5,
        ):
            raise ValueError("expected 20 derangement variants per side")
        if np.isnan(a["blend"]).any():
            raise ValueError("blend forecasts must be complete")
        self.train = np.isin(a["season"], SEASONS_TRAIN)
        self.headline = np.isin(a["season"], SEASONS_HEADLINE)
        self.sha256 = _digest(a)
        self.geometry = NoiseGeometry.from_codes(
            a["geo_week"], a["geo_game"], a["geo_offense"], a["geo_defense"]
        )
        self.geometry_eval = self.geometry.subset(self.headline)
        self.add_basis, self.int_basis = signal_bases(a["inputs"])
        t, h = self.train, self.headline
        self.blend_train, self.blend_eval = a["blend"][t], a["blend"][h]
        self.x_train, self.x_eval = a["inputs"][t], a["inputs"][h]
        self.plc_int_train, self.plc_int_eval = a["plc_int"][:, t], a["plc_int"][:, h]
        self.plc_add_train, self.plc_add_eval = a["plc_add"][:, t], a["plc_add"][:, h]
        self.table = pd.DataFrame(
            {
                "season": a["season"][h],
                "week": a["week"][h],
                "game_id": a["game_id"][h],
                "is_home": a["is_home"][h],
            }
        )
        labels = np.unique(self.table["season"] * 100 + self.table["week"])
        self.index: BlockIndex = block_index_matrix(labels, resamples, SEED_BASE)

    @property
    def n_rows(self) -> int:
        return len(self.arrays["season"])

    def save(self, path: Path) -> None:
        np.savez(path, **self.arrays)

    @classmethod
    def load(cls, path: Path, *, resamples: int = RESAMPLES) -> StudyStructure:
        with np.load(path, allow_pickle=False) as data:
            arrays = {name: data[name] for name in cls.ARRAYS}
        return cls(**arrays, resamples=resamples)


# ------------------------------------------------------------------ one dataset
def fit_predictions(s: StudyStructure, r: np.ndarray) -> dict[str, np.ndarray]:
    """Fit add, int and the 20+20 placebo arms on training rows; predict headline rows."""
    fit_add = e2_layer.fit_fold(s.x_train, r, arm="add")
    fit_int = e2_layer.fit_fold(s.x_train, r, arm="int")
    plc_int = np.empty((N_VARIANTS, len(s.blend_eval)))
    plc_add = np.empty_like(plc_int)
    for m in range(N_VARIANTS):
        fit = e2_layer.fit_fold(
            s.x_train, r, arm="int", interaction_inputs=s.plc_int_train[m]
        )
        plc_int[m] = e2_layer.predict(fit, s.blend_eval, s.x_eval, s.plc_int_eval[m])
        fit = e2_layer.fit_fold(s.plc_add_train[m], r, arm="add")
        plc_add[m] = e2_layer.predict(fit, s.blend_eval, s.plc_add_eval[m])
    return {
        "blend": s.blend_eval,
        "add": e2_layer.predict(fit_add, s.blend_eval, s.x_eval),
        "int": e2_layer.predict(fit_int, s.blend_eval, s.x_eval),
        "int_plc": plc_int,
        "add_plc": plc_add,
    }


def _compact(ev: e2_decisions.Evaluation) -> dict:
    """Deterministic per-replicate decision record (numbers and labels only)."""
    comparisons = {}
    for name in COMPARISONS:
        c = ev.comparisons[name]
        comparisons[name] = (
            {"available": False}
            if not c["available"]
            else {
                "available": True,
                "gain": c["gain"],
                "L": c["ci95"][0],
                "R": c["ci95"][1],
                "p": c["p"],
                "stability": c["stability"]["passed"] if "stability" in c else None,
            }
        )
    return {
        "status": ev.status,
        "comparisons": comparisons,
        "holm": ev.holm,
        "S_int": ev.support["S_int"],
        "S_add": ev.support["S_add"],
        "U": ev.support["U"],
        "S_int_conditions": ev.support["S_int_conditions"],
        "S_add_conditions": ev.support["S_add_conditions"],
        "classes": ev.classes,
        "disposition": ev.interaction_disposition,
        "additive_label": ev.additive_label,
        "record": ev.record,
    }


def oracle_gains(
    s: StudyStructure,
    scenario: Scenario,
    sigma: float,
    mean_eval: np.ndarray,
    preds: Mapping[str, np.ndarray],
    seed_parts: tuple,
    draws: int,
) -> dict:
    """theta_rep: mean gain over `draws` fresh outcome sets, with its Monte Carlo SE."""
    gains = np.empty((draws, len(COMPARISONS)))
    for k in range(draws):
        rng = np.random.default_rng(seed_of(SEED_BASE, *seed_parts, "oracle", k + 1))
        y = mean_eval + draw_noise(
            rng, s.geometry_eval, sigma, scenario.dependence, scenario.error
        )
        e = {arm: np.abs(y - preds[arm]) for arm in ("blend", "add", "int")}
        plc_int = np.abs(y - preds["int_plc"]).mean(axis=0)
        plc_add = np.abs(y - preds["add_plc"]).mean(axis=0)
        gains[k] = [
            np.mean(e["add"] - e["int"]),
            np.mean(e["blend"] - e["add"]),
            np.mean(e["blend"] - e["int"]),
            np.mean(plc_int - e["int"]),
            np.mean(plc_add - e["add"]),
        ]
    f0 = F0[scenario.error]
    sq = {
        arm: np.mean((mean_eval - preds[arm]) ** 2) for arm in ("blend", "add", "int")
    }
    pairs = {"H_int": ("add", "int"), "H_add": ("blend", "add"), "U": ("blend", "int")}
    return {
        "n_draws": draws,
        "theta": dict(zip(COMPARISONS, gains.mean(axis=0).tolist())),
        "mc_se": dict(
            zip(COMPARISONS, (gains.std(axis=0, ddof=1) / np.sqrt(draws)).tolist())
        ),
        "f0_approx": {
            name: float(f0 * (sq[ref] - sq[chal]))
            for name, (ref, chal) in pairs.items()
        },
        "mean_d2": {
            name: float(np.mean((preds[chal] - preds[ref]) ** 2))
            for name, (ref, chal) in pairs.items()
        },
    }


def simulate_dataset(
    s: StudyStructure,
    calibration: Mapping,
    scenario: Scenario,
    replicate: int,
    *,
    seed_key: str | None = None,
    oracle_draws: int = ORACLE_DRAWS,
) -> tuple[dict, dict]:
    """(replicate record, oracle record) for one synthetic dataset; fully deterministic."""
    key = seed_key or scenario.id
    seed = seed_of(SEED_BASE, key, replicate)
    sigma = calibration["settings"][scenario.setting]["sigma"]
    c_add = calibration["signals"]["additive"][f"{scenario.additive:g}"]
    c_int = calibration["signals"]["interaction"][f"{scenario.interaction:g}"]
    mean = s.arrays["blend"] + c_add * s.add_basis + c_int * s.int_basis
    rng = np.random.default_rng(seed)
    y = mean + draw_noise(rng, s.geometry, sigma, scenario.dependence, scenario.error)
    preds = fit_predictions(s, y[s.train] - s.arrays["blend"][s.train])
    ev = e2_decisions.evaluate(
        s.table.assign(actual=y[s.headline]),
        {arm: preds[arm] for arm in ("blend", "add", "int")},
        {"int_plc": preds["int_plc"], "add_plc": preds["add_plc"]},
        index=s.index,
    )
    base = {"synthetic": True, "scenario": scenario.id, "replicate": replicate}
    record = {**base, "seed": seed, **_compact(ev)}
    oracle = {
        **base,
        **oracle_gains(
            s, scenario, sigma, mean[s.headline], preds, (key, replicate), oracle_draws
        ),
    }
    return record, oracle


# ------------------------------------------------------------------ process facts
def peak_rss_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)


def thread_report() -> dict:
    """Environment variables and the thread counts threadpoolctl sees."""
    pools = [
        {
            "internal_api": p["internal_api"],
            "num_threads": p["num_threads"],
            "library": Path(p["filepath"]).name,
        }
        for p in threadpool_info()
    ]
    return {
        "environment": {v: os.environ.get(v) for v in THREAD_VARIABLES},
        "pools": pools,
        "verified": all(os.environ.get(v) == "1" for v in THREAD_VARIABLES)
        and all(p["num_threads"] == 1 for p in pools),
    }


def canonical_bytes(value) -> bytes:
    """Deterministic JSON bytes (sorted keys, no NaN) used for files and comparisons."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


# ------------------------------------------------------------------ batch entry
def run_batch(job: Mapping, structure: StudyStructure | None = None) -> dict:
    """Run `job["replicates"]` of one scenario; write result and meta files.

    The result file is deterministic (records only) and is written LAST, so its
    existence marks a completed batch. The meta file holds CPU, memory and threads.
    """
    report = thread_report()
    if not report["verified"]:
        raise RuntimeError(f"worker threads are not limited to 1: {report}")
    started = time.process_time()
    calibration = json.loads(Path(job["calibration"]).read_text())
    if structure is None:
        structure = StudyStructure.load(
            Path(job["structure"]), resamples=job.get("resamples", RESAMPLES)
        )
    scenario = Scenario.parse(job["scenario"])
    records, oracles, cpu = [], [], []
    for replicate in job["replicates"]:
        t0 = time.process_time()
        # Accelerate BLAS raises spurious floating-point flags in matmul; a genuinely
        # non-finite result is still rejected (canonical_bytes forbids NaN).
        with np.errstate(all="ignore"):
            record, oracle = simulate_dataset(
                structure,
                calibration,
                scenario,
                replicate,
                seed_key=job.get("seed_key"),
                oracle_draws=job.get("oracle_draws", ORACLE_DRAWS),
            )
        records.append(record)
        oracles.append(oracle)
        cpu.append(time.process_time() - t0)
        if peak_rss_bytes() > job.get("rss_limit_bytes", RSS_LIMIT_BYTES):
            raise MemoryError(f"worker RSS {peak_rss_bytes()} exceeds the limit")
    output = Path(job["output"])
    meta = {
        "scenario": scenario.id,
        "replicates": list(job["replicates"]),
        "cpu_seconds_per_dataset": cpu,
        "process_cpu_seconds": time.process_time(),
        "batch_cpu_seconds": time.process_time() - started,
        "peak_rss_bytes": peak_rss_bytes(),
        "threads": report,
        "structure_sha256": structure.sha256,
        "pid": os.getpid(),
    }
    _write_atomic(output.with_suffix(".meta.json"), canonical_bytes(meta))
    result = {
        "scenario": scenario.id,
        "replicates": records,
        "oracle": oracles,
        "structure_sha256": structure.sha256,
    }
    _write_atomic(output, canonical_bytes(result))
    return meta


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    job = json.loads(Path(args[0]).read_text())
    try:
        run_batch(job)
    except MemoryError as exc:
        print(f"memory limit: {exc}", file=sys.stderr)
        return EXIT_MEMORY
    except RuntimeError as exc:
        print(f"worker failure: {exc}", file=sys.stderr)
        return EXIT_THREADS if "threads" in str(exc) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
