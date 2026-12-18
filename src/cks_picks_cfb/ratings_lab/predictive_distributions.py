"""Phase E predictive-distribution library (pure functions, no I/O).

Implements the frozen Phase E contract
(docs/plans/2026-12-18/phase-e-predictive-distributions.md) and the F5 arms it
builds on: Gaussian arms A and B, the discrete arm D, the shuffled-input and
shape-placebo controls, the bootstrap p-value / Holm multiplicity rules, the
advancement decision table, power arithmetic and the bounded synthetic
advancement analysis. Margins are home minus away. Shared scoring math is
reused from `scoring`; nothing here touches lab storage, outcomes of 2026 or
the network.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import minimize
from scipy.special import logsumexp

from cks_picks_cfb.ratings_lab import scoring
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    Z_POWER,
    gaussian_crps,
    recenter_pmf,
    win_probability,
    within_season_permutation,
)

# ------------------------------------------------------------ constants
TAU = 0.03
SEED = DEFAULT_SEED
REPLICATES = 2000
FLOOR_CRPS = 0.025
FLOOR_LOGLOSS = 0.0025
ARMS = ("A", "B", "D", "E")
PARENT_ADOPTION_STATUS = "blocked_by_amendment_16"
HOLM_ALPHA = 0.05
TIE_TOLERANCE = 1e-9
CONVERGENCE_TOL = 1e-8
KEY_MAGNITUDES_D = (0, 3, 7)
KEY_MAGNITUDES_PLACEBO = (0, 5, 9)
KEY_MAGNITUDES_NOKEY = (0,)
OT_STATUSES = ("regulation", "verified_ot", "quarantined_ot")
MAX_FINALISTS = 2
_MAX_EXPANSIONS = 6
_FORBIDDEN_KEY_TOKENS = (
    "crps",
    "log_loss",
    "logloss",
    "brier",
    "coverage",
    "width",
    "slope",
    "gain",
    "interval",
)
D_VS_B_UNRESOLVED = (
    "D vs B unresolved: insufficient evidence of additional shape improvement. "
    "This does not establish that D's improvement comes from B."
)


class DistributionError(ValueError):
    """A distribution could not be built or failed a mass/mean/convergence check."""


class MissingOvertimeSampleError(DistributionError):
    """No verified overtime games: arm D is blocked."""


# ------------------------------------------------------------ PMF container
@dataclass(frozen=True, eq=False)
class MarginPmf:
    """Probability mass function of the final margin on consecutive integers."""

    support: np.ndarray
    probs: np.ndarray

    def __post_init__(self) -> None:
        s = np.asarray(self.support)
        p = np.asarray(self.probs, dtype=float)
        if s.ndim != 1 or s.size == 0 or s.shape != p.shape:
            raise ValueError("MarginPmf: support and probs must be equal-length 1-D")
        if (np.diff(s) != 1).any():
            raise ValueError("MarginPmf: support must be consecutive integers")
        if not np.isfinite(p).all() or (p < 0).any() or abs(p.sum() - 1) > 1e-9:
            raise ValueError("MarginPmf: probs must be non-negative and sum to 1")

    def mean(self) -> float:
        return float(
            np.einsum("i,i->", np.asarray(self.support, dtype=float), self.probs)
        )

    def home_win_probability(self) -> float:
        """P(M > 0); a zero margin is not a home win."""
        return float(np.asarray(self.probs)[np.asarray(self.support) > 0].sum())

    def tie_mass(self) -> float:
        return float(np.asarray(self.probs)[np.asarray(self.support) == 0].sum())

    def interval(self, level: float = 0.9) -> tuple[int, int]:
        """Equal-tail interval (5th/95th percentile at level 0.9)."""
        return scoring.integer_equal_tail_interval(self.support, self.probs, level)


def crps_integer_support(pmf: MarginPmf, y: int) -> float:
    """`sum_k (F(k) - 1[y <= k])^2`, including any distance from y to the support."""
    return scoring.integer_crps(pmf.support, pmf.probs, y)


def gaussian_home_win_probability(mu, sigma):
    """P(M > 0) = Phi(mu / sigma) for a Gaussian margin forecast."""
    return win_probability(mu, sigma)


def gaussian_interval(mu, sigma, level: float = 0.9):
    """Equal-tail Gaussian interval (lower, upper)."""
    return scoring.equal_tail_interval(mu, sigma, level)


def score_rows(win_prob, home_win, lower, upper, margin) -> dict:
    """Mean log loss, Brier, recalibration, coverage and width on identical rows."""
    intercept, slope = scoring.recalibration(win_prob, home_win)
    cov = scoring.interval_coverage_width(lower, upper, margin)
    return {
        "log_loss": float(np.mean(scoring.log_loss(win_prob, home_win))),
        "brier": float(np.mean(scoring.brier(win_prob, home_win))),
        "recalibration_intercept": intercept,
        "recalibration_slope": slope,
        "coverage": cov["coverage"],
        "mean_width": cov["mean_width"],
        "n": cov["n"],
    }


# ------------------------------------------------------------ unit-bin PMFs
def _bin_masses(mu: float, sigma: float, k: np.ndarray) -> np.ndarray:
    """Gaussian mass on [k - 1/2, k + 1/2], using the lighter tail for accuracy."""
    lo = (k - 0.5 - mu) / sigma
    hi = (k + 0.5 - mu) / sigma
    return np.where(
        lo > 0,
        stats.norm.sf(lo) - stats.norm.sf(hi),
        stats.norm.cdf(hi) - stats.norm.cdf(lo),
    )


def _log_bin_masses(mu, sigma, k) -> np.ndarray:
    return np.log(np.maximum(_bin_masses(mu, sigma, k), 1e-300))


def _check_scale(mu: float, sigma: float) -> None:
    if not (np.isfinite(mu) and np.isfinite(sigma) and sigma > 0):
        raise ValueError("mu must be finite and sigma finite and > 0")


def _expand_until_converged(build, mu: float, half_width: int) -> MarginPmf:
    """Double the symmetric support until mean, WP and CRPS move < 1e-8."""
    y = int(round(mu))

    def summary(p: MarginPmf):
        return p.mean(), p.home_win_probability(), crps_integer_support(p, y)

    prev = build(half_width)
    for _ in range(_MAX_EXPANSIONS):
        half_width *= 2
        cur = build(half_width)
        if all(
            abs(a - b) < CONVERGENCE_TOL for a, b in zip(summary(prev), summary(cur))
        ):
            return cur
        prev = cur
    raise DistributionError("support expansion did not converge")


def _initial_half_width(mu: float, sigma: float, minimum: int = 0) -> int:
    return max(int(math.ceil(abs(mu) + 8 * sigma)) + 8, minimum)


def rounded_gaussian_builder(mu: float, sigma: float) -> Callable[[int], MarginPmf]:
    """`build(h)`: the unit-bin Gaussian PMF on the symmetric support -h..h."""
    _check_scale(mu, sigma)

    def build(h: int) -> MarginPmf:
        k = np.arange(-h, h + 1)
        p = _bin_masses(mu, sigma, k)
        return MarginPmf(k, p / p.sum())

    return build


def rounded_gaussian_pmf(mu: float, sigma: float) -> MarginPmf:
    """Unit-bin PMF: N(mu, sigma) integrated over k +/- 1/2, support expanded to converge."""
    return _expand_until_converged(
        rounded_gaussian_builder(mu, sigma), mu, _initial_half_width(mu, sigma)
    )


def scoring_convergence(
    build: Callable[[int], MarginPmf], frozen_pmf: MarginPmf, y: int
) -> dict:
    """Scoring-time check of a frozen forecast against a wider support.

    Rebuilds the PMF with `build` at double the frozen half-width (at least
    twice |y|, so an observation beyond the frozen support is covered) and
    reports how much the integer-support CRPS at `y` and the mass outside the
    frozen support differ. Diagnostic only: it never returns or alters a forecast.
    """
    lo, hi = int(frozen_pmf.support[0]), int(frozen_pmf.support[-1])
    if lo != -hi:
        raise ValueError("frozen support must be symmetric about zero")
    y = int(y)
    half = max(2 * hi, 2 * abs(y))
    expanded = build(half)
    crps_frozen = crps_integer_support(frozen_pmf, y)
    crps_expanded = crps_integer_support(expanded, y)
    outside = np.abs(np.asarray(expanded.support)) > hi
    return {
        "crps_frozen": crps_frozen,
        "crps_expanded": crps_expanded,
        "abs_crps_difference": abs(crps_frozen - crps_expanded),
        "tail_mass_outside_frozen_support": float(expanded.probs[outside].sum()),
        "frozen_half_width": hi,
        "expanded_half_width": half,
        "y_outside_frozen_support": abs(y) > hi,
    }


# ------------------------------------------------------------ arms A and B
def constant_sigma(outcome_variance: float) -> float:
    """Arm A scale: the square root of the earlier-season outcome variance."""
    if not (np.isfinite(outcome_variance) and outcome_variance > 0):
        raise ValueError("outcome_variance must be finite and > 0")
    return float(np.sqrt(outcome_variance))


@dataclass(frozen=True)
class ScaleModel:
    """F5-B scale: log sigma = b0 + b1/(1+g) + b2*log(1+|mu|/7), b1, b2 >= 0."""

    b0: float
    b1: float
    b2: float

    def sigma(self, mu, g):
        mu = np.asarray(mu, dtype=float)
        g = np.asarray(g, dtype=float)
        if (g < 0).any():
            raise ValueError("g must be >= 0")
        return np.exp(self.b0 + self.b1 / (1 + g) + self.b2 * np.log1p(np.abs(mu) / 7))


def fit_scale_model(mu, g, residual) -> ScaleModel:
    """Minimize Gaussian NLL of earlier out-of-fold residuals; slopes bounded at 0."""
    mu, g, r = (np.asarray(a, dtype=float) for a in (mu, g, residual))
    if not (mu.shape == g.shape == r.shape and r.ndim == 1 and r.size > 0):
        raise ValueError("mu, g and residual must be equal-length 1-D")
    if (g < 0).any() or not all(np.isfinite(a).all() for a in (mu, g, r)):
        raise ValueError("inputs must be finite and g >= 0")
    x = np.column_stack([np.ones_like(r), 1 / (1 + g), np.log1p(np.abs(mu) / 7)])
    r2 = r**2

    def nll(b):
        log_s = np.einsum("ij,j->i", x, b)
        return float(np.sum(log_s + r2 * np.exp(-2 * log_s) / 2)), np.einsum(
            "ij,i->j", x, 1 - r2 * np.exp(-2 * log_s)
        )

    start = np.array([0.5 * np.log(np.mean(r2)), 0.0, 0.0])
    res = minimize(
        nll,
        start,
        jac=True,
        method="L-BFGS-B",
        bounds=[(None, None), (0, None), (0, None)],
    )
    if not res.success:
        raise DistributionError(f"scale fit failed: {res.message}")
    return ScaleModel(*map(float, res.x))


def scale_cv(sigma) -> float:
    """sd / mean of pregame scale values over the scored rows."""
    sigma = np.asarray(sigma, dtype=float)
    return float(sigma.std() / sigma.mean())


def scale_control_discriminating(sigma_b, tau: float = TAU) -> bool:
    """False (non-discriminating control) when cv(sigma_B) < tau."""
    return scale_cv(sigma_b) >= tau


def scale_control_status(sigma_b, tau: float = TAU) -> str:
    """Classify the scale control for reporting; `tau` and the rule are unchanged.

    `constant` (cv == 0): every permutation leaves the scale unchanged, so the
    permuted-scale forecast is identical to the original. `non_discriminating`
    (0 < cv < tau): the permuted forecast differs, but the control is too weak
    to be told apart from D. `discriminating` (cv >= tau).
    """
    cv = scale_cv(sigma_b)
    if cv == 0.0:
        return "constant"
    return "discriminating" if cv >= tau else "non_discriminating"


# ------------------------------------------------------------ arm D
def regulation_labels(final_margin, ot_status) -> tuple[np.ndarray, np.ndarray]:
    """(labels, keep): verified OT games label 0; quarantined OT games are dropped."""
    final_margin = np.asarray(final_margin)
    status = np.asarray(ot_status)
    if final_margin.shape != status.shape or final_margin.ndim != 1:
        raise ValueError("final_margin and ot_status must be equal-length 1-D")
    if not np.isin(status, OT_STATUSES).all():
        raise ValueError(f"ot_status must be one of {OT_STATUSES}")
    if not np.array_equal(final_margin, np.round(final_margin)):
        raise ValueError("final_margin must be integer-valued")
    keep = status != "quarantined_ot"
    labels = np.where(status == "verified_ot", 0, final_margin)[keep].astype(int)
    return labels, keep


def ot_magnitude_distribution(final_margin, ot_status) -> tuple[np.ndarray, np.ndarray]:
    """Empirical |final margin| distribution of verified OT games. Raises if none."""
    final_margin = np.asarray(final_margin)
    status = np.asarray(ot_status)
    mags = np.abs(final_margin[status == "verified_ot"]).astype(int)
    if mags.size == 0:
        raise MissingOvertimeSampleError("no verified overtime games: D is blocked")
    if (mags == 0).any():
        raise ValueError("a verified OT game cannot end tied")
    values, counts = np.unique(mags, return_counts=True)
    return values, counts / counts.sum()


def fit_key_weights(mu, sigma, labels, key_magnitudes=KEY_MAGNITUDES_D) -> np.ndarray:
    """Log weights (one per magnitude, shared across signs) by regulation NLL + 0.5*sum(lw^2)."""
    mu, sigma = np.asarray(mu, dtype=float), np.asarray(sigma, dtype=float)
    labels = np.asarray(labels, dtype=int)
    if not (mu.shape == sigma.shape == labels.shape and labels.size > 0):
        raise ValueError("mu, sigma and labels must be equal-length 1-D")
    half = max(
        _initial_half_width(float(np.abs(mu).max()), float(sigma.max())),
        int(np.abs(labels).max()),
        max(key_magnitudes),
    )
    k = np.arange(-half, half + 1)
    log_bins = np.vstack([_log_bin_masses(m, s, k) for m, s in zip(mu, sigma)])
    cls = np.array([(np.abs(k) == m) for m in key_magnitudes], dtype=float)
    pos = labels + half
    rows = np.arange(len(labels))
    label_counts = cls[:, pos].sum(axis=1)

    def objective(lw):
        lp = log_bins + np.einsum("k,kc->c", lw, cls)
        lse = logsumexp(lp, axis=1)
        nll = -(lp[rows, pos] - lse).sum() + 0.5 * (lw**2).sum()
        # einsum, not `@`: BLAS matmul raises spurious floating-point flags on the
        # exact zeros in `cls`; the values agree with a scalar log-sum-exp loop.
        grad = (
            -label_counts + np.einsum("ij,kj->k", np.exp(lp - lse[:, None]), cls) + lw
        )
        return nll, grad

    res = minimize(
        objective, np.zeros(len(key_magnitudes)), jac=True, method="L-BFGS-B"
    )
    if not res.success:
        raise DistributionError(f"key-weight fit failed: {res.message}")
    return res.x


@dataclass(frozen=True, eq=False)
class DModel:
    """Fitted arm D parameters for one fold."""

    key_magnitudes: tuple[int, ...]
    log_weights: np.ndarray
    ot_magnitudes: np.ndarray
    ot_probs: np.ndarray


def fit_arm_d(
    mu, sigma, final_margin, ot_status, key_magnitudes=KEY_MAGNITUDES_D
) -> DModel:
    """Fit D (or D_plc / D_noKey via `key_magnitudes`) on earlier games.

    `sigma` is B's scale for those games. Quarantined OT games are excluded from
    both the regulation-label fit and the OT magnitude sample. A missing verified
    OT sample raises `MissingOvertimeSampleError`.
    """
    mags, probs = ot_magnitude_distribution(final_margin, ot_status)
    labels, keep = regulation_labels(final_margin, ot_status)
    mu, sigma = np.asarray(mu, dtype=float), np.asarray(sigma, dtype=float)
    lw = fit_key_weights(mu[keep], sigma[keep], labels, key_magnitudes)
    return DModel(tuple(key_magnitudes), lw, mags, probs)


def d_builder(model: DModel, mu: float, sigma: float) -> Callable[[int], MarginPmf]:
    """`build(h)`: arm D's PMF on the symmetric support -h..h."""
    _check_scale(mu, sigma)

    def build(h: int) -> MarginPmf:
        k = np.arange(-h, h + 1)
        lp = _log_bin_masses(mu, sigma, k)
        for m, lw in zip(model.key_magnitudes, model.log_weights):
            lp[np.abs(k) == m] += lw
        p = np.exp(lp - logsumexp(lp))
        zero = k == 0
        p0, p[zero] = p[zero].sum(), 0.0
        for m, q in zip(model.ot_magnitudes, model.ot_probs):
            p[k == m] += p0 * q / 2
            p[k == -m] += p0 * q / 2
        try:
            tilted = recenter_pmf(k, p / p.sum(), mu)
        except ValueError as exc:
            raise DistributionError(f"tilt failed: {exc}") from exc
        return MarginPmf(k, tilted)

    return build


def d_pmf(model: DModel, mu: float, sigma: float) -> MarginPmf:
    """Forecast PMF: key weights, OT transfer of the zero mass, tilt to E[M] = mu."""
    pmf = _expand_until_converged(
        d_builder(model, mu, sigma),
        mu,
        _initial_half_width(mu, sigma, int(model.ot_magnitudes.max()) + 1),
    )
    if pmf.tie_mass() != 0.0:
        raise DistributionError("tie mass is not zero")
    if abs(pmf.mean() - mu) > CONVERGENCE_TOL:
        raise DistributionError("PMF mean differs from mu")
    return pmf


# ------------------------------------------------------------ controls
def permute_shape_inputs(seasons, g, sigma, seed: int = SEED):
    """Within-season seeded joint permutation of (g, sigma); means stay with their games.

    Feeding the permuted scale to B or D at each game's own mean gives B_perm and
    D_perm (D's tilt re-centres every PMF to its mean). A constant scale is
    unchanged by the permutation, so D_perm then equals D exactly.
    """
    frame = pd.DataFrame(
        {"season": np.asarray(seasons), "g": np.asarray(g), "sigma": np.asarray(sigma)}
    )
    out = within_season_permutation(frame, ["g", "sigma"], seed)
    return out["g"].to_numpy(), out["sigma"].to_numpy()


# ------------------------------------------------------------ bootstrap and Holm
def bootstrap_pvalue(gain: float, replicates) -> float:
    """Two-sided add-one bootstrap p for a gain, null-centred: Z* = G* - G.

    p1 = (1 + #{Z* >= G}) / (B + 1) if G > 0 else 1; p = min(1, 2 * p1).
    """
    reps = np.asarray(replicates, dtype=float)
    if gain <= 0:
        return 1.0
    p1 = (1 + np.count_nonzero(reps - gain >= gain)) / (reps.size + 1)
    return float(min(1.0, 2 * p1))


def max_p(*pvalues: float) -> float:
    """Intersection-claim p-value: the maximum component p."""
    return float(max(pvalues))


def holm_adjust(pvalues: Mapping[str, float]) -> dict[str, float]:
    """Holm step-down adjusted p-values over the supplied family."""
    order = sorted(pvalues, key=lambda k: (pvalues[k], k))
    m, running, out = len(order), 0.0, {}
    for rank, key in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[key]))
        out[key] = running
    return out


def holm_sensitivity(p_a: float, p_b: float, p_d: float) -> dict[str, float]:
    """Holm over the three V5 claims {A, B, D}; reported, decides nothing."""
    return holm_adjust({"A": p_a, "B": p_b, "D": p_d})


# ------------------------------------------------------------ V5 gates
def v5_gates(
    *,
    crps_gain: float,
    crps_gain_lb: float,
    slope: float,
    coverage: float,
    margin_mae_ok: bool,
    total_mae_ok: bool,
) -> dict[str, bool]:
    """Registered V5 gates for one arm; `eligible` requires every gate."""
    gates = {
        "crps_gain": bool(crps_gain >= FLOOR_CRPS and crps_gain_lb > 0),
        "slope": bool(0.85 <= slope <= 1.15),
        "coverage": bool(0.87 <= coverage <= 0.93),
        "margin_mae": bool(margin_mae_ok),
        "total_mae": bool(total_mae_ok),
    }
    gates["eligible"] = all(gates.values())
    return gates


# ------------------------------------------------------------ advancement
HOLM_FAMILIES = ("fixed", "dropped")
LOWER_BOUND_KEYS = ("B>A", "B>B_perm", "D>A_unitbin", "D>B_unitbin", "D>D_plc")


@dataclass(frozen=True)
class ArmDecision:
    advances: bool
    reason: str


@dataclass(frozen=True)
class AdvancementDecision:
    arms: dict[str, ArmDecision]
    finalists: tuple[str, ...]
    holm_adjusted: dict[str, float]
    notes: tuple[str, ...]


def _reason(failed: list[str]) -> str:
    return "advances" if not failed else "fails: " + "; ".join(failed)


def decide(
    eligible: Mapping[str, bool],
    gains: Mapping[str, float],
    lower_bounds: Mapping[str, float],
    p_values: Mapping[str, float],
    holm_family: str = "fixed",
) -> AdvancementDecision:
    """Advancement table (Holm family fixed by owner decision P9, 2026-12-18).

    `eligible` and `gains` are keyed by A, B, D (gain = registered CRPS gain vs V5);
    `lower_bounds` by `LOWER_BOUND_KEYS` (95% block interval lower endpoints);
    `p_values` by B and D (D's is the max-p intersection). The p-value of an arm
    that is not V5-eligible still sits in the Holm family (`holm_family="fixed"`,
    the default): Holm always runs over {B, D} and eligibility is a separate
    conjunct. `holm_family="dropped"` is the earlier frozen rule, where an
    ineligible arm leaves the family; it is a reported-only sensitivity.
    Finalist pool: A enters on its own V5 gates; B and D enter only when
    eligibility, incremental bounds and Holm all pass (so with B failing and D
    passing the pool is {A, D} when A qualifies, else {D}); ranked by registered
    gain, ties A, B, D, E, at most two. The scale control D_perm never enters;
    E is deferred.
    """
    if holm_family not in HOLM_FAMILIES:
        raise ValueError(f"holm_family must be one of {HOLM_FAMILIES}")
    family = {
        a: p_values[a] for a in ("B", "D") if holm_family == "fixed" or eligible[a]
    }
    adjusted = holm_adjust(family)
    holm = {a: adjusted[a] < HOLM_ALPHA for a in adjusted}
    lb = {key: lower_bounds[key] > 0 for key in LOWER_BOUND_KEYS}

    failed_b = [
        text
        for ok, text in [
            (eligible["B"], "not V5-eligible"),
            (lb["B>A"], "LB(B>A) <= 0"),
            (lb["B>B_perm"], "LB(B>B_perm) <= 0"),
            (holm.get("B", False), "Holm guard"),
        ]
        if not ok
    ]
    failed_d = [
        text
        for ok, text in [
            (eligible["D"], "not V5-eligible"),
            (lb["D>A_unitbin"], "LB(D>A_unitbin) <= 0"),
            (lb["D>B_unitbin"], "LB(D>B_unitbin) <= 0"),
            (lb["D>D_plc"], "LB(D>D_plc) <= 0"),
            (holm.get("D", False), "Holm guard"),
        ]
        if not ok
    ]
    arms = {
        "A": ArmDecision(
            eligible["A"], _reason([] if eligible["A"] else ["not V5-eligible"])
        ),
        "B": ArmDecision(not failed_b, _reason(failed_b)),
        "D": ArmDecision(not failed_d, _reason(failed_d)),
        "E": ArmDecision(
            False, "deferred: no cutoff-valid joint draws or calibrated u_i"
        ),
    }
    notes = []
    if not lb["D>B_unitbin"]:
        notes.append(D_VS_B_UNRESOLVED)

    pool = [a for a in ("A", "B", "D") if arms[a].advances]
    finalists: list[str] = []
    while pool and len(finalists) < MAX_FINALISTS:
        top = max(gains[a] for a in pool)
        best = next(a for a in ARMS if a in pool and gains[a] >= top - TIE_TOLERANCE)
        finalists.append(best)
        pool.remove(best)
    return AdvancementDecision(arms, tuple(finalists), adjusted, tuple(notes))


# ------------------------------------------------------------ power
def power_clearance(effect: float, se: float, floor: float = FLOOR_CRPS) -> float:
    """P1 = Phi((E - max(1.96 SE, floor)) / SE) for the single-comparison V5 rule."""
    return float(stats.norm.cdf((effect - max(1.96 * se, floor)) / se))


def mde_from_se(se: float) -> float:
    """MDE = 2.8016 x paired block SE."""
    return float(Z_POWER * se)


def power_table(
    effects: Sequence[float] = (0.10, 0.19),
    ses: Sequence[float] = (0.029, 0.037, 0.046),
    floor: float = FLOOR_CRPS,
) -> list[dict]:
    """Single-comparison clearance probability and MDE per (effect, SE)."""
    return [
        {
            "effect": e,
            "se": s,
            "floor": floor,
            "mde": mde_from_se(s),
            "p_clear": power_clearance(e, s, floor),
        }
        for e in effects
        for s in ses
    ]


def project_pilot_se(
    se_pilot: float, n_pilot: int = 2264, n_target: int = 2998
) -> float:
    """Project a pilot block SE to the target n by sqrt(n_pilot / n_target)."""
    return float(se_pilot * np.sqrt(n_pilot / n_target))


PILOT_SE_RATIOS = {"crps": 0.639, "log_loss": 0.040, "brier": 0.0172}


def blend_vs_v5_proxy_ses(margin_mae_se: float) -> dict[str, float]:
    """Block-SE proxies: Phase D's margin-MAE SE (already at n=2,998) x pilot ratios."""
    return {name: ratio * margin_mae_se for name, ratio in PILOT_SE_RATIOS.items()}


def _expected_gaussian_crps(sigma: float, truth_sd: float, df: float, n: int) -> float:
    """E over a zero-mean scaled-t(df) error (df=inf: Gaussian) of the CRPS of N(0, sigma^2).

    Truth is rescaled to standard deviation `truth_sd`; the expectation uses
    midpoint quantiles, so it is deterministic.
    """
    u = (np.arange(n) + 0.5) / n
    if np.isinf(df):
        e = stats.norm.ppf(u) * truth_sd
    else:
        e = stats.t.ppf(u, df) * truth_sd * np.sqrt((df - 2) / df)
    return float(gaussian_crps(0.0, sigma, e).mean())


def expected_crps_gain_sensitivity(
    *,
    rmse_v5: float,
    sigma_v5: float,
    rmse_a: float,
    sigma_a: float,
    dfs: Mapping[str, float] | None = None,
    n: int = 200_000,
) -> dict[str, float]:
    """Expected CRPS gain of A over V5 when forecast errors follow a given tail shape.

    Assumptions: each arm's signed error is zero-mean with the stated RMSE and a
    Gaussian, t8 or t5 shape; V5 and A forecasts are Gaussian with the stated
    scales; the gain is E[CRPS(V5)] - E[CRPS(A)]. MAE and sigma alone do not
    identify the gain, so this is a sensitivity analysis on assumed inputs.
    """
    dfs = {"gaussian": np.inf, "t8": 8.0, "t5": 5.0} if dfs is None else dfs
    return {
        name: _expected_gaussian_crps(sigma_v5, rmse_v5, df, n)
        - _expected_gaussian_crps(sigma_a, rmse_a, df, n)
        for name, df in dfs.items()
    }


# ------------------------------------------------------------ convention offset
def convention_offset_study(
    mus: Sequence[float] = (0.0, 3.0, 10.0, 21.0),
    sigmas: Sequence[float] = (12.0, 15.0, 18.0, 21.0),
) -> dict:
    """Outcome-free offset between analytic and integer-support CRPS.

    For each (mu, sigma) the truth is the rounded Gaussian itself (exact
    expectations; no sampling, so the result is deterministic). Reports the
    expected analytic CRPS, the expected integer-support CRPS (sum_k F(1-F)) and
    their difference, plus the continuous-truth value sigma/sqrt(pi).
    """
    grid = []
    for mu in mus:
        for sigma in sigmas:
            pmf = rounded_gaussian_pmf(mu, sigma)
            cdf = np.cumsum(pmf.probs)[:-1]
            integer = float((cdf * (1 - cdf)).sum())
            analytic = float(pmf.probs @ gaussian_crps(mu, sigma, pmf.support))
            grid.append(
                {
                    "mu": mu,
                    "sigma": sigma,
                    "analytic": analytic,
                    "integer_support": integer,
                    "offset": analytic - integer,
                    "continuous_truth": sigma / np.sqrt(np.pi),
                }
            )
    offsets = np.array([row["offset"] for row in grid])
    return {
        "grid": grid,
        "mean_offset": float(offsets.mean()),
        "max_abs_offset": float(np.abs(offsets).max()),
    }


# ------------------------------------------------------------ advancement simulation
STAT_NAMES = (
    "B>V5",
    "B>A",
    "B>B_perm",
    "D>V5",
    "D>A_unitbin",
    "D>B_unitbin",
    "D>D_plc",
)
_Z_CRIT = 1.96


def _correlation(rho_in: float, rho_btw: float) -> tuple[np.ndarray, bool]:
    """Block correlation (B stats 0-2, D stats 3-6); nearest PSD if needed."""
    arm = np.array([0, 0, 0, 1, 1, 1, 1])
    corr = np.where(arm[:, None] == arm[None, :], rho_in, rho_btw)
    np.fill_diagonal(corr, 1.0)
    w, v = np.linalg.eigh(corr)
    if w.min() >= 0:
        return corr, False
    fixed = (v * np.clip(w, 1e-8, None)) @ v.T
    d = np.sqrt(np.diag(fixed))
    return fixed / np.outer(d, d), True


def _z_pvalue(z):
    return np.where(z > 0, np.minimum(1.0, 2 * stats.norm.sf(z)), 1.0)


def _advancement_flags(
    z: np.ndarray, se: np.ndarray, holm_family: str = "fixed"
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized B and D advancement from Z-statistics (draws, 7) under the full rule."""
    if holm_family not in HOLM_FAMILIES:
        raise ValueError(f"holm_family must be one of {HOLM_FAMILIES}")
    sig = z > _Z_CRIT
    s_b = sig[:, 0] & (z[:, 0] * se[0] >= FLOOR_CRPS)
    s_d = sig[:, 3] & (z[:, 3] * se[3] >= FLOOR_CRPS)
    p_b = _z_pvalue(z[:, 1])
    p_d = _z_pvalue(np.minimum(z[:, 4], z[:, 5]))
    both = (s_b & s_d) if holm_family == "dropped" else np.ones_like(s_b)
    lo, hi = np.minimum(p_b, p_d), np.maximum(p_b, p_d)
    adj_lo = np.minimum(1.0, 2 * lo)
    adj_hi = np.minimum(1.0, np.maximum(adj_lo, hi))
    b_first = p_b <= p_d
    adj_b = np.where(both, np.where(b_first, adj_lo, adj_hi), p_b)
    adj_d = np.where(both, np.where(b_first, adj_hi, adj_lo), p_d)
    adv_b = s_b & sig[:, 1] & sig[:, 2] & (adj_b < HOLM_ALPHA)
    adv_d = s_d & sig[:, 4] & sig[:, 5] & sig[:, 6] & (adj_d < HOLM_ALPHA)
    return adv_b, adv_d


def advancement_simulation(
    scenarios: Mapping[str, Mapping[str, tuple[float, float]]],
    draws: int = 20_000,
    seed: int = SEED,
    rho_in: Sequence[float] = (0.3, 0.6, 0.9),
    rho_btw: Sequence[float] = (0, 0.3, 0.6),
) -> list[dict]:
    """Sensitivity of B and D advancement to assumed effects, SEs and correlations.

    Each scenario maps every name in `STAT_NAMES` to an assumed (effect, SE) pair.
    Z-statistics are multivariate normal with means effect/SE, correlation
    `rho_in` within an arm's statistics and `rho_btw` across arms (projected to
    the nearest PSD correlation when the pair is infeasible; flagged per row).
    A Z maps to a normal-approximation bootstrap p (two-sided, 2 * one-sided) and
    to a lower-bound test (Z > 1.96). This is a sensitivity analysis on assumed
    inputs, not a power measurement: joint power with real score differences is
    unknown.
    """
    rng = np.random.default_rng(seed)
    rows = []
    for name, effects in scenarios.items():
        eff = np.array([effects[s][0] for s in STAT_NAMES], dtype=float)
        se = np.array([effects[s][1] for s in STAT_NAMES], dtype=float)
        for r_in in rho_in:
            for r_btw in rho_btw:
                corr, adjusted = _correlation(r_in, r_btw)
                chol = np.linalg.cholesky(corr + 1e-12 * np.eye(len(STAT_NAMES)))
                noise = rng.standard_normal((draws, len(STAT_NAMES)))
                with np.errstate(all="ignore"):  # spurious BLAS flags on some builds
                    z = eff / se + noise @ chol.T
                adv_b, adv_d = _advancement_flags(z, se)
                drop_b, drop_d = _advancement_flags(z, se, "dropped")
                rows.append(
                    {
                        "scenario": name,
                        "rho_in": r_in,
                        "rho_btw": r_btw,
                        "psd_adjusted": adjusted,
                        "p_B": float(adv_b.mean()),
                        "p_D": float(adv_d.mean()),
                        "p_any": float((adv_b | adv_d).mean()),
                        "p_both": float((adv_b & adv_d).mean()),
                        "p_B_dropped": float(drop_b.mean()),
                        "p_D_dropped": float(drop_d.mean()),
                        "p_any_dropped": float((drop_b | drop_d).mean()),
                        "p_both_dropped": float((drop_b & drop_d).mean()),
                    }
                )
    return rows


def null_fwer_comparison(
    draws: int = 20_000,
    seed: int = SEED,
    rho_in: Sequence[float] = (0.3, 0.6, 0.9),
    rho_btw: Sequence[float] = (0, 0.3, 0.6),
    eligibility_z: float = 2.5,
    se: float = 0.03,
) -> list[dict]:
    """Family-wise false advancement under true incremental nulls: fixed vs dropped Holm.

    Both arms' incremental statistics (B>A, B>B_perm, D>A_unitbin, D>B_unitbin,
    D>D_plc) have mean zero, so any advancement is a false claim. The V5
    eligibility statistics (B>V5, D>V5) have mean `eligibility_z` and are
    correlated with the incremental ones through the same block correlation
    (`rho_in` within an arm, `rho_btw` across arms), so eligibility varies
    draw by draw. Returns one row per correlation cell with the probability
    that at least one arm advances under each Holm family rule.
    """
    rng = np.random.default_rng(seed)
    se_vec = np.full(len(STAT_NAMES), se)
    mean = np.zeros(len(STAT_NAMES))
    mean[[STAT_NAMES.index("B>V5"), STAT_NAMES.index("D>V5")]] = eligibility_z
    rows = []
    for r_in in rho_in:
        for r_btw in rho_btw:
            corr, adjusted = _correlation(r_in, r_btw)
            chol = np.linalg.cholesky(corr + 1e-12 * np.eye(len(STAT_NAMES)))
            noise = rng.standard_normal((draws, len(STAT_NAMES)))
            with np.errstate(all="ignore"):  # spurious BLAS flags on some builds
                z = mean + noise @ chol.T
            fixed = np.logical_or(*_advancement_flags(z, se_vec, "fixed"))
            dropped = np.logical_or(*_advancement_flags(z, se_vec, "dropped"))
            rows.append(
                {
                    "rho_in": r_in,
                    "rho_btw": r_btw,
                    "psd_adjusted": adjusted,
                    "fwer_fixed": float(fixed.mean()),
                    "fwer_dropped": float(dropped.mean()),
                }
            )
    return rows


# ------------------------------------------------------------ guard
def assert_no_candidate_metric_keys(obj, path: str = "$") -> None:
    """Raise if any (nested) key names a candidate evaluation metric."""
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            lowered = str(key).lower()
            if any(token in lowered for token in _FORBIDDEN_KEY_TOKENS):
                raise ValueError(f"forbidden candidate-metric key {key!r} at {path}")
            assert_no_candidate_metric_keys(value, f"{path}.{key}")
    elif isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            assert_no_candidate_metric_keys(value, f"{path}[{i}]")
