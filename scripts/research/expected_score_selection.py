"""V6 Increment 5: select the expected-score parent from frozen forecast pairs.

Contract: docs/plans/2026-12-13/expected-score-selection.md.

    uv run python -m scripts.research.expected_score_selection preflight
    uv run python -m scripts.research.expected_score_selection declare [--preflight-stage KEY]
    uv run python -m scripts.research.expected_score_selection score
    uv run python -m scripts.research.expected_score_selection report

Nothing is fitted. `preflight` verifies the pinned inputs and computes no forecast
error. `score` registers the family's single ledger look before any candidate
statistic; an interrupted run resumes. `report` recomputes the same run and
registers no look. Local lab storage only.

One choice the contract leaves open: in the prior-game bands a game takes the
smaller of its two teams' prior_games, so all three targets share one rule.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml

from cks_picks_cfb.ratings_lab import ledger, multiple_comparisons
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    BlockIndex,
    block_index_matrix,
    paired_summary,
)
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as increment4
from scripts.research.replay_frozen_p3 import _verified_file

FAMILY = "v6_expected_score_selection"
ARM = "expected_score_pairs"
CONTRACT = "docs/plans/2026-12-13/expected-score-selection.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/expected_score_selection.json"
MODULES = (
    "scripts/research/expected_score_selection.py",
    "src/cks_picks_cfb/ratings_lab/multiple_comparisons.py",
    "scripts/research/success_rate_ridge.py",
    "scripts/research/simple_benchmarks.py",
    "scripts/research/replay_frozen_p3.py",
    "scripts/research/repeatable_signals.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
    "src/cks_picks_cfb/ratings_lab/artifacts.py",
    "src/cks_picks_cfb/ratings_lab/ledger.py",
)
RUNS = benchmarks.RUNS
KEYS = increment4.KEYS
SCORED = increment4.SCORED
BANDS = increment4.BANDS
POPULATIONS = {"fbs_fbs": 2998, "fbs_fcs": 485}  # 3,483 games, 2022-2025
REPLICATES = 2000
SEEDS = {"bootstrap": DEFAULT_SEED, "replicates": REPLICATES}
TOL = 1e-9
SEASON_LIMIT = 0.10
EARLY_WEEK = 4
MCS_ALPHA = 0.10
MIN_EARLIER_FOLDS = 3
TARGETS = ("team", "total", "margin")
CANDIDATES = ("r1", "blend_eq", "p3_r1_composite")  # also the fixed tie order
PLACEBOS = ("control", "blend_control", "p3_control_composite")  # same order
FALLBACK = "v5"
ARMS = (FALLBACK, "r0", *CANDIDATES, *PLACEBOS)
COMPONENTS = {
    "v5": ("v5",),
    "r1": ("r1",),
    "blend_eq": ("r1", "v5"),
    "p3_r1_composite": ("p3_margin", "r1"),
}
FORMULAS = {
    "v5": "H = v5_home, A = v5_away",
    "r1": "H = r1_home, A = r1_away",
    "blend_eq": "H = (r1_home + v5_home) / 2, A = (r1_away + v5_away) / 2",
    "p3_r1_composite": (
        "M = p3_margin, T = r1_home + r1_away, H = (T + M) / 2, A = (T - M) / 2"
    ),
}
PINS = {
    "team_rows": benchmarks._pin(
        f"output/{RUNS}/success-rate-ridge-ff40b1ab17d0/team_rows.parquet",
        "a2d1cdebe7e4625418aa681ddb7acc946903228543d1faed9423886424fae69c",
    ),
    "headline": increment4.R0_PINS["headline"],
    "p3": benchmarks.P3_PIN,
    # availability only; never a metric
    "early": increment4.R0_PINS["early"],
    "v5_early": benchmarks.V5_PINS["early"],
    "v5_headline": benchmarks.V5_PINS["headline"],
}
# The contract's "Declared locus and power" table, verbatim. Diagnostic only.
POWER = {
    "rule": "MDE = 2.8 x season-week block SE",
    "r1": {
        "location": "Home-team rows (V5 home bias +1.49, R1 +0.53)",
        "vs_v5": {"proxy_se": 0.0697, "mde": 0.195, "basis": "Increment 4, realized"},
        "vs_placebo": {
            "proxy_se": 0.0202,
            "mde": 0.057,
            "basis": "Increment 4, R1 vs R0",
        },
    },
    "blend_eq": {
        "location": "Games where V5 and R1 disagree most",
        "vs_v5": {
            "proxy_se": 0.035,
            "mde": 0.098,
            "basis": "half of R1's; assumption",
        },
        "vs_placebo": {"proxy_se": 0.010, "mde": 0.028, "basis": "same assumption"},
    },
    "p3_r1_composite": {
        "location": "Weeks <= 4 and cross-tier games (P3's documented gain)",
        "vs_v5": {"proxy_se": 0.0697, "mde": 0.195, "basis": "borrowed; unmeasured"},
        "vs_placebo": {
            "proxy_se": 0.0202,
            "mde": 0.057,
            "basis": "borrowed; unmeasured",
        },
    },
}
PAUSE_STATEMENT = (
    "The look did not establish an incremental benefit from success-rate information."
)


def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


# ------------------------------------------------------------------ inputs
def input_pins(root: Path) -> dict[str, str]:
    """Every pinned input, verified, as root-relative path -> SHA-256."""
    for pin in PINS.values():
        _verified_file(root, pin)
    return {pin["path"]: pin["sha256"] for pin in PINS.values()}


def _read(root: Path, name: str, columns: list[str] | None = None) -> pd.DataFrame:
    path = _verified_file(root, PINS[name])
    return increment4.require_seasons(pq.read_table(path, columns=columns).to_pandas())


def assemble(root: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Increment 4's team rows, the headline predictions and the frozen P3."""
    return _read(root, "team_rows"), _read(root, "headline"), _read(root, "p3")


def build_games(
    rows: pd.DataFrame, predictions: pd.DataFrame, p3: pd.DataFrame
) -> tuple[pd.DataFrame, dict]:
    """One row per headline game, refusing any lost, duplicated or unequal row."""
    for frame in (rows, predictions, p3):
        increment4.require_seasons(frame)
    rows = rows.loc[rows.season.isin(SCORED)]
    if (
        rows.duplicated([*KEYS, "role"]).any()
        or not rows.role.isin(["home", "away"]).all()
    ):
        raise ValueError("Duplicated or unknown-role team rows")
    if predictions.duplicated(KEYS).any() or p3.duplicated(increment4.GAME).any():
        raise ValueError("Duplicated game rows in the predictions or P3 file")

    per_side = ["team", "population", "p3_margin", "actual", "prior_games"]
    per_side += ["v5", "r0", "r1", "control"]
    home, away = (
        rows.loc[rows.role.eq(side), [*KEYS, *per_side]] for side in ("home", "away")
    )
    reference = predictions[
        [*KEYS, "home_team", "away_team", "population", "p3_margin"]
        + ["v5_home", "v5_away", "ridge_home", "ridge_away"]
        + ["home_points", "away_points"]
    ].rename(columns=lambda c: c if c in KEYS else f"ref_{c}")
    frozen = p3[[*increment4.GAME, "actual_margin", "fbs_vs_fbs", "p3"]]

    def join(left, right, keys, message, **kwargs):
        out = left.merge(
            right,
            on=keys,
            how="outer",
            validate="one_to_one",
            indicator=True,
            **kwargs,
        )
        if not out._merge.eq("both").all():
            bad = out.loc[out._merge.ne("both"), [*keys, "_merge"]].head()
            raise ValueError(f"{message}\n{bad}")
        return out.drop(columns="_merge")

    games = join(
        home,
        away,
        KEYS,
        "A game is missing its home or away row",
        suffixes=("_home", "_away"),
    )
    games = join(
        games, reference, KEYS, "Team rows and headline predictions differ in keys"
    )
    games = join(games, frozen, increment4.GAME, "P3 and headline differ in keys")
    games = games.sort_values(KEYS, ignore_index=True)

    for side in ("home", "away"):
        same = games[f"team_{side}"].eq(games[f"ref_{side}_team"]) & games[
            f"population_{side}"
        ].eq(games.ref_population)
        if not same.all():
            raise ValueError(f"{side} team or population differs from the headline")
    if not games.fbs_vs_fbs.astype(bool).eq(games.ref_population.eq("fbs_fbs")).all():
        raise ValueError("P3 population flag differs from the headline")

    margin = games.ref_home_points - games.ref_away_points
    pairs = {"p3_vs_headline_margin": (games.p3, games.ref_p3_margin)}
    pairs["p3_actual_margin"] = (games.actual_margin, margin)
    for side in ("home", "away"):
        pairs |= {
            f"{side}_p3_margin": (games[f"p3_margin_{side}"], games.ref_p3_margin),
            f"{side}_v5": (games[f"v5_{side}"], games[f"ref_v5_{side}"]),
            f"{side}_r0": (games[f"r0_{side}"], games[f"ref_ridge_{side}"]),
            f"{side}_actual": (games[f"actual_{side}"], games[f"ref_{side}_points"]),
        }
    gaps = {}
    for name, (left, right) in pairs.items():
        gap = (left - right).abs().to_numpy(float)
        if not (gap <= TOL).all():  # also refuses NaN
            raise ValueError(f"Parity: {name} differs across inputs")
        gaps[name] = float(gap.max())

    games = games.assign(
        home_team=games.ref_home_team,
        away_team=games.ref_away_team,
        population=games.ref_population,
        p3_margin=games.ref_p3_margin,
    )
    counts = games.population.value_counts().to_dict()
    if counts != POPULATIONS:
        raise ValueError(f"Expected {POPULATIONS} games, found {counts}")
    forecasts = [
        f"{arm}_{side}"
        for arm in ("v5", "r0", "r1", "control", "actual")
        for side in ("home", "away")
    ]
    if not np.isfinite(games[[*forecasts, "p3_margin"]].to_numpy(float)).all():
        raise ValueError("Nonfinite or missing forecast or score")
    columns = [*KEYS, "home_team", "away_team", "population", "p3_margin"]
    columns += ["prior_games_home", "prior_games_away", *forecasts]
    parity = {"games": len(games), "populations": counts, "max_abs_difference": gaps}
    return games[columns], parity


def build_pairs(games: pd.DataFrame) -> pd.DataFrame:
    """Home and away expected scores of every arm."""
    out = games.copy()
    for side in ("home", "away"):
        out[f"blend_eq_{side}"] = (out[f"r1_{side}"] + out[f"v5_{side}"]) / 2
        out[f"blend_control_{side}"] = (out[f"control_{side}"] + out[f"v5_{side}"]) / 2
    for name, source in (
        ("p3_r1_composite", "r1"),
        ("p3_control_composite", "control"),
    ):
        total = out[f"{source}_home"] + out[f"{source}_away"]
        out[f"{name}_home"] = (total + out.p3_margin) / 2
        out[f"{name}_away"] = (total - out.p3_margin) / 2
    return out


def check_identities(pairs: pd.DataFrame) -> dict:
    """Composite H - A = M = p3_margin and H + A = T = its source's total."""
    out = {}
    for name, source in (
        ("p3_r1_composite", "r1"),
        ("p3_control_composite", "control"),
    ):
        home, away = pairs[f"{name}_home"], pairs[f"{name}_away"]
        gaps = {
            "margin": (home - away - pairs.p3_margin).abs(),
            "total": (
                home + away - pairs[f"{source}_home"] - pairs[f"{source}_away"]
            ).abs(),
        }
        for target, gap in gaps.items():
            if not (gap <= TOL).all():
                raise ValueError(f"{name} {target} identity failed")
        out[name] = {target: float(gap.max()) for target, gap in gaps.items()}
    return out


# ------------------------------------------------------------------ qualification
def qualification(root: Path) -> dict:
    """Out-of-fold seasons per component in pinned files, and each parent's status."""
    sources = {
        "v5": [("v5_early", "prediction"), ("v5_headline", "prediction")],
        "r0": [("early", "ridge_home"), ("headline", "ridge_home")],
        "p3_margin": [("early", "p3_margin"), ("headline", "p3_margin")],
        "r1": [("team_rows", "r1")],
        "control": [("team_rows", "control")],
    }
    components = {}
    for component, files in sources.items():
        seasons: set[int] = set()
        for name, column in files:
            frame = _read(root, name, ["season", column])
            seasons |= set(map(int, frame.loc[frame[column].notna(), "season"]))
        components[component] = sorted(seasons)
    parents = {}
    for parent, parts in COMPONENTS.items():
        folds = set.intersection(*(set(components[part]) for part in parts))
        earlier = {
            str(season): sorted(f for f in folds if f < season) for season in SCORED
        }
        short = any(len(v) < MIN_EARLIER_FOLDS for v in earlier.values())
        parents[parent] = {
            "status": "blocked" if short else "eligible",
            "earlier_seasons": earlier,
            "fold_counts": {season: len(v) for season, v in earlier.items()},
        }
    return {
        "components": components,
        "parents": parents,
        "minimum_earlier_folds": MIN_EARLIER_FOLDS,
        "note": "F5 also waits for the finalist freeze.",
    }


# ------------------------------------------------------------------ rules
def shared_index(games: pd.DataFrame) -> tuple[np.ndarray, BlockIndex]:
    """Season-week blocks and the one index matrix every arm shares."""
    blocks = (games.season.astype(str) + "-" + games.week.astype(str)).to_numpy()
    return blocks, block_index_matrix(blocks, REPLICATES, DEFAULT_SEED)


def _summary(diff, games: pd.DataFrame, blocks, index: BlockIndex) -> dict:
    return paired_summary(diff, blocks, index, games.home_team, games.away_team)


def _worse_by(games: pd.DataFrame, arm: str) -> dict[str, float]:
    """Arm MAE minus V5 MAE per target; positive is worse."""
    ours = increment4._losses(games, arm)
    base = increment4._losses(games, FALLBACK)
    return {t: float(ours[t].mean() - base[t].mean()) for t in TARGETS}


def gates(games: pd.DataFrame, arm: str, blocks, index: BlockIndex) -> dict:
    """E1-E3 against V5 on FBS-vs-FBS games."""
    games = games.loc[games.population.eq("fbs_fbs")]
    gain = (
        increment4._losses(games, FALLBACK)["team"]
        - increment4._losses(games, arm)["team"]
    )
    summary = _summary(gain, games, blocks, index)
    seasons = {str(s): _worse_by(g, arm) for s, g in games.groupby("season")}
    early = games.loc[games.week.le(EARLY_WEEK)]
    early_worse = _worse_by(early, arm)
    out = {
        "E1": {
            "gain": summary["mean_diff"],
            "block_ci95": summary["block_ci95"],
            "passed": summary["block_ci95"][0] > 0,
        },
        "E2": {
            "limit": SEASON_LIMIT,
            "worse_by": seasons,
            "passed": all(
                v <= SEASON_LIMIT + TOL
                for season in seasons.values()
                for v in season.values()
            ),
        },
        "E3": {
            "games": len(early),
            "worse_by": early_worse,
            "passed": all(v <= TOL for v in early_worse.values()),
        },
    }
    out["passed"] = all(out[gate]["passed"] for gate in ("E1", "E2", "E3"))
    return out


def select(games: pd.DataFrame, arms: tuple[str, ...], blocks, index) -> dict:
    """The winner rule over `arms`, listed in the fixed tie order."""
    games = games.loc[games.population.eq("fbs_fbs")]
    results = {arm: gates(games, arm, blocks, index) for arm in arms}
    eligible = [arm for arm in arms if results[arm]["passed"]]
    out = {"gates": results, "eligible": eligible, "leader": None, "tied": []}
    if not eligible:
        return out | {"winner": FALLBACK}
    losses = {arm: increment4._losses(games, arm) for arm in eligible}
    mae = {a: {t: losses[a][t].mean() for t in TARGETS} for a in eligible}
    leader = min(eligible, key=lambda arm: mae[arm]["team"])
    tied = []
    for arm in eligible:
        gap = losses[arm]["team"] - losses[leader]["team"]
        lower, upper = _summary(gap, games, blocks, index)["block_ci95"]
        if arm == leader or lower <= 0 <= upper:
            tied.append(arm)
    best = tied
    for target in ("margin", "total"):
        low = min(mae[arm][target] for arm in best)
        best = [arm for arm in best if mae[arm][target] <= low + TOL]
    return out | {"leader": leader, "tied": tied, "winner": best[0]}


def placebo_check(games: pd.DataFrame, winner: str, blocks, index) -> dict:
    """The winner must beat its own placebo counterpart on team-score MAE."""
    if winner == FALLBACK:
        return {"tested": False, "counterpart": None, "passed": None}
    games = games.loc[games.population.eq("fbs_fbs")]
    counterpart = PLACEBOS[CANDIDATES.index(winner)]
    gain = (
        increment4._losses(games, counterpart)["team"]
        - increment4._losses(games, winner)["team"]
    )
    summary = _summary(gain, games, blocks, index)
    return {
        "tested": True,
        "counterpart": counterpart,
        "comparison": summary,
        "passed": summary["block_ci95"][0] > 0,
    }


def disposition(selection: dict, placebo: dict, check: dict) -> dict:
    winner = selection["winner"]
    if winner == FALLBACK:
        outcome = "v5_fallback"
    else:
        outcome = "provisional_parent" if check["passed"] else "paused_for_diagnosis"
    cleared = [a for a, result in placebo["gates"].items() if result["passed"]]
    return {
        "real_winner": winner,
        "outcome": outcome,
        "retained_parent": winner if outcome == "provisional_parent" else FALLBACK,
        "statement": PAUSE_STATEMENT if outcome == "paused_for_diagnosis" else None,
        "placebo_winner": placebo["winner"],
        "placebos_clearing_v5_gates": cleared,
        # Amendment 16: a placebo that clears the V5 gates rules out adoption.
        "amendment_16_blocks_adoption": bool(cleared),
        "exploratory": True,
        "note": "A provisional research parent only; nothing is adopted or served.",
    }


def parent_table(pairs: pd.DataFrame, result: dict) -> pd.DataFrame:
    """The retained parent's H and A for all games."""
    arm = result["retained_parent"]
    home, away = pairs[f"{arm}_home"], pairs[f"{arm}_away"]
    return pairs[[*KEYS, "home_team", "away_team", "population"]].assign(
        H=home,
        A=away,
        margin=home - away,
        total=home + away,
        candidate_id=arm,
        outcome=result["outcome"],
    )


# ------------------------------------------------------------------ reported
def _maes(games: pd.DataFrame) -> dict:
    """MAE per target of V5, R0 and the candidates; P3 on margin only."""
    out: dict = {"games": len(games)}
    for arm in (FALLBACK, "r0", *CANDIDATES):
        losses = increment4._losses(games, arm)
        out[arm] = {t: losses[t].mean() for t in TARGETS}
    margin = games.actual_home - games.actual_away
    out["p3"] = {"margin": (games.p3_margin - margin).abs().mean()}
    return out


def _cancellation(games: pd.DataFrame, arm: str) -> dict:
    home, away = increment4._errors(games, arm)
    team, total = home.abs() + away.abs(), (home + away).abs()
    return {
        "opposite_sign_share": (home * away < 0).mean(),
        "summed_absolute_team_error": team.mean(),
        "cancellation": (team - total).mean(),
        "total_absolute_error": total.mean(),
    }


def metrics(pairs: pd.DataFrame, blocks, index: BlockIndex) -> dict:
    """Everything reported that decides nothing."""
    fbs = pairs.loc[pairs.population.eq("fbs_fbs")]
    losses = {arm: increment4._losses(fbs, arm) for arm in ARMS}
    p3_margin = (fbs.p3_margin - (fbs.actual_home - fbs.actual_away)).abs()
    losses["p3"] = {"margin": p3_margin}

    def gain(comparator: str, arm: str, target: str) -> dict:
        diff = losses[comparator][target] - losses[arm][target]
        return _summary(diff, fbs, blocks, index) | {
            "comparator_mae": losses[comparator][target].mean(),
            "arm_mae": losses[arm][target].mean(),
        }

    comparisons = {
        arm: {
            **{
                base: {t: gain(base, arm, t) for t in TARGETS}
                for base in (FALLBACK, "r0")
            },
            "p3": {"margin": gain("p3", arm, "margin")},
        }
        for arm in CANDIDATES
    }
    comparisons["p3_r1_composite"]["p3"]["identity"] = (
        "composite margin equals p3_margin by construction"
    )
    prior = fbs[["prior_games_home", "prior_games_away"]].min(axis=1)
    reported = (FALLBACK, "r0", *CANDIDATES)
    return {
        "comparisons": comparisons,
        "by_season": {str(s): _maes(g) for s, g in fbs.groupby("season")},
        "weeks_le_4": _maes(fbs.loc[fbs.week.le(EARLY_WEEK)]),
        "by_prior_games_minimum_of_the_two_teams": {
            band: _maes(fbs.loc[prior.between(low, high)])
            for band, (low, high) in BANDS.items()
        },
        "signed_bias_by_role": {
            arm: {
                side: (fbs[f"{arm}_{side}"] - fbs[f"actual_{side}"]).mean()
                for side in ("home", "away")
            }
            for arm in reported
        },
        "total_error_cancellation": {arm: _cancellation(fbs, arm) for arm in reported},
        "fbs_fcs": _maes(pairs.loc[pairs.population.eq("fbs_fcs")]),
        "negative_team_means": {
            arm: {
                population: int(
                    (games[[f"{arm}_home", f"{arm}_away"]] < 0).to_numpy().sum()
                )
                for population, games in pairs.groupby("population")
            }
            for arm in ARMS
        },
        "spa": multiple_comparisons.spa(
            losses[FALLBACK]["team"].to_numpy(float),
            {a: losses[a]["team"].to_numpy(float) for a in CANDIDATES},
            blocks,
            index,
        ),
        "mcs": multiple_comparisons.mcs(
            {a: losses[a]["team"].to_numpy(float) for a in (FALLBACK, *CANDIDATES)},
            blocks,
            index,
            alpha=MCS_ALPHA,
        ),
    }


def evaluate(pairs: pd.DataFrame, folds: dict) -> dict:
    """Both selections, the pause rule, the disposition and the reported tables."""
    fbs = pairs.loc[pairs.population.eq("fbs_fbs")]
    blocks, index = shared_index(fbs)
    selection = select(fbs, CANDIDATES, blocks, index)
    placebo = select(fbs, PLACEBOS, blocks, index)
    check = placebo_check(fbs, selection["winner"], blocks, index)
    result = disposition(selection, placebo, check)
    parent, winner = result["retained_parent"], result["real_winner"]
    return signals._json(
        {
            "disposition": result,
            "selection": selection,
            "placebo_selection": placebo,
            "placebo_check": check,
            "qualification": {
                "parent": parent,
                **folds["parents"][parent],
                "real_winner_status": folds["parents"][winner]["status"],
                "components": folds["components"],
                "all_parents": folds["parents"],
                "note": folds["note"],
            },
            "declared_power": POWER,
            **metrics(pairs, blocks, index),
        }
    )


# ------------------------------------------------------------------ preflight
def preflight(root: Path) -> dict:
    """Pins, parity, counts, identities and folds; scores no forecast."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    inputs = input_pins(root)
    games, parity = build_games(*assemble(root))
    modules = _module_sha256()
    receipts = {
        "parity.json": parity,
        "identities.json": check_identities(build_pairs(games)),
        "qualification.json": qualification(root),
        "input_hashes.json": {"inputs": inputs, "modules": modules},
        "power.json": POWER,
    }
    identity = f"expected-score-selection-preflight-{commit[:12]}"
    children = [
        storage.write(key=f"{RUNS}/{identity}/{name}", data=canonical_json(value))
        for name, value in receipts.items()
    ]
    stage = storage.publish_stage(
        stage="preflight",
        identity=identity,
        children=children,
        metadata={
            "commit": commit,
            "module_sha256": modules,
            "input_sha256": inputs,
            "power": POWER,
        },
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256}


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], preflight_meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "family": FAMILY,
        "preflight_stage": stage,
        "modules": preflight_meta["module_sha256"],
        "inputs": preflight_meta["input_sha256"],
        "seeds": SEEDS,
        "candidates": list(CANDIDATES),
        "placebos": list(PLACEBOS),
        "gates": {
            "season_limit": SEASON_LIMIT,
            "early_max_week": EARLY_WEEK,
            "tolerance": TOL,
            "mcs_alpha": MCS_ALPHA,
        },
        "power": preflight_meta["power"],
    }


def declare(preflight_key: str | None = None) -> dict:
    """Write CONFIG from a preflight stage; registers and computes nothing."""
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = (
            f"{RUNS}/expected-score-selection-preflight-{commit[:12]}/preflight.json"
        )
    ref, payload = benchmarks.load_stage(storage, preflight_key)
    meta = payload["metadata"]
    if meta["module_sha256"] != _module_sha256():
        raise ValueError("Modules changed since this preflight")
    config = build_config({"key": ref.key, "sha256": ref.sha256}, meta)
    CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def check_declaration(root: Path, config: dict, preflight_meta: dict) -> None:
    """Config, preflight stage, disk, HEAD and pinned inputs all agree."""
    if config != build_config(config["preflight_stage"], preflight_meta):
        raise ValueError("CONFIG differs from the preflight stage or the constants")
    if set(config["modules"]) != set(MODULES):
        raise ValueError("CONFIG modules must name the runner and its dependencies")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    if config["inputs"] != input_pins(root):
        raise ValueError("CONFIG inputs differ from the pinned inputs")


# ------------------------------------------------------------------ score
def run(root: Path, *, report: bool) -> dict:
    """The one look, or its recomputation; create-once writes enforce identity."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    if not CONFIG.exists():
        raise RuntimeError(f"Missing {CONFIG}")
    config = json.loads(CONFIG.read_text())
    _, payload = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    check_declaration(root, config, payload["metadata"])
    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    run_id = f"expected-score-selection-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
    }
    declared = {
        "candidates": list(CANDIDATES),
        "control_arms": list(PLACEBOS),
        "seasons": list(SCORED),
        "seeds": SEEDS,
        "contract_results": CONTRACT,
        "output_prefix": prefix,
        **hashes,
    }

    looks = ledger.read_all(storage, protocol_id)
    family = [e for e in looks if e["family"] == FAMILY]
    if report and not family:
        raise ValueError(f"{FAMILY} has no registered look; report registers none")
    # Data checks and forecasts only: a parity failure registers no look.
    games, _ = build_games(*assemble(root))
    pairs = build_pairs(games)
    check_identities(pairs)
    folds = qualification(root)
    if not family:
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=run_id,
                commit=commit,
                protocol_hash=sha256(protocol_bytes),
                family=FAMILY,
                arm=ARM,
                look_count=len(looks) + 1,
                protocol_id=protocol_id,
                metadata=declared,
            ),
        )
        family = [
            e for e in ledger.read_all(storage, protocol_id) if e["family"] == FAMILY
        ]
    if len(family) != 1:
        raise ValueError(f"{FAMILY} has {len(family)} looks; expected exactly one")
    (entry,) = family
    if (entry["run_id"], entry["commit"], entry["metadata"]) != (
        run_id,
        commit,
        declared,
    ):
        raise ValueError(
            f"Registered look {entry['run_id']} differs from this commit and "
            "declaration; refusing to resume"
        )
    if not report and increment4._exists(storage, f"{prefix}scoring.json"):
        raise ValueError(f"{run_id} is complete; a second scoring look is refused")

    def write(name: str, data: bytes):
        return storage.write(key=f"{prefix}{name}", data=data)

    saved = [write("pairs.parquet", benchmarks._parquet(pairs))]
    summary = evaluate(pairs, folds)
    result = summary["disposition"]
    parent = parent_table(pairs, result)
    sidecar = {
        "candidate_id": result["retained_parent"],
        "outcome": result["outcome"],
        "formula": FORMULAS[result["retained_parent"]],
        "source_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
        "control_outcome": {
            "placebo_check": summary["placebo_check"],
            "placebo_winner": result["placebo_winner"],
            "placebos_clearing_v5_gates": result["placebos_clearing_v5_gates"],
        },
    }
    saved += [
        write("provisional_parent.parquet", benchmarks._parquet(parent)),
        write("provisional_parent.json", canonical_json(sidecar)),
        write("metrics.json", canonical_json(summary)),
    ]
    stage = storage.publish_stage(
        stage="scoring",
        identity=run_id,
        children=saved,
        metadata={"ledger_entry": entry, "commit": commit, **hashes},
    )
    return {
        "run_id": run_id,
        "outputs": [ref.as_dict() for ref in (*saved, stage)],
        "look_count": entry["look_count"],
        "disposition": result,
        "placebo": summary["placebo_check"],
        "qualification": summary["qualification"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight", help="verify inputs; scores nothing")
    pin = commands.add_parser("declare", help="write CONFIG from a preflight stage")
    pin.add_argument("--preflight-stage")
    commands.add_parser("score", help="register the single ledger look and score")
    commands.add_parser("report", help="recompute the registered run; no new look")
    args = parser.parse_args()
    if args.command == "declare":
        result = declare(args.preflight_stage)
    else:
        root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
        if args.command == "preflight":
            result = preflight(root)
        else:
            result = run(root, report=args.command == "report")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
