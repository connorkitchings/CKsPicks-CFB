"""Production wiring and reproduction anchors for the Phase F frozen fits.

Every anchor refits a registered procedure on the seasons its registered fold used and
requires the registered output: the stack layer through 2024 reproduces look 13's
2025 `add` predictions and fold record, B through 2024 reproduces Phase E's 2025
scale, F3-A reproduces look 8's 2022 column bit for bit and the Phase D 2025
forecasts, and the blend rule reproduces the Phase D blend. Only 2015-2025 outcomes are
read, from hash-pinned stages.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import phase_f_fits as fits

RUNS = "output/ratings-lab/v1/runs"
PHASE_E_RUN = "phase-e-distributions-c427fa518666"
PHASE_D_RUN = "phase-d-selection-70b2483344b4"
LOOK13_RUN = fits.LOOK13_OUTCOMES["stage"]
TOL = 1e-9


def _read_verified(path: Path, digest: str | None = None) -> bytes:
    data = path.read_bytes()
    if digest is not None and sha256(data) != digest:
        raise fits.FrozenFitError(f"{path.name} does not match its pinned SHA-256")
    return data


def _outcome_vector(root: Path, structure) -> np.ndarray:
    """Development-season finals for every structure row (looks 13's own join)."""
    from scripts.research import e2_feasibility as e2
    from scripts.research import e2_look13_scoring as scoring

    training = e2.load_training_targets(root)
    pin = fits.LOOK13_OUTCOMES
    raw = _read_verified(root / RUNS / pin["stage"] / pin["file"], pin["sha256"])
    long = pd.read_parquet(__import__("io").BytesIO(raw))
    fits.require_through_2025("look 13 outcomes", long.season)
    home = long.loc[long.is_home].rename(columns={"points": "home_points"})
    away = long.loc[~long.is_home].rename(columns={"points": "away_points"})
    headline = home[["season", "game_id", "home_points"]].merge(
        away[["season", "game_id", "away_points"]], on=["season", "game_id"]
    )
    return scoring.build_outcome_vector(structure, training, headline)


def stack_anchor(fits_in: Mapping, root: Path) -> dict:
    structure, y = fits_in["structure"], fits_in["y"]
    a = structure.arrays
    fit, _ = fits.fit_stack_layer(a["season"], a["inputs"], a["blend"], y, through=2024)
    eval_season = structure.table["season"].to_numpy()
    rows = eval_season == 2025
    mine = e2_layer.predict(fit, structure.blend_eval, structure.x_eval)[rows]
    stored = pd.read_parquet(root / RUNS / LOOK13_RUN / "predictions.parquet")
    theirs = stored.loc[stored.season.eq(2025), "add"].to_numpy(float)
    folds = json.loads((root / RUNS / LOOK13_RUN / "folds.json").read_bytes())
    fold = next(f for f in folds if f["season"] == 2025)
    gap = float(np.max(np.abs(mine - theirs))) if len(mine) == len(theirs) else np.inf
    n_train = int(np.isin(a["season"], fits.STACK_TRAIN_SEASONS[:-1]).sum())
    return {
        "max_abs_gap_2025_add": gap,
        "sigma2_gap": abs(fit.ridge.sigma2 - fold["sigma2"]),
        "n_train": n_train,
        "n_train_registered": fold["n_train"],
        "passed": bool(
            gap <= fits.ANCHOR_TOL
            and abs(fit.ridge.sigma2 - fold["sigma2"]) <= fits.ANCHOR_TOL
            and n_train == fold["n_train"]
        ),
    }


def b_anchor(fits_in: Mapping, root: Path) -> dict:
    model, _ = fits.fit_b(fits_in["scale_evidence"], through=2024)
    folds = json.loads((root / RUNS / PHASE_E_RUN / "folds.json").read_bytes())
    reg = folds["2025"]["scale"]
    gap = max(
        abs(model.b0 - reg["b0"]), abs(model.b1 - reg["b1"]), abs(model.b2 - reg["b2"])
    )
    return {"max_abs_gap_2025_scale": gap, "passed": bool(gap <= fits.ANCHOR_TOL)}


def f3a_and_blend_anchors(fits_in: Mapping, root: Path) -> tuple[dict, dict]:
    from scripts.research import phase_d_selection as d
    from scripts.research import phase_e_distributions as pe

    rows = fits_in["f3a_rows"]
    look8 = d._read(root, "look8_rows", ["season", "game_id", "role", "a", "r0"])
    receipt_2022 = pe.frozen_2022_receipt(rows, look8)
    fold = d.fit_fold(rows, 2025, d.frozen_training_seasons(2025))
    forecast = d.forecast_fold(rows, fold)[rows.season.eq(2025)]
    mine = rows.loc[forecast.index, ["game_id", "role"]].assign(f3a=forecast.to_numpy())
    pairs = pd.read_parquet(root / RUNS / PHASE_D_RUN / "pairs.parquet")
    pairs = pairs.loc[pairs.season.eq(2025) & pairs.population.eq("fbs_fbs")]
    long = pd.concat(
        [
            pairs.assign(role=side)[
                ["game_id", "role", f"f3a_{side}", f"v5_{side}", f"blend_f3a_v5_{side}"]
            ].set_axis(["game_id", "role", "f3a_ref", "v5", "blend_ref"], axis=1)
            for side in ("home", "away")
        ]
    )
    both = mine.merge(long, on=["game_id", "role"], validate="1:1")
    f3a_gap = float(np.abs(both.f3a - both.f3a_ref).max()) if len(both) else np.inf
    blend_gap = float(
        np.abs(fits.apply_blend(both.f3a_ref, both.v5) - both.blend_ref).max()
    )
    f3a = {
        "fold_2022_vs_look_8": receipt_2022,
        "max_abs_gap_2025_f3a_vs_phase_d": f3a_gap,
        "rows_2025": len(both),
        "passed": bool(
            receipt_2022["passed"] and f3a_gap <= TOL and len(both) == 2 * len(pairs)
        ),
    }
    blend = {
        "max_abs_gap_blend_rule_vs_phase_d": blend_gap,
        "passed": bool(blend_gap <= 1e-12),
    }
    return f3a, blend


def real_sources(lab_root: str | Path | None = None) -> fits.FitSources:
    from scripts.research import e2_look13 as look13
    from scripts.research import f3_possession as f3
    from scripts.research import phase_e_distributions as pe
    from scripts.research import simple_benchmarks as benchmarks

    root = Path(lab_root or os.environ["CFB_LAB_LOCAL_ROOT"])
    env = look13.LookEnvironment.real(root)
    pe_env = pe.Environment.real()
    cache: dict[str, object] = {}

    def once(name, build):
        if name not in cache:
            cache[name] = build()
        return cache[name]

    def structure():
        return once("structure", lambda: env.structure_builder(env.base)[0])

    def f3a_rows():
        def build():
            data = f3.assemble(root, pe_env.storage)
            return f3.term_rows(data.base, data.weekly)

        return once("f3a_rows", build)

    def evidence():
        return once(
            "evidence",
            lambda: pe.evidence_table(pe_env.load_context(root, pe_env.storage)),
        )

    def anchors(fits_in):
        f3a, blend = f3a_and_blend_anchors(fits_in, root)
        return {
            "stack": stack_anchor(fits_in, root),
            "b": b_anchor(fits_in, root),
            "f3a": f3a,
            "blend": blend,
        }

    def input_hashes():
        return {
            "structure_content_sha256": structure().sha256,
            "look13_outcomes_sha256": fits.LOOK13_OUTCOMES["sha256"],
            "scale_evidence_games": int(len(evidence())),
        }

    return fits.FitSources(
        structure=structure,
        outcome_vector=lambda s: once("y", lambda: _outcome_vector(root, s)),
        evidence=evidence,
        f3a_rows=f3a_rows,
        anchors=anchors,
        input_hashes=input_hashes,
        commit=benchmarks._require_clean,
        repo_root=fits.Path(__file__).resolve().parents[2],
    )
