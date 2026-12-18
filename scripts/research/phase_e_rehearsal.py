"""Non-scoring end-to-end rehearsal of the Phase E true path, on synthetic outcomes.

Runs `declare` -> `score` -> `report` -> `export` of
`scripts/research/phase_e_distributions.py` through an explicit `Environment`,
entirely inside an isolated temporary lab under `--store`, with SYNTHETIC outcomes
everywhere. Only the pregame structure is real (parent means, `g`, teams,
season-week blocks, historical forecasts, V5 means and stored variances); every
outcome (headline margins and totals, early points, overtime facts, the parent's
earlier-season outcome variances) is regenerated from a fixed seed. No real outcome
enters any Phase E statistic.

    uv run python scripts/research/phase_e_rehearsal.py --store <dir> \\
        --scale full|small [--cases 1 2 ...] [--source-root <lab>]

`--source-root` (default `$CFB_LAB_LOCAL_ROOT`) is the canonical ratings lab. It is
only READ (pinned pregame inputs); nothing is ever written to it, to the canonical
ledger or to `conf/research/offseason_2027/phase_e_distributions.json`.

Outputs under `--store`: `receipts/case-NN.json` (deterministic, scientific:
intended branch, realized branch, decision, output hashes), `runtime.json`
(wall-clock only, kept apart) and `labs/case-NN/` (the isolated lab).
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import special

if __package__ in (None, ""):  # `python scripts/research/phase_e_rehearsal.py`
    sys.path[:0] = [str(Path(__file__).resolve().parents[2])]

from cks_picks_cfb.ratings_lab import ledger, scoring
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
    canonical_json,
    sha256,
)
from scripts.research import phase_d_selection as d
from scripts.research import phase_e_distributions as runner
from scripts.research import simple_benchmarks as benchmarks

SEED = 20261218
PROTOCOL_ID = "phase_e_rehearsal_protocol"
PROTOCOL_BYTES = f"protocol_id: {PROTOCOL_ID}\nledger:\n  fields: []\n".encode()
FROZEN_CLOCK = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
OFFICIAL_COMMIT12 = "6194e6225f2f"  # the commit the official receipts were produced on
COPIED_RECEIPTS = ("verify-history", "freeze-comparators", "power")
OT_MAGNITUDES = np.array([1, 2, 3, 4, 5, 6, 7, 8])
OT_PROBABILITIES = np.array([0.04, 0.04, 0.22, 0.04, 0.02, 0.24, 0.30, 0.10])
LAST_SEASON = 2025


# ------------------------------------------------------------------ isolation guards
class CanonicalWriteRefusedError(PermissionError):
    """A rehearsal write targeted the canonical lab, ledger or declaration."""


@dataclass(frozen=True)
class Canonical:
    """Paths the rehearsal must never write to (all resolved, symlinks followed)."""

    labs: tuple[Path, ...]
    config: Path
    ledgers: tuple[Path, ...]

    @classmethod
    def of(
        cls, source_root: Path | None, extra_labs: tuple[Path, ...] = ()
    ) -> Canonical:
        candidates = [source_root, Path.home() / "cfb_ratings_lab_v6", *extra_labs]
        for name in ("CFB_LAB_LOCAL_ROOT",):
            if os.environ.get(name):
                candidates.append(Path(os.environ[name]).expanduser())
        if os.environ.get("CFB_MODEL_DATA_ROOT"):
            candidates.append(Path(os.environ["CFB_MODEL_DATA_ROOT"]) / "ratings_lab")
        labs = tuple(dict.fromkeys(Path(c).resolve() for c in candidates if c))
        ledgers = tuple(
            (lab / "output" / "ratings-lab" / "v1" / "ledger").resolve() for lab in labs
        )
        return cls(labs, runner.CONFIG.resolve(), ledgers)

    def refuse(self, path: Path) -> Path:
        """Return the resolved `path`, or raise before anything is written."""
        resolved = Path(path).resolve()
        for protected in (*self.labs, self.config, *self.ledgers):
            if resolved == protected or protected in resolved.parents:
                raise CanonicalWriteRefusedError(
                    f"{resolved} is the canonical lab, ledger or declaration "
                    f"({protected}); the rehearsal never writes there"
                )
        return resolved


class RehearsalStore(LocalLabStore):
    """A local lab store for the isolated lab that refuses any canonical write.

    `identity` is the canonical lab's identity string: the copied Phase D stage
    payloads embed it in every child reference, and a stage is only readable when
    the identities agree. Physically the store is `root` (never canonical).
    """

    def __init__(self, root: Path, identity: str, canonical: Canonical):
        canonical.refuse(root)
        super().__init__(root)
        self.identity = identity
        self.canonical = canonical

    def create_once(self, key: str, data: bytes) -> str:
        self.canonical.refuse(self._path(key))
        return super().create_once(key, data)


def open_storage(lab: Path, identity: str, canonical: Canonical) -> ResearchStorage:
    (lab / "source").mkdir(parents=True, exist_ok=True)
    return ResearchStorage(
        ReadOnlySource(LocalLabStore(lab / "source")),
        RehearsalStore(lab / "output", identity, canonical),
    )


def tree_listing(root: Path) -> dict[str, str]:
    """Relative path -> SHA-256 of every file under `root` (for before/after checks)."""
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# ------------------------------------------------------------------ scenarios
@dataclass(frozen=True)
class Scenario:
    """How synthetic outcomes are generated around the real pregame forecasts."""

    centre: str  # "parent" (blend mean) or "v5" (V5 mean)
    lead: float = 0.0  # parent only: centre = v5 + (1 + lead) * (parent - v5)
    stretch: float = (
        1.0  # the margin centre is multiplied by this (offsets key-number flattening)
    )
    sd: float = 17.0  # base margin sd
    scale_slope: float = 0.0  # log-scale rise per 1/(1+g)
    gap_slope: float = 0.0  # log-scale rise per log(1 + |centre| / 7)
    lump: float = 0.0  # log weight on the margins +-3 and +-7 (key-number lumping)
    tie: float = 0.0  # log weight on a regulation tie (a tie goes to overtime)
    quarantine: float = 0.003
    total_sd: float = 13.0


def round_half_up(x: np.ndarray) -> np.ndarray:
    return np.floor(np.asarray(x, dtype=float) + 0.5)


@dataclass
class Games:
    """Real pregame structure of every game, one row per (season, game_id)."""

    frame: (
        pd.DataFrame
    )  # season, week, game_id, population, g, mu, mu_total, v5_mu, v5_total


def pregame_games(
    ctx: runner.Context, v5_early: pd.DataFrame, v5_headline: pd.DataFrame
) -> Games:
    """Forecast means and `g` of every game; no outcome column enters."""
    counts = runner.completed_counts(ctx.schedule)
    counts["g"] = counts[["home_completed", "away_completed"]].min(axis=1).astype(float)
    hist = ctx.history["forecasts"]
    old = pd.DataFrame(
        {
            "season": hist.season,
            "week": hist.week,
            "game_id": hist.game_id,
            "population": hist.population,
            "mu": hist.blend_f3a_v5_home - hist.blend_f3a_v5_away,
            "mu_total": hist.blend_f3a_v5_home + hist.blend_f3a_v5_away,
        }
    )
    new = ctx.parent[
        ["season", "week", "game_id", "population", "mu_margin", "mu_total"]
    ].rename(columns={"mu_margin": "mu"})
    both = pd.concat([old, new], ignore_index=True)
    pieces = []
    for frame in (v5_early, v5_headline):
        for target, column in (("margin", "v5_mu"), ("total", "v5_total")):
            part = frame.loc[
                frame.target.eq(target), ["season", "game_id", "prediction"]
            ]
            pieces.append(part.rename(columns={"prediction": column}))
    v5 = pd.concat(pieces[0::2]).merge(
        pd.concat(pieces[1::2]), on=["season", "game_id"], validate="1:1"
    )
    frame = both.merge(v5, on=["season", "game_id"], validate="1:1").merge(
        counts[["season", "game_id", "g"]], on=["season", "game_id"], validate="1:1"
    )
    return Games(frame.sort_values(["season", "game_id"], ignore_index=True))


@dataclass
class SyntheticGames:
    """Synthetic outcomes of every game (full structure, before any thinning)."""

    games: pd.DataFrame  # keys + home_points, away_points, margin, total, ot facts


SUPPORT = np.arange(-160, 161)


def generate_outcomes(
    games: Games, scenario: Scenario, seed: int = SEED
) -> pd.DataFrame:
    """Synthetic points and overtime facts per game; deterministic in (games, scenario, seed).

    The regulation margin is drawn from a unit-bin Gaussian around the centre whose
    cells at +-3 and +-7 carry the weight `exp(lump)` and whose zero cell carries
    `exp(tie)`. Scale: `sd * exp(scale_slope / (1 + g)) * (1 + |centre| / 7) **
    gap_slope`. A regulation tie goes to overtime: the final margin is +-(1..8), the
    home side winning with probability Phi(centre / sd). Points are built from the
    final margin and a synthetic total with the same parity.
    """
    f = games.frame
    n = len(f)
    rng = np.random.default_rng([seed, n])
    u_margin, u_side, u_mag, u_quar, z_tot = (
        rng.random(n),
        rng.random(n),
        rng.random(n),
        rng.random(n),
        rng.standard_normal(n),
    )
    own = scenario.centre == "parent"
    lead = scenario.lead if own else 0.0
    v5_mu, v5_total = f.v5_mu.to_numpy(float), f.v5_total.to_numpy(float)
    own_mu = f.mu.to_numpy(float) if own else v5_mu
    own_total = f.mu_total.to_numpy(float) if own else v5_total
    centre = scenario.stretch * (v5_mu + (1 + lead) * (own_mu - v5_mu))
    centre_total = v5_total + (1 + lead) * (own_total - v5_total)
    inv = 1 / (1 + f.g.to_numpy(float))
    fbs = f.population.eq("fbs_fbs").to_numpy()
    scale = (
        scenario.sd
        * np.exp(scenario.scale_slope * (inv - inv[fbs].mean()))
        * (1 + np.abs(centre) / 7) ** scenario.gap_slope
    )
    k = SUPPORT[None, :]
    mass = special.ndtr((k + 0.5 - centre[:, None]) / scale[:, None]) - special.ndtr(
        (k - 0.5 - centre[:, None]) / scale[:, None]
    )
    log_weight = scenario.lump * np.isin(np.abs(SUPPORT), (3, 7)) + scenario.tie * (
        SUPPORT == 0
    )
    mass = mass * np.exp(log_weight)[None, :]
    cdf = np.cumsum(mass, axis=1)
    cdf /= cdf[:, -1:]
    regulation = SUPPORT[
        np.minimum((cdf < u_margin[:, None]).sum(axis=1), len(SUPPORT) - 1)
    ]
    tie = regulation == 0
    home_wins = u_side < special.ndtr(centre / scenario.sd)
    cum = np.cumsum(OT_PROBABILITIES)
    magnitude = OT_MAGNITUDES[np.minimum(np.searchsorted(cum, u_mag), len(cum) - 1)]
    final = np.where(tie, np.where(home_wins, 1, -1) * magnitude, regulation)
    total = np.maximum(
        round_half_up(centre_total + scenario.total_sd * z_tot), np.abs(final)
    )
    total = total + (total - final) % 2  # same parity as the margin
    out = f[["season", "week", "game_id", "population"]].copy()
    out["home_points"] = (total + final) / 2
    out["away_points"] = (total - final) / 2
    out["final_margin"] = final.astype(int)
    out["regulation_margin"] = np.where(tie, 0, final).astype(int)
    out["overtime"] = tie
    out["status"] = np.where(u_quar < scenario.quarantine, "quarantined", "verified")
    return out


def variance_pool(evidence: pd.DataFrame, season: int) -> tuple[float, int]:
    """Mean squared margin residual of the blend over FBS games before `season`."""
    pool = evidence.loc[evidence.season.lt(season)]
    return float(((pool.mu - pool.margin) ** 2).mean()), len(pool)


# ------------------------------------------------------------------ the synthetic world
@dataclass
class World:
    """A context with synthetic outcomes, the matching V5 frames and their hash."""

    ctx: runner.Context
    v5: dict[str, pd.DataFrame]
    outcomes_sha256: str
    games: pd.DataFrame  # the full synthetic outcomes (before thinning)
    consistency: dict = field(default_factory=dict)
    corruption: str | None = None


def outcomes_hash(outcomes: pd.DataFrame) -> str:
    return sha256(benchmarks._parquet(outcomes))


def _points(frame: pd.DataFrame, out: pd.DataFrame) -> pd.DataFrame:
    keys = frame[["season", "game_id"]].merge(
        out[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        how="left",
        validate="1:1",
    )
    if keys[["home_points", "away_points"]].isna().any().any():
        raise ValueError("A game has no synthetic outcome")
    return frame.assign(
        home_points=keys.home_points.to_numpy(float),
        away_points=keys.away_points.to_numpy(float),
    )


def synthetic_v5(frame: pd.DataFrame, out: pd.DataFrame) -> pd.DataFrame:
    """The real V5 forecasts and stored variances with synthetic `actual` and scores."""
    points = out.set_index(["season", "game_id"])
    index = pd.MultiIndex.from_frame(frame[["season", "game_id"]])
    home, away = (
        points.home_points.reindex(index).to_numpy(float),
        points.away_points.reindex(index).to_numpy(float),
    )
    actual = np.where(frame.target.eq("margin"), home - away, home + away)
    prediction = frame.prediction.to_numpy(float)
    return frame.assign(
        actual=actual,
        absolute_error=np.abs(actual - prediction),
        gaussian_crps=scoring.gaussian_crps(
            prediction, np.sqrt(frame.variance.to_numpy(float)), actual
        ),
    )


def thin(ctx: runner.Context, fraction: float, seed: int = SEED) -> runner.Context:
    """Keep a seeded share of FBS-vs-FBS games; every FCS row and outcome stays."""
    rng = np.random.default_rng([seed, 17])
    parent = ctx.parent
    keep_parent = parent.population.ne("fbs_fbs") | (rng.random(len(parent)) < fraction)
    parent = parent.loc[keep_parent].reset_index(drop=True)
    keys = parent[["season", "game_id"]]
    pairs = ctx.pairs.merge(keys, on=["season", "game_id"], validate="1:1")
    hist = ctx.history["forecasts"]
    keep_hist = hist.population.ne("fbs_fbs") | (rng.random(len(hist)) < fraction)
    return dataclasses.replace(
        ctx,
        parent=parent,
        pairs=pairs.reset_index(drop=True),
        history={
            **ctx.history,
            "forecasts": hist.loc[keep_hist].reset_index(drop=True),
        },
    )


def synthetic_world(
    real: runner.Context,
    v5_real: dict[str, pd.DataFrame],
    scenario: Scenario,
    *,
    fraction: float | None = None,
    seed: int = SEED,
) -> World:
    """Real pregame structure, synthetic outcomes (including the parent variances)."""
    games = pregame_games(real, v5_real["v5_early"], v5_real["v5_headline"])
    out = generate_outcomes(games, scenario, seed)
    early, headline = _points(real.early, out), _points(real.headline, out)
    outcomes = (
        real.outcomes[d.KEYS]
        .merge(
            out[["season", "game_id", "home_points", "away_points"]],
            on=["season", "game_id"],
            validate="1:1",
        )
        .rename(columns={"home_points": "actual_home", "away_points": "actual_away"})
    )
    variances = d.variance_table(
        runner.PARENT_ARM, real.pairs, real.history["forecasts"], early, outcomes
    ).set_index("season")
    parent = real.parent.assign(
        margin_outcome_variance=real.parent.season.map(
            variances.margin_outcome_variance
        ).to_numpy(float),
        total_outcome_variance=real.parent.season.map(
            variances.total_outcome_variance
        ).to_numpy(float),
    )
    facts = out.loc[out.season.ne(2020), ["season", "week", "game_id"]].assign(
        home_points=out.home_points,
        away_points=out.away_points,
        overtime=out.overtime,
        regulation_margin=out.regulation_margin,
        final_margin=out.final_margin,
        status=out.status,
    )
    ctx = dataclasses.replace(
        real,
        parent=parent,
        outcomes=outcomes,
        early=early,
        headline=headline,
        facts=facts.reset_index(drop=True),
    )
    v5 = {name: synthetic_v5(frame, out) for name, frame in v5_real.items()}
    checks = world_consistency(ctx, v5, out, variances)
    if fraction is not None:
        ctx = thin(ctx, fraction, seed)
    return World(ctx, v5, outcomes_hash(ctx.outcomes), out, consistency=checks)


def world_consistency(
    ctx: runner.Context,
    v5: dict[str, pd.DataFrame],
    out: pd.DataFrame,
    variances: pd.DataFrame,
) -> dict:
    """Synthetic earlier residuals, rolling variances and overtime facts agree."""
    evidence = runner.evidence_table(ctx)
    points = out.set_index(["season", "game_id"])
    index = pd.MultiIndex.from_frame(evidence[["season", "game_id"]])
    margin = (
        points.home_points.reindex(index) - points.away_points.reindex(index)
    ).to_numpy(float)
    residual_gap = float(np.abs(evidence.margin.to_numpy(float) - margin).max())
    facts = ctx.facts
    final = (facts.home_points - facts.away_points).to_numpy(float)
    verified_ot = facts.overtime & facts.status.eq("verified")
    regulation = ~facts.overtime
    ot_ok = bool(
        (facts.final_margin.to_numpy(float) == final).all()
        and (final != 0).all()
        and (np.abs(final[facts.overtime.to_numpy()]) <= OT_MAGNITUDES.max()).all()
        and (facts.regulation_margin[facts.overtime] == 0).all()
        and (
            facts.regulation_margin[regulation] == facts.final_margin[regulation]
        ).all()
        and (np.abs(facts.final_margin[verified_ot]) >= 1).all()
        and facts.status.isin(["verified", "quarantined"]).all()
    )
    rolling = {}
    parent = ctx.parent.drop_duplicates("season").set_index("season")
    for season in runner.SCORED:
        pool = evidence.loc[evidence.season.lt(season)]
        mine = float(((pool.mu - pool.margin) ** 2).mean())
        stored = float(parent.margin_outcome_variance[season])
        rolling[str(season)] = {
            "pool_seasons": sorted(map(int, pool.season.unique())),
            "pool_games": len(pool),
            "independent_variance": mine,
            "parent_variance": stored,
            "phase_d_estimator_variance": float(
                variances.margin_outcome_variance[season]
            ),
            "gap": abs(mine - stored),
        }
    ints = bool(
        (out.home_points == out.home_points.round()).all()
        and (out.away_points == out.away_points.round()).all()
        and (out.home_points >= 0).all()
        and (out.away_points >= 0).all()
    )
    seasons = {
        name: int(frame.season.max())
        for name, frame in (
            ("parent", ctx.parent),
            ("outcomes", ctx.outcomes),
            ("pairs", ctx.pairs),
            ("early", ctx.early),
            ("headline", ctx.headline),
            ("schedule", ctx.schedule),
            ("facts", ctx.facts),
            ("v5_early", v5["v5_early"]),
            ("v5_headline", v5["v5_headline"]),
        )
    }
    checks = {
        "evidence_residual_gap_to_synthetic_points": residual_gap,
        "overtime_status_matches_final_margin": ot_ok,
        "points_are_non_negative_integers": ints,
        "no_tied_final_margin": bool((out.home_points != out.away_points).all()),
        "rolling_variances": rolling,
        "max_variance_gap": max(v["gap"] for v in rolling.values()),
        "max_season_read": seasons,
    }
    checks["passed"] = bool(
        residual_gap == 0
        and ot_ok
        and ints
        and checks["no_tied_final_margin"]
        and checks["max_variance_gap"] <= 1e-9
        and all(
            abs(v["independent_variance"] - v["phase_d_estimator_variance"]) <= 1e-9
            for v in rolling.values()
        )
        and max(seasons.values()) <= LAST_SEASON
    )
    return checks


CORRUPTIONS = {
    "non_integer_margin": "one scored 2025 outcome is a half point (shared: outcomes)",
    "invalid_v5_forecast": "one scored 2025 V5 stored variance is zero (shared: V5)",
}


def corrupt_world(world: World, kind: str) -> World:
    """A deliberate defect in one scored 2025 row, applied after the clean checks."""
    if kind not in CORRUPTIONS:
        raise ValueError(f"unknown corruption {kind!r}")
    ctx, v5 = world.ctx, world.v5
    row = ctx.parent.loc[
        ctx.parent.season.eq(LAST_SEASON) & ctx.parent.population.eq("fbs_fbs")
    ].iloc[0]
    if kind == "non_integer_margin":
        hit = (ctx.outcomes.season == row.season) & (
            ctx.outcomes.game_id == row.game_id
        )
        outcomes = ctx.outcomes.copy()
        outcomes.loc[hit, "actual_home"] += 0.5
        ctx = dataclasses.replace(ctx, outcomes=outcomes)
    else:
        frame = v5["v5_headline"].copy()
        hit = (
            frame.season.eq(row.season)
            & frame.game_id.eq(row.game_id)
            & frame.target.eq("margin")
        )
        frame.loc[hit, "variance"] = 0.0
        v5 = {**v5, "v5_headline": frame}
    return dataclasses.replace(
        world,
        ctx=ctx,
        v5=v5,
        outcomes_sha256=outcomes_hash(ctx.outcomes),
        corruption=kind,
    )


# ------------------------------------------------------------------ the isolated lab
def head_commit() -> str:
    return (
        subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ledger.REPO_ROOT,
            check=True,
            capture_output=True,
        )
        .stdout.decode()
        .strip()
    )


_PIN_CACHE: dict[Path, dict[str, str]] = {}


def pinned_inputs(source_root: Path) -> dict[str, str]:
    """Hash every pinned input once, read-only, from the canonical lab."""
    key = Path(source_root).resolve()
    if key not in _PIN_CACHE:
        _PIN_CACHE[key] = runner.input_pins(key)
    return _PIN_CACHE[key]


def read_only_stage_copy(source_root: Path, key: str, destination: Path) -> None:
    """Copy one stage directory into the isolated lab (bytes unchanged, hashes pinned)."""
    source = Path(source_root) / "output" / Path(key).parent
    shutil.copytree(source, destination / "output" / Path(key).parent)


def synthetic_ledger(storage, world: World, commit: str) -> list[dict]:
    """Eleven looks; look 11 is the Phase D look and carries the synthetic outcome hash."""
    for look in range(1, runner.EXPECTED_LOOK):
        phase_d = look == runner.LOOKS_BEFORE
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=f"rehearsal-look-{look:02d}",
                commit=commit,
                protocol_hash=sha256(PROTOCOL_BYTES),
                family=d.FAMILY if phase_d else f"rehearsal_family_{look:02d}",
                arm=d.ARM if phase_d else "rehearsal_arm",
                look_count=look,
                protocol_id=PROTOCOL_ID,
                metadata={"synthetic": True}
                | ({"outcomes_sha256": world.outcomes_sha256} if phase_d else {}),
            ),
            protocol_reader=lambda _commit: PROTOCOL_BYTES,
            now=lambda: FROZEN_CLOCK,
        )
    return ledger.read_all(storage, PROTOCOL_ID)


def patched_stages(real: runner.Context, world: World, look_11: dict) -> dict:
    """The pinned Phase D parent and scoring stages with look 11 and the outcome hash replaced."""
    stages = {}
    for name, (ref, payload) in real.stages.items():
        payload = copy.deepcopy(payload)
        if name in ("parent", "scoring"):
            payload["metadata"]["ledger_entry"] = look_11
            for child in payload["children"]:
                if child["key"].endswith("/outcomes.parquet"):
                    child["sha256"] = world.outcomes_sha256
        stages[name] = (ref, payload)
    return stages


@dataclass
class Lab:
    """An isolated lab and the environment that runs the true path inside it."""

    root: Path
    env: runner.Environment
    world: World
    consistency: dict
    commit: str
    make_env: Callable[[Path], runner.Environment]
    canonical: Canonical

    def clone(self, store: Path, name: str) -> Lab:
        """A byte copy of this lab (receipts, ledger, declaration) under a new name."""
        target = self.canonical.refuse(Path(store) / "labs" / name)
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(self.root, target)
        return dataclasses.replace(self, root=target, env=self.make_env(target))


def lab_consistency(ctx: runner.Context, world: World, real_hash: str, storage) -> dict:
    """Parent and outcome hashes, the synthetic ledger and the means agree (not bypassed)."""
    outcome = runner.outcome_hash_receipt(ctx)
    last = ledger.read_all(storage, PROTOCOL_ID)[-1]
    looks = runner.ledger_receipt(storage, ctx, PROTOCOL_ID)
    means = runner.means_receipt(ctx)
    checks = {
        "outcome_hash_parent_equals_look_11_scoring": outcome["equal"],
        "outcome_hash_is_the_synthetic_one": outcome["parent_outcomes_sha256"]
        == world.outcomes_sha256
        == last["metadata"]["outcomes_sha256"],
        "outcome_hash_differs_from_the_real_one": real_hash != world.outcomes_sha256,
        "ledger_has_eleven_synthetic_looks": looks["passed"],
        "means_equal_the_parent": means["passed"],
    }
    return {
        "checks": checks,
        "outcomes_sha256": world.outcomes_sha256,
        "passed": all(checks.values()),
    }


def assert_synthetic_frames(
    ctx: runner.Context, v5: dict[str, pd.DataFrame], world: World, real: dict
) -> None:
    """Guard: every outcome frame in use is the synthetic one, none the real one."""
    if outcomes_hash(ctx.outcomes) != world.outcomes_sha256:
        raise AssertionError("outcome frame is not the synthetic outcome frame")
    for name, frame, columns in (
        ("outcomes", ctx.outcomes, ("actual_home", "actual_away")),
        ("early", ctx.early, ("home_points", "away_points")),
        ("headline", ctx.headline, ("home_points", "away_points")),
    ):
        kept = real[name][["season", "game_id", *columns]].merge(
            frame[["season", "game_id", *columns]],
            on=["season", "game_id"],
            suffixes=("_real", ""),
        )
        same = np.ones(len(kept), dtype=bool)
        for column in columns:
            same &= (kept[f"{column}_real"] == kept[column]).to_numpy()
        if len(kept) and same.mean() > 0.02:
            raise AssertionError(f"{name} outcomes look real: {same.mean():.3f} equal")
    for name, frame in v5.items():
        kept = real[name][["season", "game_id", "target", "actual"]].merge(
            frame[["season", "game_id", "target", "actual"]],
            on=["season", "game_id", "target"],
            suffixes=("_real", ""),
        )
        if len(kept) and (kept.actual_real == kept.actual).mean() > 0.15:
            raise AssertionError(f"{name} actuals look real")
    latest = max(
        int(f.season.max())
        for f in (ctx.parent, ctx.outcomes, ctx.early, ctx.headline, ctx.facts)
    )
    if latest > LAST_SEASON:
        raise AssertionError(f"season {latest} rows are present: no 2026 data allowed")


def build_lab(
    store: Path,
    name: str,
    scenario: Scenario,
    source_root: Path,
    canonical: Canonical,
    *,
    fraction: float | None = None,
    corruption: str | None = None,
    world_cache: dict | None = None,
) -> Lab:
    """Isolated lab: Phase D stage copies, a synthetic ledger, a synthetic outcome world."""
    source_root = Path(source_root).resolve()
    root = canonical.refuse(Path(store) / "labs" / name)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    for pin in runner.PHASE_D_STAGES.values():
        read_only_stage_copy(source_root, pin["key"], root)
    storage = open_storage(
        root, f"local:{(source_root / 'output').resolve()}", canonical
    )
    real = runner.load_context(source_root, storage)
    v5_real = {n: runner._v5_frame(source_root, n) for n in ("v5_early", "v5_headline")}
    cache_key = (scenario, fraction)
    if world_cache is not None and cache_key in world_cache:
        world = world_cache[cache_key]
    else:
        world = synthetic_world(real, v5_real, scenario, fraction=fraction)
        if world_cache is not None:
            world_cache[cache_key] = world
    if corruption:
        world = corrupt_world(world, corruption)
    commit = head_commit()
    looks = synthetic_ledger(storage, world, commit)
    ctx = dataclasses.replace(
        world.ctx, storage=storage, stages=patched_stages(real, world, looks[-1])
    )
    real_hash = next(
        c["sha256"]
        for c in real.stages["parent"][1]["children"]
        if c["key"].endswith("/outcomes.parquet")
    )
    consistency = {
        "world": world.consistency,
        "lab": lab_consistency(ctx, world, real_hash, storage),
    }
    real_frames = {
        "outcomes": real.outcomes,
        "early": real.early,
        "headline": real.headline,
        "v5_early": v5_real["v5_early"],
        "v5_headline": v5_real["v5_headline"],
    }

    def make_env(lab_root: Path) -> runner.Environment:
        lab_storage = open_storage(
            lab_root, f"local:{(source_root / 'output').resolve()}", canonical
        )
        lab_ctx = dataclasses.replace(ctx, storage=lab_storage)
        config_path = canonical.refuse(
            lab_root / "config" / "phase_e_distributions.json"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)

        def load_context(_root, _storage) -> runner.Context:
            assert_synthetic_frames(lab_ctx, world.v5, world, real_frames)
            return dataclasses.replace(lab_ctx)

        def git_show(spec: str) -> bytes:
            path = spec.split(":", 1)[1]
            if path == runner.CONFIG_IN_REPO:
                return config_path.read_bytes()
            return (ledger.REPO_ROOT / path).read_bytes()

        def v5_frame(_root, frame_name: str) -> pd.DataFrame:
            assert_synthetic_frames(lab_ctx, world.v5, world, real_frames)
            return world.v5[frame_name].copy()

        return runner.Environment(
            storage=lab_storage,
            config_path=config_path,
            commit=lambda: commit,
            git_show=git_show,
            protocol_reader=lambda _commit: PROTOCOL_BYTES,
            load_context=load_context,
            v5_frame=v5_frame,
            input_pins=lambda _root: pinned_inputs(source_root),
            protocol_id=lambda: PROTOCOL_ID,
        )

    return Lab(root, make_env(root), world, consistency, commit, make_env, canonical)


# ------------------------------------------------------------------ receipts and declaration
def official_receipt(source_root: Path, name: str) -> tuple[dict, dict]:
    """The official verification receipt (read-only) and the stage it came from."""
    key = f"{runner.RUNS}/phase-e-{name}-{OFFICIAL_COMMIT12}/{name}.json"
    stage_bytes = (Path(source_root) / "output" / key).read_bytes()
    stage = json.loads(stage_bytes)
    (child,) = [c for c in stage["children"] if c["key"].endswith("/receipt.json")]
    data = (Path(source_root) / "output" / child["key"]).read_bytes()
    if sha256(data) != child["sha256"]:
        raise ValueError(f"official {name} receipt differs from its stage")
    return json.loads(data), {"key": key, "sha256": sha256(stage_bytes)}


def prepare(lab: Lab, source_root: Path) -> dict:
    """Receipts, preflight and declaration inside the isolated lab; returns stage hashes.

    `convention-offset` (outcome-free), `verify-parent` (on the synthetic parent) and
    `preflight` (fits and constructions on synthetic evidence) are run for real.
    `verify-history`, `freeze-comparators` and `power` check or project from real
    outcomes, so the official receipts (commit 6194e6225f2f) are copied unchanged
    and re-stamped with this commit's module hashes.
    """
    env, root = lab.env, lab.root
    storage, commit = env.storage, env.commit()
    published = {}
    published["convention-offset"] = runner.publish_convention_offset(env)
    ctx = env.load_context(root, storage)
    receipt = {
        "rehearsal": "stage, ledger, outcome-hash and mean checks on the synthetic parent",
        "ledger": runner.ledger_receipt(storage, ctx, env.protocol_id()),
        "outcomes_hash": runner.outcome_hash_receipt(ctx),
        "means": runner.means_receipt(ctx),
        "synthetic_world": lab.consistency,
    }
    receipt["passed"] = all(
        receipt[k]["passed"] for k in ("ledger", "outcomes_hash", "means")
    ) and bool(lab.consistency["world"]["passed"] and lab.consistency["lab"]["passed"])
    stage, children = runner.publish_receipts(
        storage, "verify-parent", commit, {"receipt.json": receipt}
    )
    published["verify-parent"] = runner._finish("verify-parent", stage, children)
    for name in COPIED_RECEIPTS:
        copied, origin = official_receipt(source_root, name)
        stage, children = runner.publish_receipts(
            storage,
            name,
            commit,
            {"receipt.json": copied},
            {"rehearsal_copy_of": origin},
            guard=name != "power",
        )
        published[name] = runner._finish(name, stage, children)
    pre = runner.preflight(env, root)
    published["preflight"] = {
        "stage_sha256": pre["stage_sha256"],
        "ready": pre["ready"],
        "failures": pre["failures"],
        "scale_control_discriminating": pre["scale_control_discriminating"],
    }
    if not pre["ready"]:
        raise RuntimeError(
            f"preflight is not ready in the rehearsal: {pre['failures']}"
        )
    config = runner.declare(env, pre["stage_key"], authorized=True)
    published["declaration"] = {"config_sha256": sha256(canonical_json(config))}
    return published


# ------------------------------------------------------------------ fault injection
@contextmanager
def frozen_ledger_clock() -> Iterator[None]:
    """The runner's own ledger append uses the wall clock; freeze it for determinism."""
    defaults = ledger.append.__kwdefaults__
    saved = defaults["now"]
    defaults["now"] = lambda: FROZEN_CLOCK
    try:
        yield
    finally:
        defaults["now"] = saved


@dataclass(frozen=True)
class Fault:
    """A deliberate failure injected into one arm of the scoring computation."""

    kind: str  # convergence | nonfinite | construction
    arm: str
    role: (
        str  # why it is in the rehearsal: isolated, control, comparator, reported-only
    )

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.arm}"


@contextmanager
def injected(fault: Fault | None) -> Iterator[None]:
    """Patch the runner so `fault` happens during `score` and `report` alike."""
    if fault is None:
        yield
        return
    saved = {
        "arm_builders": runner.arm_builders,
        "construct_arms": runner.construct_arms,
        "gaussian_scores": runner.gaussian_scores,
        "d_pmf": pl.d_pmf,
    }
    seen: list[np.ndarray] = []  # the fault arm's scale of each fold, in call order

    def shifted(build):
        def wrong(half_width: int) -> pl.MarginPmf:
            pmf = build(half_width)
            return pl.MarginPmf(pmf.support, np.roll(pmf.probs, 1))

        return wrong

    def arm_builders(models, rows, built):
        out = saved["arm_builders"](models, rows, built)
        if fault.arm in out:
            out[fault.arm] = [shifted(b) for b in out[fault.arm]]
        return out

    def construct_arms(models, rows, *, strict=True):
        built = saved["construct_arms"](models, rows, strict=strict)
        seen.append(built.gaussians[fault.arm][1].copy())
        return built

    def gaussian_scores(mu, sigma, y):
        """The fault arm's scores are non-finite (the library refuses non-finite input)."""
        scores = saved["gaussian_scores"](mu, sigma, y)
        folds = len(runner.SCORED)
        if len(seen) >= folds and np.array_equal(sigma, np.concatenate(seen[-folds:])):
            scores.crps = scores.crps.copy()
            scores.crps[0] = np.nan
        return scores

    def d_pmf(model, mu, sigma):
        if tuple(model.key_magnitudes) == pl.KEY_MAGNITUDES_PLACEBO:
            raise pl.DistributionError("forced construction failure")
        return saved["d_pmf"](model, mu, sigma)

    try:
        if fault.kind == "convergence":
            runner.arm_builders = arm_builders
        elif fault.kind == "nonfinite":
            runner.construct_arms = construct_arms
            runner.gaussian_scores = gaussian_scores
        elif fault.kind == "construction":
            pl.d_pmf = d_pmf
        else:
            raise ValueError(f"unknown fault kind {fault.kind!r}")
        yield
    finally:
        runner.arm_builders = saved["arm_builders"]
        runner.construct_arms = saved["construct_arms"]
        runner.gaussian_scores = saved["gaussian_scores"]
        pl.d_pmf = saved["d_pmf"]


# ------------------------------------------------------------------ the true path
def stage_json(env: runner.Environment, stage_key: str, name: str):
    _, payload = env.storage.stage_at(stage_key)
    return json.loads(benchmarks.stage_child(env.storage, payload, name))


EXPORT_FIELDS = {
    "disposition",
    "finalists",
    "parent",
    "power_declaration",
    "exposure_statement",
    "parent_adoption_status",
    "look",
    "scoring_stage",
    "exploratory",
}
FINALIST_FIELDS = {
    "fitted_parameters_per_fold",
    "hypotheses",
    "incremental_findings",
    "control_findings",
}
OUTCOME_COLUMNS = {"y", "y_total", "actual_home", "actual_away", "margin", "total"}


def validate_export(
    env: runner.Environment, exported: dict, scored: dict, rows: int
) -> dict:
    """Schema, parent hash, scoring-stage link and fields of the finalist or disposition stage."""
    storage = env.storage
    _, payload = storage.stage_at(exported["stage_key"])
    names = {c["key"].rsplit("/", 1)[-1] for c in payload["children"]}
    handoff = json.loads(benchmarks.stage_child(storage, payload, "handoff.json"))
    finalists = exported["finalists"]
    checks = {
        "common_fields_present": EXPORT_FIELDS <= set(handoff),
        "parent_stage_sha256_is_pinned": handoff["parent"]["stage"]["sha256"]
        == runner.PHASE_D_STAGES["parent"]["sha256"],
        "parent_means_sha256_present": len(handoff["parent"]["means_sha256"]) == 64,
        "parent_adoption_blocked": handoff["parent_adoption_status"]
        == runner.PARENT_ADOPTION_STATUS,
        "scoring_stage_is_the_scored_one": handoff["scoring_stage"]
        == scored["scoring_stage"],
        "look_is_12": handoff["look"]["look_count"] == runner.EXPECTED_LOOK,
        "exposure_statement": handoff["exposure_statement"]
        == runner.EXPOSURE_STATEMENT,
        "power_declaration_unknown_joint_power": handoff["power_declaration"][
            "joint_power"
        ]
        == "unknown",
        "disposition_matches_finalists": handoff["disposition"]
        == (runner.DISPOSITION_NO_FINALIST if not finalists else "finalists"),
        "metadata_finalists_match": payload["metadata"]["finalists"] == finalists,
    }
    if finalists:
        paired = pd.read_parquet(
            io.BytesIO(benchmarks.stage_child(storage, payload, "paired_rows.parquet"))
        )
        checks |= {
            "finalist_fields_present": FINALIST_FIELDS <= set(handoff),
            "four_folds_exported": sorted(handoff["fitted_parameters_per_fold"])
            == [str(s) for s in runner.SCORED],
            "finalists_ranked": [f["arm"] for f in handoff["finalists"]] == finalists
            and [f["rank"] for f in handoff["finalists"]]
            == list(range(1, len(finalists) + 1)),
            "paired_rows_complete": len(paired) == rows
            and all(f"{arm}_win_prob" in paired for arm in ("V5", *finalists)),
            "paired_rows_carry_no_outcome": not (OUTCOME_COLUMNS & set(paired.columns)),
            "stage_children": names == {"handoff.json", "paired_rows.parquet"},
        }
    else:
        checks |= {
            "arm_decisions_recorded": set(handoff["arm_decisions"]) >= {"A", "B", "D"},
            "stage_children": names == {"handoff.json"},
        }
    return {
        "checks": checks,
        "passed": all(checks.values()),
        "stage_children": sorted(names),
    }


def realized_summary(env: runner.Environment, scored: dict) -> dict:
    """What the real decision path did, read back from the registered scoring stage."""
    key = scored["scoring_stage"]["key"]
    decision = stage_json(env, key, "decision.json")
    metrics = stage_json(env, key, "metrics.json")
    scale = metrics.get("scale_control", {})
    pooled = scale.get("status", {}).get("pooled")
    return {
        "finalists": decision["finalists"],
        "advancing": sorted(a for a, v in decision["arms"].items() if v["advances"]),
        "arm_reasons": {a: v["reason"] for a, v in sorted(decision["arms"].items())},
        "holm_adjusted": decision["holm_adjusted"],
        "p_values": decision["p_values"],
        "lower_bounds": decision["lower_bounds"],
        "notes": decision["notes"],
        "integrity_failed": decision["integrity"]["failed"],
        "invalidated_claims": decision["integrity"]["invalidated_claims"],
        "scale_control_status": scale.get("status"),
        "pooled_scale_status": pooled,
        "d_perm_status": scale.get("d_perm_status"),
        "gains_vs_v5": {
            k: v["mean"]
            for k, v in sorted(metrics["comparisons"].items())
            if k.endswith(">V5")
        },
        "incremental_gains": {
            k: v["mean"]
            for k, v in sorted(metrics["comparisons"].items())
            if k in pl.LOWER_BOUND_KEYS
        },
        "v5_eligible": {
            a: g["eligible"] for a, g in sorted(metrics["v5_gates"].items())
        },
        "controls_clearing_v5_gates": metrics[
            "amendment_16_controls_clearing_v5_gates"
        ],
    }


def run_true_path(lab: Lab, fault: Fault | None = None, *, report: bool = True) -> dict:
    """`score` (twice), `report` and `export` in a prepared (declared) lab."""
    env, root = lab.env, lab.root
    clock = time.perf_counter()
    times: dict[str, float] = {}
    with frozen_ledger_clock(), injected(fault):
        before = tree_listing(root / "output")
        scored = runner.score(env, root)
        times["score"] = time.perf_counter() - clock
        after_score = tree_listing(root / "output")
        try:
            runner.score(env, root)
            duplicate = {"refused": False, "message": None}
        except ValueError as error:
            duplicate = {"refused": True, "message": str(error)}
        duplicate["nothing_changed"] = tree_listing(root / "output") == after_score
        mark = time.perf_counter()
        reported = runner.report(env, root) if report else None
        times["report"] = time.perf_counter() - mark
        mark = time.perf_counter()
        exported = runner.export(env, root)
        times["export"] = time.perf_counter() - mark
    if reported is not None and (
        reported["reproduced"] is not True
        or reported["output_sha256"] != scored["output_sha256"]
    ):
        raise AssertionError("report did not reproduce the scored outputs")
    realized = realized_summary(env, scored)
    _, scoring_payload = env.storage.stage_at(scored["scoring_stage"]["key"])
    scored_games = len(
        pd.read_parquet(
            io.BytesIO(
                benchmarks.stage_child(
                    env.storage, scoring_payload, "paired_scores.parquet"
                )
            )
        )
    )
    validation = validate_export(env, exported, scored, scored_games)
    return {
        "scored": scored,
        "reported": reported,
        "exported": exported,
        "realized": realized,
        "duplicate_score": duplicate,
        "listing_changed_by_score": before != after_score,
        "export_validation": validation,
        "scored_games": scored_games,
        "runtime_seconds": times,
    }


# ------------------------------------------------------------------ the ten cases
SCALES = {"full": None, "small": 0.25}  # share of FBS-vs-FBS rows kept


def describe(realized: dict) -> str:
    text = (
        f"finalists={realized['finalists']}; advancing={realized['advancing']}; "
        f"pooled scale control={realized['pooled_scale_status']}"
    )
    if realized["integrity_failed"]:
        text += f"; integrity failures={sorted(realized['integrity_failed'])}"
    return text


@dataclass(frozen=True)
class Case:
    number: int
    name: str
    intended: str
    scenario: Scenario | None  # None: the case validates other runs
    expected: Callable[[dict], bool]  # over `realized_summary`
    base: tuple[int, ...] = ()  # cases whose runs this case validates


def _scenario_pair(
    full: Scenario, small: Scenario | None = None
) -> dict[str, Scenario]:
    return {"full": full, "small": small or full}


# One scenario per branch, used at both scales (a scale only thins the FBS-vs-FBS rows).
# Tuned against the real decision path: a centre on V5 (case 1) or on the parent
# (the rest), a constant or `1/(1+g)`-rising scale, key-number lumping at +-3/+-7
# (`lump`) and a boosted regulation tie that goes to overtime (`tie`). A negative
# `gap_slope` cancels the |mu| heteroscedasticity that lumping induces (so B finds
# nothing beyond A); `stretch` offsets the win-probability flattening of lumping.
NO_FINALIST = Scenario("v5", sd=14.0)
A_ONLY = Scenario("parent", sd=14.0, lead=0.5)
B_ADVANCES = Scenario("parent", sd=14.0, scale_slope=1.0)
SHAPE = {"sd": 10.0, "lump": 1.5, "tie": 1.5, "stretch": 1.15}
D_ADVANCES = Scenario("parent", gap_slope=-0.25, **SHAPE)
TWO_FINALISTS = Scenario("parent", **SHAPE)
NON_DISCRIMINATING = Scenario("parent", gap_slope=-0.25, scale_slope=0.05, **SHAPE)

FAULT_VARIANTS: tuple[tuple[Fault | str, set[str], str], ...] = (
    ("non_integer_margin", {"A", "B", "D"}, "shared failure: a corrupted outcome"),
    ("invalid_v5_forecast", {"A", "B", "D"}, "shared failure: the V5 comparator"),
    (Fault("convergence", "D_plc", "control"), {"D"}, "control of D"),
    (Fault("nonfinite", "B_perm", "control"), {"B"}, "control of B"),
    (Fault("convergence", "A_unitbin", "comparator"), {"D"}, "comparator of D"),
    (
        Fault("nonfinite", "A", "comparator"),
        {"A", "B"},
        "comparator of B, and A's own claim",
    ),
    (Fault("convergence", "D", "isolated"), {"D"}, "isolated arm D"),
    (Fault("convergence", "D_noKey", "reported"), set(), "reported-only ablation"),
    (
        Fault("construction", "D_plc", "control"),
        {"D"},
        "construction failure of D's control",
    ),
)

CASES = (
    Case(
        1,
        "no_finalist",
        "no qualifying finalist: V5 stands",
        NO_FINALIST,
        lambda r: r["finalists"] == [] and not r["integrity_failed"],
    ),
    Case(
        2,
        "a_only",
        "only the simple benchmark A advances",
        A_ONLY,
        lambda r: r["finalists"] == ["A"],
    ),
    Case(
        3,
        "b_advances",
        "B advances (variable scale beats A and its shuffled control)",
        B_ADVANCES,
        lambda r: "B" in r["finalists"],
    ),
    Case(
        4,
        "d_advances_b_fails",
        "D advances while B fails",
        D_ADVANCES,
        lambda r: "D" in r["finalists"] and "B" not in r["advancing"],
    ),
    Case(
        5,
        "two_finalists",
        "two finalists, B and D",
        TWO_FINALISTS,
        lambda r: sorted(r["finalists"]) == ["B", "D"],
    ),
    Case(
        6,
        "non_discriminating_scale",
        "scale control non-discriminating (0 < cv < 0.03)",
        NON_DISCRIMINATING,
        lambda r: r["pooled_scale_status"] == "non_discriminating",
    ),
    Case(
        7,
        "integrity_failures",
        "failures are refused or recorded and propagate along the dependency map",
        TWO_FINALISTS,
        lambda r: True,
    ),
    Case(
        8,
        "duplicate_score",
        "a second score is refused and changes nothing",
        {},
        lambda r: True,
        base=(2,),
    ),
    Case(
        9,
        "report_reproduces",
        "report reproduces every output hash of score",
        {},
        lambda r: True,
        base=(3,),
    ),
    Case(
        10,
        "export_validates",
        "the finalist export validates and the no-finalist disposition is written",
        {},
        lambda r: True,
        base=(5, 1),
    ),
)


# ------------------------------------------------------------------ running the cases
@dataclass
class Session:
    """One invocation: where it writes, what it reads and what it has already run."""

    store: Path
    scale: str
    source_root: Path
    canonical: Canonical
    world_cache: dict = field(default_factory=dict)
    runs: dict[int, dict] = field(default_factory=dict)
    runtime: dict[str, dict] = field(default_factory=dict)

    @property
    def fraction(self) -> float | None:
        return SCALES[self.scale]


def to_json(value) -> str:
    return (
        json.dumps(
            runner.signals._json(value), sort_keys=True, indent=2, allow_nan=False
        )
        + "\n"
    )


def build_and_prepare(
    session: Session, name: str, scenario: Scenario, corruption: str | None = None
) -> tuple[Lab, dict, float]:
    clock = time.perf_counter()
    lab = build_lab(
        session.store,
        name,
        scenario,
        session.source_root,
        session.canonical,
        fraction=session.fraction,
        corruption=corruption,
        world_cache=session.world_cache,
    )
    published = prepare(lab, session.source_root)
    return lab, published, time.perf_counter() - clock


def execute(session: Session, case: Case) -> dict:
    """The true path of one scenario case in its own isolated lab (cached)."""
    if case.number in session.runs:
        return session.runs[case.number]
    name = f"case-{case.number:02d}"
    lab, published, setup = build_and_prepare(session, name, case.scenario)
    result = run_true_path(lab)
    record = {
        "lab": lab,
        "published": published,
        "result": result,
        "ledger_looks": len(ledger.read_all(lab.env.storage, PROTOCOL_ID)),
    }
    session.runtime[name] = {"setup": setup, **result["runtime_seconds"]}
    session.runs[case.number] = record
    return record


def integrity_base(session: Session, case: Case) -> dict:
    """Case 7's prepared lab (never run) and its clean run, kept for the variants."""
    if "integrity" not in session.runs:
        lab, published, setup = build_and_prepare(session, "case-07", case.scenario)
        base = run_true_path(lab.clone(session.store, "case-07-base"))
        session.runtime["case-07"] = {"setup": setup, **base["runtime_seconds"]}
        session.runs["integrity"] = {
            "lab": lab,
            "published": published,
            "result": base,
            "ledger_looks": len(ledger.read_all(lab.env.storage, PROTOCOL_ID)),
        }
    return session.runs["integrity"]


def integrity_variant(session: Session, case: Case, index: int) -> dict:
    """One injected failure, scored in its own lab, checked against the dependency map."""
    key = ("integrity", index)
    if key in session.runs:
        return session.runs[key]
    base = integrity_base(session, case)
    kind, expected, role = FAULT_VARIANTS[index - 1]
    label = kind if isinstance(kind, str) else kind.label
    clock = time.perf_counter()
    name = f"case-07-v{index}"
    if isinstance(kind, str):
        lab, _, _ = build_and_prepare(session, name, case.scenario, corruption=kind)
        result = run_true_path(lab, report=False)
        failed_key = "outcomes" if kind == "non_integer_margin" else "V5"
    else:
        lab = base["lab"].clone(session.store, name)
        result = run_true_path(lab, kind, report=False)
        failed_key = kind.arm
    realized = result["realized"]
    base_decisions = base["result"]["realized"]["arm_reasons"]
    invalid = set(realized["invalidated_claims"])
    unaffected = sorted({"A", "B", "D"} - expected)
    checks = {
        "failure_recorded": failed_key in realized["integrity_failed"],
        "invalidated_claims_match_dependency_map": invalid == expected,
        "invalidated_claims_do_not_advance": all(
            a not in realized["advancing"] for a in expected
        ),
        "unaffected_claims_unchanged": all(
            realized["arm_reasons"][a] == base_decisions[a] for a in unaffected
        ),
        "shared_failure_blocks_every_disposition": not isinstance(kind, str)
        or (
            result["exported"]["disposition"] == runner.DISPOSITION_NO_FINALIST
            and realized["finalists"] == []
        ),
        "look_registered_once_and_evidence_kept": result["scored"]["look_count"]
        == runner.EXPECTED_LOOK
        and result["duplicate_score"]["refused"]
        and result["duplicate_score"]["nothing_changed"],
        "export_validates": result["export_validation"]["passed"],
    }
    record = {
        "variant": label,
        "role": role,
        "expected_invalidated": sorted(expected),
        "observed_invalidated": sorted(invalid),
        "integrity_failed": realized["integrity_failed"],
        "finalists": realized["finalists"],
        "disposition": result["exported"]["disposition"],
        "output_sha256": result["scored"]["output_sha256"],
        "checks": checks,
        "matched": all(checks.values()),
    }
    session.runtime[name] = {
        "wall": time.perf_counter() - clock,
        **result["runtime_seconds"],
    }
    session.runs[key] = record
    return record


def base_receipt(case: Case, session: Session, record: dict) -> dict:
    result = record["result"]
    return {
        "case": case.number,
        "name": case.name,
        "scale": session.scale,
        "seed": SEED,
        "fraction_of_fbs_games": session.fraction,
        "commit": record["lab"].commit,
        "intended_branch": case.intended,
        "synthetic_world": record["lab"].consistency,
        "stages": record["published"],
        "output_sha256": result["scored"]["output_sha256"],
        "scoring_stage": result["scored"]["scoring_stage"],
        "report_reproduced": result["reported"]["reproduced"],
        "duplicate_score": result["duplicate_score"],
        "export": {
            "disposition": result["exported"]["disposition"],
            "finalists": result["exported"]["finalists"],
            "stage_sha256": result["exported"]["stage_sha256"],
            "outputs": result["exported"]["outputs"],
            "validation": result["export_validation"],
        },
    }


def case_receipt(session: Session, case: Case) -> dict:
    """The deterministic scientific receipt of one case (no wall-clock value)."""
    if case.number == 7:
        record = integrity_base(session, case)
        variants = [
            integrity_variant(session, case, i)
            for i in range(1, len(FAULT_VARIANTS) + 1)
        ]
        receipt = base_receipt(case, session, record)
        receipt["scenario"] = dataclasses.asdict(case.scenario)
        receipt["realized"] = record["result"]["realized"]
        receipt["variants"] = variants
        receipt["realized_branch"] = (
            f"{sum(v['matched'] for v in variants)} of {len(variants)} injected "
            "failures propagated as the dependency map requires; the clean run: "
            + describe(receipt["realized"])
        )
        receipt["branch_realized"] = all(v["matched"] for v in variants)
        return receipt
    if case.base:
        records = [execute(session, CASES[n - 1]) for n in case.base]
        record = records[0]
        receipt = base_receipt(case, session, record)
        receipt["validated_runs"] = {
            f"case-{n:02d}": {
                "output_sha256": r["result"]["scored"]["output_sha256"],
                "export_stage_sha256": r["result"]["exported"]["stage_sha256"],
            }
            for n, r in zip(case.base, records, strict=True)
        }
        if case.number == 8:
            checks = {
                "second_score_refused": record["result"]["duplicate_score"]["refused"],
                "nothing_changed": record["result"]["duplicate_score"][
                    "nothing_changed"
                ],
                "ledger_still_has_twelve_looks": record["ledger_looks"]
                == runner.EXPECTED_LOOK,
            }
        elif case.number == 9:
            scored, reported = record["result"]["scored"], record["result"]["reported"]
            checks = {
                "report_reproduced": reported["reproduced"] is True,
                "every_output_hash_equal": reported["output_sha256"]
                == scored["output_sha256"]
                and set(scored["output_sha256"]) == set(runner.OUTPUT_NAMES),
                "same_scoring_stage": reported["scoring_stage"]
                == scored["scoring_stage"],
                "report_registered_no_look": record["ledger_looks"]
                == runner.EXPECTED_LOOK,
            }
        else:
            finalist, none = records
            checks = {
                "finalist_export_validates": finalist["result"]["export_validation"][
                    "passed"
                ]
                and finalist["result"]["exported"]["disposition"] == "finalists",
                "no_finalist_disposition_written": none["result"]["export_validation"][
                    "passed"
                ]
                and none["result"]["exported"]["disposition"]
                == runner.DISPOSITION_NO_FINALIST,
            }
        receipt["checks"] = checks
        receipt["realized"] = record["result"]["realized"]
        receipt["realized_branch"] = ", ".join(f"{k}={v}" for k, v in checks.items())
        receipt["branch_realized"] = all(checks.values())
        return receipt
    record = execute(session, case)
    receipt = base_receipt(case, session, record)
    realized = record["result"]["realized"]
    receipt["scenario"] = dataclasses.asdict(case.scenario)
    receipt["realized"] = realized
    receipt["realized_branch"] = describe(realized)
    receipt["branch_realized"] = bool(case.expected(realized))
    return receipt


def run_cases(session: Session, numbers: list[int]) -> dict:
    """Run the cases; write receipts, `runtime.json` (separate) and `summary.json`."""
    receipts_dir = session.canonical.refuse(session.store / "receipts")
    receipts_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    with frozen_ledger_clock():
        for number in numbers:
            case = CASES[number - 1]
            receipt = case_receipt(session, case)
            (receipts_dir / f"case-{number:02d}.json").write_text(to_json(receipt))
            summary[f"case-{number:02d}"] = {
                "name": case.name,
                "intended": case.intended,
                "realized": receipt["realized_branch"],
                "branch_realized": receipt["branch_realized"],
            }
    (session.store / "summary.json").write_text(
        to_json({"scale": session.scale, "cases": summary})
    )
    (session.store / "runtime.json").write_text(
        json.dumps(
            {"scale": session.scale, "wall_seconds": session.runtime},
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--store", required=True, type=Path, help="isolated output directory"
    )
    parser.add_argument("--scale", required=True, choices=sorted(SCALES))
    parser.add_argument("--cases", nargs="*", type=int, default=list(range(1, 11)))
    parser.add_argument(
        "--source-root",
        type=Path,
        default=Path(os.environ["CFB_LAB_LOCAL_ROOT"])
        if os.environ.get("CFB_LAB_LOCAL_ROOT")
        else None,
        help="canonical lab, read only (default $CFB_LAB_LOCAL_ROOT)",
    )
    args = parser.parse_args(argv)
    if args.source_root is None:
        parser.error("--source-root or CFB_LAB_LOCAL_ROOT is required (read only)")
    if bad := [n for n in args.cases if not 1 <= n <= len(CASES)]:
        parser.error(f"unknown cases {bad}")
    source_root = args.source_root.expanduser().resolve()
    canonical = Canonical.of(source_root)
    store = canonical.refuse(args.store.expanduser())
    store.mkdir(parents=True, exist_ok=True)
    session = Session(store, args.scale, source_root, canonical)
    summary = run_cases(session, args.cases)
    print(to_json({"scale": args.scale, "store": str(store), "cases": summary}))
    return 0 if all(c["branch_realized"] for c in summary.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
