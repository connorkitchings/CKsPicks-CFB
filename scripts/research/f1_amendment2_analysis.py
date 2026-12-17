"""Non-scoring evidence for the draft F1 Amendment 2.

Contract: docs/plans/2026-12-15/f1-rating-solver.md. Changes no candidate definition
and no retention rule, registers no look and fits no candidate to a real outcome.

    uv run python -m scripts.research.f1_amendment2_analysis [--dry-run [--out DIR]]

Parts: (A) F1-B tier learning without the 2015 warm-up, (B) joint Retain and
eligibility power under three secondary-protection policies (A, B and B+), (C) how
many control assignments actually change, (D) whether numpy's matmul warnings are
spurious, (E) how much the FCS composite prior weighs, (F) how much the P-C shuffle
moves. E and F read inputs only.
"""

from __future__ import annotations

import argparse
import ast
import json
import linecache
import multiprocessing
import os
import platform
import subprocess
import sys
import tempfile
import time
import warnings
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import product
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm
from sklearn.linear_model import Ridge

from cks_picks_cfb.forecast import heads
from cks_picks_cfb.ratings_lab import evaluation, ledger
from cks_picks_cfb.ratings_lab import joint_solver as js
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, canonical_json
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    Z_95,
    block_bootstrap,
    block_index_matrix,
)
from scripts.research import f1_rating_solver as runner
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as ridge

SELF = "scripts/research/f1_amendment2_analysis.py"
TEST_SUITE = "tests/ratings_lab/test_f1_rating_solver.py"
EPS = float(np.finfo(float).eps)

# ------------------------------------------------------------------ part A
TIER_VARIANTS = {
    "all_seasons": (),
    "without_2015": (2015,),
    "without_2015_2016": (2015, 2016),
}


def without(z_term: dict, seasons: Sequence[int]) -> dict:
    return {key: z for key, z in z_term.items() if key[0] not in seasons}


def tier_sensitivity(inp) -> dict:
    """Learned tier parameters and FCS composite by variant, season and unit."""
    out = {}
    for variant, dropped in TIER_VARIANTS.items():
        z_term = without(inp.z_term, dropped)
        seasons = {}
        for season in js.SEASONS[1:]:
            priors = js.tiered_priors(
                season,
                runner.season_teams(inp.games, season),
                inp.priors,
                inp.tiers,
                z_term,
            )
            composite = (
                priors.labels.index(js.FCS_COMPOSITE)
                if js.FCS_COMPOSITE in priors.labels
                else None
            )
            cell = {}
            for role, suffix in zip(js.ROLES, ("off", "def")):
                fit = js.learn_tiers(z_term, inp.tiers, season, role)
                fallback = fit.season_pairs < js.MIN_SEASON_PAIRS
                cell[role] = {
                    "season_pairs": fit.season_pairs,
                    "individual_teams_use_v5_priors": fallback,
                    "tiers": {
                        tier: {
                            "mean": fit.mean.get(tier),
                            "rho": fit.rho.get(tier),
                            "v0": fit.v0.get(tier),
                            "pairs": fit.pairs.get(tier),
                            "pooled": tier in fit.pooled,
                        }
                        for tier in (*js.FBS_TIERS, js.FCS_TIER)
                    },
                    "fcs_composite": None
                    if composite is None
                    else {
                        "mean": getattr(priors, f"z0_{suffix}")[composite],
                        "variance": getattr(priors, f"v0_{suffix}")[composite],
                    },
                }
            seasons[str(season)] = cell
        out[variant] = seasons
    return {"recommendation": "exclude 2015 only", "variants": out}


# ------------------------------------------------------------------ part C
BUNDLE = ("z0_off", "z0_def", "v0_off", "v0_def")


def control_assignments(inp) -> dict:
    """Eligible, unpermuted (current definition) and actually changed units."""
    order = ["season", "week", "game_id", "team"]
    shuffled, unpermuted_a = js.permute_opponents(inp.observations, inp.tiers)
    original = inp.observations.sort_values(order, ignore_index=True)
    p_a = {
        "unit": "offense observations",
        "eligible": len(original),
        "unpermuted": unpermuted_a,
        "changed": int((shuffled.opponent != original.opponent).sum()),
    }

    p_b = {}
    priors = {
        "current_tier_priors": inp.z_term,
        "proposed_tier_priors_without_2015": without(inp.z_term, (2015,)),
    }
    for label, z_term in priors.items():
        seasons = {}
        for season in js.SEASONS:
            own = js.tiered_priors(
                season,
                runner.season_teams(inp.games, season),
                inp.priors,
                inp.tiers,
                z_term,
            )
            permuted, unpermuted = js.permute_prior_links(own, inp.tiers)
            column = own.column[own.fbs]
            changed = np.zeros(len(column), dtype=bool)
            for name in BUNDLE:
                changed |= getattr(own, name)[column] != getattr(permuted, name)[column]
            seasons[str(season)] = {
                "eligible": int(own.fbs.sum()),
                "unpermuted": unpermuted,
                "changed": int(changed.sum()),
            }
        p_b[label] = {
            "unit": "FBS team-seasons",
            **{
                key: sum(cell[key] for cell in seasons.values())
                for key in ("eligible", "unpermuted", "changed")
            },
            "by_season": seasons,
        }

    games = inp.frame[["season", "week", "game_id", "FCS"]]
    permuted, unpermuted_c = js.permute_fcs_indicator(games)
    original = games.sort_values(["season", "week", "game_id"], ignore_index=True)
    constant = original.groupby(["season", "week"]).FCS.transform("nunique").eq(1)
    p_c = {
        "unit": "games",
        "eligible": len(original),
        "unpermuted": unpermuted_c,
        "changed": int((permuted.FCS != original.FCS).sum()),
        "games_in_constant_indicator_weeks": int(constant.sum()),
    }

    for cell in (p_a, *p_b.values(), p_c):
        js.require_control_coverage(cell["unpermuted"], cell["eligible"])
    return {"P-A": p_a, "P-B": p_b, "P-C": p_c}


# ------------------------------------------------------------------ part E
COMPOSITE_VARIANTS = ("without_2015", "all_seasons")  # approved definition first
UNITS = ("off", "def")
# Declared before the results: prior weight proxy at a season's last cutoff.
FIXED_PROXY, DOMINATED_PROXY = 0.9, 0.5


def composite_variance(
    z_term: dict, tiers: dict, season: int, role: str
) -> tuple[float | None, int, float]:
    """(unclipped, seasons behind it, used), recomputed as `js._composite_bundle`."""
    yearly: dict = {}
    for (yr, team, unit), z in z_term.items():
        fcs = tiers.get((yr, team), js.FCS_TIER) == js.FCS_TIER
        if unit == role and yr < season and fcs:
            yearly.setdefault(yr, []).append(z)
    means = [np.mean(yearly[yr]) for yr in sorted(yearly)]
    unclipped = float(np.var(means)) if len(means) >= js.MIN_FCS_SEASONS else None
    used = js.FCS_DEFAULT_VARIANCE if unclipped is None else unclipped
    return unclipped, len(means), float(np.clip(used, *js.V0_BOUNDS))


def reading(proxy: float) -> str:
    if proxy >= FIXED_PROXY:
        return "effectively_fixed"
    return "prior_dominated" if proxy >= DOMINATED_PROXY else "neither"


def _composite_season(inp, season: int, z_term: dict) -> dict:
    """Variance, exposure and prior weight of the composite, by unit."""
    priors = js.tiered_priors(
        season,
        runner.season_teams(inp.games, season),
        inp.priors,
        inp.tiers,
        z_term,
    )
    if js.FCS_COMPOSITE not in priors.labels:
        return {}
    composite = priors.labels.index(js.FCS_COMPOSITE)
    data = js.design(inp.observations, priors)
    system = js.prior_system(priors, inp.scales[season])
    # Ordered by (week, kickoff), so the last group is the season's last cutoff.
    groups = js.group_targets(data, runner._targets(inp, season)[1])
    masks = [
        js.evidence_mask(data, week=g.week, cutoff=g.cutoff, game_id=g.game_id)
        for g in groups
    ]
    proxies = {
        (k, gamma): [
            js.prior_weight_proxy(
                data, mask, system, js.Config(k, k, gamma), week=g.week
            )
            for g, mask in zip(groups, masks)
        ]
        for k, gamma in product(js.K_GRID, js.GAMMA_GRID)
    }
    out = {}
    for index, (unit, role) in enumerate(zip(UNITS, js.ROLES)):
        unclipped, count, used = composite_variance(z_term, inp.tiers, season, role)
        applied = float(getattr(priors, f"v0_{unit}")[composite])
        if used != applied:
            raise ValueError(
                f"{season} {unit}: recomputed v0 {used} differs from {applied}"
            )
        parameter = 2 + index * len(priors.labels) + composite
        member = data.columns[:, 2 + index] == parameter
        cutoffs = []
        for i, (g, mask) in enumerate(zip(groups, masks)):
            own = member[mask]
            cutoffs.append(
                {
                    "week": g.week,
                    "cutoff": pd.Timestamp(g.cutoff).isoformat(),
                    "possessions": float(data.n[mask][own].sum()),
                    "weighted_possessions": {
                        f"{gamma:.2f}": float(
                            js.weights(data, mask, week=g.week, gamma=gamma)[own].sum()
                        )
                        for gamma in js.GAMMA_GRID
                    },
                    "prior_weight_proxy": {
                        f"{gamma:.2f}": {
                            str(k): float(proxies[k, gamma][i][index][composite])
                            for k in js.K_GRID
                        }
                        for gamma in js.GAMMA_GRID
                    },
                }
            )
        out[unit] = {
            "unclipped_variance": unclipped,
            "seasons_behind_variance": count,
            "variance": used,
            "prior_exposure": {str(k): k / used for k in js.K_GRID},
            "reading": {
                gamma: {k: reading(p) for k, p in by_k.items()}
                for gamma, by_k in cutoffs[-1]["prior_weight_proxy"].items()
            },
            "cutoffs": cutoffs,
        }
    return out


def _composite_summary(seasons: dict) -> dict:
    total: Counter = Counter()
    by_season: dict = {}
    for season, units in seasons.items():
        for unit, cell in units.items():
            counts = Counter(
                r for by_k in cell["reading"].values() for r in by_k.values()
            )
            total += counts
            last = [
                p
                for by_k in cell["cutoffs"][-1]["prior_weight_proxy"].values()
                for p in by_k.values()
            ]
            by_season.setdefault(season, {})[unit] = {
                "variance": cell["variance"],
                "unclipped_variance": cell["unclipped_variance"],
                "seasons_behind_variance": cell["seasons_behind_variance"],
                "last_cutoff_proxy_range": [min(last), max(last)],
                "readings": dict(counts),
            }
    return {"readings": dict(total), "by_season": by_season}


def fcs_composite(inp) -> dict:
    """How fixed the FCS composite is, by variant, season and unit (inputs only)."""
    variants = {}
    for variant in COMPOSITE_VARIANTS:
        z_term = without(inp.z_term, TIER_VARIANTS[variant])
        variants[variant] = {
            str(season): _composite_season(inp, season, z_term) for season in js.SEASONS
        }
    return {
        "thresholds": {
            "effectively_fixed": FIXED_PROXY,
            "prior_dominated": DOMINATED_PROXY,
        },
        "variants": variants,
        "summary": {
            name: _composite_summary(seasons) for name, seasons in variants.items()
        },
    }


# ------------------------------------------------------------------ part F
def p_c_diagnostic(inp) -> dict:
    """What the within-week shuffle of the P-C indicator actually moves."""
    games = inp.frame[["season", "week", "game_id", "FCS"]]
    permuted, _ = js.permute_fcs_indicator(games)
    original = games.sort_values(["season", "week", "game_id"], ignore_index=True)
    before, after = original.FCS.astype(bool), permuted.FCS.astype(bool)
    table = original[["season", "week"]].assign(
        positive=before, changed=before != after, moved_off=before & ~after
    )
    weeks = table.groupby(["season", "week"]).agg(
        games=("positive", "size"),
        positives=("positive", "sum"),
        changed=("changed", "sum"),
    )
    mixed = weeks.positives.gt(0) & weeks.positives.lt(weeks.games)
    positives = int(before.sum())
    moved = int(table.moved_off.sum())
    expected = 2 * weeks.positives * (weeks.games - weeks.positives) / weeks.games
    return {
        "unit": "games",
        "original_positives": positives,
        "positives_moved": moved,
        "share_of_positives_moved": moved / positives if positives else None,
        "weeks": len(weeks),
        "mixed_weeks": int(mixed.sum()),
        "mixed_weeks_changed": int((mixed & weeks.changed.gt(0)).sum()),
        "positives_in_all_positive_weeks": int(
            weeks.positives[weeks.positives.eq(weeks.games)].sum()
        ),
        "expected_changed_games_uniform_shuffle": float(expected.sum()),
        "observed_changed_games": int(table.changed.sum()),
    }


# ------------------------------------------------------------------ part B
METRICS = ("margin", "team", "total")
INCREMENTS = ("A", "B", "C", "P-A", "P-B", "P-C")
ARMS = js.STEPS
POLICIES = ("A", "B", "B+")
SLICES = ("overall", "early", *runner.SCORED)
SECONDARY = {
    "unchanged": (0.0, 0.0),
    "improved": (0.05, 0.10),
    "at_limits": (-0.05, -0.10),
    "beyond": (-0.10, -0.20),
    "far_beyond": (-0.20, -0.40),
    "team_only_beyond": (-0.10, 0.0),
    "total_only_beyond": (0.0, -0.20),
}
VARIABILITY = (1.0, 0.75, 0.5, 0.25)
MULTIPLES = (0.0, 1.0, 1.5, 2.0)
STRUCTURES = ("chain", *ARMS)
BRACKETS = ("default", "common_sign", "control_identical", "within_season")
TEAM_LIMIT, TOTAL_LIMIT = -0.05, -0.10
DATASETS, EXTRA_DATASETS = 2000, 4000
SEED = 20261216
GATES = (
    "gain_at_least_delta",
    "holm_p",
    "lower_above_zero",
    "control_lower_above_zero",
    "early_non_inferior",
    "team_score",
    "total",
    "season_protection",
)
CUMULATIVE_GATES = ("cumulative_team", "cumulative_total")  # policy B+ only
# Harm of the survivor actually chosen; "clean" is a survivor beyond neither limit.
HARM = (
    *(
        f"{judged}.{level}"
        for judged in ("incremental", "cumulative")
        for level in ("at_limit", "beyond")
    ),
    "clean",
)
FLAGS = (
    "paused",
    *(
        f"{policy}.{name}"
        for policy in POLICIES
        for name in (
            *(f"retain.{a}" for a in ARMS),
            *(f"eligible.{a}" for a in ARMS),
            *(f"survivor.{a}" for a in (*ARMS, "none")),
            *(f"harm.{h}" for h in HARM),
            *(f"fail.{a}.{g}" for a in ARMS for g in GATES),
            *(
                f"fail.{a}.{g}"
                for a in ARMS
                for g in CUMULATIVE_GATES
                if policy == "B+"
            ),
        )
    ),
)
BPLUS_PAIRED = tuple(  # B+ minus B
    name.removeprefix("A.")
    for name in FLAGS
    if name.startswith("A.") and not name.startswith("A.fail.")
)
PAIRED = tuple(n for n in BPLUS_PAIRED if not n.startswith("harm."))  # B minus A
DISCLOSURES = [
    "Proxy differences come from already-examined saved forecasts, positive when V5 "
    "is better. The margin proxy compares V5 with P3 and the score proxies compare V5 "
    "with R0, so cross-metric dependence is only partly supported.",
    "Random block signs average out fixed season offsets when increments are "
    "independent, so pooled centring keeps season differences only partly.",
    "Loss differences are built from increments; the base loss cancels and is zero.",
    "In a one-step structure the other steps have zero true gain on every metric but "
    "keep their own noise.",
    "Controls have zero true gain on every metric, so every family pause is false.",
    "The approximation uses normal bounds with fixed proxy block standard errors; "
    "the exact layer runs the runner's block bootstrap and decision functions.",
    "Early slice: pooled and within-season centring leave the early games a nonzero "
    "mean proxy difference, which the random signs turn into extra noise. The fixed "
    "early-only block SE excludes it, so the approximation understates early noise; "
    "the exact layer is authoritative for early non-inferiority.",
    "Policies B and B+ exist only in this analysis; neither is selected or "
    "implemented in the runner.",
    "B+ keeps B's Retain outcomes and adds cumulative team-score and total point "
    "estimates to eligibility only. V5-RS equals Operational V5, so B+ cannot differ "
    "from B for arm A.",
]


class Cell(NamedTuple):
    bracket: str
    variability: float
    multiple: float
    structure: str
    secondary: str

    @property
    def id(self) -> str:
        return "|".join(map(str, self))


GRID = tuple(
    Cell(*values)
    for values in product(BRACKETS, VARIABILITY, MULTIPLES, STRUCTURES, SECONDARY)
)
EXACT = tuple(
    Cell(bracket, v, multiple, "chain", secondary)
    for bracket in BRACKETS
    for v in ((1.0, 0.5) if bracket == "default" else (1.0,))
    for multiple in (0.0, 1.0, 2.0)
    for secondary in (
        ("unchanged", "at_limits", "beyond")
        if bracket == "default"
        else ("unchanged", "beyond")
    )
)
EXTRA = tuple(
    c
    for c in EXACT
    if c.bracket == "default" and c.variability == 1.0 and c.secondary != "at_limits"
)


def true_gains(cell: Cell) -> np.ndarray:
    """(increments, metrics) true gain; controls are zero."""
    out = np.zeros((len(INCREMENTS), len(METRICS)))
    for j, step in enumerate(ARMS):
        if cell.structure in ("chain", step):
            out[j] = (cell.multiple * js.DELTA[step], *SECONDARY[cell.secondary])
    return out


def proxy_games(headline: pd.DataFrame, postseason: Sequence = ()) -> pd.DataFrame:
    """FBS-vs-FBS 2022-2025 games with the three proxy differences of `power_receipt`."""
    js.require_regular_season(headline, postseason)
    games = headline.loc[
        headline.population.eq("fbs_fbs") & headline.season.isin(runner.SCORED)
    ].reset_index(drop=True)
    games = games.assign(
        actual_home=games.home_points,
        actual_away=games.away_points,
        r0_home=games.ridge_home,
        r0_away=games.ridge_away,
    )
    actual = games.actual_home - games.actual_away
    loss = runner.losses
    return games[["season", "week", "game_id"]].assign(
        margin=np.abs(games.p3_margin - actual).to_numpy() - loss(games, "v5"),
        team=loss(games, "r0", "team") - loss(games, "v5", "team"),
        total=loss(games, "r0", "total") - loss(games, "v5", "total"),
    )


class Proxy(NamedTuple):
    """Season-week blocks of the proxy games and their centred differences."""

    games: tuple[np.ndarray, ...]  # game rows of each block
    season: np.ndarray  # per block
    week: np.ndarray  # per block
    noise: dict  # centring -> (metrics, games)
    se: dict  # centring -> (metrics, [overall, early]) block SE

    def mask(self, name) -> np.ndarray:
        """Blocks belonging to a slice."""
        if name == "overall":
            return np.ones(len(self.season), dtype=bool)
        if name == "early":
            return self.week <= runner.EARLY_WEEK
        return self.season == name


def build_proxy(games: pd.DataFrame) -> Proxy:
    blocks, index = runner.shared_index(games)
    labels, codes = np.unique(blocks, return_inverse=True)
    rows = tuple(np.flatnonzero(codes == b) for b in range(len(labels)))
    season = np.array([games.season.iat[r[0]] for r in rows])
    week = np.array([games.week.iat[r[0]] for r in rows])
    early = games.week.le(runner.EARLY_WEEK).to_numpy()
    early_index = runner.shared_index(games.loc[early])[1]
    noise, se = {}, {}
    for centring in ("pooled", "within_season"):
        values = games[list(METRICS)]
        centre = (
            values.mean()
            if centring == "pooled"
            else values.groupby(games.season).transform("mean")
        )
        e = (values - centre).to_numpy(float).T
        noise[centring] = e
        se[centring] = np.array(
            [
                [
                    block_bootstrap(row, blocks, index)["se"],
                    block_bootstrap(row[early], blocks[early], early_index)["se"],
                ]
                for row in e
            ]
        )
    return Proxy(rows, season, week, noise, se)


def draw(proxy: Proxy, count: int) -> tuple[np.ndarray, np.ndarray]:
    """(datasets, K) block picks within season and (datasets, increments, K) signs.

    Dataset d depends only on (SEED, d), whatever the worker or dataset count.
    """
    k = len(proxy.season)
    own = [np.flatnonzero(proxy.season == s) for s in np.unique(proxy.season)]
    picks = np.empty((count, k), dtype=np.int64)
    signs = np.empty((count, len(INCREMENTS), k))
    for d in range(count):
        rng = np.random.default_rng([SEED, d])
        for positions in own:
            picks[d, positions] = positions[
                rng.integers(0, len(positions), len(positions))
            ]
        signs[d] = rng.integers(0, 2, (len(INCREMENTS), k)) * 2 - 1
    return picks, signs


def bracket_signs(signs: np.ndarray, bracket: str) -> np.ndarray:
    """(increments, K) signs after the bracket's departure from the default."""
    out = signs.copy()
    if bracket == "common_sign":
        out[1:3] = out[0]
    if bracket == "control_identical":
        out[3:] = 0.0
    return out


def centring(bracket: str) -> str:
    return "within_season" if bracket == "within_season" else "pooled"


def dataset(proxy: Proxy, picks: np.ndarray) -> tuple[np.ndarray, ...]:
    """(game rows, block position, early, season) of one simulated dataset."""
    rows = np.concatenate([proxy.games[b] for b in picks])
    sizes = [len(proxy.games[b]) for b in picks]
    position = np.repeat(np.arange(len(picks)), sizes)
    return (
        rows,
        position,
        proxy.week[picks][position] <= runner.EARLY_WEEK,
        proxy.season[picks][position],
    )


def increments(
    proxy: Proxy, cell: Cell, rows: np.ndarray, position: np.ndarray, signs: np.ndarray
) -> np.ndarray:
    """(increments, metrics, games) per-game gain: truth + sign * variability * e."""
    e = proxy.noise[centring(cell.bracket)][:, rows]
    s = bracket_signs(signs, cell.bracket)[:, position]
    return true_gains(cell)[:, :, None] + cell.variability * s[:, None, :] * e[None]


def model_losses(gain: np.ndarray) -> dict[str, dict[str, np.ndarray]]:
    """Loss by model and metric: base loss (zero) less the cumulative gain."""
    base = np.zeros(gain.shape[1:])
    a = base - gain[0]
    b = a - gain[1]
    models = {
        "v5": base,
        "v5_rs": base,
        "a": a,
        "b": b,
        "c": b - gain[2],
        "p_a": base - gain[3],
        "p_b": a - gain[4],
        "p_c": b - gain[5],
    }
    return {name: dict(zip(METRICS, values)) for name, values in models.items()}


def exact_evidence(
    losses: dict, blocks: np.ndarray, index, early: np.ndarray, season: np.ndarray
) -> dict:
    """The quantities `runner.evaluate` decides on, from per-game losses."""
    every = np.ones(len(blocks), dtype=bool)

    def diff(comparator, candidate, metric="margin"):
        return losses[comparator][metric] - losses[candidate][metric]

    def compare(comparator, candidate, metric="margin", mask=every):
        return runner.gain_summary(
            diff(comparator, candidate, metric), mask, blocks, index
        )

    steps = {}
    for step in ARMS:
        arm, base = runner.REAL_ARM[step], runner.COMPARATOR[step]
        margin = diff(base, arm)
        over_v5 = compare("v5", arm)
        steps[step] = {
            "overall": compare(base, arm),
            "early": compare(base, arm, mask=early),
            "over_control_lower": compare(runner.CONTROL_ARM[step], arm)["lower"],
            "team": compare(base, arm, "team"),
            "total": compare(base, arm, "total"),
            "season_gains": {
                s: float(margin[season == s].mean()) for s in runner.SCORED
            },
            "over_v5": (
                over_v5["gain"],
                over_v5["lower"],
                compare("v5", arm, mask=early)["lower"],
            ),
            "over_v5_secondary": {
                metric: compare("v5", arm, metric) for metric in METRICS[1:]
            },
        }
    return {
        "steps": steps,
        "controls": {
            js.CONTROL_OF_STEP[step]: compare(
                runner.COMPARATOR[step], runner.CONTROL_ARM[step]
            )
            for step in ARMS
        },
        "c_over_b_lower": compare("b", "c")["lower"],
    }


def _policy_a_step_outcome(
    step: str, evidence: js.StepEvidence, *, paused: bool
) -> str:
    """The pre-Amendment 2 `js.step_outcome`, kept so these receipts reproduce."""
    if paused:
        return "paused"
    overall, early = evidence.overall, evidence.early
    delta = js.DELTA[step]
    retain = (
        overall.gain >= delta
        and overall.p_holm < 0.05
        and overall.lower > 0
        and evidence.control_lower > 0
        and early.lower > -0.20
        and evidence.team_score_lower > -0.05
        and evidence.total_lower > -0.10
        and min(evidence.season_gains.values()) >= -0.20
    )
    specialist = (
        not retain
        and early.gain >= js.DELTA_EARLY[step]
        and early.p_holm < 0.05
        and early.lower > 0
        and overall.lower > -0.05
        and evidence.team_score_lower > -0.05
    )
    if overall.upper < delta and not specialist:
        return "close"
    if retain:
        return "retain"
    return "early_specialist" if specialist else "inconclusive"


def policy_outcome(
    policy: str,
    step: str,
    evidence: js.StepEvidence,
    team_gain: float,
    total_gain: float,
    *,
    paused: bool,
) -> str:
    """Policy A is `_policy_a_step_outcome`. Policy B judges the two secondary Retain
    requirements on point estimates; anything short of Retain keeps A's outcome.
    B+ has B's outcomes and differs only in eligibility (`decide`)."""
    original = _policy_a_step_outcome(step, evidence, paused=paused)
    if policy == "A":
        return original
    substituted = replace(
        evidence,
        team_score_lower=np.inf if team_gain >= TEAM_LIMIT else -np.inf,
        total_lower=np.inf if total_gain >= TOTAL_LIMIT else -np.inf,
    )
    outcome = _policy_a_step_outcome(step, substituted, paused=paused)
    return "retain" if outcome == "retain" else original


def meets(gain: float, limit: float) -> bool:
    """Inclusive, with the tolerance of `harm`."""
    return gain >= limit - 1e-12


def cumulative_checks(cell: dict) -> dict[str, bool]:
    """B+'s two eligibility requirements against Operational V5 (point estimates)."""
    own = cell["over_v5_secondary"]
    return dict(
        zip(
            CUMULATIVE_GATES,
            (
                meets(own["team"]["gain"], TEAM_LIMIT),
                meets(own["total"]["gain"], TOTAL_LIMIT),
            ),
        )
    )


def decide(evidence: dict) -> dict:
    """Every policy on one evidence set, assembled as `runner.evaluate` does."""
    steps, controls = evidence["steps"], evidence["controls"]
    holm = signals.holm(
        {
            f"{step}:{window}": steps[step][window]["p"]
            for step in ARMS
            for window in ("overall", "early")
        }
    )
    control_holm = signals.holm({name: c["p"] for name, c in controls.items()})

    def comparison(cell: dict, p: float) -> js.Comparison:
        return js.Comparison(cell["gain"], cell["lower"], cell["upper"], p)

    paused = js.paused_controls(
        {n: comparison(c, control_holm[n]) for n, c in controls.items()}
    )
    packed = {
        step: js.StepEvidence(
            overall=comparison(cell["overall"], holm[f"{step}:overall"]),
            early=comparison(cell["early"], holm[f"{step}:early"]),
            control_lower=cell["over_control_lower"],
            team_score_lower=cell["team"]["lower"],
            total_lower=cell["total"]["lower"],
            team_score_gain=cell["team"]["gain"],
            total_gain=cell["total"]["gain"],
            season_gains=cell["season_gains"],
        )
        for step, cell in steps.items()
    }
    # A and B have no cumulative secondaries (always passing); B+ applies its own.
    cumulative = {s: js.Cumulative(*steps[s]["over_v5"], np.inf, np.inf) for s in ARMS}
    out = {"paused": paused, "steps": packed}
    for policy in POLICIES:
        outcomes = {
            step: policy_outcome(
                policy,
                step,
                packed[step],
                steps[step]["team"]["gain"],
                steps[step]["total"]["gain"],
                paused=bool(paused),
            )
            for step in ARMS
        }
        allowed = outcomes
        if policy == "B+":  # still Retain, but the package is ineligible
            allowed = {
                step: "inconclusive"
                if outcome == "retain"
                and not all(cumulative_checks(steps[step]).values())
                else outcome
                for step, outcome in outcomes.items()
            }
        eligible = js.eligible_arms(allowed, cumulative, evidence["c_over_b_lower"])
        out[policy] = {
            "outcomes": outcomes,
            "eligible": eligible,
            "survivor": js.survivor(eligible),
        }
    return out


def flags(evidence: dict, harms: dict) -> np.ndarray:
    """One boolean per name in FLAGS; ``harms`` is the cell's `harm_classes`."""
    result = decide(evidence)
    out = {"paused": bool(result["paused"])}
    for policy in POLICIES:
        own = result[policy]
        for step in ARMS:
            e, cell = result["steps"][step], evidence["steps"][step]
            if policy == "A":
                team = e.team_score_lower > TEAM_LIMIT
                total = e.total_lower > TOTAL_LIMIT
            else:
                team = cell["team"]["gain"] >= TEAM_LIMIT
                total = cell["total"]["gain"] >= TOTAL_LIMIT
            passed = (
                e.overall.gain >= js.DELTA[step],
                e.overall.p_holm < 0.05,
                e.overall.lower > 0,
                e.control_lower > 0,
                e.early.lower > -0.20,
                team,
                total,
                min(e.season_gains.values()) >= -0.20,
            )
            out |= {f"{policy}.fail.{step}.{g}": not ok for g, ok in zip(GATES, passed)}
            out[f"{policy}.retain.{step}"] = own["outcomes"][step] == "retain"
            out[f"{policy}.eligible.{step}"] = step in own["eligible"]
            out[f"{policy}.survivor.{step}"] = own["survivor"] == step
            if policy == "B+":
                out |= {
                    f"{policy}.fail.{step}.{g}": not ok
                    for g, ok in cumulative_checks(cell).items()
                }
        out[f"{policy}.survivor.none"] = own["survivor"] is None
        found = None if own["survivor"] is None else harms[own["survivor"]]
        for name in HARM[:-1]:
            judged, level = name.split(".")
            out[f"{policy}.harm.{name}"] = found is not None and found[judged] == level
        out[f"{policy}.harm.clean"] = found is not None and "beyond" not in (
            found["incremental"],
            found["cumulative"],
        )
    return np.array([out[name] for name in FLAGS], dtype=bool)


def noise_means(proxy: Proxy, picks, signs) -> dict:
    """centring -> (datasets, increments, metrics, slices) mean of sign * e."""
    count = np.array([len(rows) for rows in proxy.games], dtype=float)
    masks = [proxy.mask(name) for name in SLICES]
    totals = [(count * mask)[picks].sum(axis=1) for mask in masks]
    out = {}
    for name, e in proxy.noise.items():
        sums = np.array([[row[rows].sum() for rows in proxy.games] for row in e])
        values = np.empty((len(picks), len(INCREMENTS), len(METRICS), len(SLICES)))
        for m, (s, mask) in product(range(len(METRICS)), enumerate(masks)):
            drawn = (sums[m] * mask)[picks]
            values[:, :, m, s] = (signs * drawn[:, None, :]).sum(axis=2) / totals[s][
                :, None
            ]
        out[name] = values
    return out


def _coefficients(*terms: tuple[int, float]) -> np.ndarray:
    out = np.zeros(len(INCREMENTS))
    for index, value in terms:
        out[index] += value
    return out


def approximate_evidence(
    proxy: Proxy, cell: Cell, noise: np.ndarray
) -> Callable[[int], dict]:
    """Normal-bound evidence by dataset; ``noise`` is that centring's noise_means."""
    true = true_gains(cell)
    if cell.bracket == "common_sign":
        noise = noise[:, [0, 0, 0, 3, 4, 5]]
    v = cell.variability
    se = proxy.se[centring(cell.bracket)]

    def standard_error(c: np.ndarray, m: int, early: int) -> float:
        c = c.copy()
        if cell.bracket == "control_identical":
            c[3:] = 0.0
        step = c[:3].sum() ** 2 if cell.bracket == "common_sign" else (c[:3] ** 2).sum()
        return v * se[m, early] * np.sqrt(step + (c[3:] ** 2).sum())

    live = np.ones(len(INCREMENTS))
    if cell.bracket == "control_identical":
        live[3:] = 0.0

    def mean(c: np.ndarray, m: int, s: int) -> np.ndarray:
        drawn = (noise[:, :, m, s] * (c * live)).sum(axis=1)
        return (c * true[:, m]).sum() + v * drawn

    def comparison(c, metric="margin", slice_name="overall") -> list[dict]:
        m, s = METRICS.index(metric), SLICES.index(slice_name)
        gain = mean(c, m, s)
        error = standard_error(c, m, int(slice_name == "early"))
        p = norm.sf(gain / error) if error > 0 else (gain <= 0).astype(float)
        columns = (gain, gain - Z_95 * error, gain + Z_95 * error, p)
        return [
            dict(zip(("gain", "lower", "upper", "p"), row))
            for row in zip(*(x.tolist() for x in columns))
        ]

    steps = {}
    for j, step in enumerate(ARMS):
        own = _coefficients((j, 1.0))
        chain = _coefficients(*((i, 1.0) for i in range(j + 1)))
        steps[step] = {
            "overall": comparison(own),
            "early": comparison(own, slice_name="early"),
            "over_control": comparison(_coefficients((j, 1.0), (j + 3, -1.0))),
            "team": comparison(own, "team"),
            "total": comparison(own, "total"),
            "season": [mean(own, 0, SLICES.index(s)).tolist() for s in runner.SCORED],
            "over_v5": comparison(chain),
            "over_v5_early": comparison(chain, slice_name="early"),
            "over_v5_secondary": {
                metric: comparison(chain, metric) for metric in METRICS[1:]
            },
        }
    controls = {
        js.CONTROL_OF_STEP[step]: comparison(_coefficients((j + 3, 1.0)))
        for j, step in enumerate(ARMS)
    }
    c_over_b = comparison(_coefficients((2, 1.0)))

    def evidence(d: int) -> dict:
        return {
            "steps": {
                step: {
                    "overall": x["overall"][d],
                    "early": x["early"][d],
                    "over_control_lower": x["over_control"][d]["lower"],
                    "team": x["team"][d],
                    "total": x["total"][d],
                    "season_gains": {
                        s: values[d] for s, values in zip(runner.SCORED, x["season"])
                    },
                    "over_v5": (
                        x["over_v5"][d]["gain"],
                        x["over_v5"][d]["lower"],
                        x["over_v5_early"][d]["lower"],
                    ),
                    "over_v5_secondary": {
                        metric: values[d]
                        for metric, values in x["over_v5_secondary"].items()
                    },
                }
                for step, x in steps.items()
            },
            "controls": {name: values[d] for name, values in controls.items()},
            "c_over_b_lower": c_over_b[d]["lower"],
        }

    return evidence


TALLY_ROWS = 5


def tally(matrix: np.ndarray) -> np.ndarray:
    """(TALLY_ROWS, FLAGS) counts from (datasets, FLAGS).

    Row 0 counts each flag. At the A flag's column, rows 1 and 2 count B-only and
    A-only; at the B flag's column, rows 3 and 4 count B+-only and B-only.
    """
    out = np.zeros((TALLY_ROWS, len(FLAGS)), dtype=np.int64)
    out[0] = matrix.sum(axis=0)
    for row, names, base, other in (
        (1, PAIRED, "A", "B"),
        (3, BPLUS_PAIRED, "B", "B+"),
    ):
        for name in names:
            i, j = FLAGS.index(f"{base}.{name}"), FLAGS.index(f"{other}.{name}")
            out[row, i] = (matrix[:, j] & ~matrix[:, i]).sum()
            out[row + 1, i] = (matrix[:, i] & ~matrix[:, j]).sum()
    return out


_WORKER: dict = {}


def _start(context: dict) -> None:
    _WORKER.update(context)


def _approximate_cell(cell: Cell) -> np.ndarray:
    proxy, noise = _WORKER["proxy"], _WORKER["noise"]
    evidence = approximate_evidence(proxy, cell, noise[centring(cell.bracket)])
    harms = harm_classes(cell.structure, cell.secondary)
    return tally(np.array([flags(evidence(d), harms) for d in range(_WORKER["count"])]))


def exact_flags(proxy: Proxy, cells, picks, signs, index) -> np.ndarray:
    """(cells, FLAGS) of one dataset through the runner's block bootstrap."""
    rows, position, early, season = dataset(proxy, picks)
    return np.array(
        [
            flags(
                exact_evidence(
                    model_losses(increments(proxy, cell, rows, position, signs)),
                    position,
                    index,
                    early,
                    season,
                ),
                harm_classes(cell.structure, cell.secondary),
            )
            for cell in cells
        ]
    )


def _exact_dataset(d: int) -> np.ndarray:
    cells = EXACT if d < _WORKER["count"] else EXTRA
    return exact_flags(
        _WORKER["proxy"],
        cells,
        _WORKER["picks"][d],
        _WORKER["signs"][d],
        _WORKER["index"],
    )


def wilson(k: int, n: int) -> list[float]:
    """[share, lower, upper] with the Wilson 95% Monte Carlo interval."""
    p = k / n
    scale = 1 + Z_95**2 / n
    centre = (p + Z_95**2 / (2 * n)) / scale
    half = Z_95 * np.sqrt(p * (1 - p) / n + Z_95**2 / (4 * n**2)) / scale
    return [p, max(0.0, centre - half), min(1.0, centre + half)]


def paired(up: int, down: int, n: int) -> dict:
    """Policy difference on the same datasets, Agresti-Min adjusted 95% interval."""
    b, c, size = up + 0.5, down + 0.5, n + 2
    centre = (b - c) / size
    half = Z_95 * np.sqrt(b + c - (b - c) ** 2 / size) / size
    return {
        "difference": (up - down) / n,
        "lower": centre - half,
        "upper": centre + half,
        "discordant": int(up + down),
    }


def report(counts: np.ndarray, n: int) -> dict:
    out = {"datasets": n, "family_pause": wilson(counts[0, 0], n)}
    for policy in POLICIES:
        cell: dict = {}
        for i, name in enumerate(FLAGS):
            if name.startswith(f"{policy}."):
                *path, leaf = name.split(".")[1:]
                node = cell
                for part in path:
                    node = node.setdefault(part, {})
                node[leaf] = wilson(counts[0, i], n)
        out[f"policy_{policy}"] = cell
    out["b_minus_a"] = {
        name: paired(
            counts[1, FLAGS.index(f"A.{name}")],
            counts[2, FLAGS.index(f"A.{name}")],
            n,
        )
        for name in PAIRED
    }
    out["bplus_minus_b"] = {
        name: paired(
            counts[3, FLAGS.index(f"B.{name}")],
            counts[4, FLAGS.index(f"B.{name}")],
            n,
        )
        for name in BPLUS_PAIRED
    }
    return out


def harm(team: float, total: float) -> str:
    """A true secondary change against the limits (-0.05, -0.10)."""
    if team < TEAM_LIMIT - 1e-12 or total < TOTAL_LIMIT - 1e-12:
        return "beyond"
    at_limit = team <= TEAM_LIMIT + 1e-12 or total <= TOTAL_LIMIT + 1e-12
    return "at_limit" if at_limit else "within"


def harm_classes(structure: str, secondary: str) -> dict:
    true = true_gains(Cell("default", 1.0, 1.0, structure, secondary))[:3, 1:]
    cumulative = true.cumsum(axis=0)
    return {
        arm: {
            "incremental": harm(*true[j]),
            "cumulative": harm(*cumulative[j]),
            "cumulative_true_team_total": cumulative[j].tolist(),
            "every_step_within_limits_but_sum_beyond": all(
                harm(*step) != "beyond" for step in true[: j + 1]
            )
            and harm(*cumulative[j]) == "beyond",
        }
        for j, arm in enumerate(ARMS)
    }


def harm_summary(cells: dict, layer: str) -> dict:
    """Worst-case advance and survivor probability of materially harmful arms."""
    out: dict = {}
    for policy, judged, level in product(
        POLICIES, ("incremental", "cumulative"), ("at_limit", "beyond")
    ):
        found = []
        for cell_id, cell in cells.items():
            if layer not in cell:
                continue
            _, _, _, structure, secondary = cell_id.split("|")
            classes = harm_classes(structure, secondary)
            own = cell[layer][f"policy_{policy}"]
            found += [
                (own["eligible"][a][0], own["survivor"][a][0], cell_id, a)
                for a in ARMS
                if classes[a][judged] == level
            ]
        if found:
            worst = {}
            for k, name in enumerate(("eligible", "survivor")):
                best = max(found, key=lambda row: row[k])
                worst[name] = {"max": best[k], "cell": best[2], "arm": best[3]}
            out.setdefault(f"policy_{policy}", {}).setdefault(judged, {})[level] = worst
    return out


def power(
    games: pd.DataFrame,
    *,
    grid: Sequence[Cell] = GRID,
    exact: bool = True,
    workers: int | None = None,
) -> dict:
    proxy = build_proxy(games)
    picks, signs = draw(proxy, EXTRA_DATASETS)
    k = len(proxy.season)
    context = {
        "proxy": proxy,
        "noise": noise_means(proxy, picks[:DATASETS], signs[:DATASETS]),
        "picks": picks,
        "signs": signs,
        "count": DATASETS,
        "index": block_index_matrix(np.arange(k), runner.REPLICATES, DEFAULT_SEED),
    }
    spawn = multiprocessing.get_context("spawn")
    workers = workers or max(1, (os.cpu_count() or 2) - 2)
    with spawn.Pool(workers, initializer=_start, initargs=(context,)) as pool:
        approximate = dict(zip(grid, pool.map(_approximate_cell, grid, chunksize=4)))
        empty = np.zeros((TALLY_ROWS, len(FLAGS)), dtype=np.int64)
        first = {cell: empty.copy() for cell in EXACT}
        extra = {cell: empty.copy() for cell in EXTRA}
        datasets = range(EXTRA_DATASETS) if exact else range(0)
        results = pool.imap(_exact_dataset, datasets, chunksize=4)
        for d, matrix in enumerate(results):
            cells, target = (EXACT, first) if d < DATASETS else (EXTRA, extra)
            for cell, row in zip(cells, matrix):
                target[cell] += tally(row[None])

    cells = {
        c.id: {"approximation": report(n, DATASETS)} for c, n in approximate.items()
    }
    largest: dict = {}  # A and B retain, eligibility, survivor and the pause
    largest_added: dict = {}  # B+ and the harm flags
    for cell in EXACT if exact else ():
        total = first[cell] + extra.get(cell, 0)
        own = cells.setdefault(cell.id, {})
        own["exact"] = report(total, EXTRA_DATASETS if cell in EXTRA else DATASETS)
        if cell not in approximate:
            continue
        gap = {}
        for i, name in enumerate(FLAGS):
            policy, _, rest = name.partition(".")
            kind = rest.split(".")[0]
            if name != "paused" and kind == "fail":
                continue
            gap[name] = (first[cell][0, i] - approximate[cell][0, i]) / DATASETS
            found = {"gap": gap[name], "flag": name, "cell": cell.id}
            if policy == "B+" or kind == "harm":
                if abs(gap[name]) > abs(largest_added.get("gap", 0.0)):
                    largest_added = found
            elif abs(gap[name]) > abs(largest.get("gap", 0.0)):
                largest = found
        own["exact_minus_approximation"] = gap
    e = proxy.noise["pooled"]
    return runner._round(
        {
            "disclosures": DISCLOSURES,
            "seed": SEED,
            "games": len(games),
            "blocks": k,
            "proxy_observed_gain": games[list(METRICS)].mean().to_dict(),
            "block_se": {
                name: {
                    m: {"overall": se[i, 0], "early": se[i, 1]}
                    for i, m in enumerate(METRICS)
                }
                for name, se in proxy.se.items()
            },
            "proxy_correlation": np.corrcoef(e).tolist(),
            "cells": cells,
            "harm_classes": {
                f"{s}|{x}": harm_classes(s, x)
                for s, x in product(STRUCTURES, SECONDARY)
            },
            "harm_summary": {
                layer: harm_summary(cells, layer)
                for layer in ("approximation", "exact")
            },
            "largest_exact_minus_approximation": largest,
            "largest_exact_minus_approximation_bplus_and_harm": largest_added,
        },
        6,
    )


# ------------------------------------------------------------------ part D
def reference_product(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """``a @ b`` by einsum, which does not call BLAS."""
    left = a[None, :] if a.ndim == 1 else a
    right = b[:, None] if b.ndim == 1 else b
    out = np.einsum("...ij,...jk->...ik", left, right, optimize=False)
    if a.ndim == 1:
        out = out[..., 0, :]
    return out[..., 0] if b.ndim == 1 else out


def check_product(a: np.ndarray, b: np.ndarray, result: np.ndarray) -> dict:
    """Finiteness, and the gap to einsum against ``n * eps * |a||b|``."""
    finite = all(np.isfinite(x).all() for x in (a, b, result))
    if not finite:
        return {"finite": False}
    reference = reference_product(a, b)
    gap = np.abs(result - reference)
    bound = a.shape[-1] * EPS * reference_product(np.abs(a), np.abs(b))
    ratio = np.divide(gap, bound, out=np.where(gap > 0, np.inf, 0.0), where=bound > 0)
    scale = np.abs(reference).max(initial=0.0)
    return {
        "finite": True,
        "max_abs": float(gap.max(initial=0.0)),
        "max_rel": float(gap.max(initial=0.0) / scale) if scale else 0.0,
        "max_over_bound": float(ratio.max(initial=0.0)),
    }


def _relative(path: str) -> str:
    if "site-packages/" in path:
        return path.split("site-packages/")[1]
    root = f"{ledger.REPO_ROOT}/"
    return path.removeprefix(root)


def _matmuls(filename: str, line: int) -> list[ast.BinOp]:
    tree = ast.parse("".join(linecache.getlines(filename)))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.MatMult)
        and node.lineno <= line <= node.end_lineno
    ]


def _operand(node: ast.expr, scope: dict, filename: str) -> np.ndarray:
    value = eval(compile(ast.Expression(node), filename, "eval"), scope)
    # scipy sparse operands (the dyadic team matrix) are densified for the recheck.
    value = value.toarray() if hasattr(value, "toarray") else value
    return np.asarray(value, dtype=float)


class Recorder:
    """Records every warning and, at matmul sites, rechecks the live operands.

    The first ten executions of a site and every twentieth after that are
    recomputed; operands are those in the warning frame when it is raised.
    """

    def __init__(self) -> None:
        self.sites: dict = {}
        self._busy = False

    def show(self, message, category, filename, lineno, file=None, line=None):
        if self._busy:  # raised by this recheck's own recomputation
            return
        site = self.sites.setdefault(
            (filename, lineno),
            {"warnings": Counter(), "checked": 0, "failed": [], "worst": {}},
        )
        label = f"{category.__name__}: {message}"
        primary = next(iter(site["warnings"]), label)
        site["warnings"][label] += 1
        count = site["warnings"][label]
        if label != primary or not (count <= 10 or count % 20 == 0):
            return
        if "matmul" not in label:
            return
        frame = sys._getframe(1)
        while frame and (frame.f_code.co_filename, frame.f_lineno) != (
            filename,
            lineno,
        ):
            frame = frame.f_back
        self._busy = True
        try:
            nodes = _matmuls(filename, lineno) if frame else []
            if not nodes:
                site["failed"].append("no matmul expression found in the frame")
                return
            scope = {**frame.f_globals, **frame.f_locals}
            for node in nodes:
                a, b = (_operand(x, scope, filename) for x in (node.left, node.right))
                self._merge(site, check_product(a, b, a @ b))
            site["checked"] += 1
        except Exception as error:  # reported as unchecked, never hidden
            site["failed"].append(f"{type(error).__name__}: {error}")
        finally:
            self._busy = False

    @staticmethod
    def _merge(site: dict, result: dict) -> None:
        worst = site["worst"]
        worst["finite"] = worst.get("finite", True) and result["finite"]
        for key in ("max_abs", "max_rel", "max_over_bound"):
            if key in result:
                worst[key] = max(worst.get(key, 0.0), result[key])

    @contextmanager
    def recording(self):
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            warnings.showwarning = self.show
            yield self

    def table(self) -> list[dict]:
        return [
            {
                "site": f"{_relative(filename)}:{line}",
                "warnings": dict(sorted(site["warnings"].items())),
                "executions": max(site["warnings"].values()),
                "executions_rechecked": site["checked"],
                "unchecked_reasons": sorted(set(site["failed"])),
                **site["worst"],
            }
            for (filename, line), site in sorted(self.sites.items())
        ]


class _TestPlugin:
    def __init__(self) -> None:
        self.recorder = Recorder()
        self.outcomes: Counter = Counter()

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item):
        with self.recorder.recording():
            return (yield)

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or report.outcome != "passed":
            self.outcomes[report.outcome] += 1


def record_tests(out: Path) -> None:
    """Child process: the F1 test suite with every warning rechecked."""
    plugin = _TestPlugin()
    code = pytest.main(
        ["-q", "-p", "no:cacheprovider", "-W", "always", TEST_SUITE], plugins=[plugin]
    )
    out.write_text(
        json.dumps(
            {
                "exit_code": int(code),
                "outcomes": dict(plugin.outcomes),
                "sites": plugin.recorder.table(),
            }
        )
    )


def test_suite_warnings() -> dict:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "warnings.json"
        subprocess.run(
            [sys.executable, "-m", "scripts.research.f1_amendment2_analysis"]
            + ["--record-tests", str(out)],
            cwd=ledger.REPO_ROOT,
            check=True,
            capture_output=True,
        )
        result = json.loads(out.read_text())
    if result["exit_code"]:
        raise RuntimeError(f"F1 test suite failed: {result['outcomes']}")
    return result


class BridgeCheck:
    """Wraps `heads._fit_one`, whose own filter hides its RuntimeWarnings.

    Refits the same ridge unfiltered (so its warnings are recorded and rechecked)
    and compares the returned values with augmented least squares.
    """

    def __init__(self) -> None:
        self.fits = 0
        self.nonfinite = 0
        self.worst = {"max_abs_points": 0.0, "max_over_cond_eps": 0.0, "max_cond": 0.0}

    def __call__(self, train, test, *, target, alpha, floor, features=heads.FEATURES):
        values, variance = heads._fit_one(
            train,
            test,
            target=target,
            alpha=alpha,
            floor=floor,
            features=features,
        )
        x_train, x_test, _ = heads._design(train, test, floor=floor, features=features)
        y = heads._target(train, target).to_numpy(float)
        Ridge(alpha=alpha).fit(x_train, y).predict(x_test)
        centre = x_train.mean(axis=0)
        width = len(centre)
        augmented = np.vstack([x_train - centre, np.sqrt(alpha) * np.eye(width)])
        coef = np.linalg.lstsq(
            augmented, np.concatenate([y - y.mean(), np.zeros(width)]), rcond=None
        )[0]
        reference = np.einsum("ij,j->i", x_test - centre, coef, optimize=False)
        reference += y.mean()
        cond = np.linalg.cond(augmented) ** 2
        gap = float(np.abs(values - reference).max())
        self.fits += 1
        self.nonfinite += not np.isfinite(values).all()
        ratio = gap / max(1.0, np.abs(reference).max()) / (cond * EPS)
        for key, value in zip(self.worst, (gap, ratio, cond)):
            self.worst[key] = max(self.worst[key], float(value))
        return values, variance


def solve_check(inp) -> dict:
    """Cholesky solves against augmented least squares on synthetic observations."""
    count, worst = 0, {"max_abs": 0.0, "max_rel": 0.0, "max_over_cond_eps": 0.0}
    nonfinite, max_cond = 0, 0.0
    for kind in ("v5", "B"):
        priors = runner.arm_priors(inp, kind)
        pairs = sorted({(c.k_off, c.k_def) for c in runner.PROBES})
        passes = runner.season_passes(inp, inp.observations, priors, pairs)
        for season, data, systems, _ in passes:
            _, games = runner._targets(inp, season)
            groups = js.group_targets(data, games)
            for group, config in product([*groups[::3], groups[-1]], runner.PROBES):
                mask = js.evidence_mask(
                    data,
                    week=group.week,
                    cutoff=group.cutoff,
                    game_id=group.game_id,
                )
                system = systems[config.k_off, config.k_def]
                theta = js.solve(data, mask, system, config, week=group.week)
                dense = js.solve_dense(data, mask, system, config, week=group.week)
                weight = js.weights(data, mask, week=group.week, gamma=config.gamma)
                matrix = js.gram(data, mask, weight).matrix
                matrix.flat[:: data.size + 1] += system.precision(config)
                # The 2015 cutoff without evidence is returned unsolved.
                cond = np.linalg.cond(matrix) if mask.any() else 1.0
                gap = float(np.abs(theta - dense).max())
                relative = gap / max(float(np.abs(dense).max()), 1e-300)
                count += 1
                nonfinite += not np.isfinite(theta).all()
                max_cond = max(max_cond, float(cond))
                for key, value in zip(worst, (gap, relative, relative / (cond * EPS))):
                    worst[key] = max(worst[key], float(value))
    return {"solves": count, "nonfinite": nonfinite, "max_cond": max_cond, **worst}


def random_matrix_check() -> list[dict]:
    """Do plain finite random matrices raise the same flags?"""
    rng = np.random.default_rng(SEED)
    out = []
    for shape in (
        (8, 4, 3),
        (60, 6, 6),
        (300, 40, 20),
        (2000, 100, 50),
        (500, 520, 500),
    ):
        rows, inner, columns = shape
        a, b = rng.normal(size=(rows, inner)), rng.normal(size=(inner, columns))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = a @ b
        out.append(
            {
                "shape": list(shape),
                "warnings": sorted(str(w.message) for w in caught),
                **check_product(a, b, result),
            }
        )
    return out


def selection_margins(summary: dict) -> dict:
    """Smallest distances in the synthetic look between a value and what decides it."""
    boundary, runner_up = [], []
    for arm in summary["selection"].values():
        for cell in arm.values():
            mae = sorted(cell["fold_mae"].values())
            limit = mae[0] * 1.005
            boundary.append(min(abs(value - limit) for value in mae))
            runner_up.append(mae[1] - mae[0])
    result = summary["evaluation"]
    thresholds = []
    for step, cell in result["steps"].items():
        thresholds += [
            abs(cell["overall"]["gain"] - js.DELTA[step]),
            abs(cell["overall"]["upper"] - js.DELTA[step]),
            abs(cell["overall"]["lower"]),
            abs(cell["over_control"]["lower"]),
            abs(cell["early"]["gain"] - js.DELTA_EARLY[step]),
            abs(cell["early"]["lower"]),
            abs(cell["early"]["lower"] + 0.20),
            abs(cell["overall"]["lower"] + 0.05),
            abs(cell["team_score"]["lower"] + 0.05),
            abs(cell["total"]["lower"] + 0.10),
            *(abs(gain + 0.20) for gain in cell["season_gains"].values()),
            abs(cell["over_operational_v5"]["overall"]["gain"] - js.CUMULATIVE_DELTA),
            abs(cell["over_operational_v5"]["overall"]["lower"]),
            abs(cell["over_operational_v5"]["early"]["lower"] + 0.20),
        ]
        # Amendment 2: the point estimates that B+ decides on.
        for scope in (cell, cell["over_operational_v5"]):
            thresholds += [
                abs(scope["team_score"]["gain"] - js.TEAM_SCORE_LIMIT),
                abs(scope["total"]["gain"] - js.TOTAL_LIMIT),
            ]
    for name, cell in result["controls"].items():
        step = next(s for s, n in js.CONTROL_OF_STEP.items() if n == name)
        thresholds += [
            abs(cell["gain"] - js.DELTA[step]),
            abs(cell["lower"]),
            abs(cell["p_holm"] - 0.05),
        ]
    return {
        "fold_mae_to_tie_boundary": min(boundary),
        "fold_mae_best_to_next": min(runner_up),
        "threshold": min(thresholds),
    }


@contextmanager
def _patched(*targets: tuple[object, str, object]):
    saved = [(module, name, getattr(module, name)) for module, name, _ in targets]
    try:
        for module, name, value in targets:
            setattr(module, name, value)
        yield
    finally:
        for module, name, value in saved:
            setattr(module, name, value)


def _significant(value):
    """JSON-safe copy keeping 6 significant digits: errors here are near 1e-15."""
    value = signals._json(value)
    if isinstance(value, dict):
        return {key: _significant(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_significant(item) for item in value]
    return float(f"{value:.6g}") if isinstance(value, float) else value


def numerics(inp) -> dict:
    suite = test_suite_warnings()
    recorder, bridge, seen = Recorder(), BridgeCheck(), {}
    look = runner.look

    def capture(*args, **kwargs):
        tables, seen["summary"] = look(*args, **kwargs)
        return tables, seen["summary"]

    with (
        _patched(
            (runner, "_fit_one", bridge),
            (evaluation, "_fit_one", bridge),
            (runner, "look", capture),
        ),
        recorder.recording(),
    ):
        runner.synthetic_run(inp)

    with Recorder().recording() as solving:
        solves = solve_check(runner.synthetic_inputs(inp))

    runs = {
        "f1_test_suite": suite["sites"],
        "synthetic_run": recorder.table(),
        "solve_recheck": solving.table(),
    }
    sites = [site for table in runs.values() for site in table]
    unchecked = sorted(
        {s["site"] for s in sites if not s["executions_rechecked"]}
        | {s["site"] for s in sites if s["unchecked_reasons"]}
    )
    margins = selection_margins(seen["summary"])
    states = max(
        (
            s.get("max_abs", 0.0)
            for s in runs["synthetic_run"]
            if s["site"].startswith("scripts/research/f1_rating_solver.py")
        ),
        default=0.0,
    )
    # A generous 100 points of forecast per unit of z bounds the state effect.
    mae_error = bridge.worst["max_abs_points"] + 100 * states
    failures = [
        f"non-finite or out-of-bound product at {s['site']}"
        for s in sites
        if not s.get("finite", True) or s.get("max_over_bound", 0.0) > 1
    ]
    if bridge.nonfinite or bridge.worst["max_over_cond_eps"] > 10:
        failures.append("bridge ridge fit differs from augmented least squares")
    if solves["nonfinite"] or solves["max_over_cond_eps"] > 10:
        failures.append("Cholesky solve differs from augmented least squares")
    could_change = bool(mae_error >= min(margins.values()))
    if could_change:
        failures.append("numerical differences reach the smallest decision margin")
    return _significant(
        {
            "hypothesis": "Apple Accelerate raises spurious floating-point flags",
            "tolerances": {
                "matrix_product": "n * eps * |A||B| elementwise",
                "solve_and_ridge": "relative difference within 10 * cond * eps",
            },
            "f1_test_suite": {"outcomes": suite["outcomes"]},
            "sites": runs,
            "bridge_ridge_fits": {
                "note": "heads._fit_one already filters RuntimeWarning; refitted here",
                "fits": bridge.fits,
                "nonfinite": bridge.nonfinite,
                **bridge.worst,
            },
            "solves": solves,
            "random_finite_matrices": random_matrix_check(),
            "synthetic_look_margins": margins,
            "forecast_error_bound_points": mae_error,
            "could_change_a_selection_or_decision": could_change,
            "unchecked_sites": unchecked,
            "failures": failures,
            "conclusions_conditional": bool(failures or unchecked),
        }
    )


# ------------------------------------------------------------------ run
def analyse(root: Path, storage: ResearchStorage) -> tuple[dict, dict]:
    """(deterministic receipts, seconds by part)."""
    clock: dict = {}

    def timed(name: str, function: Callable, *args):
        started = time.monotonic()
        result = function(*args)
        clock[name] = time.monotonic() - started
        return result

    pins = timed("pins", runner.input_pins, root)
    inp = timed("assemble", runner.assemble, root, storage)
    headline = pd.read_parquet(runner._verified_file(root, ridge.R0_PINS["headline"]))
    modules = {
        path: benchmarks._file_sha256(ledger.REPO_ROOT / path)
        for path in (SELF, *runner.MODULES)
    }
    receipts = {
        "input_hashes.json": {"inputs": pins, "modules": modules},
        "tier_sensitivity.json": runner._round(
            timed("tier_sensitivity", tier_sensitivity, inp)
        ),
        "control_assignments.json": runner._round(
            timed("control_assignments", control_assignments, inp)
        ),
        "fcs_composite.json": runner._round(timed("fcs_composite", fcs_composite, inp)),
        "p_c_diagnostic.json": runner._round(
            timed("p_c_diagnostic", p_c_diagnostic, inp)
        ),
        # This evidence predates Amendment 2: tiers learn from every season.
        "numerics.json": timed(
            "numerics", numerics, replace(inp, tier_z_term=inp.z_term)
        ),
        "power.json": timed(
            "power", lambda: power(proxy_games(headline, inp.postseason))
        ),
    }
    return receipts, clock


def publish(
    storage: ResearchStorage, commit: str, receipts: dict, telemetry: dict
) -> dict:
    """Create the stage once; a later run must reproduce every receipt."""
    data = {name: canonical_json(signals._json(v)) for name, v in receipts.items()}
    identity = f"f1-amendment2-analysis-{commit[:12]}"
    key = f"{runner.RUNS}/{identity}/analysis.json"
    body = canonical_json(signals._json(telemetry))
    if ridge._exists(storage, key):
        ref, payload = benchmarks.load_stage(storage, key)
        names = sorted(c["key"].rsplit("/", 1)[1] for c in payload["children"])
        if names != sorted(data):
            raise ValueError("The rerun produced different receipts")
        for name, value in data.items():
            if benchmarks.stage_child(storage, payload, name) != value:
                raise ValueError(f"{name} differs on rerun")
        rerun = {"stage_key": key, "stage_sha256": ref.sha256, "identical": names}
        storage.write(
            key=f"{runner.RUNS}/{identity}-rerun/receipt.json",
            data=canonical_json(rerun),
        )
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        telemetry_key = f"{runner.RUNS}/{identity}-rerun/telemetry-{stamp}.json"
    else:
        children = [
            storage.write(key=f"{runner.RUNS}/{identity}/{name}", data=value)
            for name, value in data.items()
        ]
        ref = storage.publish_stage(
            stage="analysis",
            identity=identity,
            children=children,
            metadata={"commit": commit, "scoring": False},
        )
        telemetry_key = f"{runner.RUNS}/{identity}/telemetry.json"
    storage.write(key=telemetry_key, data=body)
    return {"stage_key": key, "stage_sha256": ref.sha256, "telemetry": telemetry_key}


def summarize(receipts: dict) -> dict:
    """A compact view of the headline numbers."""
    tiers = receipts["tier_sensitivity.json"]["variants"]
    cells = receipts["power.json"]["cells"]
    numeric = receipts["numerics.json"]

    def brief(layer: dict) -> dict:
        return {
            "pause": layer["family_pause"][0],
            **{
                policy: {
                    **{
                        kind: [layer[f"policy_{policy}"][kind][a][0] for a in ARMS]
                        for kind in ("retain", "eligible")
                    },
                    "clean_survivor": layer[f"policy_{policy}"]["harm"]["clean"][0],
                }
                for policy in POLICIES
            },
        }

    return {
        "tier_2022": {
            variant: {
                role: {
                    tier: (cell["rho"], cell["v0"])
                    for tier, cell in seasons["2022"][role]["tiers"].items()
                    if tier in js.FBS_TIERS
                }
                for role in js.ROLES
            }
            for variant, seasons in tiers.items()
        },
        "power": {
            cell_id: {
                layer: brief(cell[layer])
                for layer in cell
                if layer in ("approximation", "exact")
            }
            for cell_id, cell in cells.items()
            if cell_id.startswith("default|1.0|")
            and cell_id.split("|")[2] in ("1.0", "2.0")
            and cell_id.split("|")[3] == "chain"
            and cell_id.split("|")[4] in ("unchanged", "at_limits", "beyond")
        },
        "largest_exact_minus_approximation": receipts["power.json"][
            "largest_exact_minus_approximation"
        ],
        "controls": {
            "P-A": receipts["control_assignments.json"]["P-A"],
            "P-B": {
                k: {x: v[x] for x in ("eligible", "unpermuted", "changed")}
                for k, v in receipts["control_assignments.json"]["P-B"].items()
            },
            "P-C": receipts["control_assignments.json"]["P-C"],
        },
        "fcs_composite": receipts["fcs_composite.json"]["summary"],
        "p_c_diagnostic": receipts["p_c_diagnostic.json"],
        "numerics": {
            key: numeric[key]
            for key in (
                "bridge_ridge_fits",
                "solves",
                "synthetic_look_margins",
                "forecast_error_bound_points",
                "unchecked_sites",
                "failures",
                "conclusions_conditional",
            )
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="publish nothing")
    parser.add_argument("--out", type=Path, help="with --dry-run, dump the JSON here")
    parser.add_argument("--record-tests", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.record_tests:
        record_tests(args.record_tests)
        return
    if args.out and not args.dry_run:
        parser.error("--out needs --dry-run")
    commit = None if args.dry_run else benchmarks._require_clean()
    storage = benchmarks._local_storage()
    receipts, seconds = analyse(runner._root(), storage)
    telemetry = {
        "recorded_at": datetime.now(UTC).isoformat(),
        "host": platform.node(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "libraries": {
            n: version(n) for n in ("numpy", "scipy", "pandas", "scikit-learn")
        },
        "seconds": seconds,
    }
    if args.dry_run:
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            for name, value in receipts.items():
                (args.out / name).write_bytes(canonical_json(signals._json(value)))
        print(json.dumps(signals._json(summarize(receipts) | {"seconds": seconds})))
        return
    print(json.dumps(publish(storage, commit, receipts, telemetry), indent=2))


if __name__ == "__main__":
    main()
