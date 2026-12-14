"""Write reference.json: SPA and MCS p-values from the `arch` package.

Run from the repository root (arch is deliberately not a project dependency):

    uv run --with arch==8.0.0 python tests/ratings_lab/fixtures/multiple_comparisons/generate_reference.py

Each observation is its own block (circular bootstrap with block_size=1, which is
the iid bootstrap). arch 8.0.0 compares unstudentized mean gains in the SPA, so
every SPA case has either one candidate or candidates whose gains are reorderings
of one noise vector (equal variance). Studentizing then rescales the statistic and
every replicate by the same factor and the p-values are comparable. arch 9.x is
not used: it re-studentizes inside each replicate, which is a different test.
"""

import json
from pathlib import Path

import arch
import numpy as np
from arch.bootstrap import MCS, SPA

ARCH_VERSION = "8.0.0"
REPS = 40_000
SEED = 20261213
DATA_SEED = 5
N = 120
ALPHA = 0.10
# Four Monte Carlo standard errors of the difference between two independent
# bootstrap p-values at p = 0.5: 4 * sqrt(2 * 0.25 / 40000) = 0.01414.
TOLERANCE = 0.015
BOOTSTRAP = {"bootstrap": "circular", "block_size": 1, "reps": REPS, "seed": SEED}


def _spa_case(rng, benchmark, noise, gain_means):
    candidates = {}
    for i, gain in enumerate(gain_means):
        shuffled = noise if i == 0 else rng.permutation(noise)
        candidates[f"arm{i}"] = np.round(benchmark - (gain + shuffled), 4)
    test = SPA(
        benchmark,
        np.column_stack(list(candidates.values())),
        studentize=True,
        nested=True,
        **BOOTSTRAP,
    )
    test.compute()
    return {
        "benchmark": benchmark.tolist(),
        "candidates": {k: v.tolist() for k, v in candidates.items()},
        "pvalues": {k: float(v) for k, v in test.pvalues.items()},
    }


def _mcs_case(rng, benchmark):
    offsets = {"a": 0.0, "b": 0.1, "c": 0.25, "d": 0.9}
    spreads = {"a": 0.3, "b": 0.8, "c": 1.5, "d": 1.0}
    losses = {
        name: np.round(
            benchmark + offsets[name] + spreads[name] * rng.normal(size=N), 4
        )
        for name in offsets
    }
    test = MCS(
        np.column_stack(list(losses.values())),
        size=ALPHA,
        method="max",
        **BOOTSTRAP,
    )
    test.compute()
    names = list(losses)
    return {
        "losses": {k: v.tolist() for k, v in losses.items()},
        "included": [names[i] for i in test.included],
        "pvalues": {names[int(i)]: float(p) for i, p in test.pvalues["Pvalue"].items()},
    }


def main():
    if arch.__version__ != ARCH_VERSION:
        raise SystemExit(f"expected arch {ARCH_VERSION}, found {arch.__version__}")
    rng = np.random.default_rng(DATA_SEED)
    benchmark = np.round(10 + 2 * rng.normal(size=N), 4)
    noise = rng.normal(size=N)
    noise -= noise.mean()
    reference = {
        "arch_version": ARCH_VERSION,
        "numpy_version": np.__version__,
        "bootstrap": BOOTSTRAP,
        "spa_settings": {"studentize": True, "nested": True},
        "mcs_settings": {"method": "max", "size": ALPHA},
        "data_seed": DATA_SEED,
        "observations": N,
        "tolerance": TOLERANCE,
        "spa": {
            "one_candidate": _spa_case(rng, benchmark, noise, [0.12]),
            # One arm ahead, one slightly behind (recentred by the consistent
            # rule) and one far behind (not recentred).
            "three_candidates": _spa_case(rng, benchmark, noise, [0.15, -0.1, -0.8]),
        },
        "mcs": _mcs_case(rng, benchmark),
    }
    path = Path(__file__).with_name("reference.json")
    path.write_text(json.dumps(reference, indent=1) + "\n")


if __name__ == "__main__":
    main()
