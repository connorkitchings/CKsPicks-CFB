"""Hansen's SPA test and the model confidence set on the block bootstrap.

Inputs are per-game losses (lower is better) with one block label per game and the
`BlockIndex` built on those labels. Replicate means are the whole-block,
game-weighted means of `scoring.block_bootstrap`, and every standard error is the
standard deviation (ddof 0) of those replicates.

Zero variance: a difference whose replicate standard deviation is within 1e-10 of
zero (relative to the largest absolute loss, at least 1) is constant. Its t is 0
when its mean is also zero and +/-inf otherwise, and it adds 0 to the bootstrap
maximum. Canonical JSON has no infinity, so an infinite statistic or t is
returned as the string "inf" or "-inf".

A p-value is the share of bootstrap maxima greater than or equal to the observed
statistic, so identical losses give p = 1 and an infinite statistic gives p = 0.
"""

from __future__ import annotations

import numpy as np

from cks_picks_cfb.ratings_lab.scoring import BlockIndex, block_bootstrap

_ZERO_TOL = 1e-10
# The SPA recentering threshold needs log(log(n)) > 0.
_MIN_BLOCKS = 3


def _check(losses: dict, blocks) -> tuple[dict[str, np.ndarray], float]:
    """Validated loss arrays and the absolute tolerance for "zero"."""
    blocks = np.asarray(blocks)
    if blocks.ndim != 1 or len(np.unique(blocks)) < _MIN_BLOCKS:
        raise ValueError(f"blocks must be 1-D with at least {_MIN_BLOCKS} labels")
    out = {name: np.asarray(x, dtype=float) for name, x in losses.items()}
    for name, x in out.items():
        if x.shape != blocks.shape:
            raise ValueError(f"loss {name!r}: expected one value per game")
        if not np.isfinite(x).all():
            raise ValueError(f"loss {name!r}: non-finite value")
    return out, _ZERO_TOL * max(1.0, *(float(np.abs(x).max()) for x in out.values()))


def _studentize(mean, replicates, tol) -> tuple[np.ndarray, np.ndarray]:
    """Per-arm t and standard error; the standard error is inf where constant.

    `mean` has one value per arm and `replicates` is (arms, replicates). Dividing
    a bootstrap deviation by an infinite standard error gives the 0 it must add.
    """
    se = replicates.std(axis=1)
    constant = se <= tol
    t = np.where(np.abs(mean) <= tol, 0.0, np.copysign(np.inf, mean))
    t[~constant] = mean[~constant] / se[~constant]
    se[constant] = np.inf
    return t, se


def _json_float(x) -> float | str:
    x = float(x)
    return x if np.isfinite(x) else str(x)


def spa(
    benchmark_loss, candidate_losses: dict, blocks, index: BlockIndex
) -> dict[str, object]:
    """Hansen (2005) test of superior predictive ability, studentized max statistic.

    Null: no candidate beats the benchmark. The gain of arm k is
    benchmark_loss - candidate_loss, and the statistic is max(0, max_k t_k).

    The consistent p-value recenters arm k on its mean gain unless
    t_k < -sqrt(2 log log n), where n is the number of blocks: blocks are the
    units the bootstrap resamples, so they, not games, are its observations. The
    lower p-value recenters only arms with a positive mean gain and the upper
    p-value recenters every arm.
    """
    if not candidate_losses:
        raise ValueError("spa: no candidate arms")
    if "benchmark" in candidate_losses:
        raise ValueError("spa: 'benchmark' is a reserved arm name")
    losses, tol = _check(
        {"benchmark": benchmark_loss, **candidate_losses}, np.asarray(blocks)
    )
    benchmark = losses.pop("benchmark")
    gains = [benchmark - x for x in losses.values()]
    mean = np.array([g.mean() for g in gains])
    reps = np.stack([block_bootstrap(g, blocks, index)["replicates"] for g in gains])
    t, se = _studentize(mean, reps, tol)
    statistic = max(0.0, float(t.max()))

    threshold = np.sqrt(2 * np.log(np.log(len(index.blocks))))
    centers = {
        "consistent": np.where(t >= -threshold, mean, 0.0),
        "lower": np.maximum(mean, 0.0),
        "upper": mean,
    }
    result: dict[str, object] = {"statistic": _json_float(statistic)}
    for name, center in centers.items():
        maxima = np.maximum(((reps - center[:, None]) / se[:, None]).max(axis=0), 0.0)
        result[f"pvalue_{name}"] = float((maxima >= statistic).mean())
    result["arms"] = {
        name: {"mean_gain": float(mean[i]), "t": _json_float(t[i])}
        for i, name in enumerate(losses)
    }
    return result


def mcs(
    losses: dict, blocks, index: BlockIndex, alpha: float = 0.10
) -> dict[str, object]:
    """Model confidence set of Hansen, Lunde and Nason (2011), Tmax statistic.

    Each step studentizes every remaining arm's mean loss minus the set average,
    tests the largest, and removes that arm (the first in input order on a tie).
    An arm's MCS p-value is the running maximum of the step p-values, and 1 for
    the last arm. `included` holds the arms with p >= alpha in input order;
    `eliminated` holds the others in the order they were removed.
    """
    if len(losses) < 2:
        raise ValueError("mcs: at least two arms are required")
    if not 0 < alpha < 1:
        raise ValueError("mcs: alpha must be in (0, 1)")
    losses, tol = _check(losses, blocks)
    names = list(losses)
    mean = np.array([x.mean() for x in losses.values()])
    reps = np.stack(
        [block_bootstrap(x, blocks, index)["replicates"] for x in losses.values()]
    )

    remaining = list(range(len(names)))
    order: list[tuple[str, float]] = []
    running = 0.0
    while len(remaining) > 1:
        d = mean[remaining] - mean[remaining].mean()
        d_reps = reps[remaining] - reps[remaining].mean(axis=0)
        t, se = _studentize(d, d_reps, tol)
        maxima = ((d_reps - d[:, None]) / se[:, None]).max(axis=0)
        worst = int(np.argmax(t))
        # t.max() is 0 when every remaining arm is identical, so p is 1.
        running = max(running, float((maxima >= t[worst]).mean()))
        order.append((names[remaining.pop(worst)], running))
    order.append((names[remaining[0]], 1.0))

    pvalues = dict(order)
    return {
        "included": [n for n in names if pvalues[n] >= alpha],
        "eliminated": [{"arm": n, "pvalue": p} for n, p in order if p < alpha],
        "pvalues": {n: pvalues[n] for n in names},
    }
