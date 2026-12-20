"""Claim-matched control validation (V6 completion contract, Task 3): one outcome-blind run.

    uv run python -m scripts.research.claim_control_validation run --lab-root LAB

Inputs are registered forecasts only (the 2025 rows of the look 13 predictions file:
V5, blend, stack team points; no outcome file is opened) and the Phase D residual
variance estimator. Outcomes are SYNTHETIC: truth plus Gaussian noise with the
registered 2025 margin and total variances. One run with the fixed settings below;
there is no retuning and no rerun. The run refuses a dirty tree and refuses to
overwrite an existing receipt. The ledger is read-only (file count recorded).

Declared definitions (v2, locked by the pre-registration commit; see
docs/plans/2026-12-20/v6-control-validation-v2-preregistration.md):
* Population: the 2025 pregame games of weeks 7-15 (the amendment 22 weeks), 100
  control variants, 500 replicates per candidate and scenario.
* Candidates: blend and stack (``add``). Every criterion is evaluated per candidate
  and must hold for both. Block bootstrap: week blocks, 2000 resamples, 95% two-sided
  (lower bound = 2.5th percentile), the registered ``scoring.block_bootstrap``.
* A forecast "clears" on a replicate when, on margin AND total, the lower block bound
  of the V5-minus-forecast MAE gain is above 0 (amendment 22: no weeks 0-4 condition).
  The control's loss is the mean of its per-variant losses.
* Scenario truths use the real increment Delta = K - V5 per role. S2 and S3 are sized
  by a fixed formula (``SIZE_MULTIPLE`` times the RMS of the real increment per target,
  see ``Game.size_formula``); S4, S5 unchanged; S6 truth = the candidate forecast.
* V4 = Monte Carlo SE of the mean control loss over variants
  (``claim_control.mean_loss_se``), averaged over replicates, worst over scenario,
  target and candidate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import claim_control as cc
from cks_picks_cfb.ratings_lab.artifacts import LocalLabStore, sha256
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    block_bootstrap,
    block_index_matrix,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS = "ratings-lab/v1/runs"
STAGE = "claim-control-validation-v2"
PREDICTIONS_KEY = f"{RUNS}/e2-look13-scoring-ecf6be53c35c/predictions.parquet"
PREDICTIONS_SHA256 = "91ddb950b0957ccf2aa15e1bca30192188bb837c049e56c4f67d9c7dfb1d60ad"
VARIANCE_KEY = f"{RUNS}/phase-d-parent-70b2483344b4/variance_estimator.json"
VARIANCE_SHA256 = "85f0b49bec02f065962a2f48f32594e0dfd047df0306f9e519d0a2d0f820ce71"
LEDGER_DIR = "ratings-lab/v1/ledger/offseason_2027_v1"
LEDGER_LOOKS = 13
SEASON = 2025
REPLICATES = 500
BOOT_REPLICATES = 2000
FIRST_WEEK, LAST_WEEK = 7, 15  # amendment 22 verified weeks
SIZE_MULTIPLE = 3.0
MIN_DENOMINATOR = 100
Z_ONE_SIDED_95 = 1.6448536269514722
CANDIDATES = {"blend": "blend", "stack": "add"}
SCENARIOS = ("S0", "S1", "S2", "S3", "S4_weak", "S4_strong", "S5", "S6")
S4_STRENGTH = {"S4_weak": 0.5, "S4_strong": 1.0}
TARGETS = ("margin", "total")
SE_LIMIT = 0.02
MERGED_SHARE_LIMIT = 0.05
SOURCE_FILES = (
    "docs/plans/2026-12-20/v6-control-validation-v2-preregistration.md",
    "src/cks_picks_cfb/ratings_lab/claim_control.py",
    "scripts/research/claim_control_validation.py",
)
SETTINGS = {
    "season": SEASON,
    "weeks": [FIRST_WEEK, LAST_WEEK],
    "size_multiple": SIZE_MULTIPLE,
    "replicates": REPLICATES,
    "bootstrap_replicates": BOOT_REPLICATES,
    "bootstrap_seed": DEFAULT_SEED,
    "seed_base": 20260928,
    "variants": cc.CONTROL_VARIANTS,
    "min_stratum_games": cc.MIN_STRATUM_GAMES,
    "min_cell_games": cc.MIN_CELL_GAMES,
    "wilson_z_one_sided_95": Z_ONE_SIDED_95,
    "min_denominator": MIN_DENOMINATOR,
}


# ------------------------------------------------------------------ statistics
def wilson_one_sided(k: int, n: int, z: float = Z_ONE_SIDED_95) -> tuple[float, float]:
    """(lower, upper) one-sided 95% Wilson bounds; NaN when n == 0."""
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (0.0 if k == 0 else centre - half), (1.0 if k == n else centre + half)


def judge(name: str, k: int, n: int, op: str, limit: float) -> dict:
    """Status of one rate criterion: holds / violated / undetermined / unsupported."""
    lo, hi = wilson_one_sided(k, n)
    record = {"criterion": name, "k": k, "n": n, "op": op, "limit": limit}
    if n < MIN_DENOMINATOR:
        return {
            **record,
            "p": k / n if n else None,
            "bound": None,
            "status": "unsupported",
        }
    p = k / n
    if op == "le":
        violated, holds, bound = p > limit, hi <= limit, hi
    else:
        violated, holds, bound = p < limit, lo >= limit, lo
    status = "violated" if violated else "holds" if holds else "undetermined"
    return {**record, "p": p, "bound": bound, "status": status}


def verdict(judgements: list[dict]) -> str:
    """FAIL on any violated point estimate; PASS only if every bound holds."""
    statuses = {j["status"] for j in judgements}
    if "violated" in statuses:
        return "FAIL"
    return "PASS" if statuses == {"holds"} else "INCONCLUSIVE"


# ----------------------------------------------------------------- simulation
class Game:
    """Pregame structure and registered forecasts of one season (team points)."""

    def __init__(self, frame: pd.DataFrame, candidate_column: str):
        self.week = frame["week"].to_numpy()
        self.v5 = np.stack([frame["v5_h"], frame["v5_a"]]).astype(float)
        self.k = np.stack(
            [frame[f"{candidate_column}_h"], frame[f"{candidate_column}_a"]]
        ).astype(float)
        self.delta = self.k - self.v5
        self.role_mean = self.delta.mean(axis=1, keepdims=True)
        centred = self.v5 - self.v5.mean(axis=1, keepdims=True)
        slope = (self.delta * centred).sum(axis=1, keepdims=True) / (centred**2).sum(
            axis=1, keepdims=True
        )
        self.shrink = slope * centred  # generic shrinkage term
        self.specific = self.delta - self.role_mean - self.shrink
        self.sd = self.delta.std(axis=1, keepdims=True)

    def size_formula(self) -> dict:
        """Fixed S2/S3 sizing: per target, a displacement of SIZE_MULTIPLE x the RMS of
        the real increment. S2 shifts by that amount in the direction of the real
        role-mean shift; S3 rescales the real generic slope term so its RMS equals
        that amount (direction and shape stay the real ones)."""
        scale = _rms(self.delta)
        slope = _rms(self.shrink)
        real_shift = to_targets(self.role_mean)
        return {
            t: {
                "increment_rms": scale[t],
                "displacement": SIZE_MULTIPLE * scale[t],
                "shift_sign": float(np.sign(real_shift[t][0])),
                "slope_rms": slope[t],
                "slope_factor": SIZE_MULTIPLE * scale[t] / slope[t],
            }
            for t in TARGETS
        }


def scenario_increments(
    game: Game, scenario: str, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """(truth increment, candidate increment), each (2, games) in team points."""
    zero = np.zeros_like(game.delta)
    if scenario == "S0":
        return zero, game.delta
    if scenario == "S1":
        return zero, rng.normal(0.0, 1.0, game.delta.shape) * game.sd
    if scenario == "S2":
        size = game.size_formula()
        shift = from_targets(
            {t: size[t]["shift_sign"] * size[t]["displacement"] for t in TARGETS},
            game.week.size,
        )
        return shift, shift
    if scenario == "S3":
        size = game.size_formula()
        tgt = to_targets(game.shrink)
        inc = from_targets(
            {t: size[t]["slope_factor"] * tgt[t] for t in TARGETS}, game.week.size
        )
        return inc, inc
    if scenario in S4_STRENGTH:
        return S4_STRENGTH[scenario] * (game.delta - game.role_mean), game.delta
    if scenario == "S5":
        return 0.5 * (game.role_mean + game.shrink) + 0.5 * game.specific, game.delta
    if scenario == "S6":  # candidate correct, including its level shift
        return game.delta, game.delta
    raise ValueError(f"unknown scenario {scenario}")


def to_targets(points: np.ndarray) -> dict[str, np.ndarray]:
    return {"margin": points[0] - points[1], "total": points[0] + points[1]}


def from_targets(values: dict, n: int) -> np.ndarray:
    """(2, games) role points from margin and total (scalars or per-game arrays)."""
    margin = np.broadcast_to(np.asarray(values["margin"], dtype=float), n)
    total = np.broadcast_to(np.asarray(values["total"], dtype=float), n)
    return np.stack([(total + margin) / 2, (total - margin) / 2])


def _rms(points: np.ndarray) -> dict[str, float]:
    return {t: float(np.sqrt(np.mean(v**2))) for t, v in to_targets(points).items()}


def _folded_gain_moments(d: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray]:
    """Mean and variance of |e + d| - |e| for e ~ N(0, sigma^2), per displacement d."""
    from scipy.stats import norm

    d = np.abs(np.asarray(d, dtype=float))
    a = d / sigma
    mean = d * (1 - 2 * norm.cdf(-a)) + 2 * sigma * (norm.pdf(a) - norm.pdf(0.0))
    # Second moment by quadrature on a fine grid (the |.| kinks defeat low-order rules).
    grid = np.linspace(-8 * sigma, 8 * sigma, 16001)
    w = norm.pdf(grid, scale=sigma)
    w = w / w.sum()
    g = np.abs(grid[None, :] + d[:, None]) - np.abs(grid)[None, :]
    second = (g**2 * w[None, :]).sum(axis=1)
    return mean, second - mean**2


def analytic_power(game: "Game", variances: dict[str, float]) -> dict:
    """Pure normal-approximation power for S2 and S3 (no draws, no outcomes).

    Per game the V5-minus-candidate MAE gain has the exact folded-normal mean and
    variance given the scenario's truth displacement d_g and outcome SD sigma; the
    lower 95% bound clears when mean/SE > 1.96 with SE = sqrt(sum var)/n. Target
    clears are independent (independent synthetic noise), so joint power is the
    product. Week-block clustering and a nine-block bootstrap are not modelled.
    """
    size = game.size_formula()
    out = {}
    for scenario in ("S2", "S3"):
        truth, _ = scenario_increments(game, scenario, np.random.default_rng(0))
        disp = to_targets(truth)
        per_target = {}
        for t in TARGETS:
            mean, var = _folded_gain_moments(disp[t], math.sqrt(variances[t]))
            n = mean.size
            z = float(mean.mean() / (math.sqrt(var.sum()) / n))
            per_target[t] = {
                "rms_displacement": float(np.sqrt(np.mean(disp[t] ** 2))),
                "z": z,
                "power": float(_norm_cdf(z - 1.959964)),
            }
        joint = float(np.prod([per_target[t]["power"] for t in TARGETS]))
        out[scenario] = {
            **per_target,
            "joint_power": joint,
            "expected_support_of_500": 500 * joint,
        }
    out["size_formula"] = size
    return out


def _norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2))


def _lower(diff: np.ndarray, weeks: np.ndarray, index) -> float:
    return block_bootstrap(diff, weeks, index)["ci95"][0]


def clears(gains: dict[str, np.ndarray], game: Game, index) -> bool:
    return all(_lower(gains[t], game.week, index) > 0 for t in TARGETS)


def replicate(
    game: Game,
    donors: cc.ControlDonors,
    index,
    scenario: str,
    variances: dict[str, float],
    rng: np.random.Generator,
) -> dict:
    truth_inc, cand_inc = scenario_increments(game, scenario, rng)
    truth = to_targets(game.v5 + truth_inc)
    cand = to_targets(game.v5 + cand_inc)
    v5 = to_targets(game.v5)
    n = game.week.size
    outcome = {
        t: truth[t] + rng.normal(0.0, math.sqrt(variances[t]), n) for t in TARGETS
    }
    base = {t: np.abs(outcome[t] - v5[t]) for t in TARGETS}
    own = {t: np.abs(outcome[t] - cand[t]) for t in TARGETS}
    variant_mae: dict[str, np.ndarray] = {}
    control: dict[str, np.ndarray] = {}
    for t in TARGETS:
        fc = cc.control_forecast(v5[t], cand[t], donors.donor)  # (variants, games)
        losses = np.abs(outcome[t][None, :] - fc)
        variant_mae[t] = losses.mean(axis=1)
        control[t] = losses.mean(axis=0)  # mean of per-variant losses
    cand_gain = {t: base[t] - own[t] for t in TARGETS}
    ctrl_gain = {t: base[t] - control[t] for t in TARGETS}
    over = {t: control[t] - own[t] for t in TARGETS}
    return {
        "cand_clears": clears(cand_gain, game, index),
        "control_clears": clears(ctrl_gain, game, index),
        "gain_over_control_positive": all(
            _lower(over[t], game.week, index) > 0 for t in TARGETS
        ),
        "se": {t: cc.mean_loss_se(variant_mae[t]) for t in TARGETS},
    }


def replicate_rng(candidate: str, scenario: str, rep: int) -> np.random.Generator:
    text = "|".join(
        str(p)
        for p in (
            SETTINGS["seed_base"],
            "claim_control_validation_v2",
            candidate,
            scenario,
            rep,
        )
    )
    return np.random.default_rng(
        int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
    )


def simulate(
    frame: pd.DataFrame,
    variances: dict[str, float],
    *,
    replicates: int = REPLICATES,
    boot_replicates: int = BOOT_REPLICATES,
    min_stratum_games: int = cc.MIN_STRATUM_GAMES,
    candidates: dict[str, str] = CANDIDATES,
    scenarios: tuple[str, ...] = SCENARIOS,
) -> dict:
    structure = pd.DataFrame(
        {
            "season": SEASON,
            "week": frame["week"].to_numpy(),
            "game_id": frame["game_id"].to_numpy(),
            "v5_margin": (frame["v5_h"] - frame["v5_a"]).to_numpy(),
            "v5_total": (frame["v5_h"] + frame["v5_a"]).to_numpy(),
        }
    )
    donors = cc.build_donors(structure, min_stratum_games=min_stratum_games)
    index = block_index_matrix(frame["week"].to_numpy(), boot_replicates, DEFAULT_SEED)
    cells: dict[str, dict] = {}
    for name, column in candidates.items():
        game = Game(frame, column)
        for scenario in scenarios:
            runs = [
                replicate(
                    game,
                    donors,
                    index,
                    scenario,
                    variances,
                    replicate_rng(name, scenario, r),
                )
                for r in range(replicates)
            ]
            cand = [r["cand_clears"] for r in runs]
            ctrl = [r["control_clears"] for r in runs]
            cells[f"{name}/{scenario}"] = {
                "replicates": replicates,
                "candidate_clears": int(sum(cand)),
                "control_clears": int(sum(ctrl)),
                "both_clear": int(
                    sum(a and b for a, b in zip(cand, ctrl, strict=True))
                ),
                "gain_over_control_positive": int(
                    sum(r["gain_over_control_positive"] for r in runs)
                ),
                "mean_control_se": {
                    t: float(np.mean([r["se"][t] for r in runs])) for t in TARGETS
                },
            }
    return {"donors": donors.report(), "cells": cells}


def criteria(result: dict, candidates=CANDIDATES) -> list[dict]:
    out = []
    cells = result["cells"]
    for name in candidates:
        for s in ("S0", "S1"):
            c = cells[f"{name}/{s}"]
            out.append(
                judge(
                    f"V1 {name} {s} confirmed",
                    c["candidate_clears"],
                    c["replicates"],
                    "le",
                    0.05,
                )
            )
        for s in ("S2", "S3"):
            c = cells[f"{name}/{s}"]
            out.append(
                judge(
                    f"V2 {name} {s} control clears given candidate clears",
                    c["both_clear"],
                    c["candidate_clears"],
                    "ge",
                    0.80,
                )
            )
        c = cells[f"{name}/S4_strong"]
        out.append(
            judge(
                f"V3 {name} S4_strong control clears",
                c["control_clears"],
                c["replicates"],
                "le",
                0.10,
            )
        )
        out.append(
            judge(
                f"V3 {name} S4_strong candidate beats control",
                c["gain_over_control_positive"],
                c["replicates"],
                "ge",
                0.80,
            )
        )
    worst = max(
        c["mean_control_se"][t]
        for key, c in cells.items()
        if key.split("/")[0] in candidates
        for t in TARGETS
    )
    out.append(
        {
            "criterion": "V4 Monte Carlo SE of the mean control loss (worst mean SE)",
            "value": worst,
            "limit": SE_LIMIT,
            "status": "holds" if worst <= SE_LIMIT else "violated",
        }
    )
    share = result["donors"]["merged_cell_share"]
    out.append(
        {
            "criterion": "V4 merged-cell share",
            "value": share,
            "limit": MERGED_SHARE_LIMIT,
            "status": "holds" if share <= MERGED_SHARE_LIMIT else "violated",
        }
    )
    return out


def rates_table(result: dict) -> dict:
    table = {}
    for key, c in result["cells"].items():
        n = c["replicates"]
        table[key] = {
            field: {
                "k": c[field],
                "n": n,
                "p": c[field] / n,
                "wilson_one_sided_95": list(wilson_one_sided(c[field], n)),
            }
            for field in (
                "candidate_clears",
                "control_clears",
                "both_clear",
                "gain_over_control_positive",
            )
        }
        table[key]["mean_control_se"] = c["mean_control_se"]
    return table


# --------------------------------------------------------------------- loading
def load_inputs(store: LocalLabStore) -> tuple[pd.DataFrame, dict[str, float]]:
    pred_bytes = store.read(PREDICTIONS_KEY)
    var_bytes = store.read(VARIANCE_KEY)
    if sha256(pred_bytes) != PREDICTIONS_SHA256 or sha256(var_bytes) != VARIANCE_SHA256:
        raise ValueError("input checksum mismatch")
    import io

    rows = pd.read_parquet(
        io.BytesIO(pred_bytes),
        columns=["season", "week", "game_id", "is_home", "blend", "add", "v5"],
    )
    rows = rows.loc[rows.season.eq(SEASON) & rows.week.between(FIRST_WEEK, LAST_WEEK)]
    home, away = rows[rows.is_home.astype(bool)], rows[~rows.is_home.astype(bool)]
    frame = home.merge(
        away,
        on=["season", "week", "game_id"],
        suffixes=("_h", "_a"),
        validate="one_to_one",
    )
    frame = frame.sort_values("game_id").reset_index(drop=True)
    seasons = json.loads(var_bytes)["seasons"][str(SEASON)]
    variances = {
        "margin": float(seasons["margin_outcome_variance"]),
        "total": float(seasons["total_outcome_variance"]),
    }
    return frame, variances


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def ledger_looks(root: Path) -> int:
    return len(list((root / LEDGER_DIR).glob("*.json")))


def run(lab_root: Path) -> dict:
    if _git("status", "--porcelain"):
        raise RuntimeError("refusing to run from a dirty tree")
    commit = _git("rev-parse", "HEAD")
    key = f"{RUNS}/{STAGE}-{commit[:12]}/receipt.json"
    store = LocalLabStore(lab_root)
    if (lab_root / key).exists():
        raise RuntimeError(f"receipt exists, refusing to overwrite: {key}")
    before = ledger_looks(lab_root)
    if before != LEDGER_LOOKS:
        raise RuntimeError(f"ledger holds {before} looks, expected {LEDGER_LOOKS}")
    frame, variances = load_inputs(store)
    result = simulate(frame, variances)
    judgements = criteria(result)
    after = ledger_looks(lab_root)
    receipt = {
        "stage": STAGE,
        "code_commit": commit,
        "source_sha256": {
            p: sha256((REPO_ROOT / p).read_bytes()) for p in SOURCE_FILES
        },
        "inputs": {
            "predictions": {
                "key": PREDICTIONS_KEY,
                "sha256": PREDICTIONS_SHA256,
                "columns_read": [
                    "season",
                    "week",
                    "game_id",
                    "is_home",
                    "blend",
                    "add",
                    "v5",
                ],
            },
            "variance_estimator": {
                "key": VARIANCE_KEY,
                "sha256": VARIANCE_SHA256,
                "season": SEASON,
                "variances": variances,
            },
        },
        "games": int(len(frame)),
        "settings": SETTINGS,
        "scenarios": list(SCENARIOS),
        "candidates": CANDIDATES,
        "seed_rule": "first 8 bytes of SHA-256 of 20260928|claim_control_validation_v2|candidate|scenario|replicate; derangement seeds via e2_placebo.stratum_seed",
        "size_formula": {
            name: Game(frame, column).size_formula()
            for name, column in CANDIDATES.items()
        },
        "analytic_power": {
            name: analytic_power(Game(frame, column), variances)
            for name, column in CANDIDATES.items()
        },
        "construction": result["donors"],
        "rates": rates_table(result),
        "criteria": judgements,
        "verdict": verdict(judgements),
        "amendment_21_operative": verdict(judgements) == "PASS",
        "ledger_looks_before": before,
        "ledger_looks_after": after,
    }
    if after != before:
        raise RuntimeError("ledger changed during the run")
    store.create_once(
        key, json.dumps(receipt, sort_keys=True, indent=2).encode() + b"\n"
    )
    return {"key": key, **receipt}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    args = parser.parse_args(argv)
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    out = run(Path(args.lab_root))
    print(json.dumps({"receipt": out["key"], "verdict": out["verdict"]}, indent=2))


if __name__ == "__main__":
    main()
