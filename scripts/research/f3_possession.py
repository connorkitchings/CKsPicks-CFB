"""V6 F3: possession-based corrections to the frozen scores-only ridge.

Contract: docs/plans/2026-12-14/f3-possession-team-score.md.

    uv run python -m scripts.research.f3_possession preflight
    uv run python -m scripts.research.f3_possession declare [--preflight-stage KEY]
    uv run python -m scripts.research.f3_possession score
    uv run python -m scripts.research.f3_possession report

`preflight` fits no correction and computes no candidate forecast or performance.
`score` registers the family's single ledger look before any candidate statistic;
an interrupted run resumes. `report` recomputes the same run and registers no look.
Local lab storage only. Every gain is comparator MAE minus candidate MAE.
"""

from __future__ import annotations

import argparse
import io
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml
from scipy import stats

from cks_picks_cfb.ratings_lab import ledger, multiple_comparisons
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchStorage,
    canonical_json,
    sha256,
)
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    BlockIndex,
    block_bootstrap,
    block_index_matrix,
    mde,
    paired_summary,
)
from scripts.research import expected_score_selection as selection
from scripts.research import possession_preflight as coverage_audit
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmark_models as models
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as ridge
from scripts.research.replay_frozen_p3 import REFERENCE, _verified_file

FAMILY = "v6_f3_possession"
ARM = "possession_corrections"
EXPECTED_LOOK = 8
CONTRACT = "docs/plans/2026-12-14/f3-possession-team-score.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/f3_possession.json"
MODULES = (
    "scripts/research/f3_possession.py",
    "scripts/research/repeatable_signals.py",
    "scripts/research/possession_preflight.py",
    "scripts/research/success_rate_ridge.py",
    "scripts/research/simple_benchmarks.py",
    "scripts/research/simple_benchmark_models.py",
    "scripts/research/expected_score_selection.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
    "src/cks_picks_cfb/ratings_lab/multiple_comparisons.py",
)
RUNS = benchmarks.RUNS

K, MIN_N = 4, 2
MEASURES = ("ppp", "opportunity_creation", "finishing")
UNITS = ("offense", "defense")
_PPP = (("ppp", "offense"), ("ppp", "defense"))
_CREATION = (
    ("opportunity_creation", "offense"),
    ("opportunity_creation", "defense"),
)
TERMS = {
    "a": _PPP,
    "b": _PPP + _CREATION,
    "c": _PPP + _CREATION + (("finishing", "offense"),),
}
PREDICTIVE_TERMS = TERMS["c"]
DESCRIPTIVE = {"a_offense": _PPP[:1], "a_defense": _PPP[1:]}
ARMS = ("a", "b", "c")
PRECEDING = {"a": "r0", "b": "a", "c": "b"}
PLACEBO_MEASURE = {"a": "ppp", "b": "opportunity_creation", "c": "finishing"}
PLACEBOS = tuple(f"p_{arm}" for arm in ARMS)
REPORTED = ("r0", *ARMS, *PLACEBOS, *DESCRIPTIVE, "v5", "r1")

DELTAS = {"a": 0.05, "b": 0.02, "c": 0.02}
CUMULATIVE_DELTA = 0.05
SEASON_LIMIT = 0.10
ALPHA = 0.05
TOL = 1e-9
REPLICATES = 2000
PLACEBO_SEED = 20261214
SEEDS = {
    "bootstrap": DEFAULT_SEED,
    "replicates": REPLICATES,
    "placebo": PLACEBO_SEED,
}
SCORED = (2022, 2023, 2024, 2025)
TRAIN_ONLY = (2018, 2019, 2021)
BANDS = {"0-1": (0, 1), "2-3": (2, 3), "4-5": (4, 5), "6-7": (6, 7), "8+": (8, np.inf)}
GATED_BANDS = ("2-3", "4-5", "6-7", "8+")
POOLED_FLOOR, BAND_FLOOR = 0.70, 0.50
EARLY_WEEK = 4
AVAILABILITY_RULES = (
    "opportunity_creation",
    "finishing_game_drop",
    "starting_field_position",
)

_HEX = "output/ratings-lab/v1/runs"
INCREMENT4_ROWS = benchmarks._pin(
    f"{_HEX}/success-rate-ridge-ff40b1ab17d0/team_rows.parquet",
    "a2d1cdebe7e4625418aa681ddb7acc946903228543d1faed9423886424fae69c",
)
INCREMENT4_METRICS = benchmarks._pin(
    f"{_HEX}/success-rate-ridge-ff40b1ab17d0/metrics.json",
    "554e12a27a3b529a3d11791e7542a7929a1f3669ff18d87c7d64fb05d98c9b21",
)
COVERAGE_STAGE = {
    "key": f"{RUNS}/possession-preflight-08c448d5813e/preflight.json",
    "sha256": "f2e685ca6e0812db71d078db478a8215eadf56d5c4d64e6e9ef7ec226ab7263b",
}

_json = signals._json


def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


def _season_week(frame: pd.DataFrame) -> np.ndarray:
    return (frame.season.astype(str) + "-" + frame.week.astype(str)).to_numpy()


# ------------------------------------------------------------------ weekly table
def weekly_terms(values: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Every (season, week) cutoff and FBS team-unit with a window game.

    Per measure: the adjusted value `a`, usable games `_n`, cause `_why`, the value
    less the equal-weight FBS mean `_x`, and the active weight `_w`. `N` counts all
    window games.
    """
    ridge.require_seasons(games)
    fbs_values = values.loc[values.population.eq("fbs_fbs")]
    fbs_games = games.loc[games.population.eq("fbs_fbs")]
    keys = ["team", "unit"]
    parts = []
    for (season, week), cutoff in (
        games.groupby(["season", "week"]).kickoff_utc.min().items()
    ):
        ids = ridge._window(fbs_games.loc[fbs_games.season.eq(season)], week, cutoff)
        window = fbs_values.loc[
            fbs_values.season.eq(season) & fbs_values.game_id.isin(ids)
        ]
        if window.empty:
            continue
        frame = window.groupby(keys).size().to_frame("N")
        for measure in MEASURES:
            why = f"{measure}_why"
            if window[why].notna().all():  # nothing to adjust
                part = window.groupby(keys)[why].agg(signals._cause).to_frame()
                part[measure] = np.nan
            else:
                part = signals.window_inputs(window, measure)[[measure, why]]
            usable = window.loc[window[why].isna()].groupby(keys).size()
            frame[measure] = part[measure]
            frame[why] = part[why]
            frame[f"{measure}_n"] = usable.reindex(frame.index).fillna(0).astype(int)
        parts.append(frame.reset_index().assign(season=int(season), week=int(week)))
    out = pd.concat(parts, ignore_index=True)
    out = out.sort_values(["season", "week", *keys], ignore_index=True)
    for measure in MEASURES:
        center = out.groupby(["season", "week", "unit"])[measure].transform("mean")
        n = out[f"{measure}_n"]
        out[f"{measure}_x"] = out[measure] - center
        active = n.ge(MIN_N) & out[measure].notna()
        out[f"{measure}_w"] = np.where(active, n / (n + K), 0.0)
    return out


# ------------------------------------------------------------------ team rows
def schedule_rows(games: pd.DataFrame) -> pd.DataFrame:
    """One row per scheduled game side, FCS sides included."""
    ridge.require_seasons(games)
    rows = pd.concat(
        games[["season", "week", "game_id", "population"]].assign(
            role=side,
            team=games[f"{side}_team"],
            opponent=games[f"{other}_team"],
            fbs=games[f"{side}_fbs"].astype(bool),
            opponent_fbs=games[f"{other}_fbs"].astype(bool),
        )
        for side, other in (("home", "away"), ("away", "home"))
    )
    return rows.sort_values(["season", "week", "game_id", "role"], ignore_index=True)


def base_rows(games: pd.DataFrame, predictions: pd.DataFrame) -> pd.DataFrame:
    """The pinned R0 team rows with opponent and venue sign."""
    rows = ridge.team_rows(predictions)
    meta = games[[*ridge.KEYS, "neutral", "home_team", "away_team"]]
    out = rows.merge(meta, on=ridge.KEYS, how="left", validate="many_to_one")
    if out.neutral.isna().any():
        raise ValueError("A forecast row has no scheduled game")
    home = out.role.eq("home")
    out["opponent"] = out.away_team.where(home, out.home_team)
    neutral = out.neutral.astype(bool)
    out["sign"] = np.where(neutral, 0.0, np.where(home, 1.0, -1.0))
    return out.drop(columns=["home_team", "away_team", "neutral"])


def _unit_terms(weekly: pd.DataFrame, unit: str, key: str) -> pd.DataFrame:
    names = {"team": key, "N": f"N_{unit}"}
    for measure in MEASURES:
        for suffix in ("x", "w", "n"):
            names[f"{measure}_{suffix}"] = f"{suffix}_{measure}_{unit}"
    part = weekly.loc[weekly.unit.eq(unit), ["season", "week", *names]]
    return part.rename(columns=names)


def _fill_terms(out: pd.DataFrame, unit: str) -> None:
    out[f"N_{unit}"] = out[f"N_{unit}"].fillna(0).astype(int)
    for measure in MEASURES:
        out[f"w_{measure}_{unit}"] = out[f"w_{measure}_{unit}"].fillna(0.0)
        out[f"n_{measure}_{unit}"] = out[f"n_{measure}_{unit}"].fillna(0).astype(int)


def term_rows(rows: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """Offense terms from the row's team, defense terms from its opponent.

    FCS teams have no weekly row, so they supply no term of their own.
    """
    out = rows
    for unit, key in (("offense", "team"), ("defense", "opponent")):
        out = out.merge(
            _unit_terms(weekly, unit, key),
            on=["season", "week", key],
            how="left",
            validate="many_to_one",
        )
        _fill_terms(out, unit)
    return out


# ------------------------------------------------------------------ fit
def _term(measure: str, unit: str) -> str:
    return f"{measure}:{unit}"


def training_rows(rows: pd.DataFrame, season: int) -> pd.DataFrame:
    """FBS-vs-FBS rows of the training seasons and earlier scored seasons."""
    earlier = rows.season.ge(SCORED[0]) & rows.season.lt(season)
    return rows.loc[
        rows.population.eq("fbs_fbs") & (rows.season.isin(TRAIN_ONLY) | earlier)
    ]


def term_sds(train: pd.DataFrame, terms: tuple) -> dict:
    out = {}
    for measure, unit in terms:
        active = train.loc[
            train[f"w_{measure}_{unit}"].gt(0), f"x_{measure}_{unit}"
        ].to_numpy(float)
        sd = float(active.std()) if len(active) else 0.0
        if not np.isfinite(sd) or sd <= 0:
            raise ValueError(f"No positive training SD for {_term(measure, unit)}")
        out[measure, unit] = sd
    return out


def design(rows: pd.DataFrame, terms: tuple, sds: dict) -> np.ndarray:
    """w * (a - c) / s per term; an inactive term is exactly zero."""
    columns = []
    for measure, unit in terms:
        weight = rows[f"w_{measure}_{unit}"].to_numpy(float)
        x = rows[f"x_{measure}_{unit}"].to_numpy(float)
        columns.append(np.where(weight > 0, weight * x / sds[measure, unit], 0.0))
    return np.column_stack(columns)


def fold_design(rows: pd.DataFrame, terms: tuple, season: int) -> tuple:
    """Training rows, scales and design of one fold; refuses a defective design."""
    train = training_rows(rows, season)
    if train.empty:
        raise ValueError(f"No training rows before {season}")
    if train.season.ge(season).any():
        raise ValueError(f"Training rows are not all before {season}")
    sds = term_sds(train, terms)
    x = design(train, terms, sds)
    if not np.isfinite(x).all() or not np.isfinite(train.r0.to_numpy(float)).all():
        raise ValueError(f"Non-finite design or R0 before {season}")
    if np.linalg.matrix_rank(x) < len(terms):
        raise ValueError(f"Rank-deficient design before {season}")
    return train, sds, x


def _collinearity(x: np.ndarray) -> tuple[float, np.ndarray]:
    """Condition number and uncentered VIF (the fit has no intercept)."""
    unit = x / np.linalg.norm(x, axis=0)
    return float(np.linalg.cond(x)), np.diag(np.linalg.inv(unit.T @ unit))


def fit_arm(rows: pd.DataFrame, terms: tuple) -> tuple[pd.Series, list[dict]]:
    """No-intercept OLS of actual - R0 per scored season from earlier rows only."""
    forecast = pd.Series(np.nan, index=rows.index)
    folds = []
    for season in SCORED:
        train, sds, x = fold_design(rows, terms, season)
        residual = (train.actual - train.r0).to_numpy(float)
        beta = np.linalg.lstsq(x, residual, rcond=None)[0]
        condition, vif = _collinearity(x)
        target = rows.season.eq(season)
        forecast.loc[target] = (
            rows.loc[target, "r0"].to_numpy(float)
            + design(rows.loc[target], terms, sds) @ beta
        )
        folds.append(
            {
                "season": season,
                "training_rows": len(train),
                "condition_number": condition,
                "terms": {
                    _term(*term): {
                        "beta": float(beta[i]),
                        "sd": sds[term],
                        "vif": float(vif[i]),
                        "active_training_rows": int(
                            train[f"w_{term[0]}_{term[1]}"].gt(0).sum()
                        ),
                    }
                    for i, term in enumerate(terms)
                },
            }
        )
    return forecast, folds


# ------------------------------------------------------------------ placebos
def _placebo_units(arm: str) -> list[str]:
    return [unit for measure, unit in TERMS[arm] if measure == PLACEBO_MEASURE[arm]]


def _donor_groups(group: pd.DataFrame, units: list[str]):
    """Active FBS teams by observed-unit pattern, each in team-name order."""
    wide = (
        group.assign(position=group.index)
        .pivot(index="team", columns="unit", values="position")
        .reindex(columns=units)
        .sort_index()
    )
    patterns = [tuple(row) for row in wide.notna().to_numpy().tolist()]
    for pattern in sorted(set(patterns)):
        yield pattern, wide.loc[[p == pattern for p in patterns]]


def placebo_weekly(weekly: pd.DataFrame, arm: str) -> pd.DataFrame:
    """Shuffle the arm's new measurement among every active FBS team at a cutoff.

    Offense and defense move jointly inside each observed-unit group. Weights,
    exposure and missingness stay with the recipient.
    """
    measure, units = PLACEBO_MEASURE[arm], _placebo_units(arm)
    x, w = f"{measure}_x", f"{measure}_w"
    weekly = weekly.reset_index(drop=True)
    out = weekly.copy()
    active = weekly.loc[weekly[w].gt(0) & weekly.unit.isin(units)]
    for (season, week), group in active.groupby(["season", "week"]):
        rng = np.random.default_rng(
            [PLACEBO_SEED, int(season), int(week), ARMS.index(arm)]
        )
        for pattern, teams in _donor_groups(group, units):
            donors = teams.iloc[rng.permutation(len(teams))]
            for unit, observed in zip(units, pattern):
                if observed:
                    out.loc[teams[unit].astype(int).to_numpy(), x] = weekly.loc[
                        donors[unit].astype(int).to_numpy(), x
                    ].to_numpy()
    return out


def check_placebo(weekly: pd.DataFrame, placebo: pd.DataFrame, arm: str) -> dict:
    """Only the shuffled values move, jointly, within each observed-unit group."""
    measure, units = PLACEBO_MEASURE[arm], _placebo_units(arm)
    x, w = f"{measure}_x", f"{measure}_w"
    weekly = weekly.reset_index(drop=True)
    pd.testing.assert_frame_equal(weekly.drop(columns=x), placebo.drop(columns=x))
    inactive = ~(weekly[w].gt(0) & weekly.unit.isin(units))
    pd.testing.assert_series_equal(weekly.loc[inactive, x], placebo.loc[inactive, x])
    active = weekly.loc[~inactive]
    groups = moved = 0
    for _, group in active.groupby(["season", "week"]):
        for pattern, teams in _donor_groups(group, units):
            pairs = []
            for frame in (weekly, placebo):
                columns = [
                    frame.loc[teams[unit].astype(int).to_numpy(), x].tolist()
                    for unit, observed in zip(units, pattern)
                    if observed
                ]
                pairs.append(list(zip(*columns)))
            if sorted(pairs[0]) != sorted(pairs[1]):
                raise ValueError(f"Placebo {arm} changed the donor values of a group")
            groups += 1
            moved += sum(a != b for a, b in zip(*pairs))
    return {"groups": groups, "recipients_changed": moved, "active_rows": len(active)}


def design_checks(base: pd.DataFrame, weekly: pd.DataFrame) -> dict:
    """Every fold of every arm, placebo and refit, from inputs only; no fit."""
    rows = term_rows(base, weekly)
    keys = ["season", "game_id", "role"]
    if len(rows) != len(base) or rows.duplicated(keys).any():
        raise ValueError("Term join changed the team rows")
    plans = {name: (rows, terms) for name, terms in {**TERMS, **DESCRIPTIVE}.items()}
    placebos = {}
    for arm in ARMS:
        shuffled = placebo_weekly(weekly, arm)
        placebos[f"p_{arm}"] = check_placebo(weekly, shuffled, arm)
        plans[f"p_{arm}"] = (term_rows(base, shuffled), TERMS[arm])
    folds = {}
    for name, (frame, terms) in plans.items():
        folds[name] = {}
        for season in SCORED:
            train, sds, x = fold_design(frame, terms, season)
            usable = (x != 0).sum(axis=0)
            if (usable == 0).any():
                raise ValueError(f"{name} {season}: a term has no usable row")
            folds[name][season] = {
                "training_rows": len(train),
                "training_seasons": sorted(train.season.unique().tolist()),
                "columns": len(terms),
                "rank": int(np.linalg.matrix_rank(x)),
                "condition_number": _collinearity(x)[0],
                "nonzero_rows": {_term(*t): int(n) for t, n in zip(terms, usable)},
                "sd": {_term(*t): sds[t] for t in terms},
            }
    return _json({"team_rows": len(rows), "folds": folds, "placebos": placebos})


# ------------------------------------------------------------------ activation
def _cell(frame: pd.DataFrame, measure: str, unit: str) -> dict:
    rows = len(frame)
    available = int(frame[f"x_{measure}_{unit}"].notna().sum())
    active = int(frame[f"w_{measure}_{unit}"].gt(0).sum())
    return {
        "rows": rows,
        "available": available,
        "active": active,
        "available_share": available / rows if rows else None,
        "active_share": active / rows if rows else None,
    }


def _by_band(frame: pd.DataFrame, column: str, summarize) -> dict:
    return {
        "pooled": summarize(frame),
        "bands": {
            band: summarize(frame.loc[frame[column].between(low, high)])
            for band, (low, high) in BANDS.items()
        },
    }


def _sliced(frame: pd.DataFrame, column: str, summarize) -> dict:
    return _by_band(frame, column, summarize) | {
        "seasons": {
            str(season): _by_band(part, column, summarize)
            for season, part in frame.groupby("season")
        }
    }


def _game_states(frame: pd.DataFrame, measure: str, unit: str) -> dict:
    count = frame[f"w_{measure}_{unit}"].gt(0).groupby(frame.game_id).sum()
    return {
        "both": int(count.eq(2).sum()),
        "one": int(count.eq(1).sum()),
        "neither": int(count.eq(0).sum()),
    }


def activation(rows: pd.DataFrame) -> dict:
    """Availability and active correction, and the coverage gate. No target."""
    out: dict = {"terms": {}, "games": {}, "fallback": {}, "games_less_usable": {}}
    for population, group in rows.groupby("population"):
        for measure, unit in PREDICTIVE_TERMS:
            name = _term(measure, unit)
            supplier = "fbs" if unit == "offense" else "opponent_fbs"
            own = group.loc[group[supplier]]
            out["terms"].setdefault(population, {})[name] = _sliced(
                own, f"N_{unit}", lambda f: _cell(f, measure, unit)
            )
            out["games"].setdefault(population, {})[name] = {
                "pooled": _game_states(group, measure, unit),
                "seasons": {
                    str(season): _game_states(part, measure, unit)
                    for season, part in group.groupby("season")
                },
            }
            played = own.loc[own[f"N_{unit}"].gt(0)]
            gap = played[f"N_{unit}"] - played[f"n_{measure}_{unit}"]
            out["games_less_usable"].setdefault(population, {})[name] = (
                gap.value_counts().sort_index().to_dict()
            )
        for arm, terms in TERMS.items():
            fallback = np.ones(len(group), dtype=bool)
            for measure, unit in terms:
                fallback &= group[f"w_{measure}_{unit}"].eq(0).to_numpy()
            marked = group.assign(fallback=fallback)
            out["fallback"].setdefault(population, {})[arm] = _sliced(
                marked,
                "N_offense",
                lambda f: {
                    "rows": len(f),
                    "equals_r0": int(f.fallback.sum()),
                    "share": f.fallback.mean() if len(f) else None,
                },
            )
    headline = rows.loc[rows.population.eq("fbs_fbs") & rows.season.isin(SCORED)]
    gate = {}
    for measure, unit in PREDICTIVE_TERMS:
        cells = _by_band(headline, f"N_{unit}", lambda f: _cell(f, measure, unit))
        pooled = cells["pooled"]["active_share"]
        bands = {b: cells["bands"][b]["active_share"] for b in GATED_BANDS}
        gate[_term(measure, unit)] = {
            "rows": cells["pooled"]["rows"],
            "pooled_available_share": cells["pooled"]["available_share"],
            "pooled_active_share": pooled,
            "band_active_shares": bands,
            "passed": bool(
                pooled is not None
                and pooled >= POOLED_FLOOR
                and all(v is not None and v >= BAND_FLOOR for v in bands.values())
            ),
        }
    out["gate"] = gate
    out["gate_passed"] = all(cell["passed"] for cell in gate.values())
    return _json(out)


# ------------------------------------------------------------------ ridge capture
@contextmanager
def capture_ridge():
    """Record every weekly and season-end theta; the original is always restored."""
    original = models._ridge_fit
    calls: list[tuple[dict, np.ndarray]] = []

    def record(rows, index, prior, alpha):
        theta = original(rows, index, prior, alpha)
        calls.append((dict(index), theta.copy()))
        return theta

    models._ridge_fit = record
    try:
        yield calls
    finally:
        models._ridge_fit = original


def team_identities(games: pd.DataFrame) -> pd.DataFrame:
    """One (season, team, id, fbs) row per team from home and away appearances."""
    sides = pd.concat(
        games[["season", f"{side}_team", f"{side}_id", f"{side}_fbs"]].set_axis(
            ["season", "team", "id", "fbs"], axis=1
        )
        for side in ("home", "away")
    ).drop_duplicates()
    if sides.isna().any().any():
        raise ValueError("A team identity is missing")
    for keys, name in ((["season", "team"], "name"), (["season", "id"], "ID")):
        conflicts = sides.loc[sides.duplicated(keys, keep=False)]
        if len(conflicts):
            raise ValueError(f"Conflicting {name} identities:\n{conflicts.head()}")
    return sides.sort_values(["season", "team"], ignore_index=True)


def entity_positions(index: dict, teams: pd.DataFrame) -> dict[str, int]:
    """Coefficient position of every team of one season; FCS teams share one."""
    fbs = {int(t) for t in teams.loc[teams.fbs.astype(bool), "id"]}
    mapped = set(index) - {models.FCS}
    if models.FCS not in index or mapped != fbs:
        raise ValueError(
            f"Coefficient entities differ from the FBS teams: {sorted(mapped ^ fbs)}"
        )
    if sorted(index.values()) != list(range(len(index))):
        raise ValueError("Coefficient positions are not unique and complete")
    return {
        team.team: index[int(team.id)] if team.fbs else index[models.FCS]
        for team in teams.itertuples(index=False)
    }


def ridge_coefficients(games: pd.DataFrame) -> tuple[dict, dict]:
    """{(season, week): weekly theta and name maps} from the unchanged ridge chain."""
    original = models._ridge_fit
    history = games.loc[games.season.le(max(SCORED))].reset_index(drop=True)
    with capture_ridge() as calls:
        _, fits = models.ridge_forecasts(history[models.INPUT_COLUMNS])
    if models._ridge_fit is not original:
        raise ValueError("The ridge fit was not restored")
    if len(calls) != len(fits):
        raise ValueError(f"Captured {len(calls)} fits, ridge reports {len(fits)}")
    teams = team_identities(history)
    positions: dict[int, dict] = {}
    out = {}
    for fit, (index, theta) in zip(fits.itertuples(index=False), calls):
        if theta[0] != fit.b0 or theta[1] != fit.h:
            raise ValueError(f"Captured fit order differs at {fit.season}/{fit.week}")
        if fit.kind != "weekly":
            continue
        season = int(fit.season)
        own = teams.loc[teams.season.eq(season)]
        if season not in positions:
            positions[season] = entity_positions(index, own)
        out[season, int(fit.week)] = {
            "theta": theta,
            "size": len(index),
            "positions": positions[season],
            "fbs": sorted(own.loc[own.fbs.astype(bool), "team"]),
        }
    if len(out) != int(fits.kind.eq("weekly").sum()):
        raise ValueError("Weekly fits are not unique per cutoff")
    counts = fits.kind.value_counts()
    return out, {
        "captured_calls": len(calls),
        "weekly_fits": int(counts["weekly"]),
        "season_end_fits": int(counts["season_end"]),
        "restored": True,
    }


def theta_parity(base: pd.DataFrame, coefficients: dict) -> dict:
    """R0 rebuilt from captured coefficients equals every pinned forecast."""
    gaps = np.empty(len(base))
    for i, row in enumerate(base.itertuples(index=False)):
        fit = coefficients[row.season, row.week]
        theta, k, where = fit["theta"], fit["size"], fit["positions"]
        value = (
            theta[0]
            + theta[1] * row.sign
            + theta[2 + where[row.team]]
            + theta[2 + k + where[row.opponent]]
        )
        gaps[i] = value - row.r0
    worst = float(np.abs(gaps).max())
    if not np.isfinite(worst) or worst > TOL:
        raise ValueError(f"Theta reconstruction differs from R0: {worst}")
    games = base.drop_duplicates(["season", "game_id"])
    return {
        "team_rows": len(base),
        "games_by_season": _json(games.season.value_counts().sort_index().to_dict()),
        "max_absolute_difference": worst,
    }


# ------------------------------------------------------------------ rating components
def _own_terms(weekly: pd.DataFrame) -> pd.DataFrame:
    offense = _unit_terms(weekly, "offense", "team")
    defense = _unit_terms(weekly, "defense", "team")
    return offense.merge(defense, on=["season", "week", "team"], how="outer")


def components(
    coefficients: dict, weekly: pd.DataFrame, folds: dict[str, list[dict]]
) -> pd.DataFrame:
    """Centered O, D, R and mu for every FBS team at every scored cutoff and arm.

    `folds` maps an arm to its fold records; R0 has no correction.
    """
    base = pd.DataFrame(
        [
            {
                "season": season,
                "week": week,
                "team": team,
                "offense": fit["theta"][2 + fit["positions"][team]],
                "defense": fit["theta"][2 + fit["size"] + fit["positions"][team]],
                "b0": fit["theta"][0],
                "h": fit["theta"][1],
            }
            for (season, week), fit in sorted(coefficients.items())
            if season in SCORED
            for team in fit["fbs"]
        ]
    )
    table = base.merge(
        _own_terms(weekly),
        on=["season", "week", "team"],
        how="left",
        validate="one_to_one",
    )
    for unit in UNITS:
        _fill_terms(table, unit)
    out = []
    for arm in ("r0", *folds):
        a, b = (
            table.offense.to_numpy(float).copy(),
            table.defense.to_numpy(float).copy(),
        )
        for fold in folds.get(arm, []):
            rows = table.season.eq(fold["season"]).to_numpy()
            for name, value in fold["terms"].items():
                term = tuple(name.split(":"))
                column = design(table.loc[rows], (term,), {term: value["sd"]})[:, 0]
                (a if term[1] == "offense" else b)[rows] += value["beta"] * column
        frame = table.assign(arm=arm, a=a, b=b)
        mean = frame.groupby(["season", "week"])[["a", "b"]].transform("mean")
        frame["O"] = frame.a - mean.a
        frame["D"] = -(frame.b - mean.b)
        frame["mu"] = frame.b0 + mean.a + mean.b
        frame["R"] = frame.O + frame.D
        out.append(frame)
    return pd.concat(out, ignore_index=True).drop(columns=["offense", "defense"])


def check_components(table: pd.DataFrame, rows: pd.DataFrame) -> dict:
    """Forecast, zero-mean and neutral-margin identities of every arm's components."""
    scored = rows.loc[rows.population.eq("fbs_fbs") & rows.season.isin(SCORED)]
    keys = ["season", "week", "team"]
    out = {}
    for arm, part in table.groupby("arm"):
        own = part[[*keys, "O", "D", "R", "mu", "h"]]
        other = part[[*keys, "D", "R"]].rename(
            columns={"team": "opponent", "D": "opp_D", "R": "opp_R"}
        )
        pair = scored[[*keys, "opponent", "game_id", "role", "sign", arm]].merge(
            own, on=keys, how="left", validate="many_to_one"
        )
        pair = pair.merge(
            other,
            on=["season", "week", "opponent"],
            how="left",
            validate="many_to_one",
        )
        forecast = (
            pair.mu + pair.h * pair.sign + pair.O - pair.opp_D - pair[arm]
        ).abs()
        home = pair.loc[pair.role.eq("home")]
        away = pair.loc[pair.role.eq("away")].set_index(["season", "game_id"])[arm]
        margin = (
            home[arm].to_numpy()
            - away.loc[pd.MultiIndex.from_frame(home[["season", "game_id"]])].to_numpy()
        )
        neutral = np.abs(margin - (home.R - home.opp_R + 2 * home.h * home.sign))
        means = part.groupby(["season", "week"])[["O", "D"]].mean().abs().to_numpy()
        total = (part.R - part.O - part.D).abs()
        worst = {
            "forecast": float(forecast.max(skipna=False)),
            "margin": float(neutral.max(skipna=False)),
            "zero_mean": float(means.max()),
            "r_equals_o_plus_d": float(total.max()),
        }
        if not all(np.isfinite(v) and v <= TOL for v in worst.values()):
            raise ValueError(f"Rating identity failed for {arm}: {worst}")
        out[arm] = worst | {"team_cutoffs": len(part), "forecast_rows": len(pair)}
    return _json(out)


def _quantiles(values: pd.Series) -> dict:
    levels = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0)
    return {str(q): values.quantile(q) for q in levels}


def _movement(pair: pd.DataFrame) -> dict:
    out = {}
    for rating in ("O", "D", "R"):
        delta = pair[f"{rating}_arm"] - pair[f"{rating}_r0"]
        ranks = [
            pair.groupby(["season", "week"])[f"{rating}_{side}"].rank(
                ascending=False, method="min"
            )
            for side in ("arm", "r0")
        ]
        moved = (ranks[0] - ranks[1]).abs()
        largest = delta.abs().sort_values(ascending=False).head(20).index
        spread = {
            side: pair.groupby(["season", "week"])[f"{rating}_{side}"]
            .std(ddof=0)
            .mean()
            for side in ("arm", "r0")
        }
        out[rating] = {
            "change": _quantiles(delta),
            "median_absolute_change": delta.abs().median(),
            "mean_absolute_change": delta.abs().mean(),
            "largest": [
                {
                    "season": pair.season[i],
                    "week": pair.week[i],
                    "team": pair.team[i],
                    "change": delta[i],
                }
                for i in largest
            ],
            "rank_change": _quantiles(moved),
            "median_rank_change": moved.median(),
            "mean_sd_candidate": spread["arm"],
            "mean_sd_r0": spread["r0"],
        }
    return out


def rating_movement(table: pd.DataFrame) -> dict:
    """Candidate ratings against R0 at every cutoff and each season's last one."""
    keys = ["season", "week", "team"]
    r0 = table.loc[table.arm.eq("r0"), [*keys, "O", "D", "R"]]
    out = {}
    for arm in ARMS:
        pair = table.loc[table.arm.eq(arm), [*keys, "O", "D", "R"]].merge(
            r0, on=keys, suffixes=("_arm", "_r0"), validate="one_to_one"
        )
        final = pair.loc[pair.week.eq(pair.groupby("season").week.transform("max"))]
        out[arm] = {
            "every_cutoff": _movement(pair.reset_index(drop=True)),
            "final_cutoff": _movement(final.reset_index(drop=True)),
        }
    return _json(out)


# ------------------------------------------------------------------ inputs
@dataclass
class Inputs:
    games: pd.DataFrame
    values: pd.DataFrame
    weekly: pd.DataFrame
    base: pd.DataFrame
    increment4: pd.DataFrame
    coefficients: dict
    capture: dict
    neutral: pd.DataFrame | None = None


def build_inputs(
    games: pd.DataFrame,
    values: pd.DataFrame,
    predictions: pd.DataFrame,
    increment4: pd.DataFrame,
    neutral: pd.DataFrame | None = None,
) -> Inputs:
    coefficients, capture = ridge_coefficients(games)
    return Inputs(
        games=games,
        values=values,
        weekly=weekly_terms(values, games),
        base=base_rows(games, predictions),
        increment4=increment4,
        coefficients=coefficients,
        capture=capture,
        neutral=neutral,
    )


def assemble(root: Path, storage: ResearchStorage) -> Inputs:
    """Every input from pinned sources only."""
    neutral = ridge.load_neutral(storage)
    games = ridge.load_games(root, neutral)
    refs = coverage_audit.byplay_refs(root)
    tables = []
    for season in ridge.SEASONS:
        plays = signals.read_mirrored(root, refs[season], season)
        table, _ = signals.season_team_games(games.loc[games.season.eq(season)], plays)
        tables.append(table)
    values = signals.unit_values(pd.concat(tables, ignore_index=True), games)
    increment4 = ridge.require_seasons(
        pq.read_table(
            _verified_file(root, INCREMENT4_ROWS),
            columns=["season", "game_id", "role", "r1"],
        ).to_pandas()
    )
    return build_inputs(
        games, values, ridge.read_predictions(root), increment4, neutral
    )


def input_pins(root: Path) -> dict[str, str]:
    """Every pinned input, verified, as root-relative path -> SHA-256."""
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    refs = [
        manifest["features"],
        manifest["postseason"],
        *(manifest["teams"][str(season)] for season in ridge.SEASONS),
        benchmarks.CLASSIFICATION,
        benchmarks.GAME_POPULATION,
        benchmarks.QUARANTINE,
        signals.ROOT_MANIFEST,
        signals.SILVER_SUMMARY,
        *ridge.R0_PINS.values(),
        INCREMENT4_ROWS,
        INCREMENT4_METRICS,
        *map(
            ridge._stage_pin,
            (
                signals.NEUTRAL_STAGE,
                ridge.INCREMENT3_STAGE,
                coverage_audit.INCREMENT3_PREFLIGHT,
                COVERAGE_STAGE,
            ),
        ),
        *map(signals._mirror_pin, coverage_audit.byplay_refs(root).values()),
    ]
    for ref in refs:
        _verified_file(root, ref)
    return {ref["path"]: ref["sha256"] for ref in refs}


# ------------------------------------------------------------------ preflight receipts
def checkpoint_parity(
    games: pd.DataFrame, weekly: pd.DataFrame, reference: pd.DataFrame
) -> dict:
    """The weekly table equals Increment 3's checkpoint rows, value for value."""
    checkpoints, _ = signals.checkpoint_rows(
        games.loc[games.season.le(signals.MAX_SEASON)]
    )
    keys = ["season", "team", "checkpoint", "week", "unit"]
    ours = checkpoints.merge(pd.DataFrame({"unit": UNITS}), how="cross").merge(
        weekly, on=["season", "week", "team", "unit"], how="left"
    )
    pair = ours.merge(
        reference,
        on=keys,
        how="outer",
        validate="one_to_one",
        indicator=True,
        suffixes=("", "_ref"),
    )
    if not pair._merge.eq("both").all():
        raise ValueError("Parity: checkpoint key sets differ")
    if not pair.N.eq(pair.input_games_ref).all():
        raise ValueError("Parity: game counts differ")
    for measure in MEASURES:
        value, other = pair[measure], pair[f"{measure}_ref"]
        if not (value.eq(other) | (value.isna() & other.isna())).all():
            raise ValueError(f"Parity: {measure} values differ")
        why, expected = pair[f"{measure}_why"], pair[f"{measure}_why_ref"]
        if not why.fillna("").eq(expected.fillna("")).all():
            raise ValueError(f"Parity: {measure} causes differ")
    return {"rows": len(pair), "measures": list(MEASURES)}


def increment3_rows(storage: ResearchStorage) -> pd.DataFrame:
    """Increment 3's saved inputs; its target columns are never decoded."""
    _, payload = benchmarks.load_stage(
        storage, ridge.INCREMENT3_STAGE["key"], ridge.INCREMENT3_STAGE["sha256"]
    )
    child = benchmarks.stage_child(storage, payload, "rows.parquet")
    columns = ["season", "team", "checkpoint", "week", "unit", "input_games"]
    for measure in MEASURES:
        columns += [measure, f"{measure}_why"]
    return ridge.require_seasons(
        pq.read_table(
            io.BytesIO(child),
            columns=columns,
            filters=[("season", "<=", signals.MAX_SEASON)],
        ).to_pandas()
    )


def values_parity(storage: ResearchStorage, values: pd.DataFrame) -> dict:
    stage = coverage_audit.INCREMENT3_PREFLIGHT
    _, payload = benchmarks.load_stage(storage, stage["key"], stage["sha256"])
    child = benchmarks.stage_child(storage, payload, signals.VALUES_FILE)
    return coverage_audit.check_values_parity(
        values, signals.read_screen_rows(io.BytesIO(child))
    )


def availability_parity(storage: ResearchStorage, data: Inputs) -> dict:
    """Recomputed availability equals the possession preflight where it measured."""
    _, payload = benchmarks.load_stage(
        storage, COVERAGE_STAGE["key"], COVERAGE_STAGE["sha256"]
    )
    pinned = json.loads(benchmarks.stage_child(storage, payload, "coverage.json"))
    theirs = coverage_audit.weekly_values(data.values, data.games)
    table = coverage_audit.coverage(
        coverage_audit.usability(coverage_audit.forecast_rows(data.games), theirs)
    )
    compared = []
    for population in pinned:
        for rule in AVAILABILITY_RULES:
            if table[population][rule] != pinned[population][rule]:
                raise ValueError(f"Availability parity failed: {population} {rule}")
            compared.append(f"{population}.{rule}")
    keys = ["season", "week", "team", "unit"]
    both = data.weekly.merge(theirs, on=keys, suffixes=("", "_audit"), how="outer")
    for measure in ("opportunity_creation", "finishing"):
        value, other = both[measure], both[f"{measure}_audit"]
        if not (value.eq(other) | (value.isna() & other.isna())).all():
            raise ValueError(f"Weekly {measure} differs from the possession preflight")
    return {"cells_compared": compared, "weekly_rows": len(both)}


def power(root: Path) -> dict:
    """Proxy: the block SE of Increment 4's one correction on the same ridge."""
    primary = json.loads(_verified_file(root, INCREMENT4_METRICS).read_bytes())[
        "primary"
    ]
    se = primary["season_week_block_se"]
    one_sided = stats.norm.ppf(1 - ALPHA / len(ARMS)) + stats.norm.ppf(0.8)
    minimum = mde(se, primary["n"])
    return {
        "basis": "proxy: Increment 4 realized block SE; unmeasured for these arms",
        "n": primary["n"],
        "season_week_block_se": se,
        "mde_unadjusted": minimum,
        "mde_first_holm_step": float(one_sided * se),
        "deltas": DELTAS,
        "exploratory": all(delta < minimum for delta in DELTAS.values()),
    }


def preflight(root: Path) -> dict:
    """Non-scoring receipts; fits no correction and computes no candidate forecast."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    inputs = input_pins(root)
    data = assemble(root, storage)
    r0_components = components(data.coefficients, data.weekly, {})
    terms = term_rows(data.base, data.weekly)
    coverage = activation(term_rows(schedule_rows(data.games), data.weekly))
    proxy = power(root)
    receipts = {
        "input_hashes.json": {"inputs": inputs, "modules": _module_sha256()},
        "r0_replay.json": ridge.replay_r0(root, data.neutral),
        "theta_capture.json": data.capture | theta_parity(data.base, data.coefficients),
        "identities.json": _identity_receipt(data.games),
        "parity.json": {
            "per_game": values_parity(storage, data.values),
            "checkpoints": checkpoint_parity(
                data.games, data.weekly, increment3_rows(storage)
            ),
        },
        "availability_parity.json": availability_parity(storage, data),
        "activation.json": coverage,
        "design_checks.json": design_checks(data.base, data.weekly),
        "components_r0.json": check_components(r0_components, terms),
        "power.json": proxy,
    }
    identity = f"f3-possession-preflight-{commit[:12]}"
    children = [
        storage.write(
            key=f"{RUNS}/{identity}/{name}", data=canonical_json(_json(value))
        )
        for name, value in receipts.items()
    ]
    stage = storage.publish_stage(
        stage="preflight",
        identity=identity,
        children=children,
        metadata={
            "commit": commit,
            "module_sha256": _module_sha256(),
            "input_sha256": inputs,
            "power": proxy,
            "gate": coverage["gate"],
            "gate_passed": coverage["gate_passed"],
        },
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "gate_passed": coverage["gate_passed"],
        "gate": coverage["gate"],
        "power": proxy,
    }


def _identity_receipt(games: pd.DataFrame) -> dict:
    teams = team_identities(games)
    return _json(
        {
            str(season): {
                "teams": len(part),
                "fbs_entities": int(part.fbs.astype(bool).sum()),
                "fcs_teams_sharing_one_entity": int((~part.fbs.astype(bool)).sum()),
            }
            for season, part in teams.groupby("season")
        }
    )


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "preflight_stage": stage,
        "modules": meta["module_sha256"],
        "inputs": meta["input_sha256"],
        "k": K,
        "min_n": MIN_N,
        "deltas": DELTAS,
        "cumulative_delta": CUMULATIVE_DELTA,
        "season_limit": SEASON_LIMIT,
        "alpha": ALPHA,
        "arms": {arm: [_term(*t) for t in terms] for arm, terms in TERMS.items()},
        "seeds": SEEDS,
    }


def declare(preflight_key: str | None = None) -> dict:
    """Write CONFIG from a passing preflight; registers and computes nothing."""
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = f"{RUNS}/f3-possession-preflight-{commit[:12]}/preflight.json"
    ref, payload = benchmarks.load_stage(storage, preflight_key)
    meta = payload["metadata"]
    if meta["module_sha256"] != _module_sha256():
        raise ValueError("Modules changed since this preflight")
    if meta["gate_passed"] is not True:
        raise ValueError("The activation coverage gate failed; no look is declared")
    config = build_config({"key": ref.key, "sha256": ref.sha256}, meta)
    CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def check_declaration(root: Path, config: dict, meta: dict) -> None:
    """Config, preflight stage, disk, HEAD and pinned inputs all agree."""
    if config != build_config(config["preflight_stage"], meta):
        raise ValueError("CONFIG differs from the preflight stage or the constants")
    if meta["gate_passed"] is not True:
        raise ValueError("The activation coverage gate failed")
    if set(config["modules"]) != set(MODULES):
        raise ValueError("CONFIG modules differ from the runner's module list")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    for path, digest in config["inputs"].items():
        _verified_file(root, benchmarks._pin(path, digest))


# ------------------------------------------------------------------ candidates
def forecast(data: Inputs) -> tuple[pd.DataFrame, dict]:
    """Every arm, placebo and descriptive refit as team-score forecasts."""
    rows = term_rows(data.base, data.weekly)
    folds: dict[str, list[dict]] = {}
    for name, terms in {**TERMS, **DESCRIPTIVE}.items():
        rows[name], folds[name] = fit_arm(rows, terms)
    for arm in ARMS:
        shuffled = term_rows(data.base, placebo_weekly(data.weekly, arm))
        rows[f"p_{arm}"], folds[f"p_{arm}"] = fit_arm(shuffled, TERMS[arm])
    merged = rows.merge(
        data.increment4,
        on=["season", "game_id", "role"],
        how="left",
        validate="one_to_one",
    )
    if merged.loc[merged.season.isin(SCORED), "r1"].isna().any():
        raise ValueError("A scored row has no Increment 4 forecast")
    return merged, folds


# ------------------------------------------------------------------ comparisons
def game_table(rows: pd.DataFrame, population: str = "fbs_fbs") -> pd.DataFrame:
    """One row per scored game with both sides, so team rows resample together."""
    scored = rows.loc[rows.population.eq(population) & rows.season.isin(SCORED)]
    scored = scored.assign(ppp_active=scored.w_ppp_offense.gt(0))
    shared = [*ridge.KEYS, "team", "actual", "ppp_active", *REPORTED]
    home = scored.loc[scored.role.eq("home"), [*shared, "p3_margin", "population"]]
    away = scored.loc[scored.role.eq("away"), shared]
    games = home.merge(
        away, on=ridge.KEYS, validate="one_to_one", suffixes=("_home", "_away")
    ).rename(columns={"team_home": "home_team", "team_away": "away_team"})
    if len(games) * 2 != len(scored):
        raise ValueError("A game lacks one of its two team rows")
    games = games.sort_values(ridge.KEYS, ignore_index=True)
    values = [f"{arm}_{side}" for arm in REPORTED for side in ("home", "away")]
    if not np.isfinite(games[values].to_numpy(float)).all():
        raise ValueError("A scored forecast is missing")
    return games


def shared_index(games: pd.DataFrame) -> tuple[np.ndarray, BlockIndex]:
    blocks = _season_week(games)
    return blocks, block_index_matrix(blocks, REPLICATES, DEFAULT_SEED)


def p_value(replicates: np.ndarray) -> float:
    """One-sided; a replicate exactly at zero counts against the arm."""
    return float((1 + np.sum(replicates <= 0)) / (len(replicates) + 1))


def _summary(
    diff: np.ndarray, games: pd.DataFrame, blocks: np.ndarray, index: BlockIndex
) -> dict:
    """`paired_summary`, keeping the deciding block statistics if the report-only
    team-clustered variance is not positive."""
    try:
        return paired_summary(diff, blocks, index, games.home_team, games.away_team)
    except ValueError as error:
        if "dyadic_team_se" not in str(error):
            raise
    boot = block_bootstrap(diff, blocks, index)
    return {
        "n": len(diff),
        "mean_diff": float(diff.mean()),
        "season_week_block_se": boot["se"],
        "block_ci95": boot["ci95"],
        "dyadic_team_ci95": None,
        "dyadic_unavailable": "non-positive dyadic variance",
    }


def compare(
    games: pd.DataFrame,
    comparator: str,
    candidate: str,
    blocks: np.ndarray,
    index: BlockIndex,
    target: str = "team",
) -> dict:
    """Gain = comparator MAE - candidate MAE on the same games and blocks."""
    theirs = ridge._losses(games, comparator)[target]
    ours = ridge._losses(games, candidate)[target]
    diff = (theirs - ours).to_numpy(float)
    summary = _summary(diff, games, blocks, index)
    replicates = block_bootstrap(diff, blocks, index)["replicates"]
    return summary | {
        "gain": summary["mean_diff"],
        "lower": summary["block_ci95"][0],
        "upper": summary["block_ci95"][1],
        "p": p_value(replicates),
        "comparator": comparator,
        "candidate": candidate,
        "comparator_mae": float(theirs.mean()),
        "candidate_mae": float(ours.mean()),
    }


def slice_gain(
    games: pd.DataFrame,
    mask: np.ndarray,
    comparator: str,
    candidate: str,
    blocks: np.ndarray,
    index: BlockIndex,
    target: str = "team",
) -> dict:
    """The gain on a slice, resampled with the family's one index matrix."""
    diff = (
        ridge._losses(games, comparator)[target]
        - ridge._losses(games, candidate)[target]
    ).to_numpy(float)
    labels, codes = np.unique(blocks, return_inverse=True)
    if not np.array_equal(labels, index.blocks):
        raise ValueError("Slice blocks differ from the shared index")
    size = len(labels)
    sums = np.bincount(codes, weights=diff * mask, minlength=size)
    counts = np.bincount(codes, weights=mask.astype(float), minlength=size)
    with np.errstate(invalid="ignore"):
        replicates = sums[index.matrix].sum(axis=1) / counts[index.matrix].sum(axis=1)
    return {
        "games": int(mask.sum()),
        "gain": float(diff[mask].mean()) if mask.any() else None,
        "block_ci95": [float(np.nanquantile(replicates, q)) for q in (0.025, 0.975)]
        if mask.any()
        else None,
    }


# ------------------------------------------------------------------ decisions
def pauses(gain: float, adjusted_p: float, lower: float, delta: float) -> bool:
    return bool(gain >= delta and adjusted_p < ALPHA and lower > 0)


def step_result(
    gain: float,
    lower: float,
    upper: float,
    adjusted_p: float,
    head_lower: float,
    worst_season: float,
    delta: float,
) -> str:
    """The step's own outcome, before any family pause."""
    if upper < delta:
        return "close"
    if (
        gain >= delta
        and adjusted_p < ALPHA
        and lower > 0
        and head_lower > 0
        and worst_season <= SEASON_LIMIT + TOL
    ):
        return "retain"
    return "inconclusive"


def survivor(
    decisions: dict[str, str],
    cumulative: dict[str, tuple[float, float]],
    higher_over_lower: dict[tuple[str, str], float],
) -> tuple[str | None, list[str]]:
    """The largest eligible arm. A paused family carries 'paused' decisions."""
    eligible: list[str] = []
    for arm in ARMS:
        gain, lower = cumulative[arm]
        if (
            decisions[arm] == "retain"
            and gain >= CUMULATIVE_DELTA
            and lower > 0
            and all(higher_over_lower[arm, low] > 0 for low in eligible)
        ):
            eligible.append(arm)
    return (eligible[-1] if eligible else None), eligible


def v5_gates(
    games: pd.DataFrame, arm: str, blocks: np.ndarray, index: BlockIndex
) -> dict:
    """The protocol's V5 adoption rule E1-E3, as `expected_score_selection.gates`,
    through the guarded summary."""
    summary = compare(games, selection.FALLBACK, arm, blocks, index)
    seasons = {str(s): selection._worse_by(g, arm) for s, g in games.groupby("season")}
    early = games.loc[games.week.le(selection.EARLY_WEEK)]
    early_worse = selection._worse_by(early, arm)
    out = {
        "E1": {
            "gain": summary["gain"],
            "block_ci95": summary["block_ci95"],
            "passed": summary["lower"] > 0,
        },
        "E2": {
            "limit": selection.SEASON_LIMIT,
            "worse_by": seasons,
            "passed": all(
                v <= selection.SEASON_LIMIT + selection.TOL
                for season in seasons.values()
                for v in season.values()
            ),
        },
        "E3": {
            "games": len(early),
            "worse_by": early_worse,
            "passed": all(v <= selection.TOL for v in early_worse.values()),
        },
    }
    out["passed"] = all(out[gate]["passed"] for gate in ("E1", "E2", "E3"))
    return out


def evaluate(games: pd.DataFrame) -> dict:
    """Steps, placebos, Holm, the family pause, decisions and the survivor."""
    blocks, index = shared_index(games)

    def gain(comparator: str, candidate: str, target: str = "team") -> dict:
        return compare(games, comparator, candidate, blocks, index, target)

    steps = {arm: gain(PRECEDING[arm], arm) for arm in ARMS}
    placebo_steps = {arm: gain(PRECEDING[arm], f"p_{arm}") for arm in ARMS}
    head = {arm: gain(f"p_{arm}", arm) for arm in ARMS}
    cumulative = {arm: gain("r0", arm) for arm in ARMS}
    pairs = {
        (high, low): gain(low, high)
        for high, low in (("b", "a"), ("c", "a"), ("c", "b"))
    }
    step_p = signals.holm({arm: steps[arm]["p"] for arm in ARMS})
    placebo_p = signals.holm({arm: placebo_steps[arm]["p"] for arm in ARMS})
    pausing = [
        arm
        for arm in ARMS
        if pauses(
            placebo_steps[arm]["gain"],
            placebo_p[arm],
            placebo_steps[arm]["lower"],
            DELTAS[arm],
        )
    ]
    seasons = {
        arm: {
            str(season): slice_gain(
                games,
                games.season.eq(season).to_numpy(),
                PRECEDING[arm],
                arm,
                blocks,
                index,
            )
            for season in SCORED
        }
        for arm in ARMS
    }
    worst = {arm: max(-cell["gain"] for cell in seasons[arm].values()) for arm in ARMS}
    own = {
        arm: step_result(
            steps[arm]["gain"],
            steps[arm]["lower"],
            steps[arm]["upper"],
            step_p[arm],
            head[arm]["lower"],
            worst[arm],
            DELTAS[arm],
        )
        for arm in ARMS
    }
    decisions = {arm: "paused" if pausing else own[arm] for arm in ARMS}
    winner, eligible = survivor(
        decisions,
        {a: (cumulative[a]["gain"], cumulative[a]["lower"]) for a in ARMS},
        {key: value["lower"] for key, value in pairs.items()},
    )
    placebo_gates = {name: v5_gates(games, name, blocks, index) for name in PLACEBOS}
    cleared = [name for name, result in placebo_gates.items() if result["passed"]]
    return _json(
        {
            "games": len(games),
            "team_rows": 2 * len(games),
            "blocks": len(index.blocks),
            "family_paused": bool(pausing),
            "pausing_placebos": [f"p_{arm}" for arm in pausing],
            "decisions": decisions,
            "step_results_before_pause": own,
            "eligible": eligible,
            "survivor": winner,
            "advanced_components": [
                _term(*t)
                for arm in ARMS
                if winner
                and ARMS.index(arm) <= ARMS.index(winner)
                and own[arm] == "retain"
                for t in TERMS[arm]
                if t[0] == PLACEBO_MEASURE[arm]
            ],
            "steps": {
                arm: steps[arm]
                | {
                    "delta": DELTAS[arm],
                    "p_holm": step_p[arm],
                    "worst_season_loss": worst[arm],
                    "by_season": seasons[arm],
                }
                for arm in ARMS
            },
            "placebo_steps": {
                arm: placebo_steps[arm]
                | {"delta": DELTAS[arm], "p_holm": placebo_p[arm]}
                for arm in ARMS
            },
            "over_placebo": head,
            "cumulative_over_r0": cumulative,
            "higher_over_lower": {
                f"{high}_over_{low}": v for (high, low), v in pairs.items()
            },
            "placebo_v5_gates": placebo_gates,
            "placebos_clearing_v5_gates": cleared,
            "amendment_16_blocks_adoption": bool(cleared),
            "exploratory": True,
        }
    )


# ------------------------------------------------------------------ reporting
def _arm_summary(games: pd.DataFrame, arm: str) -> dict:
    home, away = ridge._errors(games, arm)
    losses = ridge._losses(games, arm)
    forecasts = games[[f"{arm}_home", f"{arm}_away"]]
    actual = games[["actual_home", "actual_away"]]
    return {
        "team_mae": losses["team"].mean(),
        "margin_mae": losses["margin"].mean(),
        "total_mae": losses["total"].mean(),
        "home_mae": home.abs().mean(),
        "away_mae": away.abs().mean(),
        "home_bias": home.mean(),
        "away_bias": away.mean(),
        "sd_team_score_predicted": forecasts.to_numpy(float).std(),
        "sd_team_score_actual": actual.to_numpy(float).std(),
        "sd_total_predicted": forecasts.sum(axis=1).std(ddof=0),
        "sd_total_actual": actual.sum(axis=1).std(ddof=0),
        "cancellation": selection._cancellation(games, arm),
    }


def _row_maes(rows: pd.DataFrame, arms: tuple[str, ...]) -> dict:
    return {
        "team_rows": len(rows),
        "mae": {arm: (rows[arm] - rows.actual).abs().mean() for arm in arms},
    }


def metrics(rows: pd.DataFrame, folds: dict, ratings: pd.DataFrame) -> dict:
    """The decisions and everything reported that decides nothing."""
    games = game_table(rows)
    result = evaluate(games)
    blocks, index = shared_index(games)
    scored = rows.loc[rows.season.isin(SCORED)]
    fbs = scored.loc[scored.population.eq("fbs_fbs")]
    margin = games.actual_home - games.actual_away
    pairs = [(PRECEDING[a], a) for a in ARMS] + [("r0", "b"), ("r0", "c")]
    pairs += [("v5", a) for a in ("r0", *ARMS)] + [("r1", a) for a in ARMS]
    masks = {
        "weeks_1_to_4": games.week.le(EARLY_WEEK).to_numpy(),
        "weeks_5_plus": games.week.gt(EARLY_WEEK).to_numpy(),
        "both_ppp_active": (games.ppp_active_home & games.ppp_active_away).to_numpy(),
        **{str(s): games.season.eq(s).to_numpy() for s in SCORED},
    }
    named = ("r0", *ARMS, "v5")
    losses = {arm: ridge._losses(games, arm)["team"].to_numpy(float) for arm in named}
    fcs = scored.loc[scored.population.eq("fbs_fcs")]
    return _json(
        {
            "evaluation": result,
            "arms": {arm: _arm_summary(games, arm) for arm in REPORTED},
            "p3_margin_mae": (games.p3_margin - margin).abs().mean(),
            "comparisons": {
                target: {
                    f"{candidate}_over_{comparator}": compare(
                        games, comparator, candidate, blocks, index, target
                    )
                    for comparator, candidate in pairs
                }
                for target in ("team", "margin", "total")
            },
            "slices": {
                name: {
                    "arms": {
                        arm: {
                            target: ridge._losses(games, arm)[target]
                            .to_numpy()[mask]
                            .mean()
                            for target in ("team", "margin", "total")
                        }
                        for arm in named
                    },
                    "gains": {
                        f"{candidate}_over_{comparator}": slice_gain(
                            games, mask, comparator, candidate, blocks, index
                        )
                        for comparator, candidate in pairs
                    },
                }
                for name, mask in masks.items()
            },
            "by_prior_games": {
                band: _row_maes(fbs.loc[fbs.N_offense.between(low, high)], named)
                for band, (low, high) in BANDS.items()
            },
            "fbs_fcs": {
                "all_rows": _row_maes(fcs, named),
                "fbs_team_rows": _row_maes(fcs.loc[fcs.fbs], named),
                "fcs_team_rows": _row_maes(fcs.loc[~fcs.fbs], named),
            },
            "spa": multiple_comparisons.spa(
                losses["r0"],
                {a: losses[a] for a in (*ARMS, "v5")},
                blocks,
                index,
            ),
            "mcs": multiple_comparisons.mcs(
                losses, blocks, index, alpha=selection.MCS_ALPHA
            ),
            "folds": folds,
            "rating_movement": rating_movement(ratings),
        }
    )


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
    run_id = f"f3-possession-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
    }
    declared = {
        "arms": config["arms"],
        "placebo_arms": list(PLACEBOS),
        "descriptive_arms": list(DESCRIPTIVE),
        "seasons": list(SCORED),
        "training_only_seasons": list(TRAIN_ONLY),
        "deltas": DELTAS,
        "seeds": SEEDS,
        "contract_results": CONTRACT,
        "output_prefix": prefix,
        **hashes,
    }

    looks = ledger.read_all(storage, protocol_id)
    family = [e for e in looks if e["family"] == FAMILY]
    if not family:
        if report:
            raise ValueError(f"{FAMILY} has no registered look; report registers none")
        if len(looks) + 1 != EXPECTED_LOOK:
            raise ValueError(
                f"Expected ledger look {EXPECTED_LOOK}, next is {len(looks) + 1}"
            )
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
    if not report and ridge._exists(storage, f"{prefix}scoring.json"):
        raise ValueError(f"{run_id} is complete; a second scoring look is refused")

    data = assemble(root, storage)
    rows, folds = forecast(data)
    ratings = components(
        data.coefficients, data.weekly, {arm: folds[arm] for arm in ARMS}
    )
    identities = check_components(ratings, rows)  # before any metric
    saved = [
        storage.write(key=f"{prefix}team_rows.parquet", data=benchmarks._parquet(rows)),
        storage.write(
            key=f"{prefix}components.parquet", data=benchmarks._parquet(ratings)
        ),
        storage.write(key=f"{prefix}folds.json", data=canonical_json(_json(folds))),
        storage.write(key=f"{prefix}identities.json", data=canonical_json(identities)),
    ]
    storage.publish_stage(
        stage="outputs",
        identity=run_id,
        children=saved,
        metadata={"commit": commit, **hashes},
    )
    summary = metrics(rows, folds, ratings)
    saved.append(
        storage.write(key=f"{prefix}metrics.json", data=canonical_json(summary))
    )
    stage = storage.publish_stage(
        stage="scoring",
        identity=run_id,
        children=saved,
        metadata={"ledger_entry": entry, "commit": commit, **hashes},
    )
    result = summary["evaluation"]
    return {
        "run_id": run_id,
        "outputs": [ref.as_dict() for ref in (*saved, stage)],
        "look_count": entry["look_count"],
        "family_paused": result["family_paused"],
        "decisions": result["decisions"],
        "survivor": result["survivor"],
        "amendment_16_blocks_adoption": result["amendment_16_blocks_adoption"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight", help="non-scoring receipts; fits nothing")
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
