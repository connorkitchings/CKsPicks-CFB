"""E2 feasibility layer: fold transformation, closed-form ridge and diagnostics.

Pure numpy, deterministic, no I/O. Implements contract section 4 (arms, centering,
ridge), the unavailable-input and zero-variance rules of section 3.5, and the
allowlist A prediction diagnostics of section 2.

Units: the target `r` is team points minus the blend expectation. `beta` is points
per training-fold SD of a main effect; `gamma` is points per unit product of
z-scores. The ridge objective is
`sum((r - X beta - W gamma)^2) + sigma2 * (|beta|^2/tau_m^2 + |gamma|^2/tau_i^2)`
with no intercept.

Fold transformation (all statistics come from TRAINING rows only):
  * Per input: mean and SD over available (non-NaN) training rows; SD < 1e-9 raises
    `ZeroVariance`. z = (x - mean) / SD; unavailable entries become 0 AFTER
    standardization (mean imputation in the transformed space).
  * Interaction k: `I_k^c = z_a z_b - m_k`, `m_k` = mean of `z_a z_b` over training
    rows where both inputs are available; any row with an unavailable factor is set
    to 0 AFTER centering.
  * Training column means over ALL training rows are exactly 0 up to float rounding
    BY CONSTRUCTION, for main effects and interactions alike: the sum over available
    rows is 0 and the imputed / zero-set rows contribute 0. The achieved values are
    reported as `training_column_means`; they are measured, not forced.

Placebo fits (contract section 4): the arm's main-effect matrix supplies the z
parameters. `add_plc_m` passes the deranged five-input matrix as `train_inputs`, so
its z parameters are the deranged columns' own training statistics (zero column
means). `int_plc_m` passes the true inputs as `train_inputs` and the deranged raw
inputs as `interaction_inputs`: those are standardized with the SAME frozen z
parameters of the true fold, and the deranged interactions get their OWN `m_k` from
the deranged training rows. The same frozen statistics apply to prediction rows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

INPUTS = ("PROE_O", "C_O", "X20_O", "V_D", "X20_D")
INTERACTIONS = (("PROE_O", "V_D"), ("C_O", "V_D"), ("X20_O", "X20_D"))
_INTERACTION_COLUMNS = tuple(
    (INPUTS.index(a), INPUTS.index(b)) for a, b in INTERACTIONS
)
TAU_MAIN = 0.5
TAU_INTERACTION = 0.25
ZERO_VARIANCE_SD = 1e-9
TRAINING_MEAN_TOLERANCE = 1e-12
QUANTILE_LEVELS = (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)
ARMS = ("add", "int")


class ZeroVariance(RuntimeError):  # noqa: N818 (name fixed by the contract)
    """A training column has SD < 1e-9 on available rows (a stop, never a drop)."""

    def __init__(self, column: str, sd: float) -> None:
        super().__init__(f"zero variance in training column {column!r}: sd={sd:.3g}")
        self.column = column
        self.sd = sd


@dataclass(frozen=True)
class FoldParams:
    """Frozen training statistics, applied unchanged to prediction rows."""

    means: np.ndarray  # (5,)
    sds: np.ndarray  # (5,)
    interaction_means: np.ndarray  # (3,) m_k
    n_available: np.ndarray  # (5,) available training rows per input
    n_imputed: np.ndarray  # (5,) imputed training rows per input
    n_interaction_zeroed: np.ndarray  # (3,) training rows set to 0 after centering


@dataclass(frozen=True)
class RidgeFit:
    beta: np.ndarray
    gamma: np.ndarray  # empty when W is absent
    sigma2: float  # training variance of r (ddof=1) used in the penalty


@dataclass(frozen=True)
class FoldFit:
    arm: str
    params: FoldParams
    ridge: RidgeFit
    training_column_means: np.ndarray  # over all training rows, design columns in order


def _as_inputs(matrix: np.ndarray) -> np.ndarray:
    arr = np.asarray(matrix, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != len(INPUTS):
        raise ValueError(
            f"expected an (n, {len(INPUTS)}) input matrix, got {arr.shape}"
        )
    return arr


def _standardize(arr: np.ndarray, means: np.ndarray, sds: np.ndarray) -> np.ndarray:
    """z-transform, then set unavailable entries to 0 (imputation after standardization)."""
    return np.where(np.isnan(arr), 0.0, (arr - means) / sds)


def _products(raw: np.ndarray, means: np.ndarray, sds: np.ndarray):
    """Raw interaction products z_a z_b and the both-available mask, per interaction."""
    z = _standardize(raw, means, sds)
    available = ~np.isnan(raw)
    products = np.column_stack([z[:, a] * z[:, b] for a, b in _INTERACTION_COLUMNS])
    both = np.column_stack(
        [available[:, a] & available[:, b] for a, b in _INTERACTION_COLUMNS]
    )
    return products, both


def fit_params(
    train_inputs: np.ndarray, interaction_inputs: np.ndarray | None = None
) -> FoldParams:
    """Training statistics; `interaction_inputs` (deranged raw inputs) only feeds `m_k`."""
    train = _as_inputs(train_inputs)
    available = ~np.isnan(train)
    n_available = available.sum(axis=0)
    means = np.empty(len(INPUTS))
    sds = np.empty(len(INPUTS))
    for j, name in enumerate(INPUTS):
        column = train[available[:, j], j]
        if column.size < 2:
            raise ZeroVariance(name, 0.0)
        means[j] = column.mean()
        sds[j] = column.std(ddof=1)
        if not sds[j] >= ZERO_VARIANCE_SD:
            raise ZeroVariance(name, float(sds[j]))
    source = train if interaction_inputs is None else _as_inputs(interaction_inputs)
    if source.shape != train.shape:
        raise ValueError("interaction_inputs must match train_inputs in shape")
    products, both = _products(source, means, sds)
    interaction_means = np.array(
        [products[both[:, k], k].mean() if both[:, k].any() else 0.0 for k in range(3)]
    )
    return FoldParams(
        means=means,
        sds=sds,
        interaction_means=interaction_means,
        n_available=n_available,
        n_imputed=len(train) - n_available,
        n_interaction_zeroed=(~both).sum(axis=0),
    )


def transform(
    params: FoldParams,
    inputs: np.ndarray,
    interaction_inputs: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Apply frozen parameters: returns main-effect matrix X (n,5) and I^c matrix W (n,3)."""
    raw = _as_inputs(inputs)
    x = _standardize(raw, params.means, params.sds)
    source = raw if interaction_inputs is None else _as_inputs(interaction_inputs)
    products, both = _products(source, params.means, params.sds)
    w = np.where(both, products - params.interaction_means, 0.0)
    return x, w


def fit_arm(
    X: np.ndarray,  # noqa: N803
    W: np.ndarray | None,  # noqa: N803
    r: np.ndarray,
    tau_m: float = TAU_MAIN,
    tau_i: float = TAU_INTERACTION,
    sigma2: float | None = None,
) -> RidgeFit:
    """Closed form (D'D + sigma2 diag(1/tau^2))^-1 D'r, D = [X | W], no intercept."""
    r = np.asarray(r, dtype=float)
    design = X if W is None else np.hstack([X, W])
    if design.shape[0] != r.shape[0]:
        raise ValueError("design and target must have the same number of rows")
    if sigma2 is None:
        sigma2 = float(np.var(r, ddof=1))
    n_main = X.shape[1]
    penalty = np.full(design.shape[1], 1.0 / tau_i**2)
    penalty[:n_main] = 1.0 / tau_m**2
    solution = np.linalg.solve(
        design.T @ design + sigma2 * np.diag(penalty), design.T @ r
    )
    return RidgeFit(
        beta=solution[:n_main], gamma=solution[n_main:], sigma2=float(sigma2)
    )


def fit_fold(
    train_inputs: np.ndarray,
    r: np.ndarray,
    *,
    arm: str = "add",
    interaction_inputs: np.ndarray | None = None,
    tau_m: float = TAU_MAIN,
    tau_i: float = TAU_INTERACTION,
) -> FoldFit:
    """Fit one arm on training rows. sigma2 is computed from `r` before fitting."""
    if arm not in ARMS:
        raise ValueError(f"arm must be one of {ARMS}, got {arm!r}")
    if arm == "add" and interaction_inputs is not None:
        raise ValueError("the add arm has no interactions")
    sigma2 = float(np.var(np.asarray(r, dtype=float), ddof=1))
    params = fit_params(train_inputs, interaction_inputs)
    x, w = transform(params, train_inputs, interaction_inputs)
    design_w = w if arm == "int" else None
    ridge = fit_arm(x, design_w, r, tau_m, tau_i, sigma2)
    columns = x if design_w is None else np.hstack([x, w])
    return FoldFit(arm, params, ridge, columns.mean(axis=0))


def layer_adjustment(
    fit: FoldFit,
    inputs: np.ndarray,
    interaction_inputs: np.ndarray | None = None,
) -> np.ndarray:
    """beta.z(M) [+ gamma.I^c] on rows, using the frozen fold parameters."""
    x, w = transform(fit.params, inputs, interaction_inputs)
    adjustment = x @ fit.ridge.beta
    if fit.arm == "int":
        adjustment = adjustment + w @ fit.ridge.gamma
    return adjustment


def predict(
    fit: FoldFit,
    blend: np.ndarray,
    inputs: np.ndarray,
    interaction_inputs: np.ndarray | None = None,
) -> np.ndarray:
    """Expected team points: blend + layer adjustment."""
    return np.asarray(blend, dtype=float) + layer_adjustment(
        fit, inputs, interaction_inputs
    )


def training_fit_report(fit: FoldFit) -> dict:
    """Outcome-free fold report (allowlist A): parameters, column means, sigma2."""
    means = fit.training_column_means
    return {
        "arm": fit.arm,
        "input_names": list(INPUTS),
        "input_means": fit.params.means.tolist(),
        "input_sds": fit.params.sds.tolist(),
        "interaction_centers": fit.params.interaction_means.tolist(),
        "available_counts": fit.params.n_available.tolist(),
        "imputed_counts": fit.params.n_imputed.tolist(),
        "zeroed_interaction_counts": fit.params.n_interaction_zeroed.tolist(),
        "training_sigma2": fit.ridge.sigma2,
        "beta": fit.ridge.beta.tolist(),
        "gamma": fit.ridge.gamma.tolist(),
        "training_column_means": means.tolist(),
        "training_column_mean_abs_max": float(np.abs(means).max()),
        "training_column_means_within_tolerance": bool(
            np.abs(means).max() <= TRAINING_MEAN_TOLERANCE
        ),
    }


def _summary(values: np.ndarray) -> dict:
    values = np.asarray(values, dtype=float)
    quantiles = np.quantile(values, QUANTILE_LEVELS)
    return {
        "n": int(values.size),
        "rms": float(np.sqrt(np.mean(values**2))),
        "quantiles": {
            f"p{round(q * 100):02d}": float(v)
            for q, v in zip(QUANTILE_LEVELS, quantiles)
        },
    }


def difference_report(a: np.ndarray, b: np.ndarray, seasons: np.ndarray) -> dict:
    """RMS and quantiles of a - b, pooled and by season (allowlist A)."""
    diff = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    seasons = np.asarray(seasons)
    if diff.shape != seasons.shape:
        raise ValueError("a, b and seasons must have the same length")
    return {
        "pooled": _summary(diff),
        "by_season": {
            str(season): _summary(diff[seasons == season])
            for season in np.unique(seasons)
        },
    }


def home_away_correlation(
    diff: np.ndarray, is_home: np.ndarray, game_id: np.ndarray
) -> dict:
    """Correlation of home-row vs away-row differences, paired by game."""
    diff = np.asarray(diff, dtype=float)
    is_home = np.asarray(is_home, dtype=bool)
    game_id = np.asarray(game_id)
    home = dict(zip(game_id[is_home].tolist(), diff[is_home].tolist()))
    away = dict(zip(game_id[~is_home].tolist(), diff[~is_home].tolist()))
    paired = sorted(home.keys() & away.keys())
    n_games = len(paired)
    rho = float("nan")
    if n_games >= 2:
        h = np.array([home[g] for g in paired])
        v = np.array([away[g] for g in paired])
        if h.std() > 0 and v.std() > 0:
            rho = float(np.corrcoef(h, v)[0, 1])
    return {"rho": rho, "n_games": n_games}


def mean_contribution(
    fit: FoldFit,
    inputs: np.ndarray,
    interaction_inputs: np.ndarray | None = None,
) -> dict:
    """beta.mean(z) + gamma.mean(I^c) on prediction rows (input shift, not bias)."""
    x, w = transform(fit.params, inputs, interaction_inputs)
    main_part = float(x.mean(axis=0) @ fit.ridge.beta)
    interaction_part = (
        float(w.mean(axis=0) @ fit.ridge.gamma) if fit.arm == "int" else 0.0
    )
    return {
        "main_part": main_part,
        "interaction_part": interaction_part,
        "total": main_part + interaction_part,
    }


def pregame_difference_reports(
    predictions: Mapping[str, np.ndarray], seasons: np.ndarray
) -> dict:
    """The four allowlist A difference reports from per-row predictions.

    Requires keys `blend`, `add`, `int`, `int_plc_m`, `add_plc_m` (the last two are
    the prediction vectors of the placebo fit being reported).
    """
    pairs = {
        "int_minus_add": ("int", "add"),
        "add_minus_blend": ("add", "blend"),
        "int_plc_m_minus_int": ("int_plc_m", "int"),
        "add_plc_m_minus_add": ("add_plc_m", "add"),
    }
    return {
        name: difference_report(predictions[a], predictions[b], seasons)
        for name, (a, b) in pairs.items()
    }
