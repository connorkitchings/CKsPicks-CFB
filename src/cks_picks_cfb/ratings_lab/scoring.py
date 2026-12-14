"""Shared scoring, bootstrap and uncertainty math for the V6 research families.

Pure NumPy/SciPy functions over arrays; no I/O. Callers guard the data boundary
(no 2020/2026 seasons). Sign convention: margins are home minus away.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse, stats
from scipy.optimize import brentq, minimize
from scipy.special import logsumexp

DEFAULT_SEED = 20260928
DEFAULT_CLIP = (0.001, 0.999)
Z_POWER = 1.96 + 0.8416  # two-sided 5% test at 80% power
Z_95 = 1.96


# ------------------------------------------------------------ point scores
def _finite(name: str, *arrays) -> tuple[np.ndarray, ...]:
    out = tuple(np.asarray(a, dtype=float) for a in arrays)
    if any(not np.isfinite(a).all() for a in out):
        raise ValueError(f"{name}: non-finite input")
    return out


def gaussian_crps(mu, sigma, y):
    """Closed-form CRPS of N(mu, sigma^2) at y."""
    mu, sigma, y = _finite("gaussian_crps", mu, sigma, y)
    if (sigma <= 0).any():
        raise ValueError("gaussian_crps: sigma must be > 0")
    z = (y - mu) / sigma
    return sigma * (
        z * (2 * stats.norm.cdf(z) - 1) + 2 * stats.norm.pdf(z) - 1 / np.sqrt(np.pi)
    )


def integer_crps(support, pmf, y) -> float:
    """CRPS of a pmf on a contiguous integer support at integer y.

    Sums (F(k) - 1[y <= k])^2 over unit thresholds k = min..max-1, plus the
    distance from y to the nearest support edge when y lies outside the support.
    """
    support = np.asarray(support)
    pmf = np.asarray(pmf, dtype=float)
    if support.ndim != 1 or support.size == 0 or support.shape != pmf.shape:
        raise ValueError("integer_crps: support and pmf must be equal-length 1-D")
    if not np.array_equal(support, np.round(support)) or (np.diff(support) != 1).any():
        raise ValueError("integer_crps: support must be consecutive integers")
    if float(y) != round(float(y)):
        raise ValueError("integer_crps: y must be an integer")
    if not np.isfinite(pmf).all() or (pmf < 0).any() or abs(pmf.sum() - 1) > 1e-9:
        raise ValueError("integer_crps: pmf must be non-negative and sum to 1")
    lo, hi = support[0], support[-1]
    cdf = np.cumsum(pmf)[:-1]
    hit = (y <= support[:-1]).astype(float)
    total = float(((cdf - hit) ** 2).sum())
    if y < lo:
        total += float(lo - y)
    elif y > hi:
        total += float(y - hi)
    return total


def win_probability(mu, sigma):
    """P(home wins) = Phi(mu / sigma) for margin mu (home minus away)."""
    mu, sigma = _finite("win_probability", mu, sigma)
    if (sigma <= 0).any():
        raise ValueError("win_probability: sigma must be > 0")
    return stats.norm.cdf(mu / sigma)


def _bounds(clip) -> tuple[float, float]:
    if np.isscalar(clip):
        return float(clip), 1.0 - float(clip)
    lo, hi = clip
    return float(lo), float(hi)


def log_loss(p, y, clip=DEFAULT_CLIP):
    """Per-game log loss with p clipped to [lo, hi]; scalar clip means [eps, 1-eps]."""
    lo, hi = _bounds(clip)
    p = np.clip(np.asarray(p, dtype=float), lo, hi)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def brier(p, y):
    """Per-game Brier score on unclipped p."""
    return (np.asarray(p, dtype=float) - y) ** 2


def recalibration(p, y, clip=DEFAULT_CLIP) -> tuple[float, float]:
    """Logistic fit of y on logit(p) by maximum likelihood; returns (intercept, slope)."""
    lo, hi = _bounds(clip)
    pc = np.clip(np.asarray(p, dtype=float), lo, hi)
    x = np.log(pc / (1 - pc))
    y = np.asarray(y, dtype=float)

    def nll(w):
        return log_loss(stats.logistic.cdf(w[0] + w[1] * x), y, clip).sum()

    res = minimize(nll, [0.0, 1.0], method="BFGS")
    return float(res.x[0]), float(res.x[1])


# ------------------------------------------------------------ intervals
def equal_tail_interval(mu, sigma, level: float = 0.9):
    """Gaussian equal-tail interval (lower, upper)."""
    mu, sigma = _finite("equal_tail_interval", mu, sigma)
    if (sigma <= 0).any():
        raise ValueError("equal_tail_interval: sigma must be > 0")
    z = stats.norm.ppf(0.5 + level / 2)
    return mu - z * sigma, mu + z * sigma


def integer_equal_tail_interval(support, pmf, level: float = 0.9) -> tuple[int, int]:
    """Smallest integers with F(lower) >= (1-level)/2 and F(upper) >= (1+level)/2."""
    support = np.asarray(support)
    cdf = np.cumsum(np.asarray(pmf, dtype=float))
    tail = (1 - level) / 2
    last = len(cdf) - 1
    lower = support[min(np.searchsorted(cdf, tail - 1e-12, side="left"), last)]
    upper = support[min(np.searchsorted(cdf, 1 - tail - 1e-12, side="left"), last)]
    return int(lower), int(upper)


def interval_coverage_width(lower, upper, y, level: float = 0.9) -> dict:
    """Empirical coverage (inclusive bounds) and mean width of intervals."""
    lower, upper, y = _finite("interval_coverage_width", lower, upper, y)
    return {
        "level": level,
        "n": int(y.size),
        "coverage": float(((y >= lower) & (y <= upper)).mean()),
        "mean_width": float((upper - lower).mean()),
    }


# ------------------------------------------------------------ bootstrap
@dataclass(frozen=True)
class BlockIndex:
    """Replicate block picks, shared by every arm and metric of one family."""

    blocks: np.ndarray  # unique sorted block labels
    matrix: np.ndarray  # (replicates, k) integer picks


def block_index_matrix(
    blocks, replicates: int = 2000, seed: int = DEFAULT_SEED, rng=None
) -> BlockIndex:
    """One `rng.integers(0, k, k)` call per replicate, in order."""
    uniq = np.unique(np.asarray(blocks))
    rng = np.random.default_rng(seed) if rng is None else rng
    k = len(uniq)
    matrix = np.empty((replicates, k), dtype=np.int64)
    for b in range(replicates):
        matrix[b] = rng.integers(0, k, k)
    return BlockIndex(blocks=uniq, matrix=matrix)


def block_bootstrap(diff, blocks, index: BlockIndex) -> dict:
    """Whole-block, game-weighted replicate means; SE uses ddof 0."""
    diff = np.asarray(diff, dtype=float)
    uniq, inv = np.unique(np.asarray(blocks), return_inverse=True)
    if not np.array_equal(uniq, index.blocks):
        raise ValueError("block_bootstrap: blocks differ from the index matrix blocks")
    sums = np.bincount(inv, weights=diff)
    counts = np.bincount(inv).astype(float)
    pick = index.matrix
    boots = sums[pick].sum(axis=1) / counts[pick].sum(axis=1)
    return {
        "replicates": boots,
        "se": float(boots.std()),
        "ci95": [float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))],
    }


def mde(block_se, n_observed, n_target=None, z: float = Z_POWER) -> float:
    """Minimum detectable effect, projected from n_observed to n_target games."""
    n_target = n_observed if n_target is None else n_target
    return float(z * block_se * np.sqrt(n_observed / n_target))


def dyadic_team_se(diff, team_home, team_away) -> dict:
    """Dyadic-robust SE of the mean, clustering games that share any team.

    S[g, h] = 1 when games g and h share at least one team (including g = h);
    V = e' S e / n^2. A rematch pair is counted once, so S is clamped to 0/1.
    """
    diff = np.asarray(diff, dtype=float)
    n = len(diff)
    _, codes = np.unique(
        np.concatenate([np.asarray(team_home), np.asarray(team_away)]),
        return_inverse=True,
    )
    rows = np.concatenate([np.arange(n), np.arange(n)])
    inc = sparse.csr_matrix((np.ones(2 * n), (rows, codes)), shape=(n, codes.max() + 1))
    share = (inc @ inc.T).tocsr()
    share.data[:] = 1.0
    e = diff - diff.mean()
    v = float(e @ (share @ e)) / n**2
    floor = float((e**2).sum()) / n**2
    if not np.isfinite(v) or v < 0:
        raise ValueError(f"dyadic_team_se: invalid variance {v}")
    # With no shared teams v equals the floor in exact arithmetic; the relative
    # tolerance keeps summation-order round-off from setting the flag.
    floored = v < floor * (1.0 - 1e-9)
    se = float(np.sqrt(floor if floored else v))
    mean = float(diff.mean())
    return {
        "se": se,
        "ci95": [mean - Z_95 * se, mean + Z_95 * se],
        "floored": bool(floored),
    }


def paired_summary(
    diff, blocks, index: BlockIndex, team_home, team_away, n_target=None
) -> dict:
    diff = np.asarray(diff, dtype=float)
    n = len(diff)
    mean = float(diff.mean())
    sd = float(diff.std(ddof=1))
    game_se = sd / np.sqrt(n)
    boot = block_bootstrap(diff, blocks, index)
    dyadic = dyadic_team_se(diff, team_home, team_away)
    return {
        "n": n,
        "mean_diff": mean,
        "per_game_sd": sd,
        "game_level_se": game_se,
        "season_week_block_se": boot["se"],
        "block_ci95": boot["ci95"],
        "design_effect_se_ratio": boot["se"] / game_se if game_se > 0 else float("nan"),
        "game_level_ci95": [mean - Z_95 * game_se, mean + Z_95 * game_se],
        "dyadic_team_se": dyadic["se"],
        "dyadic_team_ci95": dyadic["ci95"],
        "dyadic_floored": dyadic["floored"],
        "mde_observed": mde(boot["se"], n),
        "mde_projected": mde(boot["se"], n, n_target),
        "n_target": n if n_target is None else n_target,
    }


# ------------------------------------------------------------ permutation
def within_season_permutation(frame: pd.DataFrame, columns, seed: int) -> pd.DataFrame:
    """Permute the named columns jointly across games within each season.

    Other columns (e.g. frozen means) are untouched, so each column keeps its
    per-season multiset of values.
    """
    columns = list(columns)
    rng = np.random.default_rng(seed)
    out = frame.copy()
    seasons = frame["season"].to_numpy()
    for season in np.unique(seasons):
        pos = np.flatnonzero(seasons == season)
        perm = rng.permutation(len(pos))
        for col in columns:
            out.iloc[pos, out.columns.get_loc(col)] = frame[col].to_numpy()[pos][perm]
    return out


def recenter_pmf(support, pmf, mean: float) -> np.ndarray:
    """Exponentially tilt a pmf so its mean equals `mean` (agreement within 1e-8)."""
    support = np.asarray(support, dtype=float)
    pmf = np.asarray(pmf, dtype=float)
    keep = pmf > 0
    s, logp = support[keep], np.log(pmf[keep])
    if not s.min() < mean < s.max():
        raise ValueError("recenter_pmf: target mean outside the pmf's support")

    def tilted(theta):
        w = logp + theta * s
        return np.exp(w - logsumexp(w))

    def gap(theta):
        return float(tilted(theta) @ s) - mean

    span = 1.0
    while gap(-span) > 0 or gap(span) < 0:
        span *= 2
        if span > 1e6:
            raise ValueError("recenter_pmf: could not bracket the tilt")
    theta = brentq(gap, -span, span, xtol=1e-14, rtol=1e-14)
    out = np.zeros(len(support))
    out[keep] = tilted(theta)
    return out
