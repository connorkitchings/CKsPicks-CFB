"""V6 Increment 4: one linear success-rate correction to the frozen scores-only ridge.

Contract: docs/plans/2026-12-13/success-rate-ridge-comparison.md.

    zsh scripts/ops/with_preview_env.sh uv run python -m \
        scripts.research.success_rate_ridge mirror-silver
    uv run python -m scripts.research.success_rate_ridge preflight
    uv run python -m scripts.research.success_rate_ridge declare [--preflight-stage KEY]
    uv run python -m scripts.research.success_rate_ridge score
    uv run python -m scripts.research.success_rate_ridge report

R0 is Increment 2's ridge, read from its pinned prediction files. R1 adds beta * z
(the team's season-to-date adjusted offensive success rate), one beta per scored
season fit on earlier seasons only. `preflight` fits nothing and computes no R1.
`score` registers the family's single ledger look before any candidate statistic;
an interrupted run resumes. `report` recomputes the same run and registers no look.
Local lab storage only.
"""

from __future__ import annotations

import argparse
import io
import json
import os
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml

from cks_picks_cfb.data.lake import DatasetRef
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchStorage,
    canonical_json,
    sha256,
)
from cks_picks_cfb.ratings_lab.contracts import Game
from cks_picks_cfb.ratings_lab.reanchoring import filter_cutoff_games
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    block_index_matrix,
    mde,
    paired_summary,
)
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmark_models as models
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.replay_frozen_p3 import REFERENCE, _verified_file
from scripts.research.verify_v5_total_replay import read_frame

FAMILY = "v6_success_rate_ridge"
ARM = "ridge_plus_success_rate"
CONTROL_ARM = "within_week_permutation"
CONTRACT = "docs/plans/2026-12-13/success-rate-ridge-comparison.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/success_rate_ridge.json"
MODULES = (
    "scripts/research/success_rate_ridge.py",
    "scripts/research/repeatable_signals.py",
    "scripts/research/simple_benchmarks.py",
    "scripts/research/simple_benchmark_models.py",
)
DELTA = 0.05
REPLICATES = 2000
CONTROL_SEED = 20261213
SEEDS = {
    "bootstrap": DEFAULT_SEED,
    "replicates": REPLICATES,
    "control": CONTROL_SEED,
}
SCORED = (2022, 2023, 2024, 2025)
TRAIN_ONLY = (2018, 2019, 2021)
SEASONS = (*signals.SEASONS, *SCORED)
SCORED_GAMES = (3483, 2998)  # 2022-2025 regular season, FBS-vs-FBS
RUNS = benchmarks.RUNS
GAME = ["season", "game_id"]
KEYS = ["season", "week", "game_id"]
TEAM_WEEK = ["season", "week", "team"]
MEASURE = "success_rate"
NO_GAME, FCS_TEAM = "no_eligible_game", "fcs_team"
ARMS = ("r0", "r1", "control", "v5")
BANDS = {
    "0-1": (0, 1),
    "2-3": (2, 3),
    "4-5": (4, 5),
    "exactly_4": (4, 4),
    "6-7": (6, 7),
    "8+": (8, np.inf),
}

_pin = benchmarks._pin


def _run_pin(run: str, name: str, digest: str) -> dict[str, str]:
    return _pin(f"output/{RUNS}/{run}/{name}", digest)


def _stage(key: str, digest: str) -> dict[str, str]:
    return {"key": f"{RUNS}/{key}", "sha256": digest}


def _stage_pin(stage: dict[str, str]) -> dict[str, str]:
    return _pin(f"output/{stage['key']}", stage["sha256"])


_EARLY = "simple-benchmarks-early-ee58a69bd768"
_HEADLINE = "simple-benchmarks-headline-7db2931302ce"
R0_PINS = {
    "early": _run_pin(
        _EARLY,
        "predictions.parquet",
        "549723d1834b945f9a5a945001e9db2922e5623b7199f03cf551b5c3b846f6da",
    ),
    "headline": _run_pin(
        _HEADLINE,
        "predictions.parquet",
        "82313a933e31cf3f6d08fcaccba32ac017b632436dbc54b2a606dee6a98686ea",
    ),
}
METRICS_PIN = _run_pin(
    _HEADLINE,
    "metrics.json",
    "a27b2585a59cf3cfe1836c24e0d6b109097214dccd9c9df8d67f260f358a1e53",
)
INCREMENT3_STAGE = _stage(
    "repeatable-signals-3f8e8fcfe615/scoring.json",
    "1840a8886fc6e14fb3b1f9c13a8d460a98b1b436a5091650427e25767f86a66e",
)
MIRROR3_STAGE = _stage(
    "repeatable-signals-silver-mirror-94018b597e0f7bd2/silver-mirror.json",
    "b4713213f281d917249aaf8aae2241635d1ebed664ae18cf18bd3bab3ff134b1",
)


# ------------------------------------------------------------------ guards
def require_seasons(frame: pd.DataFrame) -> pd.DataFrame:
    """Refuse 2020, 2026 and anything else outside 2015-2025."""
    if outside := sorted(set(map(int, frame.season)) - set(SEASONS)):
        raise ValueError(f"Seasons outside 2015-2019 and 2021-2025 refused: {outside}")
    return frame


def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


# ------------------------------------------------------------------ silver mirror
def silver_byplay_refs(
    root: Path, seasons: tuple[int, ...] = SCORED
) -> dict[int, DatasetRef]:
    """Pinned byplay partitions of the scored seasons, from the verified summary."""
    manifest = json.loads(_verified_file(root, signals.ROOT_MANIFEST).read_bytes())
    summary = json.loads(_verified_file(root, signals.SILVER_SUMMARY).read_bytes())
    prefix = f"rebuild/6a/{manifest['run_id']}"
    if (
        manifest["objects"][f"{prefix}/silver/summary.json"]
        != signals.SILVER_SUMMARY["sha256"]
    ):
        raise ValueError("Silver summary hash differs from the rebuild root")
    refs: dict[int, DatasetRef] = {}
    for entry in summary["seasons"]:
        season = int(entry["season"])
        if season not in seasons:
            continue
        ref = DatasetRef(**entry["datasets"]["byplay"]["ref"])
        if ref.schema_version != signals.DATASETS["byplay"] or (
            manifest["objects"].get(ref.uri) != ref.content_sha
        ):
            raise ValueError(f"{season} byplay ref differs from the rebuild root")
        refs[season] = ref
    if set(refs) != set(seasons):
        raise ValueError("Silver summary lacks a scored season")
    return refs


def _mirror_receipt(refs: dict[int, DatasetRef]) -> tuple[dict, str]:
    """Receipt body and stage identity; both follow from the pinned refs alone."""
    body = {
        "schema_version": "success_rate_ridge_silver_mirror_v1",
        "mirror": {
            str(season): {"byplay": {**asdict(ref), **signals._mirror_pin(ref)}}
            for season, ref in refs.items()
        },
    }
    identity = sha256(canonical_json(body))[:16]
    return body, f"success-rate-ridge-silver-mirror-{identity}"


def mirror_silver(root: Path) -> dict:
    """Receipt 1: read-only Preview reads of the pinned partitions, mirrored once."""
    from scripts.research.build_classification_crosswalk import _lake_source

    lake = _lake_source()  # exits naming the unset variables; never prints values
    storage = benchmarks._local_storage()
    refs = silver_byplay_refs(root)
    for season, ref in refs.items():
        pin = signals._mirror_pin(ref)
        destination = root / pin["path"]
        if not destination.exists():
            payload = lake.read_bytes(ref.uri)
            if sha256(payload) != ref.content_sha:
                raise ValueError(f"{season} byplay content SHA mismatch")
            signals._check_partition(io.BytesIO(payload), season)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(payload)
        signals._check_partition(_verified_file(root, pin), season)
    body, identity = _mirror_receipt(refs)
    child = storage.write(
        key=f"{RUNS}/{identity}/receipt.json", data=canonical_json(body)
    )
    stage = storage.publish_stage(
        stage="silver-mirror", identity=identity, children=[child], metadata=body
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256, **body}


# ------------------------------------------------------------------ inputs
def load_neutral(storage: ResearchStorage) -> pd.DataFrame:
    _, payload = benchmarks.load_stage(
        storage, signals.NEUTRAL_STAGE["key"], signals.NEUTRAL_STAGE["sha256"]
    )
    child = benchmarks.stage_child(storage, payload, benchmarks.NEUTRAL_FILE)
    table = pq.read_table(
        io.BytesIO(child),
        columns=["season", "game_id", "status"],
        filters=[("season", "in", list(SEASONS))],
    ).to_pandas()
    if not table.status.isin(["neutral", "non_neutral"]).all():
        raise ValueError("Neutral-site status unknown or conflicting")
    return require_seasons(table)


def load_games(root: Path, neutral: pd.DataFrame) -> pd.DataFrame:
    """Regular-season games 2015-2025, equal to Increment 3's table through 2021."""
    frame = benchmarks.load_inputs(root, neutral).frame
    features = json.loads(REFERENCE.read_text())["inputs"]["features"]
    valid = read_frame(
        _verified_file(root, features), [*KEYS, "outcome_valid"], SEASONS
    )
    games = frame.merge(valid, on=KEYS, how="left", validate="one_to_one")
    games = require_seasons(games.sort_values(KEYS, ignore_index=True))
    # unit_values reads conferences; success rate never does.
    games["home_conference"] = games["away_conference"] = None

    screen, _ = signals.load_games(
        root, neutral.loc[neutral.season.le(signals.MAX_SEASON)]
    )
    shared = [*signals.FRAME_COLUMNS, "population", "neutral"]
    pd.testing.assert_frame_equal(
        games.loc[games.season.le(signals.MAX_SEASON), shared].reset_index(drop=True),
        screen[shared],
        check_dtype=False,
        check_exact=True,
    )
    scored = games.loc[games.season.isin(SCORED)]
    counts = (len(scored), int(scored.population.eq("fbs_fbs").sum()))
    if counts != SCORED_GAMES:
        raise ValueError(f"Expected {SCORED_GAMES} 2022-2025 games, found {counts}")
    return games


def success_values(games: pd.DataFrame, plays: pd.DataFrame) -> pd.DataFrame:
    """Success numerator, denominator and cause per game and offense.

    Success rate reads plays only, so the possession ledger is never built.
    """
    require_seasons(games)
    require_seasons(plays)
    keys = {"season": "int64", "game_id": "int64"}

    def empty(columns: dict) -> pd.DataFrame:
        return pd.DataFrame(columns=list(columns)).astype(columns)

    events = empty(
        {**keys, "team": object, "scoring_category": object, "score_increment": float}
    )
    drives = empty(
        {
            **keys,
            "offense": object,
            "eligible_drives": float,
            "opportunity_known_drives": float,
            "opportunities": float,
            "opportunities_with_known_points": float,
            "opportunity_points": float,
            "starts": float,
            "start_yards": float,
        }
    )
    table = signals.team_game_values(
        games, plays.loc[plays.game_id.isin(games.game_id)], events, drives
    )
    return table[[*GAME, "team", *(f"{MEASURE}_{p}" for p in ("num", "den", "why"))]]


# ------------------------------------------------------------------ weekly assembly
def _window(games: pd.DataFrame, week: int, cutoff: pd.Timestamp) -> set[int]:
    """Earlier-week games of one season with kickoff + 6 h at or before the cutoff."""
    earlier = [
        Game(
            int(row.season),
            int(row.week),
            int(row.game_id),
            row.kickoff_utc.isoformat(),
            row.home_team,
            row.away_team,
        )
        for row in games.loc[games.week.lt(week)].itertuples(index=False)
    ]
    return {g.game_id for g in filter_cutoff_games(earlier, cutoff.to_pydatetime())}


def weekly_inputs(values: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Every (season, week) cutoff: each FBS team with a window game, playing or not."""
    require_seasons(games)
    fbs_values = values.loc[values.population.eq("fbs_fbs")]
    fbs_games = games.loc[games.population.eq("fbs_fbs")]
    parts = []
    for (season, week), cutoff in (
        games.groupby(["season", "week"]).kickoff_utc.min().items()
    ):
        ids = _window(fbs_games.loc[fbs_games.season.eq(season)], week, cutoff)
        window = fbs_values.loc[
            fbs_values.season.eq(season) & fbs_values.game_id.isin(ids)
        ]
        if window.empty:
            continue
        adjusted = signals.window_inputs(window, MEASURE).xs("offense", level="unit")
        part = adjusted[[MEASURE, f"{MEASURE}_why"]].rename(
            columns={f"{MEASURE}_why": "cause"}
        )
        if (part[MEASURE].isna() & part.cause.isna()).any():
            raise ValueError(f"{season} week {week}: missing value without a cause")
        offense = window.loc[window.unit.eq("offense")]
        part["prior_games"] = offense.team.value_counts().reindex(part.index)
        parts.append(part.reset_index().assign(season=int(season), week=int(week)))
    columns = [*TEAM_WEEK, "prior_games", MEASURE, "cause"]
    return pd.concat(parts, ignore_index=True)[columns].sort_values(
        TEAM_WEEK, ignore_index=True
    )


def check_parity(
    checkpoints: pd.DataFrame, weekly: pd.DataFrame, reference: pd.DataFrame
) -> dict:
    """Receipt 2: at Increment 3's checkpoint rows the weekly table equals its rows."""
    keys = ["season", "team", "checkpoint", "week"]
    ours = checkpoints.merge(weekly, on=TEAM_WEEK, how="left", validate="many_to_one")
    if ours.prior_games.isna().any():
        raise ValueError("Parity: a checkpoint key has no weekly row")
    theirs = reference.loc[reference.unit.eq("offense")].rename(
        columns={
            "input_games": "ref_games",
            MEASURE: "ref_value",
            f"{MEASURE}_why": "ref_cause",
        }
    )
    pair = ours.merge(
        theirs[[*keys, "ref_games", "ref_value", "ref_cause"]],
        on=keys,
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    if not pair._merge.eq("both").all():
        raise ValueError(
            f"Parity: key sets differ\n{pair.loc[pair._merge.ne('both'), keys]}"
        )
    same = {
        "counts": pair.prior_games.eq(pair.ref_games),
        "values": pair[MEASURE].eq(pair.ref_value)
        | (pair[MEASURE].isna() & pair.ref_value.isna()),
        "causes": pair.cause.fillna("").eq(pair.ref_cause.fillna("")),
    }
    for name, equal in same.items():
        if not equal.all():
            raise ValueError(f"Parity: {name} differ\n{pair.loc[~equal].head()}")
    return {
        "rows": len(pair),
        "missing_rows": int(pair[MEASURE].isna().sum()),
        "rows_by_season": signals._json(
            pair.season.value_counts().sort_index().to_dict()
        ),
    }


def load_weekly(
    root: Path, storage: ResearchStorage
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    neutral = load_neutral(storage)
    games = load_games(root, neutral)
    screen = signals.silver_refs(root)
    refs = {
        **{season: by["byplay"] for season, by in screen.items()},
        **silver_byplay_refs(root),
    }
    tables = []
    for season in SEASONS:
        plays = signals.read_mirrored(root, refs[season], season)
        tables.append(success_values(games.loc[games.season.eq(season)], plays))
    values = signals.unit_values(pd.concat(tables, ignore_index=True), games)
    return neutral, games, weekly_inputs(values, games)


# ------------------------------------------------------------------ team rows
def read_predictions(root: Path) -> pd.DataFrame:
    """Increment 2's pinned forecasts for the training-only and scored seasons."""
    return require_seasons(
        pd.concat(
            [
                pq.read_table(_verified_file(root, pin)).to_pandas()
                for pin in R0_PINS.values()
            ],
            ignore_index=True,
        )
    )


def team_rows(predictions: pd.DataFrame) -> pd.DataFrame:
    """Two rows per game: the side's R0, V5 and actual points."""
    require_seasons(predictions)
    rows = pd.concat(
        predictions[[*KEYS, "population", "p3_margin"]].assign(
            role=side,
            team=predictions[f"{side}_team"],
            fbs=predictions[f"{side}_fbs"].astype(bool),
            r0=predictions[f"ridge_{side}"],
            v5=predictions[f"v5_{side}"],
            actual=predictions[f"{side}_points"],
        )
        for side in ("home", "away")
    )
    return rows.sort_values([*KEYS, "role"], ignore_index=True)


def attach_inputs(rows: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """Each scheduled team row's own z input, or the cause it has none."""
    out = rows.merge(weekly, on=TEAM_WEEK, how="left", validate="many_to_one")
    out.loc[~out.fbs, [MEASURE, "prior_games"]] = np.nan
    out.loc[out.fbs & out.prior_games.isna(), "cause"] = NO_GAME
    out.loc[~out.fbs, "cause"] = FCS_TEAM
    out["prior_games"] = out.prior_games.fillna(0).astype(int)
    return out


def coverage(rows: pd.DataFrame) -> dict:
    """Rows and missing causes by season, population and prior-game band; no target."""

    def count(frame: pd.DataFrame) -> dict:
        return {
            "rows": len(frame),
            "missing": frame.cause.dropna().value_counts().sort_index().to_dict(),
        }

    return signals._json(
        {
            f"{season}:{population}": {
                **count(group),
                "fbs_rows_by_prior_games": {
                    band: count(
                        group.loc[group.fbs & group.prior_games.between(low, high)]
                    )
                    for band, (low, high) in BANDS.items()
                },
            }
            for (season, population), group in rows.groupby(["season", "population"])
        }
    )


# ------------------------------------------------------------------ candidate
def fit_betas(rows: pd.DataFrame, column: str) -> pd.DataFrame:
    """Per scored season, no-intercept OLS of actual - R0 on z from earlier seasons."""
    observed = rows.loc[rows.population.eq("fbs_fbs") & rows[column].notna()]
    out = []
    for season in SCORED:
        train = observed.loc[
            observed.season.isin(TRAIN_ONLY)
            | (observed.season.ge(SCORED[0]) & observed.season.lt(season))
        ]
        if train.empty:
            raise ValueError(f"No training rows before {season}")
        mean, scale = train[column].mean(), train[column].std(ddof=0) or 1.0
        z = ((train[column] - mean) / scale).to_numpy(float)
        residual = (train.actual - train.r0).to_numpy(float)
        beta = np.linalg.lstsq(z[:, None], residual, rcond=None)[0][0]
        out.append(
            {
                "season": season,
                "beta": float(beta),
                "mean": float(mean),
                "scale": float(scale),
                "training_rows": len(train),
            }
        )
    return pd.DataFrame(out)


def _corrected(rows: pd.DataFrame, column: str, betas: pd.DataFrame) -> pd.Series:
    """R0 + beta * z on scored seasons; a missing z keeps R0."""
    fold = betas.set_index("season").reindex(rows.season)
    z = (rows[column].to_numpy(float) - fold["mean"].to_numpy()) / fold.scale.to_numpy()
    correction = np.where(np.isnan(z), 0.0, fold.beta.to_numpy() * z)
    return (rows.r0 + correction).where(rows.season.isin(SCORED))


def control_values(rows: pd.DataFrame) -> pd.Series:
    """Observed values permuted among the FBS teams with a forecast row that week."""
    out = rows[MEASURE].copy()
    for (season, week), group in rows.loc[rows[MEASURE].notna()].groupby(
        ["season", "week"]
    ):
        teams = group.drop_duplicates("team").sort_values("team")
        rng = np.random.default_rng([CONTROL_SEED, int(season), int(week)])
        shuffled = teams[MEASURE].to_numpy()[rng.permutation(len(teams))]
        out.loc[group.index] = group.team.map(dict(zip(teams.team, shuffled)))
    return out


def forecast(rows: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """R1 and control team forecasts and their betas."""
    rows = rows.assign(control_success_rate=control_values(rows))
    betas = []
    for arm, column in (("r1", MEASURE), ("control", "control_success_rate")):
        fold = fit_betas(rows, column)
        rows[arm] = _corrected(rows, column, fold)
        betas.append(fold.assign(arm=arm))
    return rows, pd.concat(betas, ignore_index=True)


# ------------------------------------------------------------------ metrics
def decide(gain: float, lower: float, upper: float) -> str:
    if gain >= DELTA and lower > 0:
        return "advance"
    return "close" if upper < DELTA else "inconclusive"


def game_table(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per game with both sides, so team rows always resample together."""
    columns = [*KEYS, "team", "actual", *ARMS]
    home = rows.loc[rows.role.eq("home"), [*columns, "p3_margin"]]
    away = rows.loc[rows.role.eq("away"), columns]
    return home.merge(
        away, on=KEYS, validate="one_to_one", suffixes=("_home", "_away")
    ).sort_values(KEYS, ignore_index=True)


def _errors(games: pd.DataFrame, arm: str) -> tuple[pd.Series, pd.Series]:
    """Signed forecast - actual for the home and away scores."""
    return tuple(games[f"{arm}_{s}"] - games[f"actual_{s}"] for s in ("home", "away"))


def _losses(games: pd.DataFrame, arm: str) -> dict[str, pd.Series]:
    home, away = _errors(games, arm)
    return {
        "team": (home.abs() + away.abs()) / 2,
        "total": (home + away).abs(),
        "margin": (home - away).abs(),
    }


def _row_gain(rows: pd.DataFrame) -> dict:
    """Team-row MAE of R0 and R1; positive gain favors R1."""
    r0, r1 = (rows.r0 - rows.actual).abs(), (rows.r1 - rows.actual).abs()
    return {
        "team_rows": len(rows),
        "games": int(rows[GAME].drop_duplicates().shape[0]),
        "r0_mae": r0.mean(),
        "r1_mae": r1.mean(),
        "gain": (r0 - r1).mean(),
    }


def _cancellation(games: pd.DataFrame) -> dict:
    """How opposite-signed team errors offset in the game total."""
    out = {}
    for arm in ("r0", "r1"):
        home, away = _errors(games, arm)
        team, total = home.abs() + away.abs(), (home + away).abs()
        out[arm] = {
            "opposite_sign_share": (home * away < 0).mean(),
            "summed_absolute_team_error": team.mean(),
            "cancellation": (team - total).mean(),
            "total_absolute_error": total.mean(),
        }
    out["change_r1_minus_r0"] = {
        name: out["r1"][name] - out["r0"][name]
        for name in (
            "total_absolute_error",
            "summed_absolute_team_error",
            "cancellation",
        )
    }
    return out


def metrics(rows: pd.DataFrame, betas: pd.DataFrame, minimum_effect: float) -> dict:
    scored = require_seasons(rows).loc[rows.season.isin(SCORED)]
    fbs_rows = scored.loc[scored.population.eq("fbs_fbs")]
    games = game_table(fbs_rows)
    blocks = (games.season.astype(str) + "-" + games.week.astype(str)).to_numpy()
    index = block_index_matrix(blocks, REPLICATES, DEFAULT_SEED)
    losses = {arm: _losses(games, arm) for arm in ARMS}
    p3 = games.p3_margin - (games.actual_home - games.actual_away)
    losses["p3"] = {"margin": p3.abs()}

    def gain(comparator: str, arm: str, target: str) -> dict:
        diff = losses[comparator][target] - losses[arm][target]
        return paired_summary(diff, blocks, index, games.team_home, games.team_away) | {
            "comparator_mae": losses[comparator][target].mean(),
            "arm_mae": losses[arm][target].mean(),
        }

    primary, control = gain("r0", "r1", "team"), gain("r0", "control", "team")
    for result in (primary, control):
        result["decision"] = decide(result["mean_diff"], *result["block_ci95"])
    fcs = scored.loc[scored.population.eq("fbs_fcs")]
    return signals._json(
        {
            "delta": DELTA,
            "decision": primary["decision"],
            "primary": primary,
            "control": control,
            "control_pauses_interpretation": control["decision"] == "advance",
            "realized_block_se": primary["season_week_block_se"],
            "planning_mde": minimum_effect,
            "exploratory": DELTA < minimum_effect,
            "v5_team": {arm: gain("v5", arm, "team") for arm in ("r0", "r1")},
            "total_mae": {arm: gain(arm, "r1", "total") for arm in ("r0", "v5")},
            "margin_mae": {
                arm: gain(arm, "r1", "margin") for arm in ("r0", "v5", "p3")
            },
            "by_prior_games": {
                band: _row_gain(fbs_rows.loc[fbs_rows.prior_games.between(low, high)])
                for band, (low, high) in BANDS.items()
            },
            "by_season": {
                season: _row_gain(group) for season, group in fbs_rows.groupby("season")
            },
            "signed_bias_by_role": {
                arm: (fbs_rows[arm] - fbs_rows.actual)
                .groupby(fbs_rows.role)
                .mean()
                .to_dict()
                for arm in ("r0", "r1", "v5")
            },
            "fbs_fcs": {
                "all_rows": _row_gain(fcs),
                "fbs_team_rows": _row_gain(fcs.loc[fcs.fbs]),
                "fcs_team_rows": _row_gain(fcs.loc[~fcs.fbs]),
            },
            "cancellation": _cancellation(games),
            "betas": betas.to_dict("records"),
            "coverage": coverage(rows),
        }
    )


# ------------------------------------------------------------------ preflight
def check_replay(replayed: pd.DataFrame, pinned: pd.DataFrame) -> dict:
    """Receipt 3: the replayed ridge equals the pinned forecasts on the same games."""
    pair = replayed.merge(
        pinned[[*KEYS, "ridge_home", "ridge_away"]],
        on=KEYS,
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    if not pair._merge.eq("both").all():
        raise ValueError("R0 replay game keys differ from the pinned file")
    out = {"games": len(pair)}
    for side in ("home", "away"):
        gap = (pair[side] - pair[f"ridge_{side}"]).abs().to_numpy(float)
        if not np.isfinite(gap).all() or gap.max() > benchmarks.TOLERANCE:
            raise ValueError(f"R0 replay {side} parity failed: {gap.max()}")
        out[f"{side}_max_absolute_difference"] = float(gap.max())
    return out


def replay_r0(root: Path, neutral: pd.DataFrame) -> dict:
    """The exact Increment 2 ridge path, per window."""
    inputs = benchmarks.load_inputs(root, neutral)
    out = {}
    for window, pin in R0_PINS.items():
        seasons = benchmarks.WINDOWS[window]
        history = inputs.frame.loc[inputs.frame.season.le(max(seasons))].reset_index(
            drop=True
        )
        ridge, _ = models.ridge_forecasts(history[models.INPUT_COLUMNS])
        pinned = require_seasons(pq.read_table(_verified_file(root, pin)).to_pandas())
        out[window] = check_replay(
            ridge.loc[ridge.season.isin(seasons), [*KEYS, "home", "away"]], pinned
        )
    return out


def power(root: Path) -> dict:
    """Planning proxy: the block SE of R0 against V5 from Increment 2's metrics."""
    summary = json.loads(_verified_file(root, METRICS_PIN).read_bytes())
    proxy = summary["populations"]["fbs_fbs"]["point_mae_gains"]["ridge"]["team"]["v5"]
    se, n = proxy["season_week_block_se"], proxy["n"]
    minimum = mde(se, n)
    return {
        "basis": "planning proxy: R0 minus V5 team-score MAE, 2022-2025",
        "n": n,
        "season_week_block_se": se,
        "mde": minimum,
        "delta": DELTA,
        "exploratory": DELTA < minimum,
    }


def input_pins(root: Path, mirror_stage: dict[str, str]) -> dict[str, str]:
    """Every pinned input, verified, as root-relative path -> SHA-256."""
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    refs = [
        manifest["features"],
        manifest["postseason"],
        *(manifest["teams"][str(season)] for season in SEASONS),
        benchmarks.CLASSIFICATION,
        benchmarks.GAME_POPULATION,
        benchmarks.QUARANTINE,
        signals.ROOT_MANIFEST,
        signals.SILVER_SUMMARY,
        *R0_PINS.values(),
        METRICS_PIN,
        *benchmarks.V5_PINS.values(),
        benchmarks.P3_PIN,
        *map(
            _stage_pin,
            (signals.NEUTRAL_STAGE, INCREMENT3_STAGE, MIRROR3_STAGE, mirror_stage),
        ),
        *(
            signals._mirror_pin(by["byplay"])
            for by in signals.silver_refs(root).values()
        ),
        *map(signals._mirror_pin, silver_byplay_refs(root).values()),
    ]
    for ref in refs:
        _verified_file(root, ref)
    return {ref["path"]: ref["sha256"] for ref in refs}


def _increment3_rows(storage: ResearchStorage) -> pd.DataFrame:
    """Increment 3's saved inputs; its target columns are never decoded."""
    _, payload = benchmarks.load_stage(
        storage, INCREMENT3_STAGE["key"], INCREMENT3_STAGE["sha256"]
    )
    child = benchmarks.stage_child(storage, payload, "rows.parquet")
    columns = ["season", "team", "checkpoint", "week", "unit", "input_games"]
    return require_seasons(
        pq.read_table(
            io.BytesIO(child),
            columns=[*columns, MEASURE, f"{MEASURE}_why"],
            filters=[("season", "<=", signals.MAX_SEASON)],
        ).to_pandas()
    )


def preflight(root: Path) -> dict:
    """Receipts 2-5; fits no beta and computes neither R1 nor the control."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    benchmarks.load_stage(storage, MIRROR3_STAGE["key"], MIRROR3_STAGE["sha256"])
    body, identity = _mirror_receipt(silver_byplay_refs(root))
    mirror, payload = benchmarks.load_stage(
        storage, f"{RUNS}/{identity}/silver-mirror.json"
    )
    if payload["metadata"] != body:
        raise ValueError("Silver mirror receipt differs from the pinned refs")
    mirror_stage = {"key": mirror.key, "sha256": mirror.sha256}
    inputs = input_pins(root, mirror_stage)

    neutral, games, weekly = load_weekly(root, storage)
    checkpoints, _ = signals.checkpoint_rows(
        games.loc[games.season.le(signals.MAX_SEASON)]
    )
    rows = attach_inputs(team_rows(read_predictions(root)), weekly)
    proxy = power(root)
    receipts = {
        "parity.json": check_parity(checkpoints, weekly, _increment3_rows(storage)),
        "r0_replay.json": replay_r0(root, neutral),
        "coverage.json": coverage(rows),
        "input_hashes.json": {"inputs": inputs, "modules": _module_sha256()},
        "power.json": proxy,
    }
    identity = f"success-rate-ridge-preflight-{commit[:12]}"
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
            "module_sha256": _module_sha256(),
            "input_sha256": inputs,
            "mirror_stage": mirror_stage,
            "power": proxy,
        },
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256, "power": proxy}


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], preflight_meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "preflight_stage": stage,
        "modules": preflight_meta["module_sha256"],
        "inputs": preflight_meta["input_sha256"],
        "delta": DELTA,
        "seeds": SEEDS,
    }


def declare(preflight_key: str | None = None) -> dict:
    """Write CONFIG from a preflight stage; registers and computes nothing."""
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = (
            f"{RUNS}/success-rate-ridge-preflight-{commit[:12]}/preflight.json"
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
        raise ValueError("CONFIG modules must name the runner and its three imports")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    for path, digest in config["inputs"].items():
        _verified_file(root, _pin(path, digest))


# ------------------------------------------------------------------ score
def assemble(root: Path, storage: ResearchStorage) -> pd.DataFrame:
    """Scheduled team rows with their inputs, from pinned sources only."""
    _, _, weekly = load_weekly(root, storage)
    return attach_inputs(team_rows(read_predictions(root)), weekly)


def _exists(storage: ResearchStorage, key: str) -> bool:
    try:
        storage.output.read(key)
    except FileNotFoundError:
        return False
    return True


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
    meta = payload["metadata"]
    check_declaration(root, config, meta)
    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    run_id = f"success-rate-ridge-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
    }
    declared = {
        "control_arm": CONTROL_ARM,
        "seasons": list(SCORED),
        "training_only_seasons": list(TRAIN_ONLY),
        "delta": DELTA,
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
    if not report and _exists(storage, f"{prefix}scoring.json"):
        raise ValueError(f"{run_id} is complete; a second scoring look is refused")

    rows, betas = forecast(assemble(root, storage))
    saved = [
        storage.write(key=f"{prefix}team_rows.parquet", data=benchmarks._parquet(rows)),
        storage.write(key=f"{prefix}betas.parquet", data=benchmarks._parquet(betas)),
    ]
    storage.publish_stage(
        stage="outputs",
        identity=run_id,
        children=saved,
        metadata={"commit": commit, **hashes},
    )
    summary = metrics(rows, betas, meta["power"]["mde"])
    saved.append(
        storage.write(key=f"{prefix}metrics.json", data=canonical_json(summary))
    )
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
        "decision": summary["decision"],
        "control_pauses_interpretation": summary["control_pauses_interpretation"],
        "exploratory": summary["exploratory"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "mirror-silver", help="receipt 1: mirror 2022-2025 byplay read-only"
    )
    commands.add_parser("preflight", help="receipts 2-5; fits nothing")
    pin = commands.add_parser("declare", help="write CONFIG from a preflight stage")
    pin.add_argument("--preflight-stage")
    commands.add_parser("score", help="register the single ledger look and score")
    commands.add_parser("report", help="recompute the registered run; no new look")
    args = parser.parse_args()
    if args.command == "declare":
        result = declare(args.preflight_stage)
    else:
        root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
        if args.command == "mirror-silver":
            result = mirror_silver(root)
        elif args.command == "preflight":
            result = preflight(root)
        else:
            result = run(root, report=args.command == "report")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
