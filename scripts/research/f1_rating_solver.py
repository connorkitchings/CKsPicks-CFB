"""V6 F1: a prior-anchored joint rating solver.

Contract: docs/plans/2026-12-15/f1-rating-solver.md (with Amendments 1 and 2).

    scripts/ops/with_preview_env.sh uv run python -m scripts.research.f1_rating_solver mirror
    uv run python -m scripts.research.f1_rating_solver preflight
    uv run python -m scripts.research.f1_rating_solver declare [--preflight-stage KEY]
    uv run python -m scripts.research.f1_rating_solver score
    uv run python -m scripts.research.f1_rating_solver report

`mirror` reads Preview R2 once and writes only to the local lab. `preflight` fits no
candidate on real outcomes. `score` registers the family's single ledger look before
any candidate statistic; an interrupted run resumes. `report` recomputes the same
run and registers no look. Every gain is comparator MAE minus candidate MAE.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml
from scipy.stats import norm
from sklearn.linear_model import Ridge

from cks_picks_cfb.forecast.heads import FEATURES, _design, _fit_one, _target
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings_lab import joint_solver as js
from cks_picks_cfb.ratings_lab import ledger, multiple_comparisons
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, canonical_json, sha256
from cks_picks_cfb.ratings_lab.corpus import load_persisted_corpus
from cks_picks_cfb.ratings_lab.evaluation import (
    _calibration_variance,
    common_bridge_predictions,
    frozen_v5_predictions,
)
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    Z_95,
    BlockIndex,
    block_bootstrap,
    block_index_matrix,
    mde,
)
from scripts.research import expected_score_selection as selection
from scripts.research import f3_possession as f3
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as ridge
from scripts.research.possession_preflight import mirror_object
from scripts.research.replay_frozen_p3 import (
    REFERENCE,
    _load_frame,
    _tier,
    _verified_file,
    replay,
)

FAMILY = "v6_f1_solver"
ARM = "joint_solver"
EXPECTED_LOOK = 9
CONTRACT = "docs/plans/2026-12-15/f1-rating-solver.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/f1_rating_solver.json"
RUNS = benchmarks.RUNS
MODULES = (
    "scripts/research/f1_rating_solver.py",
    "scripts/research/f1_amendment2_analysis.py",
    "scripts/research/f3_possession.py",
    "scripts/research/repeatable_signals.py",
    "scripts/research/possession_preflight.py",
    "scripts/research/success_rate_ridge.py",
    "scripts/research/simple_benchmarks.py",
    "scripts/research/expected_score_selection.py",
    "scripts/research/replay_frozen_p3.py",
    "src/cks_picks_cfb/ratings_lab/joint_solver.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
    "src/cks_picks_cfb/ratings_lab/multiple_comparisons.py",
    "src/cks_picks_cfb/ratings_lab/evaluation.py",
    "src/cks_picks_cfb/forecast/heads.py",
    "src/cks_picks_cfb/ratings/possession_intended_update.py",
    "src/cks_picks_cfb/ratings/possession_rating_materializer.py",
    "src/cks_picks_cfb/ratings/possession_ratings.py",
)

# Set from the `mirror` output, then commit, before the preflight.
MIRROR_STAGE: dict[str, str] | None = {
    "key": f"{RUNS}/f1-solver-mirror-e75498442bd163ba/mirror.json",
    "sha256": "86bca1aeb4715aefa579cc00851650e4d1d0bf65e96ea9dd1ff09880591b10d3",
}
MIRROR_ROWS = {"observations": 285_952, "priors": 4_537, "terminal": 8_694}
_RUN = (
    "source/artifacts/research/data-first-football-v1/forecasts/intended-update/runs/"
    "v5-intended-update-corrected-w5-r1"
)
BRIDGE_MANIFEST = benchmarks._pin(
    f"{_RUN}/bridge-manifest.json",
    "52022234eb9e2c363ef8150bb864fa547fe503107a58972d4a4187d9f8f2464c",
)
CORPUS_STAGE = {
    "key": f"{RUNS}/fb0baf90841f51d42958665c/corpus.json",
    "sha256": "e90a7fb7cf2a96a62d893ffceb90998bf492d6de1d71afc16bffb936469222d1",
}
PRIOR_CANDIDATE = "ppp__rho_0_60__exposure"

SCORED = (2022, 2023, 2024, 2025)
FOLDS = js.fold_seasons(SCORED[-1])
STATE_COLUMNS = ["home_offense", "home_defense", "away_offense", "away_defense"]
C_FEATURES = FEATURES + ("FCS",)
EARLY_WEEK = 4
TOL_PARITY, TOL_BRIDGE, TOL_IDENTITY = 1e-9, 1e-12, 1e-12
REPLICATES = 2000
BUDGET_SECONDS = 7200
SYNTHETIC_SEED = 20261215
COMPARATOR = {"A": "v5_rs", "B": "a", "C": "b"}
REAL_ARM = {"A": "a", "B": "b", "C": "c"}
CONTROL_ARM = {"A": "p_a", "B": "p_b", "C": "p_c"}
WEEK_BANDS = {
    "0-1": (0, 1),
    "2": (2, 2),
    "3": (3, 3),
    "4": (4, 4),
    "5-8": (5, 8),
    "9+": (9, 99),
}
GAME_BANDS = {
    "0": (0, 0),
    "1": (1, 1),
    "2-3": (2, 3),
    "4-5": (4, 5),
    "6-7": (6, 7),
    "8+": (8, 99),
}
# Configurations the warm-up investigation and the identities exercise.
PROBES = (js.Config(8, 8, 1.0), js.Config(32, 32, 0.98), js.Config(128, 128, 0.95))


def _root() -> Path:
    value = os.environ.get("CFB_LAB_LOCAL_ROOT")
    if not value:
        raise RuntimeError("Set CFB_LAB_LOCAL_ROOT to the local research lab")
    return Path(value).expanduser()


def _round(value, digits: int = 9):
    """JSON-safe copy with floats rounded, so reruns compare byte for byte."""
    value = signals._json(value)
    if isinstance(value, dict):
        return {key: _round(item, digits) for key, item in value.items()}
    if isinstance(value, list):
        return [_round(item, digits) for item in value]
    return round(value, digits) if isinstance(value, float) else value


def _require(condition: bool, message: str) -> None:
    """A §12 stop gate."""
    if not condition:
        raise ValueError(f"Stop gate: {message}")


# ------------------------------------------------------------------ mirror
def lineage_refs(root: Path) -> dict[str, tuple[str, str]]:
    """{file: (lake key, SHA-256)} through bridge manifest -> rebuild root manifest."""
    bridge = json.loads(_verified_file(root, BRIDGE_MANIFEST).read_bytes())
    parent = bridge["parents"]["corrected_rebuild"]
    manifest = json.loads(_verified_file(root, signals.ROOT_MANIFEST).read_bytes())
    prefix = f"rebuild/6a/{manifest['run_id']}"
    _require(
        parent["uri"] == f"{prefix}/root-manifest.json"
        and parent["raw_sha256"] == signals.ROOT_MANIFEST["sha256"],
        "the bridge manifest names a different corrected rebuild",
    )
    names = (
        "observations.parquet",
        "priors.parquet",
        "terminal.parquet",
        "summary.json",
    )
    return {
        name: (
            f"{prefix}/ratings/{name}",
            manifest["objects"][f"{prefix}/ratings/{name}"],
        )
        for name in names
    }


def lineage_pins(root: Path) -> dict[str, dict[str, str]]:
    return {
        name: benchmarks._pin(f"source/{key}", digest)
        for name, (key, digest) in lineage_refs(root).items()
    }


def check_lineage_tables(root: Path, pins: dict) -> dict:
    """Row counts against ratings/summary.json; development seasons only."""
    summary = json.loads(_verified_file(root, pins["summary.json"]).read_bytes())
    out = {}
    for name, expected in MIRROR_ROWS.items():
        path = _verified_file(root, pins[f"{name}.parquet"])
        seasons = pq.read_table(path, columns=["season"]).column("season").to_pylist()
        js.require_development_seasons(set(seasons))
        _require(
            len(seasons) == expected == summary["rows"][name],
            f"{name} has {len(seasons)} rows; expected {expected}",
        )
        out[name] = {"rows": len(seasons), "seasons": sorted(set(map(int, seasons)))}
    return out


def mirror(root: Path, source=None) -> dict:
    """Fetch only the missing lineage objects, read-only, into <root>/source/."""
    storage = benchmarks._local_storage()
    refs = lineage_refs(root)
    pins = lineage_pins(root)
    if source is None:
        from scripts.research.build_overtime_facts import _lake_source

        source = _lake_source()  # exits naming the unset variables
    fetched = []
    for name, (key, digest) in refs.items():
        if not (root / pins[name]["path"]).exists():
            fetched.append(name)
        mirror_object(
            root, pins[name]["path"], digest, lambda k=key: source.read_bytes(k)
        )
    body = {
        "schema_version": "f1_solver_mirror_v1",
        "parents": {
            "bridge_manifest": BRIDGE_MANIFEST,
            "root_manifest": signals.ROOT_MANIFEST,
        },
        "objects": pins,
        "tables": check_lineage_tables(root, pins),
    }
    identity = f"f1-solver-mirror-{sha256(canonical_json(body))[:16]}"
    child = storage.write(
        key=f"{RUNS}/{identity}/receipt.json", data=canonical_json(body)
    )
    stage = storage.publish_stage(
        stage="mirror", identity=identity, children=[child], metadata={}
    )
    return {"key": stage.key, "sha256": stage.sha256, "fetched": fetched}


# ------------------------------------------------------------------ inputs
def input_refs(root: Path) -> list[dict[str, str]]:
    if MIRROR_STAGE is None:
        raise RuntimeError("Run `mirror` and pin MIRROR_STAGE first")
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    return [
        BRIDGE_MANIFEST,
        signals.ROOT_MANIFEST,
        *lineage_pins(root).values(),
        manifest["features"],
        manifest["ratings"],
        manifest["postseason"],
        *(manifest["teams"][str(season)] for season in js.SEASONS),
        benchmarks.CLASSIFICATION,
        benchmarks.GAME_POPULATION,
        benchmarks.QUARANTINE,
        *benchmarks.V5_PINS.values(),
        *ridge.R0_PINS.values(),
        *map(ridge._stage_pin, (signals.NEUTRAL_STAGE, CORPUS_STAGE, MIRROR_STAGE)),
    ]


def input_pins(root: Path) -> dict[str, str]:
    """Every pinned input, verified, as root-relative path -> SHA-256."""
    refs = input_refs(root)
    for ref in refs:
        _verified_file(root, ref)
    return {ref["path"]: ref["sha256"] for ref in refs}


@dataclass
class Inputs:
    games: pd.DataFrame  # regular season: keys, teams, kickoff, venue, population
    frame: pd.DataFrame  # regular-season bridge frame carrying the V5 states
    raw_observations: pd.DataFrame  # V5 long table, postseason included
    observations: pd.DataFrame  # one usable regular-season row per possession set
    priors: pd.DataFrame  # certified V5 priors plus neutral fallbacks
    terminal: pd.DataFrame
    tiers: dict
    saved: pd.DataFrame  # pinned comparator forecasts by (season, game_id)
    postseason: list
    fallbacks: dict
    z_term: dict
    tier_z_term: dict  # what the tiered priors learn from (Amendment 2)
    scales: dict


def season_teams(games: pd.DataFrame, season: int) -> list[str]:
    own = games.loc[games.season.eq(season)]
    return sorted(set(own.home_team) | set(own.away_team))


def build_inputs(
    games: pd.DataFrame,
    frame: pd.DataFrame,
    raw_observations: pd.DataFrame,
    priors: pd.DataFrame,
    terminal: pd.DataFrame,
    tiers: dict,
    saved: pd.DataFrame,
    postseason: list,
) -> Inputs:
    """Normalize the frames every step shares; refuses forbidden rows."""
    postseason = sorted(tuple(map(int, key)) for key in postseason)
    js.require_regular_season(games, postseason)
    js.require_regular_season(frame, postseason)
    keys = ["season", "week", "game_id"]
    games = games.sort_values(keys, ignore_index=True)
    frame = frame.drop(columns=["week", "population"], errors="ignore").merge(
        games[[*keys, "population"]],
        on=["season", "game_id"],
        how="inner",
        validate="one_to_one",
    )
    frame = frame.sort_values(keys, ignore_index=True)
    _require(
        len(frame) == len(games)
        and frame.home_team.equals(games.home_team)
        and frame.away_team.equals(games.away_team),
        "bridge frame and game table differ",
    )
    columns = ["season", "game_id", "home_team", "away_team", "neutral"]
    observations = js.ppp_observations(raw_observations, games[columns], postseason)
    pair = observations.merge(
        games[["season", "game_id", "week", "kickoff_utc"]],
        on=["season", "game_id"],
        suffixes=("", "_game"),
    )
    _require(
        pair.week.eq(pair.week_game).all()
        and pd.to_datetime(pair.kickoff_utc, utc=True).eq(pair.kickoff_utc_game).all(),
        "observation week or kickoff differs from the schedule",
    )
    certified = priors
    for column, value in (
        ("candidate_id", PRIOR_CANDIDATE),
        ("measurement_id", "ppp"),
    ):
        if column in certified:
            certified = certified[certified[column].eq(value)]
    certified = certified[
        ["season", "team", "unit_role", "prior_mean", "prior_variance"]
    ]
    fallbacks = {}
    for season in js.SEASONS:
        certified, added = js.with_neutral_fallbacks(
            certified, season, season_teams(games, season)
        )
        if added:
            fallbacks[str(season)] = [f"{team}:{role}" for team, role in added]
    z_term = js.terminal_z(terminal)
    return Inputs(
        games=games,
        frame=frame,
        raw_observations=raw_observations,
        observations=observations,
        priors=certified,
        terminal=terminal,
        tiers=tiers,
        saved=saved,
        postseason=postseason,
        fallbacks=fallbacks,
        z_term=z_term,
        tier_z_term=js.tier_learning_terms(z_term),
        scales={s: js.season_scales(terminal, s) for s in js.SEASONS},
    )


def comparator_forecasts(root: Path) -> pd.DataFrame:
    """Operational V5, R0 and frozen P3 by game, from pinned saved sources."""
    v5 = pd.concat(
        [
            pd.read_parquet(_verified_file(root, pin))
            for pin in benchmarks.V5_PINS.values()
        ]
    )
    v5 = v5.pivot(index=["season", "game_id"], columns="target", values="prediction")
    v5 = v5.rename(columns={"margin": "v5_margin", "total": "v5_total"}).reset_index()
    r0 = pd.read_parquet(
        _verified_file(root, ridge.R0_PINS["headline"]),
        columns=["season", "game_id", "ridge_home", "ridge_away"],
    )
    p3 = replay(root, list(SCORED))[["season", "game_id", "p3"]]
    out = v5.merge(r0, on=["season", "game_id"], how="left", validate="one_to_one")
    return out.merge(p3, on=["season", "game_id"], how="left", validate="one_to_one")


def bridge_frame(root: Path) -> pd.DataFrame:
    """`replay_frozen_p3`'s regular-season frame plus the total target and kickoff."""
    path = json.loads(REFERENCE.read_text())["inputs"]["features"]
    extra = pd.read_parquet(
        _verified_file(root, path),
        columns=["season", "game_id", "kickoff_utc", "actual_total", "offset_total"],
    )
    return _load_frame(root, js.SEASONS).merge(
        extra, on=["season", "game_id"], how="left", validate="one_to_one"
    )


def team_tiers(root: Path) -> dict:
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    tiers: dict = {}
    for season in js.SEASONS:
        path = _verified_file(root, manifest["teams"][str(season)])
        for record in json.loads(path.read_text()):
            team = canonical_team(record["school"])
            tiers.setdefault((season, team), _tier(team, record, season))
    return tiers


def assemble(root: Path, storage: ResearchStorage) -> Inputs:
    """Every input from pinned sources only."""
    pins = lineage_pins(root)
    tables = {
        name: pd.read_parquet(_verified_file(root, pins[f"{name}.parquet"]))
        for name in MIRROR_ROWS
    }
    postseason_ref = json.loads(REFERENCE.read_text())["inputs"]["postseason"]
    return build_inputs(
        ridge.load_games(root, ridge.load_neutral(storage)),
        bridge_frame(root),
        tables["observations"],
        tables["priors"],
        tables["terminal"],
        team_tiers(root),
        comparator_forecasts(root),
        json.loads(_verified_file(root, postseason_ref).read_text()),
    )


# ------------------------------------------------------------------ states
def arm_priors(inp: Inputs, kind: str) -> dict[int, js.SeasonPriors]:
    """Priors by season: ``v5`` (F1-A), ``B`` (F1-B), ``B1``, ``B2`` or ``p_b``."""
    out = {}
    for season in js.SEASONS:
        teams = season_teams(inp.games, season)
        if kind == "v5":
            out[season] = js.v5_priors(season, teams, inp.priors, inp.tiers)
            continue
        priors = js.tiered_priors(
            season,
            teams,
            inp.priors,
            inp.tiers,
            inp.tier_z_term,
            variant="B" if kind == "p_b" else kind,
        )
        if kind == "p_b":
            priors, _ = js.permute_prior_links(priors, inp.tiers)
        out[season] = priors
    return out


def season_passes(inp: Inputs, observations, priors: dict, pairs: Sequence):
    """Walk the seasons, chaining each (k_off, k_def)'s end-of-season h and sigma2."""
    h = dict.fromkeys(pairs, 0.0)
    sigma2: dict = {}
    for season in js.SEASONS:
        data = js.design(observations, priors[season])
        scales = inp.scales[season]
        systems = {p: js.prior_system(priors[season], scales, h[p]) for p in pairs}
        fits = {
            p: js.end_of_season_fit(data, systems[p], k_off=p[0], k_def=p[1])
            for p in pairs
        }
        # 2015 has no predecessor, so it uses its own fit (warm-up only).
        yield season, data, systems, {p: sigma2.get(p, fits[p].sigma2) for p in pairs}
        h = {p: fits[p].h for p in pairs}
        sigma2 = {p: fits[p].sigma2 for p in pairs}


def _targets(inp: Inputs, season: int) -> tuple[np.ndarray, pd.DataFrame]:
    rows = np.flatnonzero(inp.frame.season.to_numpy() == season)
    return rows, inp.games.iloc[rows]


def arm_states(
    inp: Inputs,
    observations: pd.DataFrame,
    priors: dict,
    configs: Sequence[js.Config],
    *,
    estimator: str = "joint",
) -> np.ndarray:
    """(frame rows, configs, 4) venue-free z states in ``STATE_COLUMNS`` order."""
    out = np.full((len(inp.frame), len(configs), 4), np.nan)
    pairs = sorted({(c.k_off, c.k_def) for c in configs})
    for season, data, systems, _ in season_passes(inp, observations, priors, pairs):
        rows, games = _targets(inp, season)
        maps = js.linear_maps(priors[season], inp.scales[season])
        groups = js.group_targets(data, games)
        theta = np.empty((len(groups), len(configs), data.size))
        for g, group in enumerate(groups):
            mask = js.evidence_mask(
                data, week=group.week, cutoff=group.cutoff, game_id=group.game_id
            )
            crosses: dict = {}
            for j, config in enumerate(configs):
                system = systems[config.k_off, config.k_def]
                if estimator == "ise":
                    theta[g, j] = js.independent_shrinkage(
                        data, mask, system, config, week=group.week
                    )
                    continue
                if config.gamma not in crosses:
                    weight = js.weights(data, mask, week=group.week, gamma=config.gamma)
                    crosses[config.gamma] = js.gram(data, mask, weight)
                theta[g, j] = js.solve_gram(crosses[config.gamma], system, config)
        z = [theta @ maps[n].matrix.T + maps[n].offset for n in ("z_off", "z_def")]
        of_game = {game: g for g, group in enumerate(groups) for game in group.game_ids}
        team = {name: i for i, name in enumerate(priors[season].teams)}
        group_rows = games.game_id.map(of_game).to_numpy()
        for side, column in (("home_team", 0), ("away_team", 2)):
            index = games[side].map(team).to_numpy()
            for unit, values in enumerate(z):
                out[rows, :, column + unit] = values[group_rows, :, index]
    _require(np.isfinite(out).all(), "non-finite rating states")
    return out


def prior_states(inp: Inputs, priors: dict) -> np.ndarray:
    """Frozen priors-only arm: (frame rows, 4) states equal to the prior z."""
    out = np.full((len(inp.frame), 4), np.nan)
    for season in js.SEASONS:
        rows, games = _targets(inp, season)
        states = js.priors_only_states(priors[season]).set_index("team")
        for side, column in (("home_team", 0), ("away_team", 2)):
            values = states.loc[games[side], ["z_off", "z_def"]].to_numpy(float)
            out[rows, column : column + 2] = values
    return out


def with_states(frame: pd.DataFrame, values: np.ndarray) -> pd.DataFrame:
    out = frame.copy()
    out[STATE_COLUMNS] = values
    return out


# ------------------------------------------------------------------ bridge
def rs_predict(
    frame: pd.DataFrame,
    seasons: Sequence[int],
    *,
    features: tuple[str, ...] = FEATURES,
    targets: tuple[str, ...] = ("margin", "total"),
    variance: bool = False,
) -> pd.DataFrame:
    """§2.3: alpha-10 ridge on earlier regular seasons, predicting each season."""
    parts = []
    for season in seasons:
        train, test = (
            frame.loc[frame.season.lt(season)],
            frame.loc[frame.season.eq(season)],
        )
        out = test[["season", "game_id"]].copy()
        for target in targets:
            fitted, _ = _fit_one(
                train,
                test,
                target=target,
                alpha=10.0,
                floor=1e-6,
                features=features,
            )
            out[target] = fitted + test[f"offset_{target}"].to_numpy(float)
            if variance:
                out[f"var_{target}"], _ = _calibration_variance(
                    frame, season=season, target=target, features=features
                )
        parts.append(out)
    return pd.concat(parts, ignore_index=True)


def selected_predictions(
    frame: pd.DataFrame,
    values: np.ndarray,
    configs: Sequence[js.Config],
    chosen: dict,
    **options,
) -> pd.DataFrame:
    """Season S uses its selected configuration for every season <= S."""
    index = {config: j for j, config in enumerate(configs)}
    return pd.concat(
        [
            rs_predict(
                with_states(frame, values[:, index[chosen[season]]]),
                [season],
                variance=True,
                **options,
            )
            for season in SCORED
        ],
        ignore_index=True,
    )


def select(inp: Inputs, values: np.ndarray, configs: Sequence[js.Config]) -> tuple:
    """Chosen configuration and fold-MAE surface per scored season."""
    fbs = inp.frame.loc[inp.frame.population.eq("fbs_fbs")]
    actual = fbs.set_index(["season", "game_id"]).actual_margin
    errors = []
    for j, config in enumerate(configs):
        predicted = rs_predict(
            with_states(inp.frame, values[:, j]), FOLDS, targets=("margin",)
        ).set_index(["season", "game_id"])
        error = (actual - predicted.margin.reindex(actual.index)).dropna().abs()
        errors.append(
            pd.DataFrame(
                {
                    "config": config.id,
                    "season": error.index.get_level_values("season"),
                    "abs_error": error.to_numpy(),
                }
            )
        )
    errors = pd.concat(errors, ignore_index=True)
    chosen, surface = {}, {}
    for season in SCORED:
        chosen[season], mae = js.select_for_season(errors, season, configs)
        surface[str(season)] = {config.id: value for config, value in mae.items()}
    return chosen, surface


# ------------------------------------------------------------------ comparisons
def losses(games: pd.DataFrame, model: str, target: str = "margin") -> np.ndarray:
    return ridge._losses(games, model)[target].to_numpy(float)


def shared_index(games: pd.DataFrame) -> tuple[np.ndarray, BlockIndex]:
    blocks = f3._season_week(games)
    return blocks, block_index_matrix(blocks, REPLICATES, DEFAULT_SEED)


def gain_summary(
    diff: np.ndarray, mask: np.ndarray, blocks: np.ndarray, index: BlockIndex
) -> dict:
    """Mean gain on a slice, block 95% bounds and one-sided p, one shared index."""
    _, codes = np.unique(blocks, return_inverse=True)
    size = len(index.blocks)
    sums = np.bincount(codes, weights=diff * mask, minlength=size)
    counts = np.bincount(codes, weights=mask.astype(float), minlength=size)
    if not mask.any():
        return {"games": 0, "gain": None, "lower": None, "upper": None, "p": None}
    totals = counts[index.matrix].sum(axis=1)
    replicates = sums[index.matrix].sum(axis=1)[totals > 0] / totals[totals > 0]
    return {
        "games": int(mask.sum()),
        "gain": float(diff[mask].mean()),
        "lower": float(np.quantile(replicates, 0.025)),
        "upper": float(np.quantile(replicates, 0.975)),
        "p": f3.p_value(replicates),
    }


def _require_finite(label: str, values) -> None:
    """A decision must never rest on a missing or non-finite quantity."""
    _require(
        np.isfinite(np.array(list(values), dtype=float)).all(),
        f"non-finite decision quantity: {label}",
    )


def evaluate(games: pd.DataFrame, postseason: Sequence = ()) -> dict:
    """§6-§8 from a game table with ``{model}_home/_away`` and ``actual_home/_away``."""
    js.require_regular_season(games, postseason)
    if not set(games.season) <= set(SCORED):
        raise js.JointSolverError("only 2022-2025 games are scored")
    games = games.loc[games.population.eq("fbs_fbs")].reset_index(drop=True)
    blocks, index = shared_index(games)
    every = np.ones(len(games), dtype=bool)
    early = games.week.le(EARLY_WEEK).to_numpy()

    def compare(comparator, candidate, target="margin", mask=every) -> dict:
        diff = losses(games, comparator, target) - losses(games, candidate, target)
        return gain_summary(diff, mask, blocks, index)

    steps = {
        step: {
            "overall": compare(COMPARATOR[step], REAL_ARM[step]),
            "early": compare(COMPARATOR[step], REAL_ARM[step], mask=early),
        }
        for step in js.STEPS
    }
    hypotheses = {
        f"{step}:{window}": cell["p"]
        for step, windows in steps.items()
        for window, cell in windows.items()
    }
    for key, value in signals.holm(hypotheses).items():
        step, window = key.split(":")
        steps[step][window]["p_holm"] = value

    controls = {
        js.CONTROL_OF_STEP[step]: compare(COMPARATOR[step], CONTROL_ARM[step])
        for step in js.STEPS
    }
    for name, value in signals.holm({n: c["p"] for n, c in controls.items()}).items():
        controls[name]["p_holm"] = value
    _require_finite(
        "control",
        (c[k] for c in controls.values() for k in ("gain", "lower", "p_holm")),
    )
    paused = js.paused_controls(
        {
            n: js.Comparison(c["gain"], c["lower"], c["upper"], c["p_holm"])
            for n, c in controls.items()
        }
    )

    def comparison(cell: dict) -> js.Comparison:
        return js.Comparison(cell["gain"], cell["lower"], cell["upper"], cell["p_holm"])

    outcomes, cumulative = {}, {}
    for step in js.STEPS:
        arm, base = REAL_ARM[step], COMPARATOR[step]
        cell = steps[step]
        cell["over_control"] = compare(CONTROL_ARM[step], arm)
        cell["team_score"] = compare(base, arm, "team")
        cell["total"] = compare(base, arm, "total")
        cell["season_gains"] = {
            int(s): compare(base, arm, mask=games.season.eq(s).to_numpy())["gain"]
            for s in SCORED
        }
        evidence = js.StepEvidence(
            overall=comparison(cell["overall"]),
            early=comparison(cell["early"]),
            control_lower=cell["over_control"]["lower"],
            team_score_lower=cell["team_score"]["lower"],
            total_lower=cell["total"]["lower"],
            team_score_gain=cell["team_score"]["gain"],
            total_gain=cell["total"]["gain"],
            season_gains=cell["season_gains"],
        )
        _require_finite(
            f"step {step}",
            (
                *evidence.overall,
                *evidence.early,
                evidence.control_lower,
                evidence.team_score_lower,
                evidence.total_lower,
                evidence.team_score_gain,
                evidence.total_gain,
                *evidence.season_gains.values(),
            ),
        )
        outcomes[step] = js.step_outcome(step, evidence, paused=bool(paused))
        over_v5 = compare("v5", arm)
        over_v5_early = compare("v5", arm, mask=early)
        over_v5_team = compare("v5", arm, "team")
        over_v5_total = compare("v5", arm, "total")
        cell["over_operational_v5"] = {
            "overall": over_v5,
            "early": over_v5_early,
            "team_score": over_v5_team,
            "total": over_v5_total,
        }
        cumulative[step] = js.Cumulative(
            over_v5["gain"],
            over_v5["lower"],
            over_v5_early["lower"],
            over_v5_team["gain"],
            over_v5_total["gain"],
        )
        _require_finite(f"step {step} over Operational V5", cumulative[step])
    c_over_b = compare("b", "c")
    _require_finite("C over B", [c_over_b["lower"]])
    eligible = js.eligible_arms(outcomes, cumulative, c_over_b["lower"])
    gates = {
        name: f3.v5_gates(games, name, blocks, index) for name in CONTROL_ARM.values()
    }
    cleared = [name for name, result in gates.items() if result["passed"]]
    attribution = {
        "estimator_a_minus_v5_rs": steps["A"]["overall"],
        "estimator_b_minus_a": steps["B"]["overall"],
        "bridge_c_minus_b": c_over_b,
    }
    if "v5_rs_c_home" in games:
        attribution["bridge_on_v5_rs_states"] = compare("v5_rs", "v5_rs_c")
    return signals._json(
        {
            "games": len(games),
            "blocks": len(index.blocks),
            "steps": steps,
            "controls": controls,
            "paused_controls": list(paused),
            "family_paused": bool(paused),
            "outcomes": outcomes,
            "eligible": list(eligible),
            "survivor": js.survivor(eligible),
            "attribution": attribution,
            "control_v5_gates": gates,
            "controls_clearing_v5_gates": cleared,
            "amendment_16_blocks_adoption": bool(cleared),
            "exploratory": True,
        }
    )


# ------------------------------------------------------------------ the look
def prior_games(games: pd.DataFrame) -> np.ndarray:
    """min(home, away) earlier FBS-vs-FBS games available at each game's kickoff."""
    fbs = games.loc[games.population.eq("fbs_fbs")]
    long = pd.concat(
        fbs[["season", "week", "kickoff_utc", f"{side}_team"]].set_axis(
            ["season", "week", "kickoff_utc", "team"], axis=1
        )
        for side in ("home", "away")
    )
    history = {key: part for key, part in long.groupby(["season", "team"])}
    lag = pd.Timedelta(hours=js.AVAILABILITY_HOURS)

    def count(game, team) -> int:
        part = history.get((game.season, team))
        if part is None:
            return 0
        return int(
            (
                part.week.lt(game.week) & (part.kickoff_utc + lag <= game.kickoff_utc)
            ).sum()
        )

    return np.array(
        [
            min(count(g, g.home_team), count(g, g.away_team))
            for g in games.itertuples(index=False)
        ]
    )


def game_table(inp: Inputs, predictions: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Scored games with actual, pinned and candidate home/away points."""
    keys = ["season", "game_id"]
    base = inp.frame.loc[
        inp.frame.season.isin(SCORED),
        [
            "season",
            "week",
            "game_id",
            "home_team",
            "away_team",
            "population",
            "actual_margin",
            "actual_total",
        ],
    ].assign(prior_games=prior_games(inp.games)[inp.frame.season.isin(SCORED)])
    out = base.merge(inp.saved, on=keys, how="left", validate="one_to_one")
    models = {"actual": ("actual_margin", "actual_total")}
    models["v5"] = ("v5_margin", "v5_total")
    for name, frame in predictions.items():
        renamed = frame[[*keys, "margin", "total"]].rename(
            columns={"margin": f"{name}_margin", "total": f"{name}_total"}
        )
        out = out.merge(renamed, on=keys, how="left", validate="one_to_one")
        models[name] = (f"{name}_margin", f"{name}_total")
    sides = {}
    for name, (margin, total) in models.items():
        sides[f"{name}_home"] = (out[total] + out[margin]) / 2
        sides[f"{name}_away"] = (out[total] - out[margin]) / 2
    out = out.assign(
        **sides, r0_home=out.ridge_home, r0_away=out.ridge_away, p3_margin=out.p3
    )
    _require(
        np.isfinite(out[[*sides, "r0_home", "r0_away", "p3_margin"]].to_numpy()).all(),
        "a scored forecast is missing",
    )
    keys += ["week", "home_team", "away_team", "population", "prior_games"]
    return out[[*keys, *sides, "r0_home", "r0_away", "p3_margin"]]


def rating_tables(
    inp: Inputs, priors: dict, chosen: dict
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Per-cutoff FBS ratings, working covariance and fit diagnostics of one arm.

    Season s uses the configuration selected for scored season max(s, 2022).
    """
    config_of = {s: chosen[max(s, SCORED[0])] for s in js.SEASONS}
    pairs = sorted({(c.k_off, c.k_def) for c in config_of.values()})
    ratings, targets, fit = [], [], {}
    for season, data, systems, sigma2s in season_passes(
        inp, inp.observations, priors, pairs
    ):
        config = config_of[season]
        system, sigma2 = (
            systems[config.k_off, config.k_def],
            sigma2s[config.k_off, config.k_def],
        )
        _, games = _targets(inp, season)
        maps = js.linear_maps(priors[season], inp.scales[season])
        fbs = priors[season].fbs
        column = priors[season].column[fbs]
        end = js.solve(
            data,
            np.ones(len(data.y), dtype=bool),
            system,
            config,
            week=int(data.week.max()) + 1,
        )
        fit[str(season)] = {
            "config": config.id,
            "sigma2": sigma2,
            "sigma2_floored": bool(sigma2 <= js.SIGMA2_FLOOR),
            "point_in_time": season != js.FIRST_SEASON,
            "tau_over_s_sqrt_v0": js.prior_to_scale_ratio(
                sigma2, config, inp.scales[season]
            ),
        }
        for number, group in enumerate(js.group_targets(data, games)):
            mask = js.evidence_mask(
                data, week=group.week, cutoff=group.cutoff, game_id=group.game_id
            )
            theta = js.solve(data, mask, system, config, week=group.week)
            covariance = js.working_covariance(
                data, mask, system, config, week=group.week, sigma2=sigma2
            )
            table = js.rating_states(theta, priors[season], inp.scales[season])
            table = table.loc[fbs, ["team", "O", "D", "R", "z_off", "z_def"]].assign(
                mu=float(maps["mu_centred"](theta)[0]), h=theta[1]
            )
            if covariance is not None:
                for name in ("O", "D", "R", "z_off", "z_def"):
                    table[f"var_{name}"] = maps[name].variance(covariance)[fbs]
                table["cov_OD"] = (
                    (maps["O"].matrix @ covariance) * maps["D"].matrix
                ).sum(axis=1)[fbs]
            weight = js.prior_weight_proxy(data, mask, system, config, week=group.week)
            for role, values in zip(js.ROLES, weight):
                table[f"prior_weight_{role}"] = values[column]
            for name in ("O", "D"):
                table[f"end_{name}"] = maps[name](end)[fbs]
            cutoff_id = f"{season}-{number:03d}"
            ratings.append(
                table.assign(
                    season=season,
                    week=group.week,
                    cutoff_id=cutoff_id,
                    cutoff_utc=group.cutoff,
                )
            )
            targets.extend(
                {"season": season, "game_id": game, "cutoff_id": cutoff_id}
                for game in group.game_ids
            )
    return pd.concat(ratings, ignore_index=True), pd.DataFrame(targets), fit


def rating_diagnostics(ratings: pd.DataFrame) -> dict:
    """Convergence (§4), stability and the diagnostic prior-weight proxy."""
    used = ratings.loc[ratings.season.ne(js.FIRST_SEASON)]
    convergence = {}
    for name in ("O", "D"):
        inside = (used[f"end_{name}"] - used[name]).abs() <= 1.645 * np.sqrt(
            used[f"var_{name}"]
        )
        convergence[name] = inside.groupby(used.week).mean().to_dict()
    weekly = used.sort_values(["season", "week", "cutoff_utc"]).drop_duplicates(
        ["season", "week", "team"]
    )
    weekly = weekly.assign(
        rank=weekly.groupby(["season", "week"]).R.rank(ascending=False)
    )
    moves = weekly.groupby(["season", "team"])[["R", "rank"]].diff().abs()
    weights = [f"prior_weight_{role}" for role in js.ROLES]
    return {
        "convergence_share_within_1645_sd": convergence,
        "stability_by_week": moves.groupby(weekly.week).mean().to_dict("index"),
        "prior_weight_proxy_by_week": used.groupby("week")[weights]
        .mean()
        .to_dict("index"),
        "prior_weight_label": "diagnostic proxy",
    }


def _model_stats(games: pd.DataFrame, models: Sequence[str]) -> dict:
    out = {}
    for model in models:
        home, away = ridge._errors(games, model)
        out[model] = {
            t: float(losses(games, model, t).mean())
            for t in ("margin", "team", "total")
        } | {"home_bias": float(home.mean()), "away_bias": float(away.mean())}
    return out


def diagnostics(games: pd.DataFrame, models: Sequence[str]) -> dict:
    """§9: everything reported that decides nothing."""
    fbs = games.loc[games.population.eq("fbs_fbs")].reset_index(drop=True)
    fcs = games.loc[games.population.eq("fbs_fcs")].reset_index(drop=True)
    blocks, index = shared_index(fbs)
    named = [m for m in (*models, "v5", "r0") if f"{m}_home" in games]
    every = np.ones(len(fbs), dtype=bool)

    def gain(comparator, candidate, target="margin", mask=every) -> dict:
        diff = losses(fbs, comparator, target) - losses(fbs, candidate, target)
        return gain_summary(diff, mask, blocks, index)

    bands = {
        "week": {k: fbs.week.between(*v).to_numpy() for k, v in WEEK_BANDS.items()},
        "prior_games": {
            k: fbs.prior_games.between(*v).to_numpy() for k, v in GAME_BANDS.items()
        },
    }
    priors_of = {"a": "priors_v5", "b": "priors_tiered", "c": "priors_tiered"}
    decompositions = {
        "shrinkage_ise_minus_v5_rs": ("v5_rs", "ise"),
        "joint_adjustment_a_minus_ise": ("ise", "a"),
        "b1_minus_a": ("a", "b1"),
        "b2_minus_b1": ("b1", "b2"),
        "b_minus_b2": ("b2", "b"),
    }
    set_names = [m for m in ("v5_rs", "a", "b", "c") if m in models]
    set_losses = {m: losses(fbs, m) for m in set_names}
    margin = (fbs.actual_home - fbs.actual_away).to_numpy(float)
    return signals._json(
        {
            "models": _model_stats(fbs, named),
            "by_season": {
                str(s): _model_stats(part, named) for s, part in fbs.groupby("season")
            },
            "bands": {
                kind: {
                    band: {"games": int(mask.sum())}
                    | {
                        m: float(losses(fbs, m)[mask].mean())
                        for m in named
                        if mask.any()
                    }
                    for band, mask in masks.items()
                }
                for kind, masks in bands.items()
            },
            "updates_over_priors_by_prior_games": {
                arm: {
                    band: gain(base, arm, mask=mask)
                    for band, mask in bands["prior_games"].items()
                }
                for arm, base in priors_of.items()
            },
            "decompositions": {
                name: {
                    "fbs_fbs": {t: gain(*pair, t) for t in ("margin", "team")},
                    "fbs_fcs_margin": gain_summary(
                        losses(fcs, pair[0]) - losses(fcs, pair[1]),
                        np.ones(len(fcs), dtype=bool),
                        *shared_index(fcs),
                    )
                    if len(fcs)
                    else None,
                }
                for name, pair in decompositions.items()
            },
            "p3_margin_mae": float(np.abs(fbs.p3_margin - margin).mean()),
            "over_p3_margin": {
                m: gain_summary(
                    np.abs(fbs.p3_margin - margin).to_numpy() - losses(fbs, m),
                    every,
                    blocks,
                    index,
                )
                for m in set_names
            },
            "over_operational_v5_and_r0": {
                m: {
                    f"{base}:{t}": gain(base, m, t)
                    for base in ("v5", "r0")
                    for t in ("team", "total")
                }
                for m in set_names
            },
            "fbs_fcs": {"games": len(fcs), "models": _model_stats(fcs, named)}
            if len(fcs)
            else {"games": 0},
            "spa": multiple_comparisons.spa(
                set_losses["v5_rs"],
                {m: v for m, v in set_losses.items() if m != "v5_rs"},
                blocks,
                index,
            ),
            "mcs": multiple_comparisons.mcs(
                set_losses, blocks, index, alpha=selection.MCS_ALPHA
            ),
        }
    )


def look(
    inp: Inputs, configs: Sequence[js.Config] = js.GRID, clock: dict | None = None
) -> tuple[dict[str, pd.DataFrame], dict]:
    """Everything `score` computes; the preflight runs it on synthetic targets."""
    clock = {} if clock is None else clock
    started = time.monotonic()

    def lap(name: str) -> None:
        nonlocal started
        clock[name] = time.monotonic() - started
        started = time.monotonic()

    v5, tiered = arm_priors(inp, "v5"), arm_priors(inp, "B")
    shuffled, _ = js.permute_opponents(inp.observations, inp.tiers)
    tuned = {
        "a": (inp.observations, v5),
        "b": (inp.observations, tiered),
        "p_a": (shuffled, v5),
        "p_b": (inp.observations, arm_priors(inp, "p_b")),
    }
    states, chosen, surfaces, predictions = {}, {}, {}, {}
    for name, (observations, priors) in tuned.items():
        states[name] = arm_states(inp, observations, priors, configs)
        chosen[name], surfaces[name] = select(inp, states[name], configs)
        predictions[name] = selected_predictions(
            inp.frame, states[name], configs, chosen[name]
        )
        lap(f"arm_{name}")

    predictions["c"] = selected_predictions(
        inp.frame, states["b"], configs, chosen["b"], features=C_FEATURES
    )
    permuted, _ = js.permute_fcs_indicator(
        inp.frame[["season", "week", "game_id", "FCS"]]
    )
    keys = ["season", "game_id"]
    p_c_frame = inp.frame.drop(columns="FCS").merge(
        permuted[[*keys, "FCS"]], on=keys, validate="one_to_one"
    )
    _require(p_c_frame.game_id.equals(inp.frame.game_id), "P-C reordered the frame")
    predictions["p_c"] = selected_predictions(
        p_c_frame, states["b"], configs, chosen["b"], features=C_FEATURES
    )
    predictions["v5_rs"] = rs_predict(inp.frame, SCORED, variance=True)
    predictions["v5_rs_c"] = rs_predict(
        inp.frame, SCORED, features=C_FEATURES, variance=True
    )
    for name, priors in (("priors_v5", v5), ("priors_tiered", tiered)):
        predictions[name] = rs_predict(
            with_states(inp.frame, prior_states(inp, priors)), SCORED, variance=True
        )
    for name, arm, priors, estimator in (
        ("ise", "a", v5, "ise"),
        ("b1", "b", arm_priors(inp, "B1"), "joint"),
        ("b2", "b", arm_priors(inp, "B2"), "joint"),
    ):
        own = sorted(set(chosen[arm].values()))
        values = arm_states(inp, inp.observations, priors, own, estimator=estimator)
        predictions[name] = selected_predictions(inp.frame, values, own, chosen[arm])
    lap("diagnostic_arms")

    games = game_table(inp, predictions)
    ratings, targets, fits = [], [], {}
    for name, priors in (("a", v5), ("b", tiered)):
        table, mapping, fits[name] = rating_tables(inp, priors, chosen[name])
        ratings.append(table.assign(arm=name))
        targets.append(mapping.assign(arm=name))
    ratings = pd.concat(ratings, ignore_index=True)
    lap("ratings")
    summary = {
        "evaluation": evaluate(games, inp.postseason),
        "selection": {
            name: {
                str(season): {
                    "config": chosen[name][season].id,
                    "fold_mae": surfaces[name][str(season)],
                }
                for season in SCORED
            }
            for name in tuned
        },
        "diagnostics": diagnostics(games, list(predictions)),
        "fit_quality": fits,
        "rating_diagnostics": {
            name: rating_diagnostics(part) for name, part in ratings.groupby("arm")
        },
    }
    lap("evaluation")
    tables = {
        "games": games,
        "predictions": pd.concat(
            [frame.assign(model=name) for name, frame in predictions.items()],
            ignore_index=True,
        ),
        "ratings": ratings,
        "rating_targets": pd.concat(targets, ignore_index=True),
    }
    return tables, signals._json(summary)


# ------------------------------------------------------------------ preflight receipts
def parity_receipt(
    root: Path, storage: ResearchStorage, inp: Inputs
) -> dict[str, object]:
    """§2.2 and §10 benchmark reproduction. No candidate is involved."""
    ref, _ = benchmarks.load_stage(storage, CORPUS_STAGE["key"], CORPUS_STAGE["sha256"])
    corpus = load_persisted_corpus(storage, ref)
    bridged = common_bridge_predictions(
        corpus, corpus.v5_features, candidate_id="v5_common_alpha10_v1"
    )
    pair = bridged.merge(
        frozen_v5_predictions(corpus),
        on=["season", "week", "game_id", "target"],
        suffixes=("", "_frozen"),
        validate="one_to_one",
    )
    _require(len(pair) == len(bridged), "frozen V5 keys differ")
    frozen = float((pair.prediction - pair.prediction_frozen).abs().max())
    _require(frozen <= TOL_PARITY, f"frozen V5 parity {frozen}")

    seasons = sorted(inp.saved.dropna(subset=["v5_margin"]).season.unique())
    ours = rs_predict(inp.frame, seasons)
    pair = ours.merge(inp.saved, on=["season", "game_id"], how="left")
    operational = {}
    for target in ("margin", "total"):
        worst = float((pair[target] - pair[f"v5_{target}"]).abs().max(skipna=False))
        _require(worst <= TOL_PARITY, f"V5-RS {target} parity {worst}")
        operational[target] = worst

    later = list(js.SEASONS[1:])
    pair = rs_predict(inp.frame, later, targets=("margin",)).merge(
        replay(root, later), on=["season", "game_id"], how="left"
    )
    composed = float((pair.margin - pair.baseline).abs().max(skipna=False))
    _require(composed <= TOL_BRIDGE, f"RS bridge vs replay baseline {composed}")
    return _round(
        {
            "frozen_v5": {"rows": len(bridged), "max_abs_difference": frozen},
            "v5_rs_over_operational_v5": {
                "games": len(ours),
                "seasons": seasons,
                "max_abs_difference": operational,
            },
            "rs_bridge_over_replay_baseline": {
                "games": len(pair),
                "max_abs_difference": composed,
            },
        },
        12,
    )


def postseason_audit(inp: Inputs, states: pd.DataFrame, kickoffs: pd.DataFrame) -> dict:
    """§2.4. ``states`` are the V5 states; ``kickoffs`` include postseason games."""
    keys = set(inp.postseason)
    post = np.array(
        [key in keys for key in zip(kickoffs.season, kickoffs.game_id)], dtype=bool
    )
    seasons = {}
    for season in js.SEASONS:
        own = kickoffs.season.eq(season).to_numpy()
        first = kickoffs.loc[own & post, "kickoff_utc"].min()
        last = kickoffs.loc[own & ~post, "kickoff_utc"].max()
        _require(
            not (own & post).any() or first > last,
            f"{season} postseason kickoff precedes a regular-season kickoff",
        )
        seasons[str(season)] = {
            "postseason_games": int((own & post).sum()),
            "first_postseason_kickoff": str(first),
            "last_regular_kickoff": str(last),
        }
    leaks, regular = 0, 0
    for row in states[["season", "game_id", "evidence_game_ids"]].itertuples(
        index=False
    ):
        if (row.season, row.game_id) in keys:
            continue
        regular += 1
        ids = row.evidence_game_ids
        ids = json.loads(ids) if isinstance(ids, str) else ids
        leaks += any((row.season, int(game)) in keys for game in ids)
    _require(leaks == 0, f"{leaks} V5 states use same-season postseason evidence")

    raw = inp.raw_observations.loc[inp.raw_observations.measurement_id.eq("ppp")]
    raw = raw.loc[js.usable_ppp_mask(raw)]
    in_post = np.array(
        [key in keys for key in zip(raw.season, raw.game_id)], dtype=bool
    )
    group = ["season", "team", "unit_role"]
    exposure = pd.DataFrame(
        {
            "all": raw.groupby(group).denominator.sum(),
            "regular": raw.loc[~in_post].groupby(group).denominator.sum(),
            "post": raw.loc[in_post].groupby(group).denominator.sum(),
        }
    ).fillna(0.0)
    terminal = inp.terminal.loc[inp.terminal.measurement_id.eq("ppp")]
    terminal = terminal.set_index(group).primary_exposure.astype(float)
    exposure = exposure.reindex(terminal.index).fillna(0.0)
    played = exposure["post"].gt(0)
    matches = {
        name: int(np.isclose(terminal[played], exposure.loc[played, name]).sum())
        for name in ("all", "regular")
    }
    checked = mismatched = 0
    for season in js.SEASONS[1:]:
        previous = js.SEASONS[js.SEASONS.index(season) - 1]
        for row in inp.priors.loc[inp.priors.season.eq(season)].itertuples():
            z = inp.z_term.get((previous, row.team, row.unit_role))
            if z is None:
                continue
            checked += 1
            mismatched += not np.isclose(
                row.prior_mean, 0.6 ** (season - previous) * z, atol=1e-9
            )
    return {
        "same_season_states_checked": regular,
        "same_season_states_using_postseason": leaks,
        "seasons": seasons,
        "terminal_team_units_with_postseason_games": int(played.sum()),
        "terminal_exposure_equals_all_games": matches["all"],
        "terminal_exposure_equals_regular_only": matches["regular"],
        "priors_checked_against_previous_terminal": checked,
        "priors_not_equal_to_carryover": mismatched,
        "dependency": {
            "terminal_adjusted_values": "previous season only; see exposure counts",
            "standardization": "terminal rows of earlier seasons only",
            "carryover_priors": "previous season's terminal z",
            "non_offense_offsets": "previous-season league mean plus same-season games "
            "in kickoff order; postseason kicks off after every regular game",
        },
        "passed": True,
    }


def structure_receipt(inp: Inputs) -> dict:
    """§10 input structure. Schedule, membership and inputs only; no fit."""
    # Imported here: the analysis module imports this one.
    from scripts.research.f1_amendment2_analysis import control_assignments

    v5, tiered = arm_priors(inp, "v5"), arm_priors(inp, "B")
    coverage, grouping = {}, {}
    for season in js.SEASONS:
        teams = season_teams(inp.games, season)
        tiers = [inp.tiers.get((season, t), js.FCS_TIER) for t in teams]
        previous = js.SEASONS[js.SEASONS.index(season) - 1]
        cold = [
            team
            for team, tier in zip(teams, tiers)
            if season != js.FIRST_SEASON
            and tier != js.FCS_TIER
            and (previous, team, "offense") not in inp.z_term
        ]
        fit = js.learn_tiers(inp.tier_z_term, inp.tiers, season, "offense")
        coverage[str(season)] = {
            "teams_by_tier": pd.Series(tiers).value_counts().sort_index().to_dict(),
            "parameter_columns": {
                "A": len(v5[season].labels),
                "B": len(tiered[season].labels),
            },
            "neutral_fallbacks": inp.fallbacks.get(str(season), []),
            "fbs_cold_starts": cold,
            "tier_season_pairs": fit.season_pairs,
            "tier_team_pairs": fit.pairs,
            "tiers_pooled": list(fit.pooled),
        }
        _, games = _targets(inp, season)
        data = js.design(inp.observations, v5[season])
        groups = js.group_targets(data, games)
        grouping[str(season)] = {
            "targets": len(games),
            "evidence_sets": len(groups),
            "observations": len(data.y),
        }
    assigned = control_assignments(inp)  # applies the 5% stop
    # The analysis labels the priors now in force "proposed ... without 2015".
    assigned["P-B"] = assigned["P-B"]["proposed_tier_priors_without_2015"]
    controls = {}
    for name, cell in assigned.items():
        controls[name] = {
            "unpermuted": cell["unpermuted"],
            "changed": cell["changed"],
            "total": cell["eligible"],
            "share": cell["unpermuted"] / cell["eligible"],
        }
    constant = "games_in_constant_indicator_weeks"
    controls["P-C"][constant] = assigned["P-C"][constant]
    raw = inp.raw_observations.loc[inp.raw_observations.measurement_id.eq("ppp")]
    return signals._json(
        {
            "observations": {
                "ppp_rows_all": len(raw),
                "usable_regular_possession_sets": len(inp.observations),
                "defense_mirror": "passed",
                "by_season": inp.observations.season.value_counts()
                .sort_index()
                .to_dict(),
            },
            "coverage": coverage,
            "evidence_grouping": grouping,
            "controls": controls,
            "venue_features": {
                name: sorted(map(float, inp.frame[name].astype(float).unique()))
                for name in ("home_host", "venue_unknown")
            },
        }
    )


def identity_receipt(inp: Inputs) -> dict:
    """§10: k to infinity without evidence returns the prior z; z <-> PPP is exact."""
    limit = js.Config(1e15, 1e15, 1.0)
    out = {}
    for name, priors in (
        ("A", arm_priors(inp, "v5")),
        ("B_and_C", arm_priors(inp, "B")),
    ):
        worst = {"prior_z": 0.0, "round_trip": 0.0}
        for season in js.SEASONS:
            own, scales = priors[season], inp.scales[season]
            data = js.design(inp.observations, own)
            system = js.prior_system(own, scales, 0.1)
            empty = np.zeros(len(data.y), dtype=bool)
            theta = js.solve(data, empty, system, limit, week=1)
            states = js.rating_states(theta, own, scales)
            js.require_venue_free(states, theta, own, scales)
            gap = max(
                np.abs(states.z_off - own.z0_off[own.column]).max(),
                np.abs(states.z_def - own.z0_def[own.column]).max(),
            )
            worst["prior_z"] = max(worst["prior_z"], float(gap))
            mu = theta[0]
            offense = scales.c_off + scales.s_off * states.z_off - mu
            defense = mu - scales.c_def + scales.s_def * states.z_def
            back = max(
                np.abs(offense - states.o).max(), np.abs(defense - states.d).max()
            )
            worst["round_trip"] = max(worst["round_trip"], float(back))
        _require(
            max(worst.values()) <= TOL_IDENTITY, f"{name} identity failed: {worst}"
        )
        out[name] = worst
    return _round(out, 12)


def _balanced_schedule(teams: Sequence[str], season: int) -> pd.DataFrame:
    """Double round robin: every pair meets once at each site."""
    rows, game = [], 0
    for home in teams:
        for away in teams:
            if home == away:
                continue
            game += 1
            for team, opponent, venue in ((home, away, 1.0), (away, home, -1.0)):
                rows.append((season, 1, game, team, opponent, venue, 10.0))
    frame = pd.DataFrame(
        rows, columns=["season", "week", "game_id", "team", "opponent", "venue", "n"]
    )
    return frame.assign(kickoff_utc=pd.Timestamp(f"{season}-09-01", tz="UTC"))


def sign_checks(inp: Inputs) -> dict:
    """§10 deterministic synthetic sign checks on the 2022 schedule."""
    season, config = 2022, PROBES[1]
    priors = arm_priors(inp, "v5")[season]
    scales = inp.scales[season]
    zero = np.zeros(len(priors.labels))
    flat = replace(priors, z0_off=zero, z0_def=zero)
    system = js.prior_system(flat, scales)
    own = inp.observations.loc[inp.observations.season.eq(season)]
    team = str(sorted(t for t, f in zip(flat.teams, flat.fbs) if f)[0])
    base = own.assign(y=scales.c_off)

    def states(observations: pd.DataFrame) -> tuple[np.ndarray, pd.DataFrame]:
        data = js.design(observations, flat)
        every = np.ones(len(data.y), dtype=bool)
        theta = js.solve(data, every, system, config, week=int(data.week.max()) + 1)
        return theta, js.rating_states(theta, flat, scales).set_index("team")

    _, reference = states(base)
    better_offense = base.assign(y=base.y + 0.5 * base.team.eq(team))
    better_defense = base.assign(y=base.y - 0.5 * base.opponent.eq(team))
    gains = {
        "offense_z_gain": float(
            states(better_offense)[1].z_off[team] - reference.z_off[team]
        ),
        "defense_z_gain": float(
            states(better_defense)[1].z_def[team] - reference.z_def[team]
        ),
    }
    _require(min(gains.values()) > 0, f"sign check failed: {gains}")

    names = [t for t, f in zip(flat.teams, flat.fbs) if f][:10]
    schedule = _balanced_schedule(names, season)
    effect = 0.2
    subset = js.v5_priors(season, names, inp.priors, inp.tiers)
    zero = np.zeros(len(subset.labels))
    level = js.Scales(scales.c_off, scales.s_off, scales.c_off, scales.s_def)
    system = js.prior_system(replace(subset, z0_off=zero, z0_def=zero), level)
    data = js.design(schedule.assign(y=scales.c_off + effect * schedule.venue), subset)
    theta = js.solve(data, np.ones(len(data.y), dtype=bool), system, config, week=1)
    exposure = data.n.sum()
    expected_h = effect * exposure / (exposure + js.KAPPA_H)
    leak = float(np.abs(theta[2:]).max())
    _require(
        abs(theta[1] - expected_h) <= 1e-9 and leak <= 1e-9,
        f"venue loads outside h: h={theta[1]}, leak={leak}",
    )
    return _round(
        gains | {"venue_h": theta[1], "venue_h_expected": expected_h, "leak": leak},
        9,
    )


def power_receipt(headline: pd.DataFrame, postseason: Sequence = ()) -> dict:
    """§7.5 joint Retain pass probability from already-examined saved forecasts.

    Proxies: margin = P3 loss - V5 loss; team score and total = R0 loss - V5 loss.
    Each proxy difference is centred to mean zero; margin then has true gain
    delta x multiple (overall, early and every season). Total has true gain 0.
    Team score is shown twice: true gain 0 (conservative) and half the margin gain
    (a margin improvement with unchanged totals). A simulated dataset resamples season-week blocks with replacement
    within each season (2,000 datasets, seed 20260928), so metrics, seasons and the
    early window stay jointly distributed. Each margin bound is estimate - 1.96 x
    the fixed block SE of the proxy, and p is the one-sided normal value. Team
    score and total are judged as Policy B+ judges a step: the point estimate at or
    above -0.05 and -0.10, inclusive (cumulative eligibility is not simulated). The
    head to head over the step's own control is taken to pass when the overall test does.
    The six-hypothesis Holm step is bracketed by p < 0.05/6 and p < 0.05.
    """
    js.require_regular_season(headline, postseason)
    games = headline.loc[
        headline.population.eq("fbs_fbs") & headline.season.isin(SCORED)
    ].reset_index(drop=True)
    games = games.assign(
        actual_home=games.home_points,
        actual_away=games.away_points,
        r0_home=games.ridge_home,
        r0_away=games.ridge_away,
    )
    margin = games.actual_home - games.actual_away
    diffs = {
        "margin": np.abs(games.p3_margin - margin).to_numpy() - losses(games, "v5"),
        "team": losses(games, "r0", "team") - losses(games, "v5", "team"),
        "total": losses(games, "r0", "total") - losses(games, "v5", "total"),
    }
    blocks, index = shared_index(games)
    labels, codes = np.unique(blocks, return_inverse=True)
    early = games.week.le(EARLY_WEEK).to_numpy()
    se = {k: block_bootstrap(v, blocks, index)["se"] for k, v in diffs.items()}
    se["early"] = block_bootstrap(
        diffs["margin"][early], blocks[early], shared_index(games.loc[early])[1]
    )["se"]

    season_of = games.season.groupby(codes).first().to_numpy()
    rng = np.random.default_rng(DEFAULT_SEED)
    draws = np.zeros((REPLICATES, len(labels)))  # block multiplicities
    for season in SCORED:
        own = np.flatnonzero(season_of == season)
        draws[:, own] = rng.multinomial(
            len(own), np.full(len(own), 1 / len(own)), size=REPLICATES
        )

    def means(diff: np.ndarray, mask: np.ndarray) -> np.ndarray:
        sums = np.bincount(codes, weights=diff * mask, minlength=len(labels))
        counts = np.bincount(codes, weights=mask * 1.0, minlength=len(labels))
        return (draws @ sums) / (draws @ counts)

    every = np.ones(len(games), dtype=bool)
    centred = {k: v - v.mean() for k, v in diffs.items()}
    centred["early"] = diffs["margin"] - diffs["margin"][early].mean()
    noise = {
        "margin": means(centred["margin"], every),
        "team": means(centred["team"], every),
        "total": means(centred["total"], every),
        "early": means(centred["early"], early),
        **{s: means(centred["margin"], games.season.eq(s).to_numpy()) for s in SCORED},
    }
    out = {}
    for step in js.STEPS:
        delta = js.DELTA[step]
        cell = {
            "delta": delta,
            "delta_early": js.DELTA_EARLY[step],
            "mde": mde(se["margin"], len(games)),
            "mde_early": mde(se["early"], int(early.sum())),
            "exploratory": bool(delta < mde(se["margin"], len(games))),
            "at_true_gain": {},
        }
        for multiple in (1.0, 1.5, 2.0):
            true = delta * multiple
            estimate = noise["margin"] + true
            p = norm.sf(estimate / se["margin"])
            entry = {"true_gain": true}
            for label, share in (("team_gain_0", 0.0), ("team_gain_half", 0.5)):
                team = noise["team"] + share * true
                checks = {
                    "point_at_least_delta": estimate >= delta,
                    "lower_above_zero": estimate - Z_95 * se["margin"] > 0,
                    "early_non_inferior": noise["early"] + true - Z_95 * se["early"]
                    > -0.20,
                    "team_score_point_within_limit": team >= js.TEAM_SCORE_LIMIT,
                    "total_point_within_limit": noise["total"] >= js.TOTAL_LIMIT,
                    "every_season_protected": np.all(
                        [noise[s] + true >= -0.20 for s in SCORED], axis=0
                    ),
                }
                joint = np.all(list(checks.values()), axis=0)
                entry[label] = {
                    "marginal_pass": {k: v.mean() for k, v in checks.items()},
                    "joint_pass_holm_first_step": (joint & (p < 0.05 / 6)).mean(),
                    "joint_pass_unadjusted": (joint & (p < 0.05)).mean(),
                }
            cell["at_true_gain"][f"{multiple}x"] = entry
        out[step] = cell
    return _round(
        {
            "games": len(games),
            "early_games": int(early.sum()),
            "blocks": len(labels),
            "proxy_observed_gain": {k: v.mean() for k, v in diffs.items()},
            "block_se": se,
            "steps": out,
            "assumptions": power_receipt.__doc__,
        }
    )


def synthetic_inputs(inp: Inputs) -> Inputs:
    """Real schedule, exposure, priors and scales; synthetic y and outcomes.

    Latent o, d ~ N(mean, 0.4) per team-season (FBS mean 0, others -0.5);
    y = 2.0 + o - d + 0.1 v + N(0, 7/n); margin = 12 (strength difference) + 2.5 +
    N(0, 13); total = 12 (4 + summed matchup strengths) + N(0, 13).
    """
    rng = np.random.default_rng([SYNTHETIC_SEED, 0])
    strength = {}
    for season in js.SEASONS:
        for team in season_teams(inp.games, season):
            fbs = inp.tiers.get((season, team), js.FCS_TIER) != js.FCS_TIER
            strength[season, team] = (0.0 if fbs else -0.5) + rng.normal(0, 0.4, 2)

    def of(season, teams, unit: int) -> np.ndarray:
        return np.array([strength[s, t][unit] for s, t in zip(season, teams)])

    rows = inp.observations
    y = (
        2.0
        + of(rows.season, rows.team, 0)
        - of(rows.season, rows.opponent, 1)
        + 0.1 * rows.venue
        + rng.normal(0, np.sqrt(7.0 / rows.n))
    )
    frame = inp.frame
    home = of(frame.season, frame.home_team, 0) - of(frame.season, frame.away_team, 1)
    away = of(frame.season, frame.away_team, 0) - of(frame.season, frame.home_team, 1)
    return replace(
        inp,
        observations=rows.assign(y=y),
        frame=frame.assign(
            actual_margin=12 * (home - away) + 2.5 + rng.normal(0, 13, len(frame)),
            actual_total=12 * (4.0 + home + away) + rng.normal(0, 13, len(frame)),
        ),
    )


def synthetic_run(
    inp: Inputs, configs: Sequence[js.Config] = js.GRID
) -> tuple[dict, dict]:
    """The whole look on synthetic targets: (deterministic receipt, timing)."""
    clock: dict = {}
    started = time.monotonic()
    tables, summary = look(synthetic_inputs(inp), configs, clock)
    elapsed = time.monotonic() - started
    _require(
        elapsed <= BUDGET_SECONDS,
        f"the full look took {elapsed:.0f}s; the budget is {BUDGET_SECONDS}s",
    )
    evaluation = summary["evaluation"]
    receipt = {
        "targets": synthetic_inputs.__doc__,
        "configurations": len(configs),
        "rows": {name: len(table) for name, table in tables.items()},
        "selection": {
            name: {s: cell["config"] for s, cell in seasons.items()}
            for name, seasons in summary["selection"].items()
        },
        "evaluation": {
            key: evaluation[key]
            for key in (
                "games",
                "blocks",
                "outcomes",
                "paused_controls",
                "eligible",
                "survivor",
            )
        },
        "margin_mae": {
            m: v["margin"] for m, v in summary["diagnostics"]["models"].items()
        },
    }
    return _round(receipt, 7), {"full_look_seconds": elapsed, "phases": clock}


def _distribution(values: np.ndarray) -> dict:
    q10, q50, q90 = np.quantile(values, (0.1, 0.5, 0.9))
    return {
        "mean": values.mean(),
        "sd": values.std(),
        "q10": q10,
        "q50": q50,
        "q90": q90,
    }


def warmup_receipt(inp: Inputs, configs: Sequence[js.Config] = PROBES) -> dict:
    """How the 2015 raw-PPP scale reaches the bridge. Synthetic targets only."""
    synthetic = synthetic_inputs(inp)
    priors = {"A": arm_priors(inp, "v5"), "B": arm_priors(inp, "B")}
    states = {"v5_rs": inp.frame[STATE_COLUMNS].to_numpy(float)}
    for arm, own in priors.items():
        values = arm_states(synthetic, synthetic.observations, own, configs)
        for j, config in enumerate(configs):
            states[f"{arm}:{config.id}"] = values[:, j]
    season = inp.frame.season.to_numpy()
    week = inp.frame.week.to_numpy()
    units = {"offense": [0, 2], "defense": [1, 3]}

    first = (season == js.FIRST_SEASON) & (
        week == week[season == js.FIRST_SEASON].min()
    )
    prior = prior_states(inp, priors["A"])[first]
    initialization = {
        name: np.abs(values[first] - prior).max()
        for name, values in states.items()
        if name.startswith("A:")
    }
    _require(
        max(initialization.values()) <= TOL_IDENTITY,
        "2015 first-cutoff states differ from the prior z",
    )
    by_week = {
        name: {
            int(w): {
                unit: values[(season == js.FIRST_SEASON) & (week == w)][:, c].mean()
                for unit, c in units.items()
            }
            for w in np.unique(week[season == js.FIRST_SEASON])
        }
        for name, values in states.items()
    }
    by_season = {
        name: {
            int(s): {
                unit: _distribution(values[season == s][:, c].ravel())
                for unit, c in units.items()
            }
            for s in js.SEASONS
        }
        for name, values in states.items()
    }

    without = {k: v for k, v in inp.z_term.items() if k[0] != js.FIRST_SEASON}
    tier_learning = {}
    for s in js.SEASONS[1:]:
        for role in js.ROLES:
            cell = {}
            for label, z_term in (("with_2015", inp.z_term), ("without_2015", without)):
                fit = js.learn_tiers(z_term, inp.tiers, s, role)
                cell[label] = {"rho": fit.rho, "v0": fit.v0, "mean": fit.mean}
            tier_learning[f"{s}:{role}"] = cell
    inherited = {}
    for arm, own in priors.items():
        for s in (2016, 2017):
            table = js.priors_only_states(own[s])
            table = table.loc[table.fbs]
            inherited[f"{arm}:{s}"] = {
                "z_off_mean": table.z_off.mean(),
                "z_def_mean": table.z_def.mean(),
            }

    drops = {"all": (), "without_2015": (2015,), "without_2015_2016": (2015, 2016)}
    frame = synthetic.frame
    design_scale = {}
    for name, values in states.items():
        own = with_states(frame, values)
        cell = {}
        for label, dropped in drops.items():
            train = own.loc[own.season.lt(SCORED[-1]) & ~own.season.isin(dropped)]
            cell[label] = {
                column: {
                    "center": train[column].mean(),
                    "scale": train[column].std(ddof=0),
                }
                for column in STATE_COLUMNS
            }
        design_scale[name] = cell
    bridge = {}
    for name, values in states.items():
        own = with_states(frame, values)
        coefficients: dict = {}
        forecasts: dict = {}
        for label, dropped in drops.items():
            kept = own.loc[~own.season.isin(dropped)]
            for target in ("margin", "total"):
                parts = []
                for s in SCORED:
                    train = kept.loc[kept.season.lt(s)]
                    test = own.loc[own.season.eq(s)]
                    x_train, x_test, varying = _design(
                        train, test, floor=1e-6, features=FEATURES
                    )
                    model = Ridge(alpha=10.0).fit(x_train, _target(train, target))
                    scale = train[list(varying)].std(ddof=0).clip(lower=1e-6)
                    coefficients.setdefault(target, {}).setdefault(label, {})[s] = dict(
                        zip(varying, model.coef_ / scale.to_numpy())
                    )
                    parts.append(model.predict(x_test) + test[f"offset_{target}"])
                forecasts[target, label] = np.concatenate(parts)
        shift = {}
        for target in ("margin", "total"):
            for label in ("without_2015", "without_2015_2016"):
                gap = np.abs(forecasts[target, label] - forecasts[target, "all"])
                shift[f"{target}:{label}"] = {
                    "mean_abs": gap.mean(),
                    "max_abs": gap.max(),
                }
        bridge[name] = {"coefficient_per_z": coefficients, "forecast_shift": shift}
    spread = {}
    for arm in priors:
        for key in bridge[f"{arm}:{configs[0].id}"]["forecast_shift"]:
            values = [
                bridge[f"{arm}:{c.id}"]["forecast_shift"][key]["mean_abs"]
                for c in configs
            ]
            spread[f"{arm}:{key}"] = {"min": min(values), "max": max(values)}
    return _round(
        {
            "initialization_max_abs_gap_from_prior_z": initialization,
            "feature_mean_2015_by_week": by_week,
            "feature_distribution_by_season": by_season,
            "tier_learning": tier_learning,
            "inherited_prior_means": inherited,
            "pooled_design_center_scale": design_scale,
            "bridge_with_and_without_warmup_rows": bridge,
            "forecast_shift_range_across_configurations": spread,
        },
        7,
    )


def numerics_receipt(inp: Inputs) -> dict:
    """Amendment 2: finite values and warning monitoring; any failure stops."""
    # Imported here: the analysis module imports this one.
    from scripts.research.f1_amendment2_analysis import numerics

    out = numerics(inp)
    _require(not out["failures"], f"numerical checks failed: {out['failures']}")
    return out


def preflight_receipts(root: Path, storage: ResearchStorage) -> tuple[dict, dict]:
    """(deterministic receipts, telemetry). Fits no candidate on real outcomes."""
    clock: dict = {}
    started = time.monotonic()
    pins = input_pins(root)
    inp = assemble(root, storage)
    states = pd.read_parquet(
        _verified_file(root, json.loads(REFERENCE.read_text())["inputs"]["ratings"]),
        columns=["season", "game_id", "evidence_game_ids"],
    )
    features = json.loads(REFERENCE.read_text())["inputs"]["features"]
    kickoffs = pd.read_parquet(
        _verified_file(root, features), columns=["season", "game_id", "kickoff_utc"]
    )
    headline = pd.read_parquet(_verified_file(root, ridge.R0_PINS["headline"]))
    receipts = {
        "input_hashes.json": {
            "inputs": pins,
            "modules": _module_sha256(),
            "mirror_stage": MIRROR_STAGE,
            "neutral_stage": signals.NEUTRAL_STAGE,
            "corpus_stage": CORPUS_STAGE,
        },
        "lineage.json": check_lineage_tables(root, lineage_pins(root)),
        "parity.json": parity_receipt(root, storage, inp),
        "postseason_audit.json": postseason_audit(inp, states, kickoffs),
        "structure.json": structure_receipt(inp),
        "identities.json": identity_receipt(inp),
        "sign_checks.json": sign_checks(inp),
        "power.json": power_receipt(headline, inp.postseason),
    }
    clock["input_receipts"] = time.monotonic() - started
    started = time.monotonic()
    receipts["warmup.json"] = warmup_receipt(inp)
    clock["warmup"] = time.monotonic() - started
    receipts["synthetic_run.json"], timing = synthetic_run(inp)
    started = time.monotonic()
    receipts["numerics.json"] = numerics_receipt(inp)
    clock["numerics"] = time.monotonic() - started
    return receipts, clock | timing


def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


def preflight(root: Path) -> dict:
    """First run publishes the stage; later runs must reproduce it byte for byte."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    receipts, timing = preflight_receipts(root, storage)
    data = {name: canonical_json(signals._json(v)) for name, v in receipts.items()}
    identity = f"f1-solver-preflight-{commit[:12]}"
    key = f"{RUNS}/{identity}/preflight.json"
    telemetry = canonical_json(
        signals._json(
            {
                "recorded_at": datetime.now(UTC).isoformat(),
                "host": platform.node(),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "libraries": {
                    n: version(n)
                    for n in ("numpy", "scipy", "pandas", "scikit-learn", "pyarrow")
                },
                "seconds": timing,
            }
        )
    )
    if ridge._exists(storage, key):
        ref, payload = benchmarks.load_stage(storage, key)
        names = sorted(c["key"].rsplit("/", 1)[1] for c in payload["children"])
        _require(names == sorted(data), "the rerun produced different receipts")
        for name, body in data.items():
            _require(
                benchmarks.stage_child(storage, payload, name) == body,
                f"{name} differs on rerun",
            )
        rerun = {"stage_key": key, "stage_sha256": ref.sha256, "identical": names}
        storage.write(
            key=f"{RUNS}/{identity}-rerun/receipt.json", data=canonical_json(rerun)
        )
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        telemetry_key = f"{RUNS}/{identity}-rerun/telemetry-{stamp}.json"
    else:
        children = [
            storage.write(key=f"{RUNS}/{identity}/{name}", data=body)
            for name, body in data.items()
        ]
        ref = storage.publish_stage(
            stage="preflight",
            identity=identity,
            children=children,
            metadata={
                "commit": commit,
                "module_sha256": _module_sha256(),
                "input_sha256": receipts["input_hashes.json"]["inputs"],
                "passed": True,
            },
        )
        telemetry_key = f"{RUNS}/{identity}/telemetry.json"
    saved = storage.write(key=telemetry_key, data=telemetry)
    return {
        "stage_key": key,
        "stage_sha256": ref.sha256,
        "telemetry": saved.as_dict(),
        "full_look_seconds": timing.get("full_look_seconds"),
    }


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "preflight_stage": stage,
        "modules": meta["module_sha256"],
        "inputs": meta["input_sha256"],
        "grid": [config.id for config in js.GRID],
        "kappa": {"mu": js.KAPPA_MU, "h": js.KAPPA_H},
        "deltas": js.DELTA,
        "early_deltas": js.DELTA_EARLY,
        "cumulative_delta": js.CUMULATIVE_DELTA,
        "retention_policy": "B+",
        "secondary_limits": {
            "team_score": js.TEAM_SCORE_LIMIT,
            "total": js.TOTAL_LIMIT,
        },
        "seeds": {
            "bootstrap": DEFAULT_SEED,
            "replicates": REPLICATES,
            "control": js.CONTROL_SEED,
        },
    }


def declare(preflight_key: str | None = None) -> dict:
    """Write CONFIG from a passing preflight; registers and computes nothing."""
    _root()
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = f"{RUNS}/f1-solver-preflight-{commit[:12]}/preflight.json"
    ref, payload = benchmarks.load_stage(storage, preflight_key)
    meta = payload["metadata"]
    if payload["stage"] != "preflight" or meta.get("passed") is not True:
        raise ValueError("A passing preflight stage is required")
    if meta["module_sha256"] != _module_sha256():
        raise ValueError("Modules changed since this preflight")
    config = build_config({"key": ref.key, "sha256": ref.sha256}, meta)
    CONFIG.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def check_declaration(root: Path, config: dict, meta: dict) -> None:
    """Config, preflight stage, disk, HEAD and pinned inputs all agree."""
    if config != build_config(config["preflight_stage"], meta):
        raise ValueError("CONFIG differs from the preflight stage or the constants")
    if meta.get("passed") is not True:
        raise ValueError("A passing preflight stage is required")
    if set(config["modules"]) != set(MODULES):
        raise ValueError("CONFIG modules differ from the runner's module list")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    for path, digest in config["inputs"].items():
        _verified_file(root, benchmarks._pin(path, digest))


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
    run_id = f"f1-solver-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "preflight_stage": config["preflight_stage"],
    }
    declared = {
        "arms": ["a", "b", "c"],
        "control_arms": list(CONTROL_ARM.values()),
        "seasons": list(SCORED),
        "deltas": js.DELTA,
        "seeds": config["seeds"],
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

    tables, summary = look(assemble(root, storage))
    saved = [
        storage.write(key=f"{prefix}{name}.parquet", data=benchmarks._parquet(table))
        for name, table in tables.items()
    ]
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
        "outcomes": result["outcomes"],
        "survivor": result["survivor"],
        "amendment_16_blocks_adoption": result["amendment_16_blocks_adoption"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mirror", help="one-time read-only Preview mirror")
    commands.add_parser("preflight", help="non-scoring receipts")
    pin = commands.add_parser("declare", help="write CONFIG from a preflight stage")
    pin.add_argument("--preflight-stage")
    commands.add_parser("score", help="register the single ledger look and score")
    commands.add_parser("report", help="recompute the registered run; no new look")
    args = parser.parse_args()
    if args.command == "declare":
        result = declare(args.preflight_stage)
    elif args.command in ("mirror", "preflight"):
        result = {"mirror": mirror, "preflight": preflight}[args.command](_root())
    else:
        result = run(_root(), report=args.command == "report")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
