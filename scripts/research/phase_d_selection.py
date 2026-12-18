"""V6 Phase D: select the expected-score parent from frozen forecasts (look 11).

Contract: docs/plans/2026-12-18/phase-d-expected-score-selection.md.

    uv run python -m scripts.research.phase_d_selection history
    uv run python -m scripts.research.phase_d_selection preflight --history-stage KEY
    uv run python -m scripts.research.phase_d_selection declare --authorized \\
        [--preflight-stage KEY]
    uv run python -m scripts.research.phase_d_selection score
    uv run python -m scripts.research.phase_d_selection report
    uv run python -m scripts.research.phase_d_selection export

`history` is non-scoring: it replays R0 from 2015, fits the three historical F3-A
folds (2018, 2019, 2021) under the amended training origin, verifies the possession
inputs, and exports forecasts without any outcome column. `preflight` is
non-scoring and deterministic: pins, identities, E4 qualification and the
`forecast_parent_v1` readiness of V5, F3-A and the blend with synthetic variances.
`declare` refuses without `--authorized`. `score` registers the family's single
ledger look (look 11) before any candidate statistic; an interrupted run resumes.
`report` recomputes the same run and registers no look. `export` runs only after a
completed registered look and writes the retained parent as `forecast_parent_v1`
with real, earlier-only outcome variances. Local lab storage only.

Export cutoff convention: the model's cutoff is the week's earliest kickoff, which
admits the games whose result is available (kickoff + 6 h) at or before it. The
`forecast_parent_v1` schema needs `cutoff_utc < kickoff_utc`, so exported rows carry
`cutoff_utc` one microsecond earlier and keep the model cutoff as `model_cutoff_utc`.
`cutoff_equivalence` proves for every regular-season week that both cutoffs admit the
same observations; if any differs, the readiness gate refuses.

One choice the contract leaves open: in the prior-game bands a game takes the
smaller of its two teams' prior_games, so all three targets share one rule.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml

from cks_picks_cfb.ratings_lab import forecast_parent, ledger, multiple_comparisons
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    BlockIndex,
    block_bootstrap,
    block_index_matrix,
    paired_summary,
)
from scripts.research import expected_score_selection as look7
from scripts.research import f3_possession as f3
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmark_models as models
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as increment4
from scripts.research.replay_frozen_p3 import _verified_file

FAMILY = "v6_phase_d_expected_score_selection"
ARM = "expected_score_pairs"
EXPECTED_LOOK = 11
CONTRACT = "docs/plans/2026-12-18/phase-d-expected-score-selection.md#results"
CONFIG_IN_REPO = "conf/research/offseason_2027/phase_d_selection.json"
CONFIG = ledger.REPO_ROOT / CONFIG_IN_REPO
THIS_MODULE = "scripts/research/phase_d_selection.py"
RUNS = benchmarks.RUNS
KEYS = increment4.KEYS
SCORED = increment4.SCORED
BANDS = increment4.BANDS
EARLY = benchmarks.WINDOWS["early"]  # 2018, 2019, 2021
POPULATIONS = {"fbs_fbs": 2998, "fbs_fcs": 485}  # 3,483 games, 2022-2025
REPLICATES = 2000
SEEDS = {"bootstrap": DEFAULT_SEED, "replicates": REPLICATES}
TOL = 1e-9
SEASON_LIMIT = 0.10
EARLY_WEEK = 4
MCS_ALPHA = 0.10
MIN_EARLIER_FOLDS = 3
TARGETS = ("team", "total", "margin")
CANDIDATES = ("f3a", "blend_f3a_v5")  # also the fixed tie order
PLACEBO_OF = {"f3a": "p_a", "blend_f3a_v5": "blend_pa_v5"}
FALLBACK = "v5"
REFERENCES = ("r0", "r1")  # reported; p3 is margin only. Never selectable.
LOOK7_IDS = (*look7.CANDIDATES, *look7.PLACEBOS)
COMPONENTS = {"v5": ("v5",), "f3a": ("f3a",), "blend_f3a_v5": ("f3a", "v5")}
FORMULAS = {
    "v5": "H = v5_home, A = v5_away",
    "f3a": "H = f3a_home, A = f3a_away (look 8 arm a)",
    "blend_f3a_v5": "H = (f3a_home + v5_home) / 2, A = (f3a_away + v5_away) / 2",
}
PAUSE_STATEMENT = (
    "The look did not establish an incremental benefit from possession information."
)

_LOOK8 = "f3-possession-4d61a107d929"
PINS = {
    # Look 8's team rows (arm `a`, placebo `p_a`, R0, V5, Increment 4 R1), found at
    # output/ratings-lab/v1/runs/<run>/team_rows.parquet with this SHA-256 in the
    # look 8 scoring stage's children.
    "look8_rows": benchmarks._pin(
        f"output/{RUNS}/{_LOOK8}/team_rows.parquet",
        "1ecbd46cae14c33b6f3c00d12ce0928aaca4fbeefc7b67a87a4ad14e17a7ab0b",
    ),
    "team_rows": look7.PINS["team_rows"],  # Increment 4 rows: R1 and prior_games
    "headline": increment4.R0_PINS["headline"],
    "p3": benchmarks.P3_PIN,
    "early": increment4.R0_PINS["early"],
    "v5_early": benchmarks.V5_PINS["early"],
    "v5_headline": benchmarks.V5_PINS["headline"],
}

# Power disclosure: proxies unless stated. MDE = 2.8 x SE.
POWER = {
    "rule": "MDE = 2.8 x season-week block SE; blend entries are proxies",
    "f3a": {
        "vs_v5": {
            "se": 0.0636,
            "mde": 0.178,
            "basis": "look 8 realized block SE of F3-A against V5 (measured)",
        },
        "vs_placebo": {
            "se": 0.0200,
            "mde": 0.056,
            "basis": "look 8 realized block SE of F3-A against p_a (measured)",
        },
    },
    "blend_f3a_v5": {
        "vs_v5": {
            "ratio": 0.536,
            "se": 0.034,
            "mde": 0.095,
            "sensitivity": {
                "ratios": [0.45, 0.75],
                "se": [0.029, 0.048],
                "mde": [0.080, 0.134],
            },
            "basis": "proxy: look 7 blend/component SE ratio 0.0373 / 0.0697 applied "
            "to F3-A; assumes F3-A and R1 error correlations with V5 are similar",
        },
        "vs_placebo": {
            "ratio": 0.537,
            "se": 0.0107,
            "mde": 0.030,
            "basis": "proxy: look 7 blend vs blend_control block SE 0.01097 over R1 "
            "vs control 0.02043 (from the look 7 pairs file) applied to F3-A vs p_a "
            "0.0200",
        },
    },
}

# ------------------------------------------------------------------ history constants
HISTORY_FOLDS = {
    2018: (2015, 2016, 2017),
    2019: (2015, 2016, 2017, 2018),
    2021: (2015, 2016, 2017, 2018, 2019),
}
TERMS_A = f3.TERMS["a"]
MIN_ACTIVE_ROWS = 1000
MAX_CONDITION = 10.0
COEFFICIENT_BOUNDS = (0.5, 2.0)
D3_LIMIT = 0.25
CORRECTION_SD_BOUNDS = (0.67, 1.5)
QUANTILES = (1, 10, 50, 90, 99)
REFUSED_SEASONS = (2020, 2026)
FCS_REASON = "pooled_fcs_entity_inside_the_forecast_mean"
SYNTHETIC_VARIANCE = 1.0  # readiness only; never a real variance
EXPORT_CUTOFF_SHIFT = pd.Timedelta(microseconds=1)  # documented export convention
ALL_SEASONS = increment4.SEASONS  # 2015-2019 and 2021-2025
_OUTCOME_COLUMNS = re.compile(
    r"actual|outcome|point|residual|error|loss|mae|rmse|variance|margin_diff|target",
    re.IGNORECASE,
)
_OUTCOME_KEYS = re.compile(r"loss|mae|residual|variance|rmse|error", re.IGNORECASE)


def _term(term: tuple) -> str:
    return f"{term[0]}:{term[1]}"


# ------------------------------------------------------------------ module hashes
def _resolve(name: str) -> list[Path]:
    """Repository files executed by importing the dotted `name`; none if external."""
    parts = name.split(".")
    base = {"scripts": ledger.REPO_ROOT, "cks_picks_cfb": ledger.REPO_ROOT / "src"}
    if parts[0] not in base:
        return []
    found = []
    for i in range(1, len(parts) + 1):
        stem = base[parts[0]].joinpath(*parts[:i])
        if (stem / "__init__.py").is_file():
            found.append(stem / "__init__.py")
        elif i == len(parts) and stem.with_suffix(".py").is_file():
            found.append(stem.with_suffix(".py"))
    return found


def _package(path: Path) -> list[str]:
    """Dotted package parts a file's relative imports resolve against."""
    src = ledger.REPO_ROOT / "src"
    relative = path.relative_to(src if path.is_relative_to(src) else ledger.REPO_ROOT)
    return list(relative.with_suffix("").parts[:-1])


def local_modules(entry: str = THIS_MODULE) -> list[str]:
    """Sorted repository paths of every module the runner transitively imports."""
    seen: dict[Path, None] = {}
    todo = [ledger.REPO_ROOT / entry]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen[path] = None
        package = _package(path)
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    keep = len(package) - (node.level - 1)
                    module = ".".join(
                        [*package[:keep], *(node.module or "").split(".")]
                    )
                    module = module.strip(".")
                else:
                    module = node.module or ""
                names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
            for name in names:
                todo.extend(p for p in _resolve(name) if p not in seen)
    return sorted(p.relative_to(ledger.REPO_ROOT).as_posix() for p in seen)


def _module_sha256() -> dict[str, str]:
    return {
        path: benchmarks._file_sha256(ledger.REPO_ROOT / path)
        for path in local_modules()
    }


def _code_sha256() -> str:
    return sha256(canonical_json(_module_sha256()))


# ------------------------------------------------------------------ inputs
def input_pins(root: Path) -> dict[str, str]:
    """Every pinned input, verified, as root-relative path -> SHA-256."""
    for pin in PINS.values():
        _verified_file(root, pin)
    return {pin["path"]: pin["sha256"] for pin in PINS.values()}


def _read(root: Path, name: str, columns: list[str] | None = None) -> pd.DataFrame:
    path = _verified_file(root, PINS[name])
    return increment4.require_seasons(pq.read_table(path, columns=columns).to_pandas())


def assemble(root: Path) -> tuple[pd.DataFrame, ...]:
    """Look 8 rows, Increment 4 rows, the headline predictions and the frozen P3."""
    return tuple(_read(root, n) for n in ("look8_rows", "team_rows", "headline", "p3"))


def build_games(
    look8: pd.DataFrame,
    rows: pd.DataFrame,
    predictions: pd.DataFrame,
    p3: pd.DataFrame,
) -> tuple[pd.DataFrame, dict]:
    """One row per headline game, refusing any lost, duplicated or unequal row."""
    for frame in (look8, rows, predictions, p3):
        increment4.require_seasons(frame)
    look8, rows = (f.loc[f.season.isin(SCORED)] for f in (look8, rows))
    for frame in (look8, rows):
        if (
            frame.duplicated([*KEYS, "role"]).any()
            or not frame.role.isin(["home", "away"]).all()
        ):
            raise ValueError("Duplicated or unknown-role team rows")
    if predictions.duplicated(KEYS).any() or p3.duplicated(increment4.GAME).any():
        raise ValueError("Duplicated game rows in the predictions or P3 file")

    look8 = look8.rename(columns={"a": "f3a"})
    per_side = ["team", "population", "p3_margin", "actual", "v5", "r0", "r1"]
    per_side += ["f3a", "p_a"]
    home, away = (
        look8.loc[look8.role.eq(side), [*KEYS, *per_side]] for side in ("home", "away")
    )
    third = [*KEYS, "prior_games", "r1"]
    prior = {
        side: rows.loc[rows.role.eq(side), third].rename(
            columns={"prior_games": f"prior_games_{side}", "r1": f"i4_r1_{side}"}
        )
        for side in ("home", "away")
    }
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
    for side in ("home", "away"):
        games = join(
            games, prior[side], KEYS, "Look 8 and Increment 4 rows differ in keys"
        )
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
            f"{side}_r1": (games[f"r1_{side}"], games[f"i4_r1_{side}"]),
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
    counts = {k: int(v) for k, v in games.population.value_counts().items()}
    if counts != POPULATIONS:
        raise ValueError(f"Expected {POPULATIONS} games, found {counts}")
    forecasts = [
        f"{arm}_{side}"
        for arm in ("v5", "r0", "r1", "f3a", "p_a", "actual")
        for side in ("home", "away")
    ]
    if not np.isfinite(games[[*forecasts, "p3_margin"]].to_numpy(float)).all():
        raise ValueError("Nonfinite or missing forecast or score")
    columns = [*KEYS, "home_team", "away_team", "population", "p3_margin"]
    columns += ["prior_games_home", "prior_games_away", *forecasts]
    parity = {
        "games": len(games),
        "populations": counts,
        "one_home_and_one_away_row_per_game": len(look8) == 2 * len(games),
        "max_abs_difference": gaps,
    }
    return games[columns], parity


def build_pairs(games: pd.DataFrame) -> pd.DataFrame:
    """Home and away expected scores of every arm."""
    out = games.copy()
    for side in ("home", "away"):
        out[f"blend_f3a_v5_{side}"] = (out[f"f3a_{side}"] + out[f"v5_{side}"]) / 2
        out[f"blend_pa_v5_{side}"] = (out[f"p_a_{side}"] + out[f"v5_{side}"]) / 2
    return out


BLENDS = {"blend_f3a_v5": ("f3a", "v5"), "blend_pa_v5": ("p_a", "v5")}


def check_identities(pairs: pd.DataFrame) -> dict:
    """Blend = half the sum per team, so its margin and total are the halves too."""
    out = {}
    for name, (first, second) in BLENDS.items():
        col = {
            arm: (pairs[f"{arm}_home"], pairs[f"{arm}_away"])
            for arm in (name, first, second)
        }
        gaps = {
            "team": max(
                (col[name][i] - (col[first][i] + col[second][i]) / 2).abs().max()
                for i in (0, 1)
            ),
            "margin": (
                col[name][0]
                - col[name][1]
                - ((col[first][0] - col[first][1]) + (col[second][0] - col[second][1]))
                / 2
            )
            .abs()
            .max(),
            "total": (
                col[name][0]
                + col[name][1]
                - ((col[first][0] + col[first][1]) + (col[second][0] + col[second][1]))
                / 2
            )
            .abs()
            .max(),
        }
        for target, gap in gaps.items():
            if not gap <= TOL:
                raise ValueError(f"{name} {target} identity failed")
        out[name] = {target: float(gap) for target, gap in gaps.items()}
    return out


# ------------------------------------------------------------------ id guards
def refuse_look7_ids(*ids: str) -> None:
    if bad := sorted(set(ids) & set(LOOK7_IDS)):
        raise ValueError(f"Look 7 identifiers cannot be candidates or placebos: {bad}")


def placebos_of(arms: tuple[str, ...] = CANDIDATES) -> tuple[str, ...]:
    """The explicit candidate-to-placebo mapping, in the candidates' order."""
    refuse_look7_ids(*arms, *PLACEBO_OF.values())
    return tuple(PLACEBO_OF[arm] for arm in arms)


# ------------------------------------------------------------------ qualification (E4)
def e4_status(f3a_seasons, v5_seasons) -> dict:
    """Earlier out-of-fold seasons per parent, for every headline season."""
    f3a, v5 = set(map(int, f3a_seasons)), set(map(int, v5_seasons))
    folds = {"v5": v5, "f3a": f3a, "blend_f3a_v5": f3a & v5}
    parents = {}
    for parent, seasons in folds.items():
        earlier = {str(s): sorted(f for f in seasons if f < s) for s in SCORED}
        counts = {season: len(v) for season, v in earlier.items()}
        short = any(n < MIN_EARLIER_FOLDS for n in counts.values())
        parents[parent] = {
            "status": "blocked" if short else "eligible",
            "earlier_seasons": earlier,
            "fold_counts": counts,
            "season_2022_checked": counts["2022"] >= MIN_EARLIER_FOLDS,
        }
    return {
        "components": {"v5": sorted(v5), "f3a": sorted(f3a)},
        "parents": parents,
        "minimum_earlier_folds": MIN_EARLIER_FOLDS,
        "rule": "F3-A earlier folds for season S = historical-stage folds union look 8 "
        "folds before S; V5 = 2018, 2019, 2021 plus earlier headline seasons; "
        "the blend uses the intersection",
        "note": "F5 also waits for the finalist freeze.",
    }


def qualification(root: Path, historical: list[int] | tuple[int, ...]) -> dict:
    """E4 from pinned files and the seasons the history stage qualified."""
    if outside := sorted(set(map(int, historical)) - set(EARLY)):
        raise ValueError(f"Historical folds outside 2018, 2019 and 2021: {outside}")

    def seasons(name: str, column: str) -> set[int]:
        frame = _read(root, name, ["season", column])
        return set(map(int, frame.loc[frame[column].notna(), "season"]))

    v5 = seasons("v5_early", "prediction") | seasons("v5_headline", "prediction")
    f3a = seasons("look8_rows", "a") | set(map(int, historical))
    return e4_status(f3a, v5)


# ------------------------------------------------------------------ rules
def shared_index(games: pd.DataFrame) -> tuple[np.ndarray, BlockIndex]:
    """Season-week blocks and the one index matrix every arm shares."""
    blocks = (games.season.astype(str) + "-" + games.week.astype(str)).to_numpy()
    return blocks, block_index_matrix(blocks, REPLICATES, DEFAULT_SEED)


def _summary(diff, games: pd.DataFrame, blocks, index: BlockIndex) -> dict:
    """`paired_summary`; the deciding block statistics survive a flat dyadic variance."""
    try:
        return paired_summary(diff, blocks, index, games.home_team, games.away_team)
    except ValueError as error:
        if "dyadic_team_se" not in str(error):
            raise
    boot = block_bootstrap(diff, blocks, index)
    return {
        "n": len(diff),
        "mean_diff": float(np.mean(diff)),
        "season_week_block_se": boot["se"],
        "block_ci95": boot["ci95"],
        "dyadic_team_ci95": None,
        "dyadic_unavailable": "non-positive dyadic variance",
    }


def _worse_by(games: pd.DataFrame, arm: str) -> dict[str, float]:
    """Arm MAE minus V5 MAE per target; positive is worse."""
    ours = increment4._losses(games, arm)
    base = increment4._losses(games, FALLBACK)
    return {t: float(ours[t].mean() - base[t].mean()) for t in TARGETS}


def gates(
    games: pd.DataFrame,
    arm: str,
    blocks,
    index: BlockIndex,
    e4: dict | None = None,
) -> dict:
    """E1-E3 against V5 on FBS-vs-FBS games, and E4 when `e4` (parents) is given."""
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
    names = ["E1", "E2", "E3"]
    if e4 is not None:
        record = e4[arm]
        out["E4"] = {
            "status": record["status"],
            "fold_counts": record["fold_counts"],
            "passed": record["status"] == "eligible",
        }
        names.append("E4")
    out["passed"] = all(out[gate]["passed"] for gate in names)
    return out


def select(
    games: pd.DataFrame,
    arms: tuple[str, ...],
    blocks,
    index,
    e4: dict | None = None,
) -> dict:
    """The winner rule over `arms`, listed in the fixed tie order."""
    refuse_look7_ids(*arms)
    games = games.loc[games.population.eq("fbs_fbs")]
    results = {arm: gates(games, arm, blocks, index, e4) for arm in arms}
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
    """The winner must beat its own placebo (explicit map) on team-score MAE."""
    if winner == FALLBACK:
        return {"tested": False, "counterpart": None, "passed": None}
    refuse_look7_ids(winner)
    if winner not in PLACEBO_OF:
        raise ValueError(f"No placebo is mapped to {winner}")
    refuse_look7_ids(PLACEBO_OF[winner])
    games = games.loc[games.population.eq("fbs_fbs")]
    counterpart = PLACEBO_OF[winner]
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
    """The retained parent's H and A for all games; no outcome column."""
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


def outcome_variances(
    forecasts: pd.DataFrame, outcomes: pd.DataFrame, seasons=SCORED
) -> pd.DataFrame:
    """C4: per-season margin and total outcome variance of one parent.

    `forecasts` holds the parent's own out-of-fold means (`season`, `game_id`,
    `population`, `H`, `A`) for every qualified season; `outcomes` holds
    `home_points` and `away_points`. For season S the value is the mean squared
    residual over all FBS-vs-FBS games of every qualified season before S,
    game-weighted, expanding window. A season with fewer than three earlier
    qualified seasons has no row. Post-look only; never called by `history` or
    `preflight`.
    """
    both = forecasts.loc[forecasts.population.eq("fbs_fbs")].merge(
        outcomes[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        validate="one_to_one",
    )
    both = both.assign(
        margin_sq=((both.H - both.A) - (both.home_points - both.away_points)) ** 2,
        total_sq=((both.H + both.A) - (both.home_points + both.away_points)) ** 2,
    )
    rows = []
    for season in seasons:
        pool = both.loc[both.season.lt(season)]
        earlier = sorted(set(map(int, pool.season)))
        if len(earlier) < MIN_EARLIER_FOLDS:
            continue
        rows.append(
            {
                "season": int(season),
                "margin_outcome_variance": float(pool.margin_sq.mean()),
                "total_outcome_variance": float(pool.total_sq.mean()),
                "pool_seasons": earlier,
                "pool_games": len(pool),
            }
        )
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ reported
def _maes(games: pd.DataFrame, arms: tuple[str, ...]) -> dict:
    """MAE per target of the named arms; P3 on margin only."""
    out: dict = {"games": len(games)}
    for arm in arms:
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
    placebos = placebos_of()
    shown = (FALLBACK, *REFERENCES, *CANDIDATES)
    arms = (*shown, *placebos)
    fbs = pairs.loc[pairs.population.eq("fbs_fbs")]
    losses = {arm: increment4._losses(fbs, arm) for arm in arms}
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
            "placebo": {"team": gain(PLACEBO_OF[arm], arm, "team")},
        }
        for arm in CANDIDATES
    }
    prior = fbs[["prior_games_home", "prior_games_away"]].min(axis=1)
    return {
        "comparisons": comparisons,
        "by_season": {str(s): _maes(g, shown) for s, g in fbs.groupby("season")},
        "weeks_le_4": _maes(fbs.loc[fbs.week.le(EARLY_WEEK)], shown),
        "by_prior_games_minimum_of_the_two_teams": {
            band: _maes(fbs.loc[prior.between(low, high)], shown)
            for band, (low, high) in BANDS.items()
        },
        "signed_bias_by_role": {
            arm: {
                side: (fbs[f"{arm}_{side}"] - fbs[f"actual_{side}"]).mean()
                for side in ("home", "away")
            }
            for arm in shown
        },
        "total_error_cancellation": {arm: _cancellation(fbs, arm) for arm in shown},
        "fbs_fcs": _maes(pairs.loc[pairs.population.eq("fbs_fcs")], shown),
        "negative_team_means": {
            arm: {
                population: int(
                    (games[[f"{arm}_home", f"{arm}_away"]] < 0).to_numpy().sum()
                )
                for population, games in pairs.groupby("population")
            }
            for arm in arms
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
    selection = select(fbs, CANDIDATES, blocks, index, folds["parents"])
    placebo = select(fbs, placebos_of(), blocks, index)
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


# ------------------------------------------------------------------ historical folds
def assert_no_outcomes(frame: pd.DataFrame) -> None:
    """The earlier-fold export carries means and provenance, never an outcome."""
    if bad := [c for c in frame.columns if _OUTCOME_COLUMNS.search(str(c))]:
        raise ValueError(f"Export carries outcome-like columns: {bad}")


def assert_no_outcome_keys(value, allowed=(), path: str = "$") -> None:
    """No JSON key anywhere names a loss, residual, variance or error."""
    if isinstance(value, dict):
        for key, item in value.items():
            if _OUTCOME_KEYS.search(str(key)) and key not in allowed:
                raise ValueError(
                    f"Stage JSON key {path}.{key} names an outcome statistic"
                )
            assert_no_outcome_keys(item, allowed, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            assert_no_outcome_keys(item, allowed, f"{path}[{i}]")


@dataclass
class Fold:
    """One F3-A fit and the checks that gate it."""

    season: int
    train_seasons: tuple[int, ...]
    training_rows: int
    sds: dict
    beta: np.ndarray
    condition: float
    vif: np.ndarray
    active_rows: dict
    checks: dict = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return all(self.checks.values())

    def record(self) -> dict:
        return signals._json(
            {
                "season": self.season,
                "fit_through_season": max(self.train_seasons),
                "training_seasons": list(self.train_seasons),
                "training_rows": self.training_rows,
                "condition_number": self.condition,
                "valid": self.valid,
                "checks": self.checks,
                "terms": {
                    _term(t): {
                        "beta": float(self.beta[i]),
                        "sd": self.sds.get(t),
                        "vif": float(self.vif[i]),
                        "active_training_rows": self.active_rows[t],
                    }
                    for i, t in enumerate(TERMS_A)
                },
            }
        )


def fit_fold(
    rows: pd.DataFrame,
    season: int,
    train_seasons,
    terms: tuple = TERMS_A,
    min_active: int | None = None,
) -> Fold:
    """The frozen F3-A fit on explicit, strictly earlier seasons.

    Training outcome use is limited to actual - R0 of the training rows (C1).
    """
    min_active = MIN_ACTIVE_ROWS if min_active is None else min_active
    train_seasons = tuple(sorted(map(int, train_seasons)))
    if not train_seasons or max(train_seasons) >= season:
        raise ValueError(
            f"Training seasons {train_seasons} are not all before {season}"
        )
    if set(train_seasons) & set(REFUSED_SEASONS) or season in REFUSED_SEASONS:
        raise ValueError("Seasons 2020 and 2026 are refused")
    train = rows.loc[rows.population.eq("fbs_fbs") & rows.season.isin(train_seasons)]
    if set(train_seasons) - set(map(int, train.season)):
        raise ValueError(f"A training season of {season} has no FBS-vs-FBS rows")
    active = {t: int(train[f"w_{t[0]}_{t[1]}"].gt(0).sum()) for t in terms}
    checks = {"positive_sds": True}
    try:
        sds = f3.term_sds(train, terms)
    except ValueError:
        checks["positive_sds"] = False
        nan = np.full(len(terms), np.nan)
        return Fold(
            season, train_seasons, len(train), {}, nan, np.nan, nan, active, checks
        )
    x = f3.design(train, terms, sds)
    residual = (train.actual - train.r0).to_numpy(float)
    finite = bool(np.isfinite(x).all() and np.isfinite(residual).all())
    full_rank = finite and np.linalg.matrix_rank(x) == len(terms)
    nan = np.full(len(terms), np.nan)
    if full_rank:
        beta = np.linalg.lstsq(x, residual, rcond=None)[0]
        condition, vif = f3._collinearity(x)
    else:
        beta, condition, vif = nan, np.nan, nan
    checks |= {
        "finite_design": finite,
        "full_rank": bool(full_rank),
        "condition_below_10": bool(condition < MAX_CONDITION),
        "active_rows_at_least_1000": all(n >= min_active for n in active.values()),
        "coefficients_finite_and_positive": bool(
            np.isfinite(beta).all() and (beta > 0).all()
        ),
    }
    return Fold(
        season, train_seasons, len(train), sds, beta, condition, vif, active, checks
    )


def forecast_fold(rows: pd.DataFrame, fold: Fold, terms: tuple = TERMS_A) -> pd.Series:
    """R0 plus the fold's correction for every row of its season."""
    if not fold.sds or not np.isfinite(fold.beta).all():
        raise ValueError(f"Fold {fold.season} has no usable coefficients")
    target = rows.season.eq(fold.season)
    out = pd.Series(np.nan, index=rows.index)
    out.loc[target] = (
        rows.loc[target, "r0"].to_numpy(float)
        + f3.design(rows.loc[target], terms, fold.sds) @ fold.beta
    )
    return out


def frozen_training_seasons(season: int) -> tuple[int, ...]:
    return (*f3.TRAIN_ONLY, *(s for s in SCORED if s < season))


def refit_frozen(rows: pd.DataFrame) -> tuple[pd.Series, dict]:
    """Look 8's F3-A rule for the scored seasons, through `fit_fold`."""
    forecast = pd.Series(np.nan, index=rows.index)
    folds = {}
    for season in SCORED:
        fold = fit_fold(rows, season, frozen_training_seasons(season))
        forecast.loc[rows.season.eq(season)] = forecast_fold(rows, fold)[
            rows.season.eq(season)
        ]
        folds[season] = fold
    return forecast, folds


def correction_distribution(values) -> dict:
    values = np.asarray(values, dtype=float)
    return {
        "quantiles": {str(q): float(np.quantile(values, q / 100)) for q in QUANTILES},
        "sd": float(values.std()),
        "rows": len(values),
    }


def material_flags(
    fold: int,
    coefficient_ratio: dict,
    d3_change: dict,
    sd_ratio: float,
) -> list[dict]:
    """The frozen material-concern flags of one historical fold."""
    low, high = COEFFICIENT_BOUNDS
    flags = []
    for term, ratio in coefficient_ratio.items():
        if not np.isfinite(ratio) or ratio <= 0 or ratio < low or ratio > high:
            flags.append(
                {
                    "fold": fold,
                    "rule": "coefficient outside 0.5x to 2x of the 2022 fold, "
                    "or of opposite sign",
                    "term": term,
                    "value": ratio,
                }
            )
    for term, change in d3_change.items():
        if change is None or not np.isfinite(change) or abs(change) > D3_LIMIT:
            flags.append(
                {
                    "fold": fold,
                    "rule": "D3 refit without 2015 changes a coefficient by "
                    "more than 25%",
                    "term": term,
                    "value": change,
                }
            )
    low, high = CORRECTION_SD_BOUNDS
    if not np.isfinite(sd_ratio) or sd_ratio < low or sd_ratio > high:
        flags.append(
            {
                "fold": fold,
                "rule": "correction SD ratio to the 2022 fold outside 0.67 to 1.5",
                "term": None,
                "value": sd_ratio,
            }
        )
    return signals._json(flags)


def analyze_history(rows: pd.DataFrame, reference: dict) -> dict:
    """Fit the three historical folds; diagnostics D1-D4 and the flags.

    `rows` are historical team rows with `ppp` terms; `reference` holds the 2022
    fold: {"beta": {term_name: coefficient}, "correction": array of F3-A - R0 on its
    FBS-vs-FBS rows}. Everything computed here is a coefficient or a forecast.
    """
    folds = {s: fit_fold(rows, s, seasons) for s, seasons in HISTORY_FOLDS.items()}
    ref_dist = correction_distribution(reference["correction"])
    forecasts, d1, d2, d3, flags = {}, {}, {}, {}, []
    for season, fold in folds.items():
        if not fold.valid:
            d1[str(season)] = None
            continue
        forecasts[season] = forecast_fold(rows, fold)
        held = rows.season.eq(season) & rows.population.eq("fbs_fbs")
        correction = forecasts[season][held].to_numpy(float) - rows.loc[
            held, "r0"
        ].to_numpy(float)
        d2[str(season)] = correction_distribution(correction)
        ratios = {
            _term(t): float(fold.beta[i] / reference["beta"][_term(t)])
            for i, t in enumerate(TERMS_A)
        }
        d1[str(season)] = {
            "beta": {_term(t): float(fold.beta[i]) for i, t in enumerate(TERMS_A)},
            "reference_2022_beta": reference["beta"],
            "ratio_to_2022": ratios,
        }
        trimmed = fit_fold(
            rows, season, [s for s in fold.train_seasons if s != 2015], min_active=0
        )
        train = rows.loc[
            rows.population.eq("fbs_fbs") & rows.season.isin(fold.train_seasons)
        ]
        change = {
            _term(t): float(trimmed.beta[i] / fold.beta[i] - 1)
            if trimmed.valid
            else None
            for i, t in enumerate(TERMS_A)
        }
        d3[str(season)] = {
            "share_of_training_rows_from_2015": float(train.season.eq(2015).mean()),
            "refit_training_seasons": list(trimmed.train_seasons),
            "refit_valid": trimmed.valid,
            "relative_coefficient_change": change,
        }
        sd_ratio = d2[str(season)]["sd"] / ref_dist["sd"]
        flags += material_flags(season, ratios, change, sd_ratio)
    d4 = None
    if 2021 in forecasts:
        d4 = {
            "coefficient_ratio_2021_to_2022": d1["2021"]["ratio_to_2022"],
            "correction_sd_ratio_2021_to_2022": d2["2021"]["sd"] / ref_dist["sd"],
            "correction_2021": d2["2021"],
            "correction_2022": ref_dist,
        }
    return {
        "folds": folds,
        "forecasts": forecasts,
        "diagnostics": {
            "D1_coefficients": d1,
            "D2_correction_distribution": d2 | {"2022": ref_dist},
            "D3_cold_start_refit_not_exported": d3,
            "D4_2021_against_2022": d4,
            "thresholds": {
                "coefficient_ratio": list(COEFFICIENT_BOUNDS),
                "d3_relative_change": D3_LIMIT,
                "correction_sd_ratio": list(CORRECTION_SD_BOUNDS),
            },
        },
        "flags": flags,
    }


# ------------------------------------------------------------------ history inputs
def replay_history_r0(games: pd.DataFrame) -> pd.DataFrame:
    """R0 replayed from 2015 through 2021 with the unchanged ridge chain."""
    history = games.loc[games.season.le(max(EARLY))].reset_index(drop=True)
    ridge, _ = models.ridge_forecasts(history[models.INPUT_COLUMNS])
    return ridge[[*KEYS, "home", "away"]].rename(
        columns={"home": "r0_home", "away": "r0_away"}
    )


def historical_rows(games: pd.DataFrame, r0: pd.DataFrame) -> pd.DataFrame:
    """Two team rows per game of 2015-2021 with R0, outcome and venue sign."""
    increment4.require_seasons(games)
    frame = games.loc[games.season.le(max(EARLY))].merge(
        r0, on=KEYS, how="left", validate="one_to_one"
    )
    if frame[["r0_home", "r0_away"]].isna().any().any():
        raise ValueError("A historical game has no replayed R0 forecast")
    parts = []
    for side, other in (("home", "away"), ("away", "home")):
        neutral = frame.neutral.astype(bool)
        sign = 1.0 if side == "home" else -1.0
        parts.append(
            pd.DataFrame(
                {
                    **{k: frame[k] for k in (*KEYS, "population")},
                    "role": side,
                    "team": frame[f"{side}_team"],
                    "opponent": frame[f"{other}_team"],
                    "fbs": frame[f"{side}_fbs"].astype(bool),
                    "sign": np.where(neutral, 0.0, sign),
                    "r0": frame[f"r0_{side}"],
                    "actual": frame[f"{side}_points"].astype(float),
                }
            )
        )
    rows = pd.concat(parts).sort_values([*KEYS, "role"], ignore_index=True)
    return increment4.require_seasons(rows)


def check_base_agreement(rows: pd.DataFrame, base: pd.DataFrame) -> dict:
    """Replayed rows equal the pinned look 8 base rows for 2018, 2019 and 2021."""
    keys = ["season", "game_id", "role"]
    pair = rows.loc[rows.season.isin(EARLY), [*keys, "r0", "actual", "opponent"]].merge(
        base.loc[base.season.isin(EARLY), [*keys, "r0", "actual", "opponent"]],
        on=keys,
        how="outer",
        validate="one_to_one",
        indicator=True,
        suffixes=("", "_base"),
    )
    if not pair._merge.eq("both").all():
        raise ValueError("Historical rows and the pinned rows differ in keys")
    if not pair.opponent.eq(pair.opponent_base).all():
        raise ValueError("Historical and pinned opponents differ")
    gap = (pair.r0 - pair.r0_base).abs().to_numpy(float)
    if not np.isfinite(gap).all() or gap.max() > TOL:
        raise ValueError(f"Replayed R0 differs from the pinned rows: {gap.max()}")
    if not (pair.actual - pair.actual_base).abs().le(TOL).all():
        raise ValueError("Historical actual points differ from the pinned rows")
    return {"rows": len(pair), "max_absolute_r0_difference": float(gap.max())}


def check_reproduction(
    terms: pd.DataFrame, pinned: pd.DataFrame
) -> tuple[dict, pd.Series]:
    """Look 8's F3-A for 2022-2025, recomputed two ways, equals its stored column."""
    ours, folds = refit_frozen(terms)
    theirs, fits = f3.fit_arm(terms, TERMS_A)
    keys = ["season", "game_id", "role"]
    stored = pinned.loc[pinned.season.isin(SCORED), [*keys, "a"]]
    scored = terms.loc[terms.season.isin(SCORED), keys].assign(
        refit=ours[terms.season.isin(SCORED)], frozen=theirs[terms.season.isin(SCORED)]
    )
    pair = scored.merge(stored, on=keys, how="outer", validate="one_to_one")
    if pair[["refit", "frozen", "a"]].isna().any().any():
        raise ValueError("Recomputed and stored F3-A forecasts differ in keys")
    worst = {
        "refit_vs_stored": float((pair.refit - pair.a).abs().max()),
        "refit_vs_fit_arm": float((pair.refit - pair.frozen).abs().max()),
        "fit_arm_vs_stored": float((pair.frozen - pair.a).abs().max()),
    }
    if not all(v <= 1e-12 for v in worst.values()):
        raise ValueError(f"F3-A 2022-2025 is not reproduced: {worst}")
    record = {
        "rows": len(pair),
        "max_absolute_difference": worst,
        "bitwise_equal": bool(np.array_equal(pair.refit.to_numpy(), pair.a.to_numpy())),
        "reference_fold_2022": fits[0],
        "folds": {str(s): f.record() for s, f in folds.items()},
    }
    return record, ours


def v5_coverage(early: pd.DataFrame, v5: pd.DataFrame) -> dict:
    """V5 means per game for 2018/2019/2021; the V5 file must equal the R0 file's."""
    margin = v5.loc[v5.target.eq("margin")].set_index(KEYS).prediction
    total = v5.loc[v5.target.eq("total")].set_index(KEYS).prediction
    games = early.set_index(KEYS)
    if not set(margin.index) == set(total.index) == set(games.index):
        raise ValueError("V5 and R0 early files differ in game keys")
    gap = max(
        (margin - (games.v5_home - games.v5_away).reindex(margin.index)).abs().max(),
        (total - (games.v5_home + games.v5_away).reindex(total.index)).abs().max(),
    )
    if not gap <= TOL:
        raise ValueError(f"V5 means differ between the V5 and R0 files: {gap}")
    per_season = {
        str(season): {
            "games": len(part),
            "fbs_fbs": int(part.population.eq("fbs_fbs").sum()),
            "fbs_fcs": int(part.population.eq("fbs_fcs").sum()),
            "v5_finite": int(
                np.isfinite(part[["v5_home", "v5_away"]]).all(axis=1).sum()
            ),
            "kickoff_present": int(part.kickoff_utc.notna().sum()),
        }
        for season, part in early.groupby("season")
    }
    return {
        "games": len(early),
        "max_absolute_difference_to_v5_file": float(gap),
        "seasons": per_season,
        "passed": all(c["games"] == c["v5_finite"] for c in per_season.values()),
    }


def earlier_fold_forecasts(
    rows: pd.DataFrame,
    folds: dict[int, Fold],
    forecasts: dict[int, pd.Series],
    early: pd.DataFrame,
    code: str,
    inputs: str,
) -> pd.DataFrame:
    """Per-game F3-A, V5 and blend means of the valid historical folds; no outcome."""
    parts = []
    for season, fold in folds.items():
        if season not in forecasts:
            continue
        mine = rows.loc[rows.season.eq(season)].assign(f3a=forecasts[season])
        wide = mine.pivot(
            index=["season", "week", "game_id"], columns="role", values="f3a"
        )
        wide = wide.rename(columns={"home": "f3a_home", "away": "f3a_away"})
        game = early.loc[early.season.eq(season)].merge(
            wide.reset_index(), on=KEYS, validate="one_to_one"
        )
        game = game.assign(
            fold=season,
            fit_through_season=max(fold.train_seasons),
            training_seasons=",".join(map(str, fold.train_seasons)),
        )
        parts.append(game)
    if not parts:
        return pd.DataFrame(columns=[*KEYS])
    out = pd.concat(parts, ignore_index=True)
    for side in ("home", "away"):
        out[f"blend_f3a_v5_{side}"] = (out[f"f3a_{side}"] + out[f"v5_{side}"]) / 2
    out = out.assign(code_sha256=code, input_sha256=inputs)
    columns = [*KEYS, "home_team", "away_team", "home_id", "away_id", "population"]
    columns += ["fold", "fit_through_season", "training_seasons"]
    columns += [
        f"{a}_{s}" for a in ("f3a", "v5", "blend_f3a_v5") for s in ("home", "away")
    ]
    columns += ["code_sha256", "input_sha256"]
    out = out[columns].sort_values(KEYS, ignore_index=True)
    assert_no_outcomes(out)
    return out


def _exported_finite(exported: pd.DataFrame, season: int) -> bool:
    """The export holds the season, and every F3-A mean in it is finite."""
    if "f3a_home" not in exported:
        return False
    part = exported.loc[exported.season.eq(season), ["f3a_home", "f3a_away"]]
    return bool(len(part) and np.isfinite(part.to_numpy(float)).all())


def feasibility(
    *,
    r0_parity: dict,
    ppp: dict,
    reproduction: dict,
    analysis: dict,
    coverage: dict,
    exported: pd.DataFrame,
    v5_seasons: set[int],
    look8_seasons: set[int],
    equivalence: dict | None = None,
) -> dict:
    """Per-criterion pass or blocker, the E4 counts and a recommendation."""
    folds: dict[int, Fold] = analysis["folds"]
    valid = sorted(s for s, f in folds.items() if f.valid)
    complete = [s for s in valid if _exported_finite(exported, s)]
    e4 = e4_status(look8_seasons | set(complete), v5_seasons)
    blockers = []
    for season, fold in folds.items():
        for name, ok in fold.checks.items():
            if not ok:
                blockers.append(f"fold {season}: numerical check {name} failed")
    blockers += [
        f"material concern, fold {f['fold']}: {f['rule']} ({f['term']}, {f['value']})"
        for f in analysis["flags"]
    ]
    if not coverage["passed"]:
        blockers.append("V5 coverage of 2018, 2019 and 2021 is incomplete")
    if equivalence is None or not equivalence["passed"]:
        blockers.append(
            "cutoff equivalence was not shown for every regular season week"
        )
    for parent in ("f3a", "blend_f3a_v5"):
        if e4["parents"][parent]["status"] != "eligible":
            blockers.append(f"E4: {parent} lacks three earlier folds for a season")
    both_fail = all(
        e4["parents"][p]["status"] != "eligible" for p in ("f3a", "blend_f3a_v5")
    )
    if both_fail:
        recommendation = (
            "Do not recommend look 11: both challengers fail E4. Record a V5 "
            "freeze without a look after checking V5's own qualification and "
            "parent readiness, or seek a separately approved remedy."
        )
    elif blockers:
        recommendation = (
            "Report these blockers to the owner before any declaration; a "
            "material-concern flag needs owner review of the training origin."
        )
    else:
        recommendation = (
            "Historical folds are feasible and pass every frozen check; proceed "
            "to the two preflights."
        )
    return {
        "criteria": {
            "r0_parity": {"passed": True, **r0_parity},
            "ppp_parity": {"passed": True, **ppp},
            "frozen_rule_reproduces_look8_2022_2025": {
                "passed": True,
                "max_absolute_difference": reproduction["max_absolute_difference"],
                "bitwise_equal": reproduction["bitwise_equal"],
            },
            "numerical_validity": {
                str(s): {"passed": f.valid, "checks": f.checks}
                for s, f in folds.items()
            },
            "material_concern_flags": {
                "passed": not analysis["flags"],
                "flags": analysis["flags"],
            },
            "v5_coverage": coverage,
            "cutoff_equivalence": equivalence
            if equivalence is not None
            else {"executed": False, "passed": None},
            "e4_earlier_folds": e4,
        },
        "historical_folds": {
            str(s): {"valid": s in complete, "rows": int(exported.season.eq(s).sum())}
            for s in folds
        },
        "blockers": blockers,
        "recommendation": recommendation,
    }


def equivalence_games(root: Path, storage) -> pd.DataFrame:
    """Every pinned regular-season game of 2015-2019 and 2021-2025."""
    return f3.assemble(root, storage).games


def cutoff_equivalence(
    games: pd.DataFrame, expected_seasons: tuple[int, ...] | None = None
) -> dict:
    """The model cutoff and the export cutoff admit identical observations.

    For every (season, week) of every regular season, compare the game-id sets the
    R0 chain (`models._usable`) and the possession window (`increment4._window`,
    FBS games) admit at the week's earliest kickoff and at that kickoff less
    `EXPORT_CUTOFF_SHIFT`. Also count the observations whose availability (kickoff
    plus six hours) equals the model cutoff exactly. Any difference is listed by
    key and fails the check; nothing is adjusted.
    """
    increment4.require_seasons(games)
    expected_seasons = ALL_SEASONS if expected_seasons is None else expected_seasons
    hours = pd.Timedelta(hours=models.AVAILABILITY_HOURS)
    mismatches, weeks, boundary = [], 0, 0
    for season, season_games in games.groupby("season"):
        fbs = season_games.loc[season_games.population.eq("fbs_fbs")]
        cutoffs = season_games.groupby("week").kickoff_utc.min()
        for week, cutoff in cutoffs.items():
            weeks += 1
            revised = cutoff - EXPORT_CUTOFF_SHIFT
            admitted = {
                "r0_usable_games": lambda c: set(
                    map(int, models._usable(season_games, week, c).game_id)
                ),
                "possession_window": lambda c: set(
                    map(int, increment4._window(fbs, week, c))
                ),
            }
            for source, admit in admitted.items():
                original, export = admit(cutoff), admit(revised)
                if original != export:
                    mismatches.append(
                        {
                            "season": int(season),
                            "week": int(week),
                            "source": source,
                            "admitted_by_model_cutoff_only": sorted(original - export),
                            "admitted_by_export_cutoff_only": sorted(export - original),
                        }
                    )
            earlier = season_games.loc[season_games.week.lt(week)]
            boundary += int((earlier.kickoff_utc + hours).eq(cutoff).sum())
    missing = sorted(set(expected_seasons) - set(map(int, games.season)))
    return {
        "executed": True,
        "passed": not mismatches and not missing,
        "convention": "export cutoff_utc = model cutoff - 1 microsecond",
        "seasons_covered": sorted(set(map(int, games.season))),
        "missing_seasons": missing,
        "weeks_checked": weeks,
        "boundary_observations_at_the_model_cutoff": boundary,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


def ppp_verification(storage, data) -> dict:
    """C2: Increment 3 parity of the historical `ppp`, and what it does not cover."""
    return {
        "per_game_values": f3.values_parity(storage, data.values),
        "checkpoints": f3.checkpoint_parity(
            data.games, data.weekly, f3.increment3_rows(storage)
        ),
        "independently_verified": (
            "per-game ppp for 2015-2019 and 2021; season-to-date ppp at "
            "checkpoints 2, 4, 6 and 8"
        ),
        "not_independently_verified": (
            "k = 4 weights at weekly cutoffs between the checkpoints; covered "
            "only by the shared code path and tests"
        ),
        "availability_parity": (
            "stage possession-preflight-08c448d5813e covers only the three "
            "measurements it measured"
        ),
    }


def publish_history(
    storage,
    *,
    commit: str,
    exported: pd.DataFrame,
    feasible: dict,
    diagnostics: dict,
    provenance: dict,
    metadata: dict,
):
    """Write the history stage's children and publish it, create-once."""
    assert_no_outcomes(exported)
    for name, value in (
        ("feasibility", feasible),
        ("diagnostics", diagnostics),
        ("fold_provenance", provenance),
    ):
        assert_no_outcome_keys(value)
    identity = f"phase-d-history-{commit[:12]}"
    children = [
        storage.write(
            key=f"{RUNS}/{identity}/earlier_fold_forecasts.parquet",
            data=benchmarks._parquet(exported),
        ),
        *(
            storage.write(
                key=f"{RUNS}/{identity}/{name}.json",
                data=canonical_json(signals._json(value)),
            )
            for name, value in (
                ("feasibility", feasible),
                ("diagnostics", diagnostics),
                ("fold_provenance", provenance),
            )
        ),
    ]
    return storage.publish_stage(
        stage="history",
        identity=identity,
        children=children,
        metadata={"commit": commit, **metadata},
    )


def history(root: Path) -> dict:
    """Non-scoring feasibility of the historical F3-A folds, and their export."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    pins = input_pins(root) | f3.input_pins(root)
    data = f3.assemble(root, storage)
    early = _read(root, "early")
    pinned_early = early[[*KEYS, "ridge_home", "ridge_away"]]

    replayed = replay_history_r0(data.games)
    r0_parity = increment4.check_replay(
        replayed.loc[replayed.season.isin(EARLY)].rename(
            columns={"r0_home": "home", "r0_away": "away"}
        ),
        pinned_early,
    ) | {"replayed_seasons": sorted(set(map(int, replayed.season)))}
    rows = historical_rows(data.games, replayed)
    base_agreement = check_base_agreement(rows, data.base)
    ppp = ppp_verification(storage, data)
    terms = f3.term_rows(rows, data.weekly)

    scored_terms = f3.term_rows(data.base, data.weekly)
    look8 = _read(root, "look8_rows", ["season", "game_id", "role", "a", "r0"])
    reproduction, refit = check_reproduction(scored_terms, look8)
    fits = reproduction["reference_fold_2022"]["terms"]
    held = scored_terms.season.eq(2022) & scored_terms.population.eq("fbs_fbs")
    reference = {
        "beta": {name: fit["beta"] for name, fit in fits.items()},
        "correction": (refit[held] - scored_terms.loc[held, "r0"]).to_numpy(float),
    }

    analysis = analyze_history(terms, reference)
    v5_file = _read(root, "v5_early")
    coverage = v5_coverage(early, v5_file)
    code, inputs = _code_sha256(), sha256(canonical_json(pins))
    exported = earlier_fold_forecasts(
        terms, analysis["folds"], analysis["forecasts"], early, code, inputs
    )
    v5_seasons = {
        int(s)
        for name in ("v5_early", "v5_headline")
        for s in _read(root, name, ["season"]).season
    }
    look8_seasons = set(map(int, look8.loc[look8.a.notna(), "season"]))
    feasible = feasibility(
        r0_parity=r0_parity | {"base_agreement": base_agreement},
        ppp=ppp,
        reproduction=reproduction,
        analysis=analysis,
        coverage=coverage,
        exported=exported,
        v5_seasons=v5_seasons,
        look8_seasons=look8_seasons,
        equivalence=cutoff_equivalence(data.games),
    )
    provenance = {
        "amendment": "historical folds extend the F3-A training origin to 2015",
        "folds": {str(s): f.record() for s, f in analysis["folds"].items()},
        "unavailable_warm_up_rows": "R0 forecasts of 2015-2017 serve only as F3-A "
        "training targets, never as residual evidence",
        "code_sha256": code,
        "input_sha256": inputs,
    }
    stage = publish_history(
        storage,
        commit=commit,
        exported=exported,
        feasible=feasible,
        diagnostics=analysis["diagnostics"],
        provenance=provenance,
        metadata={
            "module_sha256": _module_sha256(),
            "input_sha256": pins,
            "blockers": feasible["blockers"],
            "recommendation": feasible["recommendation"],
        },
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "blockers": feasible["blockers"],
        "recommendation": feasible["recommendation"],
    }


def load_history(storage, key: str, expected_sha256: str | None = None) -> dict:
    """The verified history stage: feasibility, export and provenance."""
    ref, payload = benchmarks.load_stage(storage, key, expected_sha256)
    feasible = json.loads(benchmarks.stage_child(storage, payload, "feasibility.json"))
    exported = pd.read_parquet(
        io.BytesIO(
            benchmarks.stage_child(storage, payload, "earlier_fold_forecasts.parquet")
        )
    )
    assert_no_outcomes(exported)
    increment4.require_seasons(exported)
    qualified = [
        int(s)
        for s, record in feasible["historical_folds"].items()
        if record["valid"] and _exported_finite(exported, int(s))
    ]
    return {
        "ref": ref,
        "payload": payload,
        "feasibility": feasible,
        "forecasts": exported,
        "qualified_seasons": sorted(qualified),
    }


# ------------------------------------------------------------------ parent readiness
def schedule_frame(early: pd.DataFrame, headline: pd.DataFrame) -> pd.DataFrame:
    """Every pinned regular-season game with kickoff, ids and classification."""
    columns = [*KEYS, "kickoff_utc", "home_id", "away_id", "home_fbs", "away_fbs"]
    schedule = pd.concat([early[columns], headline[columns]], ignore_index=True)
    if schedule.duplicated(["season", "game_id"]).any():
        raise ValueError("Duplicated games in the pinned schedule")
    schedule["kickoff_utc"] = pd.to_datetime(schedule.kickoff_utc, utc=True)
    return schedule.sort_values(KEYS, ignore_index=True)


def _cutoffs_and_inputs(schedule: pd.DataFrame) -> pd.DataFrame:
    """Per (season, week): the earliest kickoff, and the latest availability at it.

    A game's result is available six hours after kickoff. The forecast uses every
    game whose result is available by the cutoff, so the latest such availability
    is `inputs_available_at`; it is at most the cutoff by construction.
    """
    hours = pd.Timedelta(hours=models.AVAILABILITY_HOURS)
    cutoffs = (
        schedule.groupby(["season", "week"]).kickoff_utc.min().rename("cutoff_utc")
    ).reset_index()
    available = np.sort((schedule.kickoff_utc + hours).to_numpy("datetime64[ns]"))
    at = cutoffs.cutoff_utc.to_numpy("datetime64[ns]")
    where = np.searchsorted(available, at, side="right")
    latest = np.where(
        where > 0, available[np.maximum(where - 1, 0)], np.datetime64("NaT")
    )
    cutoffs["inputs_available_at"] = pd.to_datetime(latest, utc=True)
    return cutoffs


def _completed_before(schedule: pd.DataFrame) -> dict:
    """Sorted kickoffs per (season, team): the rule `verify_completed_counts` uses."""
    long = pd.concat(
        schedule[["season", f"{s}_id", "kickoff_utc"]].set_axis(
            ["season", "team", "kickoff_utc"], axis=1
        )
        for s in ("home", "away")
    )
    return {
        key: np.sort(part.kickoff_utc.to_numpy("datetime64[ns]"))
        for key, part in long.groupby(["season", "team"])
    }


def parent_means(pairs: pd.DataFrame, arm: str) -> dict:
    """Home and away means and the additive components of one parent."""
    cols = {
        name: pairs[f"{name}_home"] - pairs[f"{name}_away"] for name in ("v5", "r0")
    }
    home, away = pairs[f"{arm}_home"], pairs[f"{arm}_away"]
    if arm == "v5":
        parts = {"v5": cols["v5"]}
    elif arm == "f3a":
        parts = {
            "r0": cols["r0"],
            "possession_correction": (home - pairs.r0_home) - (away - pairs.r0_away),
        }
    else:
        full = pairs.f3a_home - pairs.f3a_away
        parts = {"f3a_half": full / 2, "v5_half": cols["v5"] / 2}
    return {"home": home, "away": away, "components": parts}


def _parent_rows(
    pairs: pd.DataFrame,
    schedule: pd.DataFrame,
    arm: str,
    quals: dict,
    *,
    code: str,
    inputs: dict,
    shift: pd.Timedelta,
    variances: pd.DataFrame | None = None,
) -> list[dict]:
    """Rows with `cutoff_utc` = model cutoff - `shift`; the model cutoff is kept."""
    eligible = {
        int(s)
        for s, n in quals["parents"][arm]["fold_counts"].items()
        if n >= MIN_EARLIER_FOLDS
    }
    values = None
    if variances is not None:
        values = variances.set_index("season")
        eligible &= set(map(int, values.index))
    games = pairs.loc[pairs.season.isin(eligible)].merge(
        schedule, on=KEYS, validate="one_to_one"
    )
    cutoffs = _cutoffs_and_inputs(schedule)
    games = games.merge(cutoffs, on=["season", "week"], validate="many_to_one")
    means = parent_means(games, arm)
    kicks = _completed_before(schedule)
    digest = sha256(canonical_json(inputs))
    rows = []
    for i, game in enumerate(games.itertuples(index=False)):
        margin = float(means["home"].iloc[i] - means["away"].iloc[i])
        counts = {
            side: int(
                np.searchsorted(
                    kicks[game.season, getattr(game, f"{side}_id")],
                    np.datetime64(game.kickoff_utc.value, "ns"),
                    side="left",
                )
            )
            for side in ("home", "away")
        }
        fcs = game.population == "fbs_fcs"
        margin_variance = total_variance = SYNTHETIC_VARIANCE
        if values is not None:
            margin_variance = float(values.margin_outcome_variance[game.season])
            total_variance = float(values.total_outcome_variance[game.season])
        rows.append(
            {
                "season": int(game.season),
                "week": int(game.week),
                "game_id": int(game.game_id),
                "fold": int(game.season),
                "fit_through_season": int(game.season) - 1,
                "is_warmup": False,
                "warmup_reason": None,
                "cutoff_utc": game.cutoff_utc - shift,
                "model_cutoff_utc": game.cutoff_utc,
                "kickoff_utc": game.kickoff_utc,
                "inputs_available_at": game.inputs_available_at,
                "home_team_id": int(game.home_id),
                "away_team_id": int(game.away_id),
                "home_classification": "fbs" if game.home_fbs else "fcs",
                "away_classification": "fbs" if game.away_fbs else "fcs",
                "population": game.population,
                "home_completed_games": counts["home"],
                "away_completed_games": counts["away"],
                "mu_margin": margin,
                "mu_total": float(means["home"].iloc[i] + means["away"].iloc[i]),
                "margin_outcome_variance": margin_variance,
                "total_outcome_variance": total_variance,
                "mean_components": {
                    k: float(v.iloc[i]) for k, v in means["components"].items()
                },
                "fcs_mean_term": None,
                "fcs_mean_term_applied": 0,
                "fcs_suppressed_reason": FCS_REASON if fcs else None,
                "code_sha256": code,
                "input_sha256": digest,
            }
        )
    return rows


def parent_rows(
    pairs: pd.DataFrame,
    schedule: pd.DataFrame,
    arm: str,
    quals: dict,
    *,
    code: str,
    inputs: dict,
    variances: pd.DataFrame | None = None,
) -> list[dict]:
    """`forecast_parent_v1` rows of one parent under the export cutoff convention.

    Variances are synthetic unless a per-season `variances` table is given.
    """
    return _parent_rows(
        pairs,
        schedule,
        arm,
        quals,
        code=code,
        inputs=inputs,
        shift=EXPORT_CUTOFF_SHIFT,
        variances=variances,
    )


def _violation_counts(report) -> dict[str, int]:
    counts: dict[str, int] = {}
    for message in report.violations:
        rule = re.sub(r"\d[\d.e+-]*", "#", message.split("): ", 1)[-1])
        counts[rule] = counts.get(rule, 0) + 1
    return dict(sorted(counts.items()))


def _completed_schedule(schedule: pd.DataFrame) -> pd.DataFrame:
    """The headline seasons' schedule in `verify_completed_counts` form."""
    return schedule.assign(completed=True, start_date=schedule.kickoff_utc).loc[
        lambda f: f.season.isin(SCORED)
    ]


def _means_sha(rows: list[dict]) -> str:
    return sha256(
        canonical_json(
            [
                [r["season"], r["game_id"], r["mu_margin"], r["mu_total"]]
                + sorted(r["mean_components"].items())
                for r in rows
            ]
        )
    )


def parent_equivalence(
    rows: list[dict], original: list[dict], pairs: pd.DataFrame, arm: str
) -> dict:
    """Export-cutoff rows against model-cutoff rows and the source means."""
    margin = pairs.set_index(KEYS)
    source = {
        (r["season"], r["week"], r["game_id"]): (
            float(margin.loc[r["season"], r["week"], r["game_id"]][f"{arm}_home"])
            - float(margin.loc[r["season"], r["week"], r["game_id"]][f"{arm}_away"]),
            float(margin.loc[r["season"], r["week"], r["game_id"]][f"{arm}_home"])
            + float(margin.loc[r["season"], r["week"], r["game_id"]][f"{arm}_away"]),
        )
        for r in rows
    }
    same = {
        "game_coverage": [(r["season"], r["week"], r["game_id"]) for r in rows]
        == [(r["season"], r["week"], r["game_id"]) for r in original],
        "forecast_means": _means_sha(rows) == _means_sha(original),
        "forecast_means_equal_source": all(
            abs(source[r["season"], r["week"], r["game_id"]][0] - r["mu_margin"]) <= TOL
            and abs(source[r["season"], r["week"], r["game_id"]][1] - r["mu_total"])
            <= TOL
            for r in rows
        ),
        "completed_game_counts": all(
            (a["home_completed_games"], a["away_completed_games"])
            == (b["home_completed_games"], b["away_completed_games"])
            for a, b in zip(rows, original)
        ),
        "feature_availability": all(
            a["inputs_available_at"] == b["inputs_available_at"]
            for a, b in zip(rows, original)
        ),
        "model_cutoff_preserved": all(
            a["model_cutoff_utc"] == b["cutoff_utc"] for a, b in zip(rows, original)
        ),
        "export_cutoff_before_kickoff": all(
            r["cutoff_utc"] < r["kickoff_utc"] for r in rows
        ),
    }
    return {
        **same,
        "means_sha256": _means_sha(rows),
        "passed": all(same.values()),
    }


def readiness(
    pairs: pd.DataFrame,
    schedule: pd.DataFrame,
    quals: dict,
    *,
    code: str,
    inputs: dict[str, str],
) -> dict:
    """Parent readiness of V5, F3-A and the blend; real means, synthetic variances."""
    sched = _completed_schedule(schedule)
    first = _cutoffs_and_inputs(schedule)
    first_games = pairs.merge(
        schedule[[*KEYS, "kickoff_utc"]], on=KEYS, validate="one_to_one"
    ).merge(first, on=["season", "week"])
    out = {
        "variances": f"SYNTHETIC constant {SYNTHETIC_VARIANCE}; not real variances",
        "cutoff_rule": "model cutoff = the week's earliest kickoff; exported "
        "cutoff_utc = model cutoff - 1 microsecond, with model_cutoff_utc kept; "
        "inputs_available_at = the latest kickoff + 6 h at or before the model cutoff",
        "games_at_the_week_first_kickoff": int(
            first_games.kickoff_utc.eq(first_games.cutoff_utc).sum()
        ),
        "outcomes": "no outcome column in any parent row; outcomes are keyed apart",
        "parents": {},
    }
    prov = {"orientation": forecast_parent.ORIENTATION}
    for arm in (FALLBACK, *CANDIDATES):
        rows = parent_rows(pairs, schedule, arm, quals, code=code, inputs=inputs)
        record = {
            "fold_qualification": quals["parents"][arm]["fold_counts"],
            "seasons_with_rows": sorted({r["season"] for r in rows}),
            "rows": len(rows),
        }
        if not rows:
            out["parents"][arm] = record | {"validate_ok": False}
            continue
        original = _parent_rows(
            pairs,
            schedule,
            arm,
            quals,
            code=code,
            inputs=inputs,
            shift=pd.Timedelta(0),
        )
        manifest = forecast_parent.build_manifest(
            rows,
            producer=f"phase_d_selection:{arm}",
            model_id=arm,
            code_sha256=code,
            input_sha256=inputs,
            fcs_mean_term_provenance={
                **prov,
                "fit_through_season": max(r["fit_through_season"] for r in rows),
                "parent_sha256": _means_sha(rows),
            },
            mean_components_additive=True,
        )
        report = forecast_parent.validate(rows, manifest)
        counts = forecast_parent.verify_completed_counts(rows, sched)
        out["parents"][arm] = record | {
            "validate_ok": report.ok,
            "violations_by_rule": _violation_counts(report),
            "completed_counts_ok": counts.ok,
            "completed_count_violations": len(counts.violations),
            "unverified_fcs_side_counts": len(counts.unverified),
            "rows_sha256": manifest["rows_sha256"],
            "mean_components": sorted(rows[0]["mean_components"]),
            "fcs_mean_term": "suppressed with a reason: the pooled FCS entity sits "
            "inside the forecast mean, so no separate additive term exists",
            "equivalence_to_model_cutoff": parent_equivalence(
                rows, original, pairs, arm
            ),
        }
    return out


# ------------------------------------------------------------------ readiness gate
def _entry(executed: bool, passed: bool | None, detail) -> dict:
    return {"executed": executed, "passed": passed, "detail": detail}


def _history_integrity(feasible: dict) -> dict[str, dict]:
    """Each history criterion as a gate entry; a missing one is not executed."""
    criteria = feasible["criteria"]

    def criterion(name: str, passed_of) -> dict:
        record = criteria.get(name)
        if not record or record.get("executed") is False:
            return _entry(False, None, f"{name} missing from the history stage")
        return _entry(True, bool(passed_of(record)), record.get("detail", name))

    return {
        "history_blockers_empty": _entry(
            True, not feasible["blockers"], feasible["blockers"]
        ),
        "history_material_concern_flags": criterion(
            "material_concern_flags", lambda r: r["passed"]
        ),
        "history_numerical_validity": criterion(
            "numerical_validity", lambda r: all(f["passed"] for f in r.values())
        ),
        "history_r0_and_ppp_parity": _entry(
            True,
            bool(
                criteria.get("r0_parity", {}).get("passed") is True
                and criteria.get("ppp_parity", {}).get("passed") is True
            ),
            "R0 replay and possession-value parity",
        ),
        "history_frozen_rule_reproduction": criterion(
            "frozen_rule_reproduces_look8_2022_2025", lambda r: r["passed"]
        ),
        "history_v5_coverage": criterion("v5_coverage", lambda r: r["passed"]),
        "cutoff_equivalence_history": criterion(
            "cutoff_equivalence", lambda r: r["passed"] is True
        ),
    }


def readiness_gate(
    *,
    feasible: dict,
    equivalence: dict,
    parents: dict,
    quals: dict,
    stale: list[str],
) -> dict:
    """The preflight's gate: what ran (`executed`) and what passed (`passed`).

    E4 failing for a challenger makes it ineligible; it is not a gate failure, so
    that entry records only that E4 was evaluated.
    """
    entries = _history_integrity(feasible)
    entries["cutoff_equivalence_preflight"] = _entry(
        True,
        bool(equivalence["passed"]),
        {
            "weeks_checked": equivalence["weeks_checked"],
            "mismatch_count": equivalence["mismatch_count"],
            "boundary_observations": equivalence[
                "boundary_observations_at_the_model_cutoff"
            ],
        },
    )
    detail, ok = {}, True
    for arm in (FALLBACK, *CANDIDATES):
        record = parents["parents"][arm]
        required = [
            int(s)
            for s, n in quals["parents"][arm]["fold_counts"].items()
            if n >= MIN_EARLIER_FOLDS
        ]
        if arm == FALLBACK:
            required = list(SCORED)
        passed = (record["rows"] > 0 or not required) and record.get(
            "seasons_with_rows", []
        ) == sorted(required)
        if record["rows"]:
            passed = (
                passed
                and record["validate_ok"] is True
                and not record["violations_by_rule"]
                and record["completed_counts_ok"] is True
                and record["equivalence_to_model_cutoff"]["passed"] is True
            )
        detail[arm] = {"rows": record["rows"], "passed": bool(passed)}
        ok &= bool(passed)
    entries["parent_readiness"] = _entry(True, ok, detail)
    entries["identities"] = _entry(True, True, "blend identities within tolerance")
    entries["pins_verified"] = _entry(True, True, "pinned inputs and history stage")
    entries["e4_evaluated"] = _entry(
        True,
        True,
        {a: p["status"] for a, p in quals["parents"].items()},
    )
    entries["module_list_current"] = _entry(True, not stale, stale)
    failures = sorted(
        name
        for name, e in entries.items()
        if not (e["executed"] is True and e["passed"] is True)
    )
    return {"entries": entries, "ready": not failures, "failures": failures}


def _stale_modules(label: str, recorded: dict, disk: dict) -> list[str]:
    """Differences between a stage's module hashes and the current import graph."""
    out = []
    if set(recorded) != set(disk):
        out.append(f"{label}: import graph differs")
    out += [
        f"{label}: {path}"
        for path in sorted(set(recorded) & set(disk))
        if recorded[path] != disk[path]
    ]
    return out


def _child_json(storage, payload: dict, name: str):
    found = [c for c in payload["children"] if c["key"].endswith(f"/{name}")]
    return json.loads(benchmarks.stage_child(storage, payload, name)) if found else None


def verify_receipts(
    storage, preflight_payload: dict, *, history_pin: dict | None = None
) -> dict:
    """Refuse unless the pinned preflight and history receipts are ready and current.

    Returns the verified history. `passed` must be True, never merely executed.
    """
    meta = preflight_payload["metadata"]
    gate = _child_json(storage, preflight_payload, "readiness_gate.json")
    if gate is None:
        raise ValueError("Readiness gate is missing from the preflight stage")
    entries = gate.get("entries") or {}
    unresolved = sorted(
        name
        for name, e in entries.items()
        if not (e.get("executed") is True and e.get("passed") is True)
    )
    if gate.get("ready") is not True or gate.get("failures"):
        raise ValueError(
            f"Readiness gate is not ready: {gate.get('failures') or unresolved}"
        )
    if unresolved or not entries:
        raise ValueError(
            f"Readiness gate entries executed but not passed: {unresolved}"
        )
    pinned = meta["history_stage"]
    if history_pin is not None and history_pin != pinned:
        raise ValueError("The preflight pins a different history stage than the config")
    hist = load_history(storage, pinned["key"], pinned["sha256"])
    feasible = hist["feasibility"]
    if feasible["blockers"]:
        raise ValueError(f"History blockers remain: {feasible['blockers']}")
    criteria = feasible["criteria"]
    if not criteria["material_concern_flags"]["passed"]:
        raise ValueError("History material-concern flags are raised")
    failed = sorted(
        name
        for name, entry in _history_integrity(feasible).items()
        if not (entry["executed"] and entry["passed"])
    )
    if failed:
        raise ValueError(f"History integrity checks failed: {failed}")
    disk = _module_sha256()
    stale = _stale_modules("preflight", meta["module_sha256"], disk)
    stale += _stale_modules(
        "history", hist["payload"]["metadata"].get("module_sha256", {}), disk
    )
    stale += [
        f"HEAD: {path}"
        for path, digest in disk.items()
        if sha256(benchmarks._git("show", f"HEAD:{path}")) != digest
    ]
    if stale:
        raise ValueError(f"Stale dependencies: {stale}")
    return hist


# ------------------------------------------------------------------ preflight
def preflight(root: Path, history_key: str, history_sha256: str | None = None) -> dict:
    """Non-scoring, deterministic receipts; no candidate metric is computed."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    inputs = input_pins(root)
    hist = load_history(storage, history_key, history_sha256)
    pinned = {"key": hist["ref"].key, "sha256": hist["ref"].sha256}
    games, parity = build_games(*assemble(root))
    pairs = build_pairs(games)
    quals = qualification(root, hist["qualified_seasons"])
    modules = _module_sha256()
    code = sha256(canonical_json(modules))
    early, headline = _read(root, "early"), _read(root, "headline")
    parents = readiness(
        pairs,
        schedule_frame(early, headline),
        quals,
        code=code,
        inputs=inputs | {"history_stage": pinned["sha256"]},
    )
    equivalence = cutoff_equivalence(equivalence_games(root, storage))
    stale = _stale_modules(
        "history", hist["payload"]["metadata"].get("module_sha256", {}), modules
    )
    gate = readiness_gate(
        feasible=hist["feasibility"],
        equivalence=equivalence,
        parents=parents,
        quals=quals,
        stale=stale,
    )
    receipts = {
        "parity.json": parity,
        "identities.json": check_identities(pairs),
        "qualification.json": quals,
        "parent_readiness.json": parents,
        "cutoff_equivalence.json": equivalence,
        "readiness_gate.json": gate,
        "history_stage.json": pinned
        | {
            "blockers": hist["feasibility"]["blockers"],
            "recommendation": hist["feasibility"]["recommendation"],
        },
        "input_hashes.json": {
            "inputs": inputs,
            "history_stage": pinned,
            "modules": modules,
        },
        "power.json": POWER,
    }
    identity = f"phase-d-preflight-{commit[:12]}"
    children = [
        storage.write(
            key=f"{RUNS}/{identity}/{name}", data=canonical_json(signals._json(value))
        )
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
            "history_stage": pinned,
            "power": POWER,
            "qualification": quals,
        },
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "receipt_sha256": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in children},
        "ready": gate["ready"],
        "failures": gate["failures"],
        "blockers": hist["feasibility"]["blockers"],
        "parent_readiness": {
            arm: {
                k: v
                for k, v in record.items()
                if k in ("rows", "validate_ok", "violations_by_rule")
            }
            for arm, record in parents["parents"].items()
        },
    }


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "family": FAMILY,
        "expected_look": EXPECTED_LOOK,
        "preflight_stage": stage,
        "history_stage": meta["history_stage"],
        "modules": meta["module_sha256"],
        "inputs": meta["input_sha256"],
        "seeds": SEEDS,
        "candidates": list(CANDIDATES),
        "placebo_of": PLACEBO_OF,
        "gates": {
            "season_limit": SEASON_LIMIT,
            "early_max_week": EARLY_WEEK,
            "tolerance": TOL,
            "mcs_alpha": MCS_ALPHA,
            "minimum_earlier_folds": MIN_EARLIER_FOLDS,
        },
        "export_cutoff_shift_microseconds": 1,
        "power": meta["power"],
    }


def declare(preflight_key: str | None = None, *, authorized: bool = False) -> dict:
    """Write CONFIG from a ready preflight stage; registers and computes nothing."""
    if not authorized:
        raise PermissionError("declare needs --authorized: the owner has not approved")
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = f"{RUNS}/phase-d-preflight-{commit[:12]}/preflight.json"
    ref, payload = benchmarks.load_stage(storage, preflight_key)
    verify_receipts(storage, payload)  # before anything is written
    config = build_config({"key": ref.key, "sha256": ref.sha256}, payload["metadata"])
    CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def check_declaration(
    root: Path, storage, config: dict, preflight_payload: dict, quals: dict
) -> dict:
    """Config, committed copy, receipts, stages, disk, HEAD and inputs all agree."""
    committed = benchmarks._git("show", f"HEAD:{CONFIG_IN_REPO}")
    if committed != CONFIG.read_bytes():
        raise ValueError("CONFIG is not committed at HEAD")
    meta = preflight_payload["metadata"]
    if config != build_config(config["preflight_stage"], meta):
        raise ValueError("CONFIG differs from the preflight stage or the constants")
    hist = verify_receipts(
        storage, preflight_payload, history_pin=config["history_stage"]
    )
    if meta["qualification"] != quals:
        raise ValueError("E4 qualification differs from the preflight stage")
    disk = _module_sha256()
    if set(config["modules"]) != set(disk):
        raise ValueError("CONFIG modules differ from the runner's import graph")
    for path in disk:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    if config["inputs"] != input_pins(root):
        raise ValueError("CONFIG inputs differ from the pinned inputs")
    return hist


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
    hist = load_history(
        storage, config["history_stage"]["key"], config["history_stage"]["sha256"]
    )
    folds = qualification(root, hist["qualified_seasons"])
    check_declaration(root, storage, config, payload, folds)
    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    run_id = f"phase-d-selection-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
        "history_stage": config["history_stage"],
    }
    declared = {
        "candidates": list(CANDIDATES),
        "placebo_of": PLACEBO_OF,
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
    # Data checks and means only: a parity failure registers no look.
    games, _ = build_games(*assemble(root))
    pairs = build_pairs(games)
    check_identities(pairs)
    if not family:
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
    if not report and increment4._exists(storage, f"{prefix}scoring.json"):
        raise ValueError(f"{run_id} is complete; a second scoring look is refused")

    def write(name: str, data: bytes):
        return storage.write(key=f"{prefix}{name}", data=data)

    outcome_columns = ["actual_home", "actual_away"]
    saved = [
        write(
            "pairs.parquet",
            benchmarks._parquet(pairs.drop(columns=outcome_columns)),
        ),
        write(
            "outcomes.parquet",
            benchmarks._parquet(pairs[[*KEYS, *outcome_columns]]),
        ),
    ]
    summary = evaluate(pairs, folds)
    result = summary["disposition"]
    parent = parent_table(pairs, result)
    sidecar = {
        "candidate_id": result["retained_parent"],
        "outcome": result["outcome"],
        "formula": FORMULAS[result["retained_parent"]],
        "source_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
        "history_stage": config["history_stage"],
        "outcomes_dataset": f"{prefix}outcomes.parquet",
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


# ------------------------------------------------------------------ export
LIMITATIONS = (
    "Outcome variances are one value per season and parent, applied to both "
    "populations; they pool only earlier qualified seasons' FBS-vs-FBS games.",
    "The FCS mean term is suppressed with provenance: the pooled FCS entity sits "
    "inside the forecast mean, and no additive FCS term is manufactured. FCS "
    "probability restrictions carry forward.",
    "Exported cutoff_utc is the model cutoff less one microsecond, which "
    "cutoff_equivalence shows admits identical observations; model_cutoff_utc keeps "
    "the original.",
    "The look is exploratory: every headline season was examined before.",
)


def v5_native_variance(root: Path) -> dict:
    """V5's own stated variance by season and target; a reference, never used."""
    frame = _read(root, "v5_headline", ["season", "target", "variance"])
    grouped = frame.groupby(["season", "target"]).variance.mean()
    return {f"{s}/{t}": float(v) for (s, t), v in grouped.items()}


def variance_table(
    arm: str,
    pairs: pd.DataFrame,
    earlier: pd.DataFrame,
    early: pd.DataFrame,
    outcomes: pd.DataFrame,
) -> pd.DataFrame:
    """C4 for one parent: earlier-fold forecasts and its own headline forecasts."""
    columns = ["season", "game_id", "population"]
    # V5 has its own file for every early season; the F3-A arms need a valid fold.
    prior = early if arm == FALLBACK else earlier
    forecasts = pd.concat(
        [
            prior[columns].assign(H=prior[f"{arm}_home"], A=prior[f"{arm}_away"]),
            pairs[columns].assign(H=pairs[f"{arm}_home"], A=pairs[f"{arm}_away"]),
        ],
        ignore_index=True,
    )
    actual = pd.concat(
        [
            early[["season", "game_id", "home_points", "away_points"]],
            outcomes.rename(
                columns={"actual_home": "home_points", "actual_away": "away_points"}
            )[["season", "game_id", "home_points", "away_points"]],
        ],
        ignore_index=True,
    )
    table = outcome_variances(forecasts, actual)
    for column in ("margin_outcome_variance", "total_outcome_variance"):
        if table.empty or not (np.isfinite(table[column]) & (table[column] > 0)).all():
            raise ValueError(f"A {column} is not finite and positive")
    return table


def export(root: Path) -> dict:
    """The retained parent as `forecast_parent_v1`; only after a completed look."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    if not CONFIG.exists():
        raise RuntimeError(f"Missing {CONFIG}")
    config = json.loads(CONFIG.read_text())
    _, pre = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    hist = verify_receipts(storage, pre, history_pin=config["history_stage"])
    quals = qualification(root, hist["qualified_seasons"])
    if pre["metadata"]["qualification"] != quals:
        raise ValueError("E4 qualification differs from the preflight stage")
    protocol_id = yaml.safe_load(ledger.git_protocol_reader(commit))["protocol_id"]
    family = [e for e in ledger.read_all(storage, protocol_id) if e["family"] == FAMILY]
    if len(family) != 1:
        raise ValueError(f"{FAMILY} has {len(family)} looks; export needs exactly one")
    (entry,) = family
    try:
        scoring_ref, scoring = benchmarks.load_stage(
            storage, f"{RUNS}/{entry['run_id']}/scoring.json"
        )
    except FileNotFoundError:
        raise ValueError(
            f"The registered look {entry['run_id']} is not complete; nothing to export"
        ) from None

    def child(name: str) -> bytes:
        return benchmarks.stage_child(storage, scoring, name)

    sidecar = json.loads(child("provisional_parent.json"))
    arm = sidecar["candidate_id"]
    pairs = pd.read_parquet(io.BytesIO(child("pairs.parquet")))
    outcomes = pd.read_parquet(io.BytesIO(child("outcomes.parquet")))
    early, headline = _read(root, "early"), _read(root, "headline")
    schedule = schedule_frame(early, headline)
    variances = variance_table(arm, pairs, hist["forecasts"], early, outcomes)

    code = _code_sha256()
    inputs = {
        **config["inputs"],
        "history_stage": config["history_stage"]["sha256"],
        "scoring_stage": scoring_ref.sha256,
    }
    rows = parent_rows(
        pairs, schedule, arm, quals, code=code, inputs=inputs, variances=variances
    )
    if not rows:
        raise ValueError(f"{arm} has no season with three earlier qualified seasons")
    manifest = forecast_parent.build_manifest(
        rows,
        producer=f"phase_d_selection:{arm}",
        model_id=arm,
        code_sha256=code,
        input_sha256=inputs,
        fcs_mean_term_provenance={
            "orientation": forecast_parent.ORIENTATION,
            "fit_through_season": max(r["fit_through_season"] for r in rows),
            "parent_sha256": _means_sha(rows),
            "suppressed_reason": FCS_REASON,
            "cutoff_convention": "cutoff_utc = model_cutoff_utc - 1 microsecond",
        },
        mean_components_additive=True,
    )
    report = forecast_parent.validate(rows, manifest)
    if not report.ok:
        raise ValueError(f"forecast_parent_v1 violations: {report.violations[:5]}")
    counts = forecast_parent.verify_completed_counts(
        rows, _completed_schedule(schedule)
    )
    if not counts.ok:
        raise ValueError(f"Completed-game counts differ: {counts.violations[:5]}")

    frame = pd.DataFrame(rows).assign(
        mean_components=[canonical_json(r["mean_components"]).decode() for r in rows]
    )
    exported = {(r["season"], r["week"], r["game_id"]) for r in rows}
    keyed = outcomes.set_index(KEYS).index
    kept = outcomes.loc[[k in exported for k in keyed], [*KEYS, *outcome_columns()]]
    seasons = sorted({r["season"] for r in rows})
    estimator = {
        "estimator": "mean squared residual of the parent's own out-of-fold "
        "forecasts over FBS-vs-FBS games of every earlier qualified season; "
        "game-weighted, expanding window; one value per season and parent",
        "parent": arm,
        "seasons": {
            str(r.season): {
                "margin_outcome_variance": r.margin_outcome_variance,
                "total_outcome_variance": r.total_outcome_variance,
                "pool_seasons": list(r.pool_seasons),
                "pool_games": r.pool_games,
            }
            for r in variances.itertuples()
        },
        "v5_native_variance_reference_only": v5_native_variance(root),
        "earlier_fold_dataset_sha256": next(
            c["sha256"]
            for c in hist["payload"]["children"]
            if c["key"].endswith("/earlier_fold_forecasts.parquet")
        ),
    }
    handoff = {
        "retained_candidate": arm,
        "outcome": sidecar["outcome"],
        "validate_ok": report.ok,
        "completed_counts_ok": counts.ok,
        "row_count": manifest["row_count"],
        "season_counts": manifest["season_counts"],
        "seasons_with_rows": seasons,
        "historically_qualified": seasons == list(SCORED),
        "qualification": quals["parents"][arm],
        "e4_all_parents": {a: p["status"] for a, p in quals["parents"].items()},
        "code_sha256": code,
        "input_sha256": inputs,
        "scoring_stage": {"key": scoring_ref.key, "sha256": scoring_ref.sha256},
        "limitations": list(LIMITATIONS),
        "no_parent_rows_for_seasons": [2018, 2019, 2021],
    }
    identity = f"phase-d-parent-{commit[:12]}"
    saved = [
        storage.write(
            key=f"{RUNS}/{identity}/forecast_parent.parquet",
            data=benchmarks._parquet(frame),
        ),
        storage.write(
            key=f"{RUNS}/{identity}/outcomes.parquet",
            data=benchmarks._parquet(kept.reset_index(drop=True)),
        ),
        *(
            storage.write(
                key=f"{RUNS}/{identity}/{name}.json",
                data=canonical_json(signals._json(value)),
            )
            for name, value in (
                ("variance_estimator", estimator),
                ("manifest", manifest),
                ("handoff", handoff),
            )
        ),
    ]
    stage = storage.publish_stage(
        stage="parent",
        identity=identity,
        children=saved,
        metadata={"commit": commit, "retained_candidate": arm, "ledger_entry": entry},
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "retained_candidate": arm,
        "outputs": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in saved},
        "handoff": handoff,
    }


def outcome_columns() -> list[str]:
    return ["actual_home", "actual_away"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("history", help="historical folds; non-scoring")
    flight = commands.add_parser("preflight", help="non-scoring receipts")
    flight.add_argument("--history-stage", required=True)
    flight.add_argument("--history-sha256")
    pin = commands.add_parser("declare", help="write CONFIG from a preflight stage")
    pin.add_argument("--preflight-stage")
    pin.add_argument("--authorized", action="store_true")
    commands.add_parser("score", help="register the single ledger look and score")
    commands.add_parser("report", help="recompute the registered run; no new look")
    commands.add_parser("export", help="retained parent as forecast_parent_v1")
    args = parser.parse_args()
    if args.command == "declare":
        if not args.authorized:
            parser.error("declare requires --authorized")
        result = declare(args.preflight_stage, authorized=True)
    else:
        root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
        if args.command == "history":
            result = history(root)
        elif args.command == "preflight":
            result = preflight(root, args.history_stage, args.history_sha256)
        elif args.command == "export":
            result = export(root)
        else:
            result = run(root, report=args.command == "report")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
