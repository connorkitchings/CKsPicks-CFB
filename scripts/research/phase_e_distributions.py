"""V6 Phase E: predictive distributions on the Phase D research parent (look 12).

Contract: docs/plans/2026-12-18/phase-e-predictive-distributions.md.

    uv run python -m scripts.research.phase_e_distributions verify-parent
    uv run python -m scripts.research.phase_e_distributions verify-history
    uv run python -m scripts.research.phase_e_distributions freeze-comparators
    uv run python -m scripts.research.phase_e_distributions convention-offset
    uv run python -m scripts.research.phase_e_distributions power
    uv run python -m scripts.research.phase_e_distributions preflight
    uv run python -m scripts.research.phase_e_distributions declare --authorized \\
        [--preflight-stage KEY]
    uv run python -m scripts.research.phase_e_distributions score
    uv run python -m scripts.research.phase_e_distributions report
    uv run python -m scripts.research.phase_e_distributions export

The first six commands are non-scoring and deterministic: they publish receipt
stages named `phase-e-<command>-<commit12>` in the local lab and never compute a
candidate evaluation metric. `declare` refuses without `--authorized`; `score`
registers the family's single ledger look (look 12) before any candidate
statistic and refuses a second completed scoring; `report` recomputes the run in
memory, registers no look and refuses unless every output hash equals the
registered one; `export` writes the finalist handoff, or the `V5 stands`
disposition when no arm advanced, only from a completed registered look. Every
command takes an explicit `Environment` (`Environment.real()` is the command-line
wiring only); the lab root comes from `CFB_LAB_LOCAL_ROOT`; local lab storage only.
Wall-clock time goes only to `runtime.json`, never into a scientific output.

Choices the contract leaves open (recorded in the Phase E log):
- Evidence for fold S uses FBS-vs-FBS games of 2018/2019/2021 and earlier headline
  seasons; `g` is the smaller uncapped completed-game count, recomputed here from
  the pinned schedule by a code path independent of Phase D's.
- OT status comes from the overtime fact table: `verified` with overtime is
  `verified_ot`, `verified` without it is `regulation`, every `quarantined` game is
  `quarantined_ot` and leaves regulation-label and OT-magnitude fitting.
- F5-R is the logistic recalibration of arm A's win probability fitted on the fold's
  earlier games; it is reported on probability scores only and never a finalist.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import special

from cks_picks_cfb.ratings_lab import (
    forecast_parent,
    ledger,
    multiple_comparisons,
    scoring,
)
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from scripts.research import f3_possession as f3
from scripts.research import phase_d_selection as d
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.replay_frozen_p3 import _verified_file

FAMILY = "v6_phase_e_predictive_distributions"
ARM = "predictive_distributions"
EXPECTED_LOOK = 12
LOOKS_BEFORE = EXPECTED_LOOK - 1
CONTRACT = "docs/plans/2026-12-18/phase-e-predictive-distributions.md"
CONFIG_IN_REPO = "conf/research/offseason_2027/phase_e_distributions.json"
CONFIG = ledger.REPO_ROOT / CONFIG_IN_REPO
THIS_MODULE = "scripts/research/phase_e_distributions.py"
RUNS = benchmarks.RUNS
SCORED = d.SCORED
EARLY = d.EARLY
PARENT_ARM = d.CANDIDATES[1]  # blend_f3a_v5
TOL = 1e-9
PMF_TOL = 1e-8
MIN_EARLIER_SEASONS = d.MIN_EARLIER_FOLDS
SEEDS = {"bootstrap": scoring.DEFAULT_SEED, "replicates": pl.REPLICATES}
PROTOCOL_READER = ledger.git_protocol_reader  # tests replace it
PROTOCOL_FILE = ledger.REPO_ROOT / ledger.PROTOCOL_PATH

REQUIRED_STAGES = (
    "verify-parent",
    "verify-history",
    "freeze-comparators",
    "convention-offset",
    "power",
)
FOLD_COUNTS = {"2022": 3, "2023": 4, "2024": 5, "2025": 6}
SEASON_COUNTS = {"2022": 854, "2023": 868, "2024": 873, "2025": 888}
DOCUMENTED_V5_SIGMA = {2022: 18.12, 2023: 18.04, 2024: 17.93, 2025: 17.90}
OVERTIME_PREFIX = "output/ratings-lab/v1/v6-foundation/overtime-facts/9fc64991575e8024"
OVERTIME_IDENTITY = "ratings-lab/v1/v6-foundation/overtime-facts/9fc64991575e8024"
PARENT_ADOPTION_STATUS = pl.PARENT_ADOPTION_STATUS
SMOKE_WEEKS = ((2018, 8), (2019, 6), (2021, 10))  # weekly leakage targets
EXPOSURE_STATEMENT = (
    "No 2026 outcome was seen by the blend or by any finalist; the parent, its "
    "variances and every fold used only 2018-2025 regular-season evidence that "
    "predates the fold's season."
)


def _stage(identity: str, kind: str, digest: str) -> dict[str, str]:
    return {"key": f"{RUNS}/{identity}/{kind}.json", "sha256": digest}


PHASE_D_STAGES = {
    "parent": _stage(
        "phase-d-parent-70b2483344b4",
        "parent",
        "6cfafd183b53038fe7a2c4b6e197314525fc767b24d1bb768c9f58814fd635cf",
    ),
    "scoring": _stage(
        "phase-d-selection-70b2483344b4",
        "scoring",
        "9eca83c961848bc491c45c73bb3c7bc185f40a9f1c6196195b37333c82159b72",
    ),
    "history": _stage(
        "phase-d-history-2877dd058a5d",
        "history",
        "564503bf09b4aea8dd22d91e176d418ed345ac7c2fea9f45f7f41b1e3f03fb44",
    ),
    "preflight": _stage(
        "phase-d-preflight-2877dd058a5d",
        "preflight",
        "7d9574956dad0ec32f1e9e77629e56bc31fc42d53969bb607c0c6aaac1d027de",
    ),
}
PINS = {
    "overtime_facts": benchmarks._pin(
        f"{OVERTIME_PREFIX}/facts.parquet",
        "118b58f357010be5bebff60b5e029d3b4a8f343b6750981d8580ce9d99837e6a",
    ),
    "overtime_quarantine": benchmarks._pin(
        f"{OVERTIME_PREFIX}/quarantine.json",
        "a69016bec302043b8ebeed8f1196287b3be1ebe0c0ac161b3080377f376d602d",
    ),
    "classification_quarantine": benchmarks.QUARANTINE,
    "v5_historical_early": benchmarks._pin(
        "output/regular-season-benchmark-2026-11-15/"
        "early_predictions_historical_v5.parquet",
        "4fd83c2bd86e058995252a4f4d12f37f5e402516f5f256d0b6f58870947cd49a",
    ),
    "v5_historical_headline": benchmarks._pin(
        "output/regular-season-benchmark-2026-11-15/predictions_historical_v5.parquet",
        "6b62aa9ef47ab69c891f89304dd7d14b0b0cb0ef533df2f9d5d1054c44116594",
    ),
}
V5_FILES = {"early": d.PINS["v5_early"], "headline": d.PINS["v5_headline"]}


# ------------------------------------------------------------------ plumbing
def _module_sha256() -> dict[str, str]:
    return {
        path: benchmarks._file_sha256(ledger.REPO_ROOT / path)
        for path in d.local_modules(THIS_MODULE)
    }


def _code_sha256() -> str:
    return sha256(canonical_json(_module_sha256()))


def stage_identity(name: str, commit: str) -> str:
    return f"phase-e-{name}-{commit[:12]}"


def stage_key(name: str, commit: str) -> str:
    return f"{RUNS}/{stage_identity(name, commit)}/{name}.json"


def protocol_id() -> str:
    return yaml.safe_load(PROTOCOL_FILE.read_bytes())["protocol_id"]


def input_pins(root: Path) -> dict[str, str]:
    """Phase D's pinned inputs plus the Phase E pins, verified."""
    for pin in PINS.values():
        _verified_file(root, pin)
    return {**d.input_pins(root), **{p["path"]: p["sha256"] for p in PINS.values()}}


def _read_pin(root: Path, name: str) -> pd.DataFrame:
    return pd.read_parquet(_verified_file(root, PINS[name]))


def _json_child(storage, payload: dict, name: str):
    return d._child_json(storage, payload, name)


def _frame_child(storage, payload: dict, name: str) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(benchmarks.stage_child(storage, payload, name)))


def publish_receipts(
    storage,
    name: str,
    commit: str,
    receipts: Mapping[str, object],
    metadata: Mapping[str, object] | None = None,
    *,
    guard: bool = True,
):
    """Write the receipts as children of one stage; no candidate metric key allowed."""
    values = {key: signals._json(value) for key, value in receipts.items()}
    if guard:
        pl.assert_no_candidate_metric_keys(values)
    identity = stage_identity(name, commit)
    children = [
        storage.write(key=f"{RUNS}/{identity}/{key}", data=canonical_json(value))
        for key, value in values.items()
    ]
    return storage.publish_stage(
        stage=name,
        identity=identity,
        children=children,
        metadata={
            "commit": commit,
            "module_sha256": _module_sha256(),
            **(metadata or {}),
        },
    ), children


def _finish(name: str, stage, children) -> dict:
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "receipt_sha256": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in children},
    }


# ------------------------------------------------------------------ context
@dataclass
class Context:
    """Pinned Phase D evidence and the pinned schedule, outcomes kept in their frames."""

    storage: object
    stages: dict
    parent: pd.DataFrame  # forecast_parent_v1 rows
    outcomes: pd.DataFrame  # season, week, game_id, actual_home, actual_away
    pairs: pd.DataFrame  # Phase D scoring pairs: every arm's means, no outcomes
    history: dict
    early: pd.DataFrame
    headline: pd.DataFrame
    schedule: pd.DataFrame
    facts: pd.DataFrame

    def parent_child(self, name: str) -> bytes:
        """A child of the pinned parent stage, read through the hashed lab store."""
        return benchmarks.stage_child(self.storage, self.stages["parent"][1], name)


def load_context(root: Path, storage) -> Context:
    stages = {
        name: benchmarks.load_stage(storage, pin["key"], pin["sha256"])
        for name, pin in PHASE_D_STAGES.items()
    }
    parent_payload, scoring_payload = stages["parent"][1], stages["scoring"][1]
    early, headline = d._read(root, "early"), d._read(root, "headline")
    return Context(
        storage=storage,
        stages=stages,
        parent=_frame_child(storage, parent_payload, "forecast_parent.parquet"),
        outcomes=_frame_child(storage, parent_payload, "outcomes.parquet"),
        pairs=_frame_child(storage, scoring_payload, "pairs.parquet"),
        history=d.load_history(
            storage,
            PHASE_D_STAGES["history"]["key"],
            PHASE_D_STAGES["history"]["sha256"],
        ),
        early=early,
        headline=headline,
        schedule=d.schedule_frame(early, headline),
        facts=_read_pin(root, "overtime_facts"),
    )


@dataclass(frozen=True)
class Environment:
    """Everything a command reads from the outside world, injected explicitly.

    `commit()` returns the clean HEAD commit (and refuses a dirty tree);
    `git_show(spec)` returns the bytes of `git show spec`; `load_context(root,
    storage)` and `v5_frame(root, name)` read the pinned Phase D evidence and the
    V5 files; `input_pins(root)` verifies and hashes every pinned input and
    `protocol_id()` names the protocol whose ledger is read. There is no implicit
    default: only `real()` (the command line) builds the production wiring, and a
    rehearsal must construct its own.
    """

    storage: object
    config_path: Path
    commit: Callable[[], str]
    git_show: Callable[[str], bytes]
    protocol_reader: Callable[[str], bytes]
    load_context: Callable[[Path, object], Context]
    v5_frame: Callable[[Path, str], pd.DataFrame]
    input_pins: Callable[[Path], dict[str, str]]
    protocol_id: Callable[[], str]

    @classmethod
    def real(cls) -> Environment:
        """The production wiring: local lab storage, the working tree's git, CONFIG."""
        return cls(
            storage=benchmarks._local_storage(),
            config_path=CONFIG,
            commit=lambda: benchmarks._require_clean(),
            git_show=lambda spec: benchmarks._git("show", spec),
            protocol_reader=PROTOCOL_READER,
            load_context=load_context,
            v5_frame=_v5_frame,
            input_pins=input_pins,
            protocol_id=protocol_id,
        )


def completed_counts(schedule: pd.DataFrame) -> pd.DataFrame:
    """Uncapped completed games per side: schedule games strictly before the kickoff.

    Independent of Phase D's `searchsorted` path: a within-(season, team) minimum
    rank of the kickoff, so equal kickoffs do not count each other.
    """
    long = pd.concat(
        schedule[["season", "game_id", f"{side}_id", "kickoff_utc"]]
        .rename(columns={f"{side}_id": "team"})
        .assign(side=side)
        for side in ("home", "away")
    )
    long["completed"] = (
        long.groupby(["season", "team"]).kickoff_utc.rank(method="min").astype(int) - 1
    )
    wide = long.pivot(index=["season", "game_id"], columns="side", values="completed")
    return wide.rename(
        columns={"home": "home_completed", "away": "away_completed"}
    ).reset_index()


def ot_status(facts: pd.DataFrame) -> pd.Series:
    """`regulation`, `verified_ot` or `quarantined_ot` per fact-table game."""
    verified = facts.status.eq("verified")
    if facts.loc[verified, "overtime"].isna().any():
        raise ValueError("A verified overtime fact has no overtime flag")
    status = np.where(
        ~verified,
        "quarantined_ot",
        np.where(
            facts.overtime.astype("boolean").fillna(False).astype(bool),
            "verified_ot",
            "regulation",
        ),
    )
    return pd.Series(status, index=facts.index, name="ot_status")


def evidence_table(ctx: Context) -> pd.DataFrame:
    """FBS-vs-FBS evidence games: blend mean, `g`, final margin and OT status.

    2018/2019/2021 come from the historical folds (the blend's own out-of-fold means),
    2022-2025 from the Phase D parent export; both kinds serve only as earlier
    evidence for a later fold.
    """
    counts = completed_counts(ctx.schedule)
    hist = ctx.history["forecasts"]
    hist = hist.loc[hist.population.eq("fbs_fbs")]
    points = ctx.early[["season", "game_id", "home_points", "away_points"]]
    old = hist.merge(points, on=["season", "game_id"], validate="one_to_one")
    old = old.assign(
        mu=old.blend_f3a_v5_home - old.blend_f3a_v5_away,
        margin=old.home_points - old.away_points,
    )[["season", "week", "game_id", "mu", "margin"]]
    parent = ctx.parent.loc[ctx.parent.population.eq("fbs_fbs")]
    new = parent.merge(ctx.outcomes, on=["season", "week", "game_id"], validate="1:1")
    new = new.assign(mu=new.mu_margin, margin=new.actual_home - new.actual_away)[
        ["season", "week", "game_id", "mu", "margin"]
    ]
    table = pd.concat([old, new], ignore_index=True).merge(
        counts, on=["season", "game_id"], validate="one_to_one"
    )
    table["g"] = table[["home_completed", "away_completed"]].min(axis=1).astype(float)
    facts = ctx.facts.assign(ot_status=ot_status(ctx.facts))[
        ["season", "game_id", "ot_status", "final_margin"]
    ]
    table = table.merge(facts, on=["season", "game_id"], validate="one_to_one")
    return table.sort_values(d.KEYS, ignore_index=True)


# ------------------------------------------------------------------ fold models
@dataclass
class FoldModels:
    """Everything fitted for one headline season from strictly earlier seasons."""

    season: int
    train_seasons: tuple[int, ...]
    train_rows: int
    scale: pl.ScaleModel
    d_models: dict[str, pl.DModel]
    blocked: dict[str, str]
    ot_counts: dict[str, int]
    recalibration: tuple[float, float] | None = None

    def record(self) -> dict:
        def model(m: pl.DModel) -> dict:
            return {
                "key_magnitudes": list(m.key_magnitudes),
                "log_weights": [float(w) for w in m.log_weights],
                "ot_magnitudes": [int(v) for v in m.ot_magnitudes],
                "ot_probabilities": [float(v) for v in m.ot_probs],
            }

        return {
            "season": self.season,
            "fit_through_season": max(self.train_seasons),
            "training_seasons": list(self.train_seasons),
            "training_rows": self.train_rows,
            "scale": {"b0": self.scale.b0, "b1": self.scale.b1, "b2": self.scale.b2},
            "d_models": {k: model(m) for k, m in self.d_models.items()},
            "blocked": self.blocked,
            "ot_training_counts": self.ot_counts,
        }


D_VARIANTS = {
    "D": pl.KEY_MAGNITUDES_D,
    "D_plc": pl.KEY_MAGNITUDES_PLACEBO,
    "D_noKey": pl.KEY_MAGNITUDES_NOKEY,
}


def fit_fold_models(evidence: pd.DataFrame, season: int) -> FoldModels:
    """Fit B and the D variants on evidence from seasons before `season` only."""
    if evidence.empty or evidence.season.max() >= season:
        raise ValueError(f"Fold {season} evidence is not strictly earlier")
    seasons = tuple(sorted(map(int, evidence.season.unique())))
    if len(seasons) < MIN_EARLIER_SEASONS:
        raise ValueError(f"Fold {season} has fewer than three earlier seasons")
    mu, g = evidence.mu.to_numpy(float), evidence.g.to_numpy(float)
    margin = evidence.margin.to_numpy(float)
    scale = pl.fit_scale_model(mu, g, margin - mu)
    sigma = scale.sigma(mu, g)
    models, blocked = {}, {}
    for name, magnitudes in D_VARIANTS.items():
        try:
            models[name] = pl.fit_arm_d(
                mu, sigma, margin, evidence.ot_status.to_numpy(), magnitudes
            )
        except pl.MissingOvertimeSampleError as error:
            blocked[name] = f"missing_overtime_sample: {error}"
        except pl.DistributionError as error:
            blocked[name] = f"fit_failed: {error}"
    counts = {
        k: int(v) for k, v in evidence.ot_status.value_counts().sort_index().items()
    }
    return FoldModels(season, seasons, len(evidence), scale, models, blocked, counts)


def fit_recalibration(models: FoldModels, evidence: pd.DataFrame, sigma_a: float):
    """F5-R: logistic recalibration of arm A's win probability on earlier games."""
    p = pl.gaussian_home_win_probability(evidence.mu.to_numpy(float), sigma_a)
    home_win = (evidence.margin.to_numpy(float) > 0).astype(float)
    models.recalibration = scoring.recalibration(p, home_win)
    return models.recalibration


@dataclass
class Forecasts:
    """One season's per-game arm constructions (pregame values only)."""

    gaussians: dict[str, tuple[np.ndarray, np.ndarray]]  # arm -> (mu, sigma)
    pmfs: dict[str, list[pl.MarginPmf]]
    failures: dict[str, str]
    scales: dict[str, np.ndarray] = field(default_factory=dict)  # PMF arm -> scale


def construct_arms(
    models: FoldModels, rows: pd.DataFrame, *, strict: bool = True
) -> Forecasts:
    """A, B, B_perm, the unit-bin Gaussians, D, D_plc, D_noKey and D_perm.

    `rows` carry `season`, `mu`, `g` and `sigma_a` and never an outcome. With
    `strict=False` a construction failure is recorded per arm instead of raised.
    """
    mu, g = rows.mu.to_numpy(float), rows.g.to_numpy(float)
    sigma_a = rows.sigma_a.to_numpy(float)
    sigma_b = models.scale.sigma(mu, g)
    _, sigma_perm = pl.permute_shape_inputs(rows.season.to_numpy(), g, sigma_b)
    gaussians = {"A": (mu, sigma_a), "B": (mu, sigma_b), "B_perm": (mu, sigma_perm)}
    plan = {
        "A_unitbin": lambda m, s, _: pl.rounded_gaussian_pmf(m, s),
        "B_unitbin": lambda m, s, _: pl.rounded_gaussian_pmf(m, s),
        **{
            name: (lambda m, s, model: pl.d_pmf(model, m, s))
            for name in models.d_models
        },
        "D_perm": lambda m, s, model: pl.d_pmf(model, m, s),
    }
    scale_of = {
        "A_unitbin": sigma_a,
        "B_unitbin": sigma_b,
        "D": sigma_b,
        "D_plc": sigma_b,
        "D_noKey": sigma_b,
        "D_perm": sigma_perm,
    }
    pmfs: dict[str, list[pl.MarginPmf]] = {}
    failures: dict[str, str] = dict(models.blocked)
    for name, build in plan.items():
        model = models.d_models.get("D" if name == "D_perm" else name)
        if name.startswith("D") and model is None:
            continue
        try:
            pmfs[name] = [
                build(m, s, model) for m, s in zip(mu, scale_of[name], strict=True)
            ]
        except (pl.DistributionError, ValueError) as error:
            if strict:
                raise
            failures[name] = f"{type(error).__name__}: {error}"
    return Forecasts(gaussians, pmfs, failures, scale_of)


def pmf_structure(pmfs: list[pl.MarginPmf], mu: np.ndarray) -> dict:
    """Mass, mean, tie and support facts of a PMF list; structural only."""
    return {
        "built": len(pmfs),
        "max_abs_mean_gap": float(max(abs(p.mean() - m) for p, m in zip(pmfs, mu))),
        "max_tie_mass": float(max(p.tie_mass() for p in pmfs)),
        "max_abs_mass_gap": float(max(abs(float(p.probs.sum()) - 1) for p in pmfs)),
        "support_min": int(min(p.support[0] for p in pmfs)),
        "support_max": int(max(p.support[-1] for p in pmfs)),
    }


def season_rows(ctx: Context, season: int) -> pd.DataFrame:
    """Pregame FBS-vs-FBS rows of one headline season: mean, `g`, A's scale."""
    parent = ctx.parent.loc[
        ctx.parent.season.eq(season) & ctx.parent.population.eq("fbs_fbs")
    ]
    rows = parent[
        [
            "season",
            "week",
            "game_id",
            "home_team_id",
            "away_team_id",
            "mu_margin",
            "mu_total",
            "margin_outcome_variance",
            "home_completed_games",
            "away_completed_games",
        ]
    ].reset_index(drop=True)
    return rows.assign(
        mu=rows.mu_margin,
        g=rows[["home_completed_games", "away_completed_games"]]
        .min(axis=1)
        .astype(float),
        sigma_a=np.sqrt(rows.margin_outcome_variance.to_numpy(float)),
    )


# ------------------------------------------------------------------ verify-parent
def assert_no_outcome_columns(frame: pd.DataFrame) -> None:
    """Parent rows carry means and variances of earlier games, never a result."""
    allowed = {"margin_outcome_variance", "total_outcome_variance"}
    bad = [
        c
        for c in frame.columns
        if d._OUTCOME_COLUMNS.search(str(c)) and c not in allowed
    ]
    if bad:
        raise ValueError(f"Parent rows carry outcome-like columns: {bad}")


def stage_receipt(ctx: Context) -> dict:
    """Stage and child hashes of the four pinned Phase D stages."""
    return {
        name: {
            "key": ref.key,
            "sha256": ref.sha256,
            "pinned_sha256": PHASE_D_STAGES[name]["sha256"],
            "children": {
                c["key"].rsplit("/", 1)[-1]: c["sha256"] for c in payload["children"]
            },
        }
        for name, (ref, payload) in ctx.stages.items()
    }


def ledger_receipt(storage, ctx: Context, pid: str) -> dict:
    looks = ledger.read_all(storage, pid)
    last = looks[-1] if looks else {}
    parent_entry = ctx.stages["parent"][1]["metadata"].get("ledger_entry")
    scoring_entry = ctx.stages["scoring"][1]["metadata"].get("ledger_entry")
    checks = {
        "exactly_eleven_looks": len(looks) == LOOKS_BEFORE,
        "look_11_is_phase_d": last.get("family") == d.FAMILY
        and last.get("look_count") == LOOKS_BEFORE,
        "parent_stage_carries_look_11": parent_entry == last,
        "scoring_stage_carries_look_11": scoring_entry == last,
        "no_phase_e_look_yet": all(e["family"] != FAMILY for e in looks),
    }
    return {"looks": len(looks), "checks": checks, "passed": all(checks.values())}


def parent_rows_receipt(ctx: Context, schedule_cutoffs: pd.DataFrame) -> dict:
    """Schema, counts, cutoffs and folds of the 3,483 exported rows."""
    parent = ctx.parent
    payload = ctx.stages["parent"][1]
    manifest = json.loads(ctx.parent_child("manifest.json"))
    handoff = json.loads(ctx.parent_child("handoff.json"))
    assert_no_outcome_columns(parent)
    report = forecast_parent.validate(parent, manifest)
    counts = forecast_parent.verify_completed_counts(
        parent, d._completed_schedule(ctx.schedule)
    )
    merged = parent.merge(schedule_cutoffs, on=["season", "week"], validate="m:1")
    shift = d.EXPORT_CUTOFF_SHIFT
    fold_counts = {
        str(k): int(v) for k, v in handoff["qualification"]["fold_counts"].items()
    }
    checks = {
        "row_count_3483": len(parent) == sum(SEASON_COUNTS.values()),
        "season_counts": {
            str(k): int(v) for k, v in parent.groupby("season").size().items()
        }
        == SEASON_COUNTS,
        "zero_schema_violations": report.ok,
        "zero_completed_count_violations": counts.ok,
        "no_outcome_columns": True,
        "model_cutoff_is_original_cutoff": bool(
            (merged.model_cutoff_utc == merged.cutoff_utc_original).all()
        ),
        "export_cutoff_one_microsecond_earlier": bool(
            (merged.model_cutoff_utc - merged.cutoff_utc == shift).all()
        ),
        "fold_counts_3_4_5_6": fold_counts == FOLD_COUNTS,
        "fit_through_is_previous_season": bool(
            (parent.fit_through_season == parent.season - 1).all()
        ),
        "fcs_rows_suppressed": bool(
            parent.loc[parent.population.eq("fbs_fcs"), "fcs_suppressed_reason"]
            .eq(d.FCS_REASON)
            .all()
        ),
    }
    return {
        "rows": len(parent),
        "season_counts": SEASON_COUNTS,
        "fold_counts": fold_counts,
        "schema_violations": len(report.violations),
        "completed_count_violations": len(counts.violations),
        "rows_sha256": manifest["rows_sha256"],
        "checks": checks,
        "passed": all(checks.values()),
        "stage_children": sorted(
            c["key"].rsplit("/", 1)[-1] for c in payload["children"]
        ),
    }


def outcome_hash_receipt(ctx: Context) -> dict:
    parent_children = {
        c["key"].rsplit("/", 1)[-1]: c["sha256"]
        for c in ctx.stages["parent"][1]["children"]
    }
    scoring_children = {
        c["key"].rsplit("/", 1)[-1]: c["sha256"]
        for c in ctx.stages["scoring"][1]["children"]
    }
    same = parent_children["outcomes.parquet"] == scoring_children["outcomes.parquet"]
    return {
        "parent_outcomes_sha256": parent_children["outcomes.parquet"],
        "look_11_outcomes_sha256": scoring_children["outcomes.parquet"],
        "equal": same,
        "rows": len(ctx.outcomes),
        "passed": same and len(ctx.outcomes) == sum(SEASON_COUNTS.values()),
    }


def _v5_frame(root: Path, name: str) -> pd.DataFrame:
    return pd.read_parquet(_verified_file(root, d.PINS[name]))


def independent_variances(env: Environment, root: Path, ctx: Context) -> dict:
    """The outcome variances from V5-file outcomes and numpy squares.

    A second code path for Phase D's estimator: forecasts come from the V5 files
    (V5), the history stage (F3-A and the blend, 2018/2019/2021) and the scoring
    pairs (2022-2025); results come from the V5 files' own `actual`, not from the
    early or parent outcome frames.
    """
    v5 = pd.concat([env.v5_frame(root, "v5_early"), env.v5_frame(root, "v5_headline")])
    population = (
        pd.concat([ctx.early, ctx.headline]).set_index(["season", "game_id"]).population
    )
    hist = ctx.history["forecasts"].set_index(["season", "game_id"])
    pairs = ctx.pairs.set_index(["season", "game_id"])
    out: dict = {}
    for arm in ("v5", "f3a", "blend_f3a_v5"):
        squares: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        for target in ("margin", "total"):
            part = v5.loc[v5.target.eq(target)].set_index(["season", "game_id"])
            sign = -1.0 if target == "margin" else 1.0
            if arm == "v5":
                mean = part.prediction
            else:
                src = pd.concat([hist, pairs])
                mean = (src[f"{arm}_home"] + sign * src[f"{arm}_away"]).reindex(
                    part.index
                )
                mean = mean.dropna()
            part = part.loc[mean.index]
            fbs = population.reindex(part.index).eq("fbs_fbs").to_numpy()
            resid = (mean.to_numpy(float) - part.actual.to_numpy(float)) ** 2
            for season in sorted(set(part.index.get_level_values(0))):
                mask = fbs & (part.index.get_level_values(0) == season)
                squares.setdefault(int(season), [None, None])[
                    0 if target == "margin" else 1
                ] = resid[mask]
        table = {}
        for season in SCORED:
            earlier = [s for s in sorted(squares) if s < season]
            if len(earlier) < MIN_EARLIER_SEASONS:
                continue
            margin = np.concatenate([squares[s][0] for s in earlier])
            total = np.concatenate([squares[s][1] for s in earlier])
            table[season] = {
                "margin": float(margin.mean()),
                "total": float(total.mean()),
                "pool_seasons": earlier,
                "pool_games": int(margin.size),
            }
        out[arm] = table
    return out


def variance_receipt(env: Environment, root: Path, ctx: Context) -> dict:
    """Twelve margin variances (3 parents x 4 seasons) by two code paths."""
    mine = independent_variances(env, root, ctx)
    estimator = json.loads(ctx.parent_child("variance_estimator.json"))["seasons"]
    gaps, rows = {}, []
    for arm, table in mine.items():
        theirs = d.variance_table(
            arm, ctx.pairs, ctx.history["forecasts"], ctx.early, ctx.outcomes
        ).set_index("season")
        for season, value in table.items():
            gap = max(
                abs(value["margin"] - theirs.margin_outcome_variance[season]),
                abs(value["total"] - theirs.total_outcome_variance[season]),
            )
            if arm == PARENT_ARM:
                stored = estimator[str(season)]
                gap = max(
                    gap,
                    abs(value["margin"] - stored["margin_outcome_variance"]),
                    abs(value["total"] - stored["total_outcome_variance"]),
                    abs(value["pool_games"] - stored["pool_games"]),
                )
            gaps[f"{arm}/{season}"] = float(gap)
            rows.append({"arm": arm, "season": season, **value})
    return {
        "values_compared": len(gaps) * 2,
        "margin_variances": len(gaps),
        "max_abs_gap": max(gaps.values()),
        "gaps": gaps,
        "blend_by_season": {
            str(s): mine[PARENT_ARM][s] for s in sorted(mine[PARENT_ARM])
        },
        "passed": len(gaps) == 12 and max(gaps.values()) <= TOL,
    }


def means_receipt(ctx: Context) -> dict:
    """Parent means equal the pairs, the blend identity holds, components add up."""
    pairs = ctx.pairs.set_index(d.KEYS)
    parent = ctx.parent.set_index(d.KEYS)
    home, away = pairs.blend_f3a_v5_home, pairs.blend_f3a_v5_away
    margin_gap = (parent.mu_margin - (home - away).reindex(parent.index)).abs().max()
    total_gap = (parent.mu_total - (home + away).reindex(parent.index)).abs().max()
    parts = [
        json.loads(c) if isinstance(c, str) else c for c in ctx.parent.mean_components
    ]
    split_gap = max(
        abs(p["f3a_half"] + p["v5_half"] - m)
        for p, m in zip(parts, ctx.parent.mu_margin)
    )
    try:
        identities = d.check_identities(ctx.pairs)
    except ValueError as error:
        identities = {"error": str(error)}
    passed = (
        margin_gap <= TOL
        and total_gap <= TOL
        and split_gap <= TOL
        and "error" not in identities
        and bool(parent.index.isin(pairs.index).all())
    )
    return {
        "max_abs_margin_gap": float(margin_gap),
        "max_abs_total_gap": float(total_gap),
        "max_abs_component_gap": float(split_gap),
        "blend_identities": identities,
        "means_sha256": means_hash(ctx.parent),
        "passed": bool(passed),
    }


def means_hash(parent: pd.DataFrame) -> str:
    """Hash of (key, mu_margin, mu_total) over the sorted parent rows."""
    ordered = parent.sort_values(d.KEYS)
    rows = [
        [
            int(r.season),
            int(r.week),
            int(r.game_id),
            float(r.mu_margin),
            float(r.mu_total),
        ]
        for r in ordered.itertuples(index=False)
    ]
    return sha256(canonical_json(rows))


def verify_parent(env: Environment, root: Path) -> dict:
    commit, storage = env.commit(), env.storage
    ctx = env.load_context(root, storage)
    cutoffs = d._cutoffs_and_inputs(ctx.schedule).rename(
        columns={"cutoff_utc": "cutoff_utc_original"}
    )[["season", "week", "cutoff_utc_original"]]
    receipt = {
        "stages": stage_receipt(ctx),
        "ledger": ledger_receipt(storage, ctx, env.protocol_id()),
        "parent_rows": parent_rows_receipt(ctx, cutoffs),
        "outcomes_hash": outcome_hash_receipt(ctx),
        "outcome_variances": variance_receipt(env, root, ctx),
        "means": means_receipt(ctx),
    }
    receipt["passed"] = all(
        receipt[k]["passed"]
        for k in (
            "ledger",
            "parent_rows",
            "outcomes_hash",
            "outcome_variances",
            "means",
        )
    )
    stage, children = publish_receipts(
        storage, "verify-parent", commit, {"receipt.json": receipt}
    )
    return {**_finish("verify-parent", stage, children), "passed": receipt["passed"]}


# ------------------------------------------------------------------ verify-history
def evidence_receipt(ctx: Context, evidence: pd.DataFrame) -> dict:
    """Evidence-game counts by season, the pools Phase D used and OT facts per season."""
    estimator = json.loads(ctx.parent_child("variance_estimator.json"))["seasons"]
    pools = {}
    for season in SCORED:
        pool = evidence.loc[evidence.season.lt(season)]
        stored = estimator[str(season)]
        pools[str(season)] = {
            "pool_seasons": sorted(map(int, pool.season.unique())),
            "pool_games": len(pool),
            "equals_phase_d": len(pool) == stored["pool_games"]
            and sorted(map(int, pool.season.unique())) == stored["pool_seasons"],
        }
    by_season = {
        str(s): {
            "games": len(part),
            **{
                k: int(v) for k, v in part.ot_status.value_counts().sort_index().items()
            },
        }
        for s, part in evidence.groupby("season")
    }
    return {
        "by_season": by_season,
        "pools": pools,
        "passed": all(p["equals_phase_d"] for p in pools.values()),
    }


def completed_count_receipt(ctx: Context, evidence: pd.DataFrame) -> dict:
    """Uncapped completed-game counts of every evidence row, by two code paths."""
    kicks = d._completed_before(ctx.schedule)
    schedule = ctx.schedule.set_index(["season", "game_id"])
    frame = evidence.join(
        schedule[["kickoff_utc", "home_id", "away_id"]], on=["season", "game_id"]
    )
    mismatches = 0
    for r in frame.itertuples(index=False):
        stamp = np.datetime64(r.kickoff_utc.value, "ns")
        for side, ours in (("home", r.home_completed), ("away", r.away_completed)):
            theirs = int(
                np.searchsorted(
                    kicks[r.season, getattr(r, f"{side}_id")], stamp, side="left"
                )
            )
            mismatches += int(theirs != ours)
    parent = ctx.parent.set_index(d.KEYS)
    headline = evidence.loc[evidence.season.isin(SCORED)].set_index(d.KEYS)
    exported = parent.loc[headline.index]
    against_export = int(
        (
            (exported.home_completed_games != headline.home_completed)
            | (exported.away_completed_games != headline.away_completed)
        ).sum()
    )
    return {
        "evidence_rows": len(evidence),
        "mismatches_vs_phase_d_rule": mismatches,
        "mismatches_vs_parent_export": against_export,
        "min_games": int(evidence.g.min()),
        "max_games": int(evidence.g.max()),
        "passed": mismatches == 0 and against_export == 0,
    }


def outcome_agreement_receipt(
    env: Environment, root: Path, ctx: Context, evidence: pd.DataFrame
) -> dict:
    """Final margins agree across the evidence frame, the V5 files and the OT facts."""
    v5 = pd.concat([env.v5_frame(root, "v5_early"), env.v5_frame(root, "v5_headline")])
    v5 = v5.loc[v5.target.eq("margin")].set_index(["season", "game_id"]).actual
    mine = evidence.set_index(["season", "game_id"])
    gap_v5 = (mine.margin - v5.reindex(mine.index)).abs().max()
    verified = mine.ot_status.ne("quarantined_ot")
    gap_facts = (mine.margin - mine.final_margin).abs()[verified].max()
    return {
        "games": len(mine),
        "max_abs_gap_to_v5_files": float(gap_v5),
        "max_abs_gap_to_overtime_facts": float(gap_facts),
        "ties": int((mine.margin == 0).sum()),
        "passed": bool(
            gap_v5 <= TOL and gap_facts <= TOL and not (mine.margin == 0).any()
        ),
    }


def v5_prequential_receipt(early: pd.DataFrame, headline: pd.DataFrame) -> dict:
    """V5 files are prequential: constant per season, trained only on earlier seasons."""
    seasons, problems = {}, []
    for name, frame in (("early", early), ("headline", headline)):
        for season, part in frame.groupby("season"):
            for target, rows in part.groupby("target"):
                trained = sorted(
                    {
                        int(s)
                        for text in rows.training_seasons.unique()
                        for s in text.split(",")
                    }
                )
                record = {
                    "file": name,
                    "target": target,
                    "training_seasons": trained,
                    "calibration_count": int(rows.calibration_count.iloc[0]),
                    "constant": bool(
                        rows.variance.nunique() == 1
                        and rows.calibration_count.nunique() == 1
                    ),
                    "trained_only_on_earlier_seasons": max(trained) < int(season),
                }
                seasons[f"{season}/{target}"] = record
                if not (
                    record["constant"] and record["trained_only_on_earlier_seasons"]
                ):
                    problems.append(f"{season}/{target}")
    counts = [
        (int(k.split("/")[0]), v["calibration_count"])
        for k, v in seasons.items()
        if k.endswith("/margin")
    ]
    counts.sort()
    monotone = all(a[1] <= b[1] for a, b in zip(counts, counts[1:]))
    return {
        "seasons": seasons,
        "problems": problems,
        "calibration_count_nondecreasing": monotone,
        "passed": not problems and monotone,
    }


# ---- annual coefficient fitting
def poison_outcomes(rows: pd.DataFrame, first_season: int) -> pd.DataFrame:
    """Replace every outcome of `first_season` and later by a distinct value."""
    out = rows.copy()
    late = out.season.ge(first_season)
    out.loc[late, "actual"] = out.loc[late, "actual"] * -1.0 + 1000.0
    return out


def frozen_fitter(rows: pd.DataFrame, season: int, train_seasons: tuple[int, ...]):
    """The frozen F3-A fit and forecast of one fold: (coefficients, forecasts)."""
    fold = d.fit_fold(rows, season, train_seasons)
    forecast = d.forecast_fold(rows, fold)[rows.season.eq(season)]
    return fold.beta, forecast.to_numpy(float)


def svd_refit(rows: pd.DataFrame, season: int, train_seasons) -> np.ndarray:
    """Coefficients of the fold by an SVD solve written from the contract's formula."""
    train = rows.loc[rows.population.eq("fbs_fbs") & rows.season.isin(train_seasons)]
    columns = []
    for measure, unit in d.TERMS_A:
        weight = train[f"w_{measure}_{unit}"].to_numpy(float)
        x = train[f"x_{measure}_{unit}"].to_numpy(float)
        active = weight > 0
        sd = float(np.std(x[active]))
        with np.errstate(invalid="ignore"):
            columns.append(np.where(active, weight * x / sd, 0.0))
    design = np.column_stack(columns)
    target = (train.actual - train.r0).to_numpy(float)
    u, s, vt = np.linalg.svd(design, full_matrices=False)
    return vt.T @ ((u.T @ target) / s)


def annual_leakage(
    rows: pd.DataFrame,
    folds: Mapping[int, tuple[int, ...]],
    fitter: Callable = frozen_fitter,
) -> dict:
    """Poison all outcomes of seasons >= S; fold-S coefficients and forecasts must not move.

    `fitter(rows, season, train_seasons)` returns (coefficients, forecasts of season
    S); the default is the frozen F3-A fit. An independent SVD refit must match the
    clean coefficients to 1e-9.
    """
    results = {}
    for season, train in folds.items():
        beta, forecast = fitter(rows, season, train)
        poisoned = poison_outcomes(rows, season)
        beta_p, forecast_p = fitter(poisoned, season, train)
        svd = svd_refit(rows, season, train)
        gap = float(np.max(np.abs(svd - np.asarray(beta, dtype=float))))
        results[str(season)] = {
            "training_seasons": [int(s) for s in train],
            "poisoned_outcome_rows": int(rows.season.ge(season).sum()),
            "coefficients_unchanged": bool(np.array_equal(beta, beta_p)),
            "forecasts_unchanged": bool(np.array_equal(forecast, forecast_p)),
            "svd_max_abs_difference": gap,
            "svd_matches_1e-9": gap <= TOL,
        }
    results["passed"] = all(
        v["coefficients_unchanged"]
        and v["forecasts_unchanged"]
        and v["svd_matches_1e-9"]
        for k, v in results.items()
        if k != "passed"
    )
    return results


def frozen_2022_receipt(scored_terms: pd.DataFrame, stored: pd.DataFrame) -> dict:
    """The 2022 fold trains on 2018/2019/2021 and equals look 8's stored column bit for bit."""
    forecast, folds = d.refit_frozen(scored_terms)
    keys = ["season", "game_id", "role"]
    mine = scored_terms.assign(refit=forecast).loc[scored_terms.season.eq(2022)]
    theirs = stored.loc[stored.season.eq(2022), [*keys, "a"]]
    both = mine[[*keys, "refit"]].merge(theirs, on=keys, how="outer", validate="1:1")
    complete = not both[["refit", "a"]].isna().any().any()
    bitwise = complete and bool(
        np.array_equal(both.refit.to_numpy(), both.a.to_numpy())
    )
    trained = tuple(folds[2022].train_seasons)
    return {
        "rows": len(both),
        "training_seasons": list(trained),
        "trained_on_2018_2019_2021": trained == tuple(EARLY),
        "bitwise_equal_to_look_8": bitwise,
        "passed": complete and bitwise and trained == tuple(EARLY),
    }


def origin_extension_receipt(
    hist_terms: pd.DataFrame, scored_terms: pd.DataFrame
) -> dict:
    """Adding the 2015-2017 rows changes only the 2018/2019/2021 forecasts."""
    base, _ = d.refit_frozen(scored_terms)
    extra = hist_terms.loc[hist_terms.season.lt(min(EARLY))]
    extended_rows = pd.concat([extra, scored_terms], ignore_index=True)
    extended, _ = d.refit_frozen(extended_rows)
    scored = scored_terms.season.isin(SCORED).to_numpy()
    same_scored = bool(
        np.array_equal(
            base.to_numpy()[scored], extended.to_numpy()[len(extra) :][scored]
        )
    )
    altered = []
    for season, train in d.HISTORY_FOLDS.items():
        fold = d.fit_fold(hist_terms, season, train)
        forecast = d.forecast_fold(hist_terms, fold)[hist_terms.season.eq(season)]
        old = base.reindex(hist_terms.index)[hist_terms.season.eq(season)]
        if not np.array_equal(
            forecast.to_numpy(float), old.to_numpy(float), equal_nan=True
        ):
            altered.append(season)
    return {
        "scored_forecasts_bitwise_equal": same_scored,
        "added_rows_2015_2017": len(extra),
        "seasons_with_new_f3a_forecasts": altered,
        "passed": same_scored and altered == sorted(EARLY),
    }


# ---- weekly feature generation
AVAILABILITY = pd.Timedelta(hours=6)
_KEY_COLUMNS = {"season", "week", "game_id"}


def unavailable_game_ids(games: pd.DataFrame, season: int, week: int) -> set:
    """Games whose result a forecast at (season, week) cannot know.

    Later seasons, and same-season games whose kickoff + 6 h falls after the
    week's cutoff (its earliest kickoff): later weeks and late finishers alike.
    """
    cutoff = games.loc[
        games.season.eq(season) & games.week.eq(week), "kickoff_utc"
    ].min()
    late = games.season.gt(season) | (
        games.season.eq(season) & (games.kickoff_utc + AVAILABILITY > cutoff)
    )
    return set(games.loc[late, "game_id"])


def poison_frames(games: pd.DataFrame, values: pd.DataFrame, game_ids: set):
    """Copies whose points and possession values of `game_ids` are replaced."""
    g, v = games.copy(), values.copy()
    hit = g.game_id.isin(game_ids)
    for column in ("home_points", "away_points"):
        g.loc[hit, column] = g.loc[hit, column] * 2.5 + 11.0
    hit = v.game_id.isin(game_ids)
    for column in v.select_dtypes("number").columns:
        if column not in _KEY_COLUMNS and not column.endswith("_id"):
            v.loc[hit, column] = v.loc[hit, column] * 2.5 + 11.0
    return g, v


def _changed_rows(clean: pd.DataFrame, poisoned: pd.DataFrame, keep) -> tuple[int, int]:
    """(rows compared, rows differing) of two key-indexed outputs on rows `keep(index)`."""
    a, b = clean.sort_index(), poisoned.sort_index()
    if not a.index.equals(b.index) or list(a.columns) != list(b.columns):
        raise ValueError("Generator output keys differ between runs")
    mask = keep(a.index)
    differing = np.zeros(int(mask.sum()), dtype=bool)
    for column in a.columns:
        x, y = a[column][mask], b[column][mask]
        if pd.api.types.is_numeric_dtype(x):
            same = (x.to_numpy(float) == y.to_numpy(float)) | (
                np.isnan(x.to_numpy(float)) & np.isnan(y.to_numpy(float))
            )
        else:
            same = (x == y).to_numpy() | (x.isna() & y.isna()).to_numpy()
        differing |= ~same
    return int(mask.sum()), int(differing.sum())


def weekly_leakage(
    games: pd.DataFrame,
    values: pd.DataFrame,
    generate: Callable,
    targets=SMOKE_WEEKS,
) -> dict:
    """Poison only what a cutoff cannot know; features of the affected weeks must hold.

    `generate(games, values)` returns named outputs, each a frame indexed by key
    columns that include `season` and `week` (R0, weekly `ppp`, F3-A, blend means).
    For each (S, W): poison every game unavailable at week W's cutoff and compare
    all weeks up to and including W of season S and every earlier season. As a
    sensitivity control poison only the games that *are* available and require the
    week-W output to move, so a generator that ignores its inputs cannot pass.
    """
    clean = generate(games, values)
    results = {}
    for season, week in targets:
        cutoff = games.loc[
            games.season.eq(season) & games.week.eq(week), "kickoff_utc"
        ].min()
        blocked = unavailable_game_ids(games, season, week)
        pg, pv = poison_frames(games, values, blocked)
        poisoned = generate(pg, pv)

        def affected(index, season=season, week=week):
            s = index.get_level_values("season")
            w = index.get_level_values("week")
            return np.asarray((s < season) | ((s == season) & (w <= week)))

        def here(index, season=season, week=week):
            s = index.get_level_values("season")
            w = index.get_level_values("week")
            return np.asarray((s == season) & (w == week))

        outputs = {}
        for name in clean:
            compared, changed = _changed_rows(clean[name], poisoned[name], affected)
            outputs[name] = {"rows_compared": compared, "rows_changed": changed}
        available = set(
            games.loc[
                games.season.lt(season)
                | (
                    games.season.eq(season)
                    & (games.kickoff_utc + AVAILABILITY <= cutoff)
                ),
                "game_id",
            ]
        )
        cg, cv = poison_frames(games, values, available)
        control = generate(cg, cv)
        moved = sum(_changed_rows(clean[n], control[n], here)[1] for n in clean)
        complete = not (blocked & available) and (blocked | available) == set(
            games.game_id
        )
        results[f"{season}-week-{week}"] = {
            "season": season,
            "week": week,
            "poisoned_unavailable_games": len(blocked),
            "available_games_left_untouched": len(available),
            "outputs": outputs,
            "unavailable_poison_changes_nothing": all(
                o["rows_changed"] == 0 and o["rows_compared"] > 0
                for o in outputs.values()
            ),
            "available_poison_moves_the_target_week": moved > 0,
            "partition_is_complete": complete,
        }
    results["passed"] = all(
        v["unavailable_poison_changes_nothing"]
        and v["available_poison_moves_the_target_week"]
        and v["partition_is_complete"]
        for k, v in results.items()
        if k != "passed"
    )
    return results


def historical_generator(v5_early: pd.DataFrame) -> Callable:
    """R0 replay, weekly `ppp`, F3-A and blend means of 2015-2021 from games and values."""
    v5 = v5_early.set_index(d.KEYS)[["v5_home", "v5_away"]]

    def generate(games: pd.DataFrame, values: pd.DataFrame) -> dict[str, pd.DataFrame]:
        r0 = d.replay_history_r0(games)
        weekly = f3.weekly_terms(values, games)
        terms = f3.term_rows(d.historical_rows(games, r0), weekly)
        parts = []
        for season, train in d.HISTORY_FOLDS.items():
            fold = d.fit_fold(terms, season, train)
            mask = terms.season.eq(season)
            parts.append(
                terms.loc[mask, [*d.KEYS, "role"]].assign(
                    f3a=d.forecast_fold(terms, fold)[mask]
                )
            )
        f3a = pd.concat(parts).pivot_table(
            index=d.KEYS, columns="role", values="f3a", aggfunc="first"
        )
        blend = pd.DataFrame(
            {
                "blend_margin": (f3a.home - f3a.away + v5.v5_home - v5.v5_away).reindex(
                    f3a.index
                )
                / 2,
                "blend_total": (f3a.home + f3a.away + v5.v5_home + v5.v5_away).reindex(
                    f3a.index
                )
                / 2,
            }
        )
        return {
            "r0": r0.set_index(d.KEYS),
            "ppp": weekly.set_index(["season", "week", "team", "unit"])[
                ["N", "ppp", "ppp_n", "ppp_x", "ppp_w"]
            ],
            "f3a": f3a.rename(columns={"home": "f3a_home", "away": "f3a_away"}),
            "blend": blend,
        }

    return generate


def history_inputs(root: Path, storage):
    """Assembled pinned inputs and the team rows with possession terms (slow: plays)."""
    data = f3.assemble(root, storage)
    replayed = d.replay_history_r0(data.games)
    hist_terms = f3.term_rows(d.historical_rows(data.games, replayed), data.weekly)
    scored_terms = f3.term_rows(data.base, data.weekly)
    return data, replayed, hist_terms, scored_terms


def verify_history(env: Environment, root: Path, *, data_loader=history_inputs) -> dict:
    """Reproduce Phase D's variance and outcome evidence; run both leakage tests."""
    commit, storage = env.commit(), env.storage
    ctx = env.load_context(root, storage)
    evidence = evidence_table(ctx)
    data, replayed, hist_terms, scored_terms = data_loader(root, storage)
    v5_early = env.v5_frame(root, "v5_early")
    v5_headline = env.v5_frame(root, "v5_headline")
    look8 = d._read(root, "look8_rows", ["season", "game_id", "role", "a", "r0"])
    pinned_early = ctx.early[[*d.KEYS, "ridge_home", "ridge_away"]]
    receipt = {
        "evidence_games": evidence_receipt(ctx, evidence),
        "completed_counts": completed_count_receipt(ctx, evidence),
        "outcome_agreement": outcome_agreement_receipt(env, root, ctx, evidence),
        "v5_early_prequential": v5_prequential_receipt(v5_early, v5_headline),
        "r0_replay": d.increment4.check_replay(
            replayed.loc[replayed.season.isin(EARLY)].rename(
                columns={"r0_home": "home", "r0_away": "away"}
            ),
            pinned_early,
        ),
        "ppp_parity": d.ppp_verification(storage, data),
        "cutoff_equivalence": d.cutoff_equivalence(data.games),
        "leakage_annual_coefficient_fitting": {
            "historical_folds": annual_leakage(hist_terms, d.HISTORY_FOLDS),
            "frozen_folds": annual_leakage(
                scored_terms, {s: d.frozen_training_seasons(s) for s in SCORED}
            ),
            "fold_2022_vs_look_8": frozen_2022_receipt(scored_terms, look8),
            "origin_extension": origin_extension_receipt(hist_terms, scored_terms),
        },
        "leakage_weekly_feature_generation": weekly_leakage(
            data.games,
            data.values,
            historical_generator(
                ctx.early.set_index(d.KEYS)[["v5_home", "v5_away"]].reset_index()
            ),
        ),
    }
    annual = receipt["leakage_annual_coefficient_fitting"]
    receipt["leakage_annual_coefficient_fitting"]["passed"] = all(
        v["passed"] for v in annual.values()
    )
    receipt["passed"] = all(
        receipt[k].get("passed") is True
        for k in (
            "evidence_games",
            "completed_counts",
            "outcome_agreement",
            "v5_early_prequential",
            "cutoff_equivalence",
            "leakage_annual_coefficient_fitting",
            "leakage_weekly_feature_generation",
        )
    )
    stage, children = publish_receipts(
        storage, "verify-history", commit, {"receipt.json": receipt}
    )
    return {**_finish("verify-history", stage, children), "passed": receipt["passed"]}


# ------------------------------------------------------------------ freeze-comparators
def v5_receipt(root: Path) -> dict:
    """V5 files, hashes, stored sigma and stored-score parity; Historical V5 stand-in rule."""

    def sigma_by_season(frame: pd.DataFrame) -> dict[str, float]:
        margin = frame.loc[frame.target.eq("margin")]
        return {
            str(s): float(np.sqrt(v))
            for s, v in margin.groupby("season").variance.first().items()
        }

    def parity(frame: pd.DataFrame) -> float:
        sigma = np.sqrt(frame.variance.to_numpy(float))
        mine = scoring.gaussian_crps(
            frame.prediction.to_numpy(float), sigma, frame.actual.to_numpy(float)
        )
        return float(np.max(np.abs(mine - frame.gaussian_crps.to_numpy(float))))

    out = {}
    for kind, pins in (
        ("operational_v5", V5_FILES),
        (
            "historical_v5",
            {
                "early": PINS["v5_historical_early"],
                "headline": PINS["v5_historical_headline"],
            },
        ),
    ):
        frames = {
            k: pd.read_parquet(_verified_file(root, pin)) for k, pin in pins.items()
        }
        sigma = sigma_by_season(frames["headline"])
        reproduces = {
            int(s): round(v, 2) for s, v in sigma.items()
        } == DOCUMENTED_V5_SIGMA
        gap = max(parity(f) for f in frames.values())
        out[kind] = {
            "files": {k: dict(pin) for k, pin in pins.items()},
            "stored_sigma_by_season": sigma,
            "reproduces_documented_sigma": reproduces,
            "stored_score_parity_max_abs": gap,
            "stored_score_parity_ok": gap <= TOL,
            "rows": {k: len(f) for k, f in frames.items()},
        }
    operational, historical = out["operational_v5"], out["historical_v5"]
    operational["pinned"] = bool(
        operational["reproduces_documented_sigma"]
        and operational["stored_score_parity_ok"]
    )
    historical["pinned_as_stand_in"] = bool(
        historical["reproduces_documented_sigma"]
        and historical["stored_score_parity_ok"]
    )
    historical["stand_in_reason"] = (
        "reproduces the documented 2022-2025 sigma"
        if historical["pinned_as_stand_in"]
        else "stored sigma differs from the documented 18.12, 18.04, 17.93, 17.90"
    )
    runs = root / "output" / RUNS
    common = sorted(p.name for p in runs.glob("*v5*common*")) if runs.is_dir() else []
    out["v5_common"] = {
        "available": bool(common),
        "blocking": False,
        "reason": "no persisted artifact in the local lab" if not common else "found",
        "artifacts": common,
    }
    return out


def overtime_receipt(root: Path, ctx: Context, evidence: pd.DataFrame) -> dict:
    """Quarantined OT excluded from fitting; verified-OT counts per fold; D's block rule."""
    quarantine = json.loads(
        _verified_file(root, PINS["overtime_quarantine"]).read_text()
    )
    folds = {}
    for season in SCORED:
        earlier = evidence.loc[evidence.season.lt(season)]
        labels, keep = pl.regulation_labels(earlier.margin, earlier.ot_status)
        mags, _ = pl.ot_magnitude_distribution(earlier.margin, earlier.ot_status)
        clean_mags, _ = pl.ot_magnitude_distribution(
            earlier.margin[keep], earlier.ot_status[keep]
        )
        verified = int(earlier.ot_status.eq("verified_ot").sum())
        folds[str(season)] = {
            "training_games": len(earlier),
            "verified_ot": verified,
            "quarantined_excluded": int((~keep).sum()),
            "regulation_labels": len(labels),
            "ot_magnitude_sample_excludes_quarantined": bool(
                np.array_equal(mags, clean_mags)
            ),
            "verified_ot_sample_present": verified > 0,
        }
    stripped = evidence.ot_status.where(
        evidence.ot_status.ne("verified_ot"), "regulation"
    )
    try:
        pl.ot_magnitude_distribution(evidence.margin, stripped)
        blocks = False
    except pl.MissingOvertimeSampleError:
        blocks = True
    return {
        "fact_table": OVERTIME_IDENTITY,
        "fact_table_sha256": PINS["overtime_facts"]["sha256"],
        "games": len(ctx.facts),
        "quarantined_games": int(ctx.facts.status.eq("quarantined").sum()),
        "quarantine_games_listed": quarantine["games"]
        if isinstance(quarantine["games"], int)
        else len(quarantine["games"]),
        "folds": folds,
        "no_verified_ot_sample_blocks_d": blocks,
        "passed": blocks
        and all(
            f["verified_ot_sample_present"]
            and f["ot_magnitude_sample_excludes_quarantined"]
            for f in folds.values()
        ),
    }


def classification_receipt(root: Path) -> dict:
    quarantine = json.loads(
        _verified_file(root, PINS["classification_quarantine"]).read_text()
    )
    reasons = {
        s: v["quarantine_reasons"] for s, v in quarantine["counts_by_season"].items()
    }
    empty = all(not r for r in reasons.values())
    return {
        "quarantine_reasons_by_season": reasons,
        "quarantine_empty": empty,
        "passed": empty,
    }


def fcs_receipt(ctx: Context) -> dict:
    fcs = ctx.parent.loc[ctx.parent.population.eq("fbs_fcs")]
    suppressed = bool(
        len(fcs)
        and fcs.fcs_suppressed_reason.eq(d.FCS_REASON).all()
        and fcs.fcs_mean_term.isna().all()
        and fcs.fcs_mean_term_applied.eq(0).all()
    )
    return {
        "fcs_rows": len(fcs),
        "suppression_reason": d.FCS_REASON,
        "all_fcs_rows_suppressed_with_reason": suppressed,
        "fcs_mean_term_manufactured": False,
        "fcs_probability_rows": 0,
        "exported_fcs_variance_feeds_a_probability": False,
        "fbs_vs_fcs_evaluation": "point-forecast MAE only; no probability or distribution score",
        "passed": suppressed and len(fcs) == d.POPULATIONS["fbs_fcs"],
    }


def preservation_receipt(
    ctx: Context, evidence: pd.DataFrame, *, sample_every: int = 10
) -> dict:
    """Point forecasts survive every arm construction (A/B bitwise, D within 1e-8)."""
    pairs = ctx.pairs
    derived = pairs.assign(
        mu_margin=pairs.blend_f3a_v5_home - pairs.blend_f3a_v5_away,
        mu_total=pairs.blend_f3a_v5_home + pairs.blend_f3a_v5_away,
    )
    folds = {}
    for season in SCORED:
        models = fit_fold_models(evidence.loc[evidence.season.lt(season)], season)
        rows = season_rows(ctx, season)
        built = construct_arms(models, rows.iloc[::sample_every], strict=False)
        sample = rows.iloc[::sample_every]
        structure = {
            name: pmf_structure(pmfs, sample.mu.to_numpy(float))
            for name, pmfs in built.pmfs.items()
            if name.startswith("D")
        }
        folds[str(season)] = {
            "rows": len(rows),
            "sampled_rows": len(sample),
            "a_location_bitwise_equal": bool(
                np.array_equal(built.gaussians["A"][0], sample.mu_margin.to_numpy())
            ),
            "b_location_bitwise_equal": bool(
                np.array_equal(built.gaussians["B"][0], sample.mu_margin.to_numpy())
            ),
            "d_pmf": structure,
            "failures": built.failures,
            "d_mean_within_1e-8": bool(
                structure.get("D")
                and structure["D"]["max_abs_mean_gap"] <= PMF_TOL
                and structure["D"]["max_tie_mass"] == 0.0
            ),
        }
    parent_hash, source_hash = means_hash(ctx.parent), means_hash(derived)
    return {
        "folds": folds,
        "parent_means_sha256": parent_hash,
        "pairs_derived_means_sha256": source_hash,
        "hash_equal_to_parent_export": parent_hash == source_hash,
        "passed": parent_hash == source_hash
        and all(
            f["a_location_bitwise_equal"]
            and f["b_location_bitwise_equal"]
            and f["d_mean_within_1e-8"]
            and not f["failures"]
            for f in folds.values()
        ),
    }


def freeze_comparators(env: Environment, root: Path, *, sample_every: int = 10) -> dict:
    commit, storage = env.commit(), env.storage
    ctx = env.load_context(root, storage)
    evidence = evidence_table(ctx)
    comparators = v5_receipt(root)
    receipt = {
        "comparators": comparators,
        "overtime": overtime_receipt(root, ctx, evidence),
        "classification": classification_receipt(root),
        "fcs": fcs_receipt(ctx),
        "point_forecast_preservation": preservation_receipt(
            ctx, evidence, sample_every=sample_every
        ),
    }
    receipt["passed"] = comparators["operational_v5"]["pinned"] is True and all(
        receipt[k]["passed"]
        for k in ("overtime", "classification", "fcs", "point_forecast_preservation")
    )
    stage, children = publish_receipts(
        storage, "freeze-comparators", commit, {"receipt.json": receipt}
    )
    return {
        **_finish("freeze-comparators", stage, children),
        "passed": receipt["passed"],
    }


# ------------------------------------------------------------------ convention-offset, power
def convention_offset() -> dict:
    """Outcome-free offset between analytic and integer-support CRPS on a fixed grid."""
    study = pl.convention_offset_study()
    return {"study": study, "passed": True}


EFFECT_SCENARIOS = {
    # (effect, SE) per statistic; V5 gains rest on the projected 0.19, increments vary.
    "no_shape_value": 0.0,
    "modest_shape_value": 0.010,
    "clear_shape_value": 0.030,
}
V5_GAIN, V5_SE, INCREMENT_SE = 0.19, 0.037, 0.006


def advancement_scenarios() -> dict:
    scenarios = {}
    for name, increment in EFFECT_SCENARIOS.items():
        scenarios[name] = {
            "B>V5": (V5_GAIN + increment, V5_SE),
            "B>A": (increment, INCREMENT_SE),
            "B>B_perm": (increment, INCREMENT_SE),
            "D>V5": (V5_GAIN + increment, V5_SE),
            "D>A_unitbin": (increment, INCREMENT_SE),
            "D>B_unitbin": (increment, INCREMENT_SE),
            "D>D_plc": (increment, INCREMENT_SE),
        }
    return scenarios


def power_inputs(env: Environment, root: Path | None = None) -> dict:
    """Phase D receipt inputs for the projections; absent inputs are recorded as missing."""
    storage = env.storage
    missing, out = [], {}
    try:
        _, scoring_payload = benchmarks.load_stage(
            storage,
            PHASE_D_STAGES["scoring"]["key"],
            PHASE_D_STAGES["scoring"]["sha256"],
        )
        metrics = json.loads(
            benchmarks.stage_child(storage, scoring_payload, "metrics.json")
        )
        out["blend_vs_v5_margin_mae_block_se"] = metrics["comparisons"][PARENT_ARM][
            d.FALLBACK
        ]["margin"]["season_week_block_se"]
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as error:
        missing.append(f"margin_mae_block_se: {type(error).__name__}")
    try:
        if root is None:
            raise ValueError("no lab root")
        ctx = env.load_context(root, storage)
        tables = independent_variances(env, root, ctx)
        out["blend_margin_variance"] = {
            str(s): v["margin"] for s, v in tables[PARENT_ARM].items()
        }
        out["v5_margin_residual_variance"] = {
            str(s): v["margin"] for s, v in tables["v5"].items()
        }
        v5_file = env.v5_frame(root, "v5_headline")
        v5_file = v5_file.loc[v5_file.target.eq("margin")]
        out["v5_stored_margin_variance"] = {
            str(s): float(v)
            for s, v in v5_file.groupby("season").variance.first().items()
        }
    except (FileNotFoundError, KeyError, ValueError, StopIteration) as error:
        missing.append(f"variance_inputs: {type(error).__name__}")
    out["missing"] = missing
    return out


def power_receipt(env: Environment | None = None, root: Path | None = None) -> dict:
    """Power table, projected SE proxies, expected-gain sensitivity and the bounded simulation."""
    inputs = power_inputs(env, root) if env is not None else {"missing": ["no storage"]}
    receipt: dict = {
        "single_comparison_table": pl.power_table(),
        "floor": pl.FLOOR_CRPS,
        "floor_log_loss": pl.FLOOR_LOGLOSS,
        "pilot_projection": {
            "rule": "SE x sqrt(2264 / 2998)",
            "factor": float(np.sqrt(2264 / 2998)),
            "projected_se_of_0.037_pilot": pl.project_pilot_se(0.037),
        },
        "inputs": {k: v for k, v in inputs.items() if k != "missing"},
        "missing_inputs": inputs["missing"],
    }
    if "blend_vs_v5_margin_mae_block_se" in inputs:
        receipt["blend_vs_v5_proxy_ses"] = pl.blend_vs_v5_proxy_ses(
            inputs["blend_vs_v5_margin_mae_block_se"]
        )
    if "blend_margin_variance" in inputs:
        sensitivity = {}
        for season, variance in inputs["blend_margin_variance"].items():
            sigma_a = float(np.sqrt(variance))
            sensitivity[season] = pl.expected_crps_gain_sensitivity(
                rmse_v5=float(np.sqrt(inputs["v5_margin_residual_variance"][season])),
                sigma_v5=float(np.sqrt(inputs["v5_stored_margin_variance"][season])),
                rmse_a=sigma_a,
                sigma_a=sigma_a,
            )
        receipt["expected_crps_gain_sensitivity"] = {
            "by_season": sensitivity,
            "assumptions": "A: error RMSE and sigma are the earlier-season outcome "
            "variance; V5: error RMSE is its earlier-season FBS-vs-FBS residual "
            "variance and sigma its stored variance; Gaussian, t8 and t5 error "
            "shapes; forecasts Gaussian; MAE and sigma alone do not identify the gain",
        }
    else:
        receipt["expected_crps_gain_sensitivity"] = {"inputs": "missing"}
    simulation = pl.advancement_simulation(advancement_scenarios())
    receipt["advancement_simulation"] = {
        "scenarios": {
            name: {stat: {"effect": e, "se": s} for stat, (e, s) in stats.items()}
            for name, stats in advancement_scenarios().items()
        },
        "draws": 20_000,
        "seed": pl.SEED,
        "cells": simulation,
        "psd_adjusted_cells": sum(1 for c in simulation if c["psd_adjusted"]),
        "statement": "Joint power is unknown. This is a sensitivity analysis on "
        "assumed effects, standard errors and correlations, not a power measurement; "
        "cells flagged psd_adjusted use the nearest feasible correlation matrix.",
    }
    receipt["null_fwer_comparison"] = null_fwer_report()
    receipt["joint_power"] = "unknown"
    receipt["passed"] = True
    return receipt


def publish_synthetic(env: Environment, name: str, receipt: dict) -> dict:
    stage, children = publish_receipts(
        env.storage, name, env.commit(), {"receipt.json": receipt}, guard=False
    )
    return {**_finish(name, stage, children), "passed": receipt["passed"]}


# ------------------------------------------------------------------ preflight
def stage_pins(storage, commit: str) -> dict[str, dict | None]:
    """The commit's receipt stages, pinned by SHA; `None` when a stage was not published."""
    pins: dict[str, dict | None] = {}
    for name in REQUIRED_STAGES:
        try:
            ref, _ = storage.stage_at(stage_key(name, commit))
            pins[name] = {"key": ref.key, "sha256": ref.sha256}
        except FileNotFoundError:
            pins[name] = None
    return pins


def fold_receipt(models: FoldModels, rows: pd.DataFrame) -> tuple[dict, np.ndarray]:
    """One fold's fitted parameters and forecast construction checks; structure only."""
    built = construct_arms(models, rows, strict=False)
    mu = rows.mu.to_numpy(float)
    sigma_b = built.gaussians["B"][1]
    record = {
        "models": models.record(),
        "forecast_rows": len(rows),
        "scale_cv": pl.scale_cv(sigma_b),
        "scale_control_discriminating": pl.scale_control_discriminating(sigma_b),
        "scale_control_status": pl.scale_control_status(sigma_b),
        "scale_a": float(rows.sigma_a.iloc[0]),
        "scale_a_constant": bool(rows.sigma_a.nunique() == 1),
        "scale_b_range": [float(sigma_b.min()), float(sigma_b.max())],
        "gaussians_finite_positive": {
            arm: bool(np.isfinite(s).all() and (s > 0).all())
            for arm, (_, s) in built.gaussians.items()
        },
        "pmf": {name: pmf_structure(p, mu) for name, p in built.pmfs.items()},
        "failures": built.failures,
    }
    return record, sigma_b


def fold_receipts(ctx: Context, evidence: pd.DataFrame) -> dict:
    """Fit every fold from earlier seasons and construct its forecasts; structure only."""
    folds, pooled = {}, []
    for season in SCORED:
        models = fit_fold_models(evidence.loc[evidence.season.lt(season)], season)
        folds[str(season)], sigma_b = fold_receipt(models, season_rows(ctx, season))
        pooled.append(sigma_b)
    pool = np.concatenate(pooled)
    return {
        "folds": folds,
        "pooled_scale_cv": pl.scale_cv(pool),
        "pooled_scale_control_discriminating": pl.scale_control_discriminating(pool),
        "tau": pl.TAU,
    }


def _pmf_ok(fold: dict, rows: int) -> bool:
    structure = fold["pmf"]
    needed = {"A_unitbin", "B_unitbin", "D", "D_plc", "D_noKey", "D_perm"}
    if not needed <= set(structure) or fold["failures"]:
        return False
    return all(
        s["built"] == rows
        and s["max_abs_mass_gap"] <= PMF_TOL
        and (
            not name.startswith("D")
            or (s["max_abs_mean_gap"] <= PMF_TOL and s["max_tie_mass"] == 0.0)
        )
        for name, s in structure.items()
    )


def readiness_gate(
    *,
    pins: Mapping[str, dict | None],
    receipts: Mapping[str, dict | None],
    folds: dict,
    parent_clean: bool,
    fcs: dict,
    stale: list[str],
) -> dict:
    """What ran (`executed`) and what passed (`passed`), gate by gate."""
    entries = {}
    for name in REQUIRED_STAGES:
        receipt = receipts.get(name)
        entries[f"stage_{name.replace('-', '_')}"] = d._entry(
            receipt is not None,
            None if receipt is None else receipt.get("passed") is True,
            pins.get(name),
        )
    comparator = (receipts.get("freeze-comparators") or {}).get("comparators", {})
    entries["comparator_pinned"] = d._entry(
        "operational_v5" in comparator,
        None
        if "operational_v5" not in comparator
        else comparator["operational_v5"].get("pinned") is True,
        "Operational V5 files, hashes, stored sigma and score parity",
    )
    entries["stages_pinned"] = d._entry(
        True,
        all(pins.get(n) for n in REQUIRED_STAGES),
        {n: bool(pins.get(n)) for n in REQUIRED_STAGES},
    )
    entries["modules_current"] = d._entry(True, not stale, stale)
    fits = folds["folds"]
    entries["fold_fits"] = d._entry(
        True,
        all(not f["models"]["blocked"] for f in fits.values()),
        {s: f["models"]["blocked"] for s, f in fits.items()},
    )
    entries["overtime_sample_per_fold"] = d._entry(
        True,
        all(
            f["models"]["ot_training_counts"].get("verified_ot", 0) > 0
            and set(f["models"]["d_models"]) == set(D_VARIANTS)
            for f in fits.values()
        ),
        {s: f["models"]["ot_training_counts"] for s, f in fits.items()},
    )
    entries["pmf_construction"] = d._entry(
        True,
        all(_pmf_ok(f, f["forecast_rows"]) for f in fits.values()),
        {s: sorted(f["failures"]) for s, f in fits.items()},
    )
    entries["scale_control_evaluated"] = d._entry(
        True,
        all(np.isfinite(f["scale_cv"]) for f in fits.values()),
        {
            "per_fold_cv": {s: f["scale_cv"] for s, f in fits.items()},
            "per_fold_discriminating": {
                s: f["scale_control_discriminating"] for s, f in fits.items()
            },
            "pooled_cv": folds["pooled_scale_cv"],
            "pooled_discriminating": folds["pooled_scale_control_discriminating"],
        },
    )
    entries["fcs_suppressed"] = d._entry(True, fcs["passed"], fcs["suppression_reason"])
    entries["parent_rows_carry_no_outcomes"] = d._entry(True, parent_clean, None)
    failures = sorted(
        name
        for name, e in entries.items()
        if not (e["executed"] is True and e["passed"] is True)
    )
    return {"entries": entries, "ready": not failures, "failures": failures}


def preflight(env: Environment, root: Path) -> dict:
    """Non-scoring, deterministic: fits and constructions from earlier seasons only."""
    commit, storage = env.commit(), env.storage
    inputs = env.input_pins(root)
    ctx = env.load_context(root, storage)
    evidence = evidence_table(ctx)
    pins = stage_pins(storage, commit)
    receipts = {
        name: d._child_json(storage, storage.stage_at(pin["key"])[1], "receipt.json")
        if pin
        else None
        for name, pin in pins.items()
    }
    disk = _module_sha256()
    stale = []
    for name, pin in pins.items():
        if pin:
            meta = storage.stage_at(pin["key"])[1]["metadata"]
            stale += d._stale_modules(name, meta.get("module_sha256", {}), disk)
    try:
        assert_no_outcome_columns(ctx.parent)
        parent_clean = True
    except ValueError:
        parent_clean = False
    folds = fold_receipts(ctx, evidence)
    fcs = fcs_receipt(ctx)
    gate = readiness_gate(
        pins=pins,
        receipts=receipts,
        folds=folds,
        parent_clean=parent_clean,
        fcs=fcs,
        stale=stale,
    )
    phase_d = {n: dict(p) for n, p in PHASE_D_STAGES.items()}
    stage, children = publish_receipts(
        storage,
        "preflight",
        commit,
        {
            "fold_fits.json": folds,
            "fcs.json": fcs,
            "stage_pins.json": {"phase_e": pins, "phase_d": phase_d},
            "input_hashes.json": {"inputs": inputs, "modules": disk},
            "readiness_gate.json": gate,
        },
        {
            "stages": pins,
            "phase_d_stages": phase_d,
            "input_sha256": inputs,
        },
    )
    return {
        **_finish("preflight", stage, children),
        "ready": gate["ready"],
        "failures": gate["failures"],
        "scale_control_discriminating": {
            s: f["scale_control_discriminating"] for s, f in folds["folds"].items()
        },
    }


# ------------------------------------------------------------------ gate verification
def verify_receipts(env: Environment, preflight_payload: dict) -> dict[str, dict]:
    """Refuse unless the preflight, its pinned stages and every module hash are current.

    `passed` must be True for every gate, never merely executed. Returns each
    pinned stage's receipt.
    """
    storage = env.storage
    meta = preflight_payload["metadata"]
    gate = d._child_json(storage, preflight_payload, "readiness_gate.json")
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
    pins = meta.get("stages", {})
    if unpinned := [n for n in REQUIRED_STAGES if not pins.get(n)]:
        raise ValueError(f"Unpinned stages: {unpinned}")
    if meta.get("phase_d_stages") != PHASE_D_STAGES:
        raise ValueError("Unpinned stages: the Phase D stage pins differ")
    disk = _module_sha256()
    stale = d._stale_modules("preflight", meta["module_sha256"], disk)
    receipts = {}
    for name in REQUIRED_STAGES:
        _, payload = benchmarks.load_stage(
            storage, pins[name]["key"], pins[name]["sha256"]
        )
        receipt = d._child_json(storage, payload, "receipt.json")
        if not receipt or receipt.get("passed") is not True:
            raise ValueError(f"Stage {name} did not pass")
        stale += d._stale_modules(
            name, payload["metadata"].get("module_sha256", {}), disk
        )
        receipts[name] = receipt
    operational = (
        receipts["freeze-comparators"].get("comparators", {}).get("operational_v5", {})
    )
    if operational.get("pinned") is not True:
        raise ValueError("Missing comparator: Operational V5 is not pinned")
    stale += [
        f"HEAD: {path}"
        for path, digest in disk.items()
        if sha256(env.git_show(f"HEAD:{path}")) != digest
    ]
    if stale:
        raise ValueError(f"Stale dependencies: {stale}")
    return receipts


# ------------------------------------------------------------------ declaration
def build_config(stage: dict[str, str], meta: dict) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "family": FAMILY,
        "expected_look": EXPECTED_LOOK,
        "preflight_stage": stage,
        "stages": meta["stages"],
        "phase_d_stages": meta["phase_d_stages"],
        "modules": meta["module_sha256"],
        "inputs": meta["input_sha256"],
        "seeds": SEEDS,
        "arms": ["v5", "A", "B", "D", "E", "R", "B_perm", "D_perm", "D_plc", "D_noKey"],
        "conventions": {
            "gaussian_vs_gaussian": "analytic continuous CRPS",
            "d_vs_v5": "integer-support CRPS against V5 analytic CRPS (registered)",
            "d_vs_unit_bin": "common integer-support CRPS",
            "intervals": "equal-tail 5th/95th percentiles",
        },
        "gates": {
            "crps_floor": pl.FLOOR_CRPS,
            "log_loss_floor": pl.FLOOR_LOGLOSS,
            "slope": [0.85, 1.15],
            "coverage": [0.87, 0.93],
            "tau": pl.TAU,
            "holm_alpha": pl.HOLM_ALPHA,
            "max_finalists": pl.MAX_FINALISTS,
            "season_limit": d.SEASON_LIMIT,
            "early_max_week": d.EARLY_WEEK,
        },
        "parent": PHASE_D_STAGES["parent"],
        "parent_adoption_status": PARENT_ADOPTION_STATUS,
    }


def declare(
    env: Environment, preflight_key: str | None = None, *, authorized: bool = False
) -> dict:
    """Write the config from a ready preflight stage; registers and computes nothing."""
    if not authorized:
        raise PermissionError("declare needs --authorized: the owner has not approved")
    if preflight_key is None:
        preflight_key = stage_key("preflight", env.commit())
    ref, payload = benchmarks.load_stage(env.storage, preflight_key)
    verify_receipts(env, payload)  # before anything is written
    config = build_config({"key": ref.key, "sha256": ref.sha256}, payload["metadata"])
    env.config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def load_config(env: Environment) -> dict:
    if not env.config_path.exists():
        raise RuntimeError(
            f"Missing {env.config_path}: the declaration has not been written"
        )
    return json.loads(env.config_path.read_text())


def check_declaration(
    env: Environment, root: Path, config: dict, preflight_payload: dict
) -> dict:
    """Config, committed copy, receipts, stages, disk, HEAD and inputs all agree."""
    committed = env.git_show(f"HEAD:{CONFIG_IN_REPO}")
    if committed != env.config_path.read_bytes():
        raise ValueError("CONFIG is not committed at HEAD")
    if config != build_config(config["preflight_stage"], preflight_payload["metadata"]):
        raise ValueError("CONFIG differs from the preflight stage or the constants")
    receipts = verify_receipts(env, preflight_payload)
    disk = _module_sha256()
    if set(config["modules"]) != set(disk):
        raise ValueError("CONFIG modules differ from the runner's import graph")
    for path in disk:
        head = sha256(env.git_show(f"HEAD:{path}"))
        if not disk[path] == config["modules"][path] == head:
            raise ValueError(f"Module SHA mismatch for {path}")
    if config["inputs"] != env.input_pins(root):
        raise ValueError("CONFIG inputs differ from the pinned inputs")
    return receipts


# ------------------------------------------------------------------ scoring
@dataclass
class ArmScores:
    """Per-game scores of one arm on the scored rows."""

    crps: np.ndarray
    win_prob: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    mass: dict[str, np.ndarray] | None = None  # PMF arms: key-margin mass per game


MASS_KEYS = ("plus_3", "minus_3", "plus_7", "minus_7", "within_3")


def gaussian_scores(mu, sigma, y) -> ArmScores:
    """Analytic continuous CRPS, P(M > 0) and the equal-tail 90% interval."""
    mu, sigma, y = (np.asarray(a, dtype=float) for a in (mu, sigma, y))
    lower, upper = pl.gaussian_interval(mu, sigma)
    return ArmScores(
        scoring.gaussian_crps(mu, sigma, y),
        pl.gaussian_home_win_probability(mu, sigma),
        np.asarray(lower, dtype=float),
        np.asarray(upper, dtype=float),
    )


def _key_mass(pmf: pl.MarginPmf) -> dict[str, float]:
    """Mass at the signed +-3 and +-7 margins and within three points."""
    support, probs = np.asarray(pmf.support), np.asarray(pmf.probs)
    return {
        "plus_3": float(probs[support == 3].sum()),
        "minus_3": float(probs[support == -3].sum()),
        "plus_7": float(probs[support == 7].sum()),
        "minus_7": float(probs[support == -7].sum()),
        "within_3": float(probs[np.abs(support) <= 3].sum()),
    }


def pmf_scores(pmfs: list[pl.MarginPmf], y) -> ArmScores:
    """Integer-support CRPS, P(M > 0) and the equal-tail 90% interval of PMFs."""
    y = np.asarray(y, dtype=float)
    bounds = np.array([p.interval() for p in pmfs], dtype=float)
    masses = [_key_mass(p) for p in pmfs]
    return ArmScores(
        np.array([pl.crps_integer_support(p, int(v)) for p, v in zip(pmfs, y)]),
        np.array([p.home_win_probability() for p in pmfs]),
        bounds[:, 0],
        bounds[:, 1],
        {k: np.array([m[k] for m in masses]) for k in MASS_KEYS},
    )


def mae_gates(table: pd.DataFrame) -> dict:
    """Margin and total MAE non-regression against V5: overall, by season, weeks <= 4."""
    out = {}
    for target, mine, theirs, actual in (
        ("margin", "mu", "v5_mu", "y"),
        ("total", "mu_total", "v5_total", "y_total"),
    ):
        ours = (table[actual] - table[mine]).abs()
        base = (table[actual] - table[theirs]).abs()
        worse = ours - base
        seasons = worse.groupby(table.season).mean()
        early = worse[table.week.le(d.EARLY_WEEK)].mean()
        overall = worse.mean()
        out[target] = {
            "worse_overall": float(overall),
            "worse_by_season": {str(s): float(v) for s, v in seasons.items()},
            "worse_weeks_le_4": float(early),
            "ok": bool(
                overall <= TOL
                and (seasons <= d.SEASON_LIMIT + TOL).all()
                and early <= TOL
            ),
        }
    return out


COMPARISONS = {
    # name: (simpler arm, complex arm); a gain is simpler CRPS minus complex CRPS.
    "A>V5": ("V5", "A"),
    "B>V5": ("V5", "B"),
    "D>V5": ("V5", "D"),
    "B_perm>V5": ("V5", "B_perm"),
    "D_perm>V5": ("V5", "D_perm"),
    "B>A": ("A", "B"),
    "B>B_perm": ("B_perm", "B"),
    "D>A_unitbin": ("A_unitbin", "D"),
    "D>B_unitbin": ("B_unitbin", "D"),
    "D>D_plc": ("D_plc", "D"),
    "D>D_noKey": ("D_noKey", "D"),
    "D_noKey>B_unitbin": ("B_unitbin", "D_noKey"),
    "D>D_perm": ("D_perm", "D"),
    "A_unitbin>V5_unitbin": ("V5_unitbin", "A_unitbin"),
    "B_unitbin>V5_unitbin": ("V5_unitbin", "B_unitbin"),
    "D>V5_unitbin": ("V5_unitbin", "D"),
    "B_unitbin>A_unitbin": ("A_unitbin", "B_unitbin"),
}
METRICS = ("crps", "log_loss", "brier")
TARGET_GAMES = 2998  # the contract's FBS-vs-FBS scored games
REPORT_ARMS = ("V5", "A", "B", "D")
STAGES = {"0-2": (0, 2), "3": (3, 3), "4+": (4, 10_000)}
D_PERM_STATUS = {
    "constant": "not applicable: the scale is constant (cv = 0), so the permuted "
    "scale is identical to the original and D_perm equals D",
    "non_discriminating": "non-discriminating control: cv is below tau, so the "
    "permuted forecast differs from D but the control cannot be told apart from "
    "D; never enters D's advancement",
    "discriminating": "run and reported; never enters D's advancement",
}


def scale_control_report(sigma_b: Mapping[str, np.ndarray]) -> dict[str, str]:
    """`pl.scale_control_status` of the pooled scale and of every season's scale."""
    pooled = np.concatenate([np.asarray(s, dtype=float) for s in sigma_b.values()])
    return {
        "pooled": pl.scale_control_status(pooled),
        **{str(k): pl.scale_control_status(v) for k, v in sigma_b.items()},
    }


# ------------------------------------------------------------------ integrity
SCORING_CONVERGENCE_TOL = pl.CONVERGENCE_TOL  # the in-forecast tolerance, reused
CLAIM_DEPENDENCIES = {
    # Every claim also depends on the shared inputs below.
    "A": ("V5", "A"),
    "B": ("V5", "B", "A", "B_perm"),
    "D": ("V5", "D", "A_unitbin", "B_unitbin", "D_plc"),
}
SHARED_INPUTS = ("V5", "outcomes")
CONVERGENCE_ARMS = (
    "A_unitbin",
    "B_unitbin",
    "V5_unitbin",
    "D",
    "D_plc",
    "D_noKey",
    "D_perm",
)


def invalidated_claims(failed) -> dict[str, list[str]]:
    """Claims with a failed required arm or shared input, and the failures behind each."""
    failed = set(failed)
    out = {}
    for claim, dependencies in CLAIM_DEPENDENCIES.items():
        hit = sorted(failed & {*dependencies, *SHARED_INPUTS})
        if hit:
            out[claim] = hit
    return out


def scoring_time_convergence(
    builders: Mapping[str, list[Callable[[int], pl.MarginPmf]]],
    frozen: Mapping[str, list[pl.MarginPmf]],
    y,
) -> tuple[dict, dict[str, str]]:
    """Check every frozen PMF against a wider support at its observed outcome.

    Returns per-arm summaries and `{arm: reason}` for each arm with an
    `integrity_failure`. A forecast is never rebuilt: the wider support only
    measures how much the frozen forecast's score would have moved.
    """
    summaries, failures = {}, {}
    for arm, pmfs in frozen.items():
        if arm not in builders:
            continue
        differences, tails, outside, errors = [], [], 0, []
        for build, pmf, outcome in zip(builders[arm], pmfs, y, strict=True):
            try:
                check = pl.scoring_convergence(build, pmf, int(outcome))
            except (pl.DistributionError, ValueError) as error:
                errors.append(f"{type(error).__name__}: {error}")
                continue
            differences.append(check["abs_crps_difference"])
            tails.append(check["tail_mass_outside_frozen_support"])
            outside += int(check["y_outside_frozen_support"])
        exceeded = sum(v > SCORING_CONVERGENCE_TOL for v in differences)
        summaries[arm] = {
            "games": len(pmfs),
            "max_abs_crps_difference": float(max(differences, default=0.0)),
            "max_tail_mass_outside_frozen_support": float(max(tails, default=0.0)),
            "games_over_tolerance": int(exceeded),
            "games_with_errors": len(errors),
            "outcomes_outside_frozen_support": outside,
        }
        if errors:
            failures[arm] = f"scoring_convergence_error: {errors[0]}"
        elif exceeded:
            failures[arm] = (
                f"scoring_convergence: {exceeded} of {len(pmfs)} games moved by more "
                f"than {SCORING_CONVERGENCE_TOL}"
            )
    return summaries, failures


def _finite(scores: ArmScores) -> bool:
    return all(
        np.isfinite(a).all()
        for a in (scores.crps, scores.win_prob, scores.lower, scores.upper)
    )


# ------------------------------------------------------------------ evaluation
def _paired(diff, table, blocks, index) -> dict:
    """SD, game and block SEs, intervals, observed and projected MDE, p-value."""
    summary = d._summary(diff, table, blocks, index)
    replicates = scoring.block_bootstrap(diff, blocks, index)["replicates"]
    diff = np.asarray(diff, dtype=float)
    n = len(diff)
    sd = float(np.std(diff, ddof=1))
    block_se = summary["season_week_block_se"]
    return {
        "mean": summary["mean_diff"],
        "per_game_sd": sd,
        "game_level_se": sd / float(np.sqrt(n)),
        "block_se": block_se,
        "block_ci95": summary["block_ci95"],
        "mde_observed": scoring.mde(block_se, n),
        "mde_projected": scoring.mde(block_se, n, TARGET_GAMES),
        "n_target": TARGET_GAMES,
        "game_level_ci95": summary.get("game_level_ci95"),
        "dyadic_team_ci95": summary.get("dyadic_team_ci95"),
        "p_value": pl.bootstrap_pvalue(summary["mean_diff"], replicates),
        "n": n,
    }


def _comparison(diffs: Mapping[str, np.ndarray], table, blocks, index) -> dict:
    """CRPS (primary, at the top level) with log-loss and Brier summaries nested."""
    return {
        **_paired(diffs["crps"], table, blocks, index),
        "log_loss": _paired(diffs["log_loss"], table, blocks, index),
        "brier": _paired(diffs["brier"], table, blocks, index),
    }


def _slice(losses: Mapping[str, Mapping[str, np.ndarray]], mask, arms) -> dict:
    """Mean scores and CRPS/log-loss/Brier gains against V5 on one subset of rows."""
    mask = np.asarray(mask, dtype=bool)
    out: dict = {"n": int(mask.sum())}
    if not mask.any():
        return out
    for arm in arms:
        out[arm] = {m: float(losses[arm][m][mask].mean()) for m in METRICS}
        if arm != "V5" and "V5" in losses:
            out[arm].update(
                {
                    f"{m}_gain_vs_v5": float(
                        (losses["V5"][m] - losses[arm][m])[mask].mean()
                    )
                    for m in METRICS
                }
            )
    return out


def earlier_gap_boundaries(table: pd.DataFrame) -> dict[int, list[float]]:
    """Quartile cut points of |predicted margin| from strictly earlier seasons only."""
    gap = table.mu.abs()
    out = {}
    for season in sorted(map(int, table.season.unique())):
        earlier = gap[table.season.lt(season)]
        if len(earlier) >= 4:
            out[season] = [float(q) for q in np.quantile(earlier, [0.25, 0.5, 0.75])]
    return out


def gap_quartile_labels(table: pd.DataFrame, boundaries) -> np.ndarray:
    """Q1-Q4 of |predicted margin| per game; `unassigned` when no earlier games exist."""
    gap = table.mu.abs().to_numpy(float)
    labels = np.full(len(table), "unassigned", dtype=object)
    for season, cuts in boundaries.items():
        mask = table.season.eq(int(season)).to_numpy()
        labels[mask] = np.array(["Q1", "Q2", "Q3", "Q4"])[
            np.searchsorted(np.asarray(cuts, dtype=float), gap[mask], side="right")
        ]
    return labels


def reliability_table(win_prob, home_win, bins: int = 10) -> list[dict]:
    """Equal-width probability bins: games, mean forecast and observed home-win rate."""
    p = np.asarray(win_prob, dtype=float)
    slot = np.minimum((p * bins).astype(int), bins - 1)
    return [
        {
            "bin": f"{b / bins:.1f}-{(b + 1) / bins:.1f}",
            "n": int((slot == b).sum()),
            "mean_forecast": float(p[slot == b].mean()),
            "observed_rate": float(home_win[slot == b].mean()),
        }
        for b in range(bins)
        if (slot == b).any()
    ]


def interval_report(s: ArmScores, y, seasons) -> dict:
    """Coverage, tail misses and width of the equal-tail 90% interval."""
    inside = (y >= s.lower) & (y <= s.upper)
    width = s.upper - s.lower
    return {
        "coverage": float(inside.mean()),
        "below_rate": float((y < s.lower).mean()),
        "above_rate": float((y > s.upper).mean()),
        "mean_width": float(width.mean()),
        "median_width": float(np.median(width)),
        "coverage_by_season": {
            str(k): float(inside[seasons == k].mean()) for k in np.unique(seasons)
        },
    }


def key_margin_report(y, scores: Mapping[str, ArmScores]) -> dict:
    """Observed against predicted signed +-3 and +-7 and within-3 frequencies."""
    observed = {
        "plus_3": float((y == 3).mean()),
        "minus_3": float((y == -3).mean()),
        "plus_7": float((y == 7).mean()),
        "minus_7": float((y == -7).mean()),
        "within_3": float((np.abs(y) <= 3).mean()),
    }
    predicted = {
        arm: {k: float(s.mass[k].mean()) for k in MASS_KEYS}
        for arm, s in scores.items()
        if s.mass is not None
    }
    return {
        "observed": observed,
        "predicted": predicted,
        "predicted_minus_observed": {
            arm: {k: values[k] - observed[k] for k in MASS_KEYS}
            for arm, values in predicted.items()
        },
    }


def spa_mcs_report(losses, failed, blocks, index, metric: str) -> dict:
    """SPA (V5 against A, B, D) and MCS over {V5, A, B, D}; reported, decides nothing."""
    candidates = [a for a in ("A", "B", "D") if a in losses and a not in failed]
    if "V5" in failed or "V5" not in losses or not candidates:
        return {"unavailable": "V5 or every candidate failed an integrity check"}
    return {
        "spa": multiple_comparisons.spa(
            losses["V5"][metric],
            {a: losses[a][metric] for a in candidates},
            blocks,
            index,
        ),
        "mcs": multiple_comparisons.mcs(
            {a: losses[a][metric] for a in ("V5", *candidates)},
            blocks,
            index,
            alpha=d.MCS_ALPHA,
        ),
        "mcs_alpha": d.MCS_ALPHA,
    }


def null_fwer_report() -> dict:
    """Outcome-free family-wise false advancement under fixed and dropped Holm."""
    return {
        "rows": pl.null_fwer_comparison(),
        "statement": "Synthetic sensitivity on assumed standard errors and "
        "correlations with every incremental null true; decides nothing.",
    }


def evaluate_arms(
    table: pd.DataFrame,
    scores: Mapping[str, ArmScores],
    *,
    scale_status: Mapping[str, str],
    recalibration: ArmScores | None = None,
    integrity: Mapping[str, str] | None = None,
    gap_boundaries: Mapping[int, list[float]] | None = None,
) -> dict:
    """Every registered gate, incremental rule, control and sensitivity on shared rows.

    `table` holds the scored FBS-vs-FBS rows (`season`, `week`, `y`, `y_total`,
    `mu`, `mu_total`, `v5_mu`, `v5_total`, `home_team`, `away_team`, and `g` for
    the completed-game stages); `scores` maps arm names to per-game scores in table
    order; `scale_status` maps `pooled` and each season to a
    `pl.scale_control_status`. `integrity` maps an arm (or `V5` / `outcomes`) to
    its failure reason: a failed arm or shared input invalidates every claim that
    depends on it (`CLAIM_DEPENDENCIES`); the evidence is still reported.
    """
    blocks, index = d.shared_index(table)
    y = table.y.to_numpy(float)
    home_win = (y > 0).astype(float)
    if (y == 0).any():
        raise ValueError("A scored game ended tied")
    failed = dict(integrity or {})
    for arm, s in scores.items():
        if not _finite(s):
            failed.setdefault(arm, "non_finite_scores")
    usable = {a: s for a, s in scores.items() if _finite(s)}
    losses = {
        arm: {
            "crps": s.crps,
            "log_loss": scoring.log_loss(s.win_prob, home_win),
            "brier": scoring.brier(s.win_prob, home_win),
        }
        for arm, s in usable.items()
    }
    comparisons = {
        name: _comparison(
            {m: losses[simple][m] - losses[complex_][m] for m in METRICS},
            table,
            blocks,
            index,
        )
        for name, (simple, complex_) in COMPARISONS.items()
        if simple in losses and complex_ in losses
    }
    maes = mae_gates(table)
    arm_rows, gates = {}, {}
    for arm in (
        "V5",
        "A",
        "B",
        "D",
        "B_perm",
        "D_perm",
        "A_unitbin",
        "B_unitbin",
        "D_plc",
        "D_noKey",
    ):
        if arm not in usable:
            continue
        s = usable[arm]
        arm_rows[arm] = pl.score_rows(s.win_prob, home_win, s.lower, s.upper, y)
        arm_rows[arm]["crps_mean"] = float(s.crps.mean())
        if arm in ("A", "B", "D", "B_perm", "D_perm") and f"{arm}>V5" in comparisons:
            gain = comparisons[f"{arm}>V5"]
            gates[arm] = pl.v5_gates(
                crps_gain=gain["mean"],
                crps_gain_lb=gain["block_ci95"][0],
                slope=arm_rows[arm]["recalibration_slope"],
                coverage=arm_rows[arm]["coverage"],
                margin_mae_ok=maes["margin"]["ok"],
                total_mae_ok=maes["total"]["ok"],
            )
    invalid = invalidated_claims(failed)

    def lower_bound(key: str) -> float:
        return comparisons[key]["block_ci95"][0] if key in comparisons else -np.inf

    def p_value(key: str) -> float:
        return comparisons[key]["p_value"] if key in comparisons else 1.0

    eligible = {
        a: bool(gates.get(a, {}).get("eligible", False)) and a not in invalid
        for a in ("A", "B", "D")
    }
    gains = {
        a: comparisons[f"{a}>V5"]["mean"] if f"{a}>V5" in comparisons else 0.0
        for a in ("A", "B", "D")
    }
    lower_bounds = {k: lower_bound(k) for k in pl.LOWER_BOUND_KEYS}
    p_values = {
        "B": p_value("B>A"),
        "D": pl.max_p(p_value("D>A_unitbin"), p_value("D>B_unitbin")),
    }
    decision = pl.decide(eligible, gains, lower_bounds, p_values)
    dropped = pl.decide(eligible, gains, lower_bounds, p_values, holm_family="dropped")
    all_v5 = [f"{a}>V5" in comparisons for a in ("A", "B", "D")]
    holm_sensitivity = (
        pl.holm_sensitivity(
            comparisons["A>V5"]["p_value"],
            comparisons["B>V5"]["p_value"],
            comparisons["D>V5"]["p_value"],
        )
        if all(all_v5)
        else None
    )
    arm_decisions = {
        a: {
            "advances": False,
            "reason": "integrity_failure: " + ", ".join(invalid[a]) + " failed",
        }
        if a in invalid
        else {"advances": v.advances, "reason": v.reason}
        for a, v in decision.arms.items()
    }
    notes = [
        n for n in decision.notes if not ("D" in invalid and n == pl.D_VS_B_UNRESOLVED)
    ]
    magnitude = {}
    a_crps = float(usable["A"].crps.mean()) if "A" in usable else None
    for arm in ("A", "B", "D"):
        if not all(x in usable for x in ("V5", "A", arm)):
            continue
        s, gain = usable[arm], comparisons[f"{arm}>V5"]
        base = usable["V5"]
        magnitude[arm] = {
            "gain_points": gain["mean"],
            "gain_percent_of_a_crps": 100 * gain["mean"] / a_crps,
            "log_loss_difference_vs_v5": float(
                scoring.log_loss(base.win_prob, home_win).mean()
                - scoring.log_loss(s.win_prob, home_win).mean()
            ),
            "brier_difference_vs_v5": float(
                scoring.brier(base.win_prob, home_win).mean()
                - scoring.brier(s.win_prob, home_win).mean()
            ),
            "share_of_games_differing_from_a": float(
                (np.abs(s.win_prob - usable["A"].win_prob) > 0.01).mean()
            ),
            "mde_observed": gain["mde_observed"],
            "above_mde": gain["mean"] >= (gain["mde_observed"] or np.inf),
            "relative_to_floor": gain["mean"] - pl.FLOOR_CRPS,
        }
    arms = [a for a in REPORT_ARMS if a in losses]
    seasons = table.season.to_numpy()
    by_season = {
        arm: {
            str(s): float(
                (losses["V5"]["crps"] - losses[arm]["crps"])[seasons == s].mean()
            )
            for s in sorted(table.season.unique())
        }
        for arm in ("A", "B", "D")
        if arm in losses and "V5" in losses
    }
    early_mask = table.week.le(d.EARLY_WEEK).to_numpy()
    early = {
        arm: float((losses["V5"]["crps"] - losses[arm]["crps"])[early_mask].mean())
        for arm in ("A", "B", "D")
        if arm in losses and "V5" in losses
    }
    slices = {
        "by_season": {
            str(s): _slice(losses, seasons == s, arms)
            for s in sorted(table.season.unique())
        },
        "early_weeks_le_4": _slice(losses, early_mask, arms),
    }
    if "g" in table.columns:
        g = table.g.to_numpy(float)
        slices["completed_game_stages"] = {
            name: _slice(losses, (g >= low) & (g <= high), arms)
            for name, (low, high) in STAGES.items()
        }
    boundaries = (
        {int(k): list(v) for k, v in gap_boundaries.items()}
        if gap_boundaries is not None
        else earlier_gap_boundaries(table)
    )
    labels = gap_quartile_labels(table, boundaries)
    slices["predicted_gap_quartiles"] = {
        "boundaries_from_earlier_seasons_only": {
            str(k): v for k, v in sorted(boundaries.items())
        },
        "quartiles": {
            q: _slice(losses, labels == q, arms)
            for q in ("Q1", "Q2", "Q3", "Q4", "unassigned")
        },
    }
    reference = None
    if recalibration is not None:
        reference = {
            "arm": "R",
            "finalist_eligible": False,
            "log_loss": float(
                scoring.log_loss(recalibration.win_prob, home_win).mean()
            ),
            "brier": float(scoring.brier(recalibration.win_prob, home_win).mean()),
        }
    controls_clearing = [
        c for c in ("B_perm", "D_perm") if gates.get(c, {}).get("eligible")
    ]
    pooled = scale_status.get("pooled", "discriminating")
    return {
        "arms": arm_rows,
        "v5_gates": gates,
        "mae_gates": maes,
        "comparisons": comparisons,
        "decision": {
            "arms": arm_decisions,
            "finalists": list(decision.finalists),
            "holm_adjusted": decision.holm_adjusted,
            "notes": notes,
            "p_values": p_values,
            "lower_bounds": {
                k: (v if np.isfinite(v) else None) for k, v in lower_bounds.items()
            },
            "dropped_rule_sensitivity": {
                "holm_family": "dropped",
                "reported_only": True,
                "arms": {
                    a: {"advances": v.advances, "reason": v.reason}
                    for a, v in dropped.arms.items()
                },
                "finalists": list(dropped.finalists),
                "holm_adjusted": dropped.holm_adjusted,
            },
        },
        "holm_sensitivity_three_v5_claims": holm_sensitivity,
        "integrity": {
            "tolerance": SCORING_CONVERGENCE_TOL,
            "failed": {a: failed[a] for a in sorted(failed)},
            "claim_dependencies": {k: list(v) for k, v in CLAIM_DEPENDENCIES.items()},
            "shared_inputs": list(SHARED_INPUTS),
            "invalidated_claims": invalid,
        },
        "scale_control": {
            "tau": pl.TAU,
            "status": dict(scale_status),
            "discriminating": {
                k: v == "discriminating" for k, v in scale_status.items()
            },
            "d_perm_status": D_PERM_STATUS[pooled],
        },
        "amendment_16_controls_clearing_v5_gates": controls_clearing,
        "practical_magnitude": magnitude,
        "by_season_crps_gain_vs_v5": by_season,
        "weeks_le_4_crps_gain_vs_v5": early,
        "slices": slices,
        "key_margins": key_margin_report(y, usable),
        "reliability": {
            a: reliability_table(usable[a].win_prob, home_win) for a in arms
        },
        "intervals": {a: interval_report(usable[a], y, seasons) for a in arms},
        "spa_mcs": {
            "reported_only": True,
            "crps": spa_mcs_report(losses, failed, blocks, index, "crps"),
            "win_log_loss": spa_mcs_report(losses, failed, blocks, index, "log_loss"),
        },
        "reference_r": reference,
        "exploratory": True,
        "parent_adoption_status": PARENT_ADOPTION_STATUS,
    }


def blocked_metrics(failed: Mapping[str, str]) -> dict:
    """Metrics when a shared input failed before any score existed: V5 stands."""
    invalid = invalidated_claims(failed)
    reason = "integrity_failure: " + ", ".join(sorted(failed)) + " failed"
    return {
        "decision": {
            "arms": {
                a: {"advances": False, "reason": reason} for a in ("A", "B", "D", "E")
            },
            "finalists": [],
            "holm_adjusted": {},
            "notes": ["A shared input failed an integrity check: V5 stands."],
            "p_values": {},
            "lower_bounds": {},
            "dropped_rule_sensitivity": None,
        },
        "integrity": {
            "tolerance": SCORING_CONVERGENCE_TOL,
            "failed": {a: failed[a] for a in sorted(failed)},
            "claim_dependencies": {k: list(v) for k, v in CLAIM_DEPENDENCIES.items()},
            "shared_inputs": list(SHARED_INPUTS),
            "invalidated_claims": invalid,
        },
        "comparisons": {},
        "v5_gates": {},
        "amendment_16_controls_clearing_v5_gates": [],
        "exploratory": True,
        "parent_adoption_status": PARENT_ADOPTION_STATUS,
    }


def fcs_point_report(env: Environment, ctx: Context, root: Path) -> dict:
    """FBS-vs-FCS point-forecast MAE only; probabilities stay suppressed."""
    parent = ctx.parent.loc[
        ctx.parent.population.eq("fbs_fcs"), [*d.KEYS, "mu_margin", "mu_total"]
    ]
    games = parent.merge(ctx.outcomes, on=d.KEYS, validate="1:1")
    y = (games.actual_home - games.actual_away).to_numpy(float)
    total = (games.actual_home + games.actual_away).to_numpy(float)
    v5 = env.v5_frame(root, "v5_headline")
    out: dict = {
        "games": len(games),
        "probabilities": "suppressed",
        "suppression_reason": d.FCS_REASON,
    }
    for target, mine, actual in (
        ("margin", games.mu_margin.to_numpy(float), y),
        ("total", games.mu_total.to_numpy(float), total),
    ):
        theirs = (
            games[["season", "game_id"]]
            .merge(
                v5.loc[v5.target.eq(target), ["season", "game_id", "prediction"]],
                on=["season", "game_id"],
                how="left",
            )
            .prediction.to_numpy(float)
        )
        known = np.isfinite(theirs)
        out[f"{target}_mae"] = {
            "blend": float(np.abs(mine - actual).mean()) if len(games) else None,
            "v5": float(np.abs(theirs[known] - actual[known]).mean())
            if known.any()
            else None,
            "v5_games": int(known.sum()),
        }
    return out


def scoring_table(env: Environment, ctx: Context, root: Path) -> pd.DataFrame:
    """The scored FBS-vs-FBS rows with outcomes and V5's stored forecast (post-look only)."""
    rows = pd.concat([season_rows(ctx, s) for s in SCORED], ignore_index=True)
    out = rows.merge(ctx.outcomes, on=d.KEYS, validate="1:1")
    v5 = env.v5_frame(root, "v5_headline")
    parts = {}
    for target in ("margin", "total"):
        part = v5.loc[
            v5.target.eq(target), ["season", "game_id", "prediction", "variance"]
        ]
        parts[target] = part.rename(
            columns={"prediction": f"v5_{target}", "variance": f"v5_{target}_variance"}
        )
    out = out.merge(parts["margin"], on=["season", "game_id"], validate="1:1").merge(
        parts["total"][["season", "game_id", "v5_total"]],
        on=["season", "game_id"],
        validate="1:1",
    )
    return out.assign(
        y=out.actual_home - out.actual_away,
        y_total=out.actual_home + out.actual_away,
        v5_mu=out.v5_margin,
        v5_sigma=np.sqrt(out.v5_margin_variance),
        home_team=out.home_team_id,
        away_team=out.away_team_id,
    ).sort_values(d.KEYS, ignore_index=True)


def shared_input_failures(table: pd.DataFrame) -> dict[str, str]:
    """Outcome and V5 integrity before any score: finite, integer margins; valid V5 scale."""
    failed = {}
    y = table[["y", "y_total"]].to_numpy(float)
    if not np.isfinite(y).all():
        failed["outcomes"] = "non_finite_outcome"
    elif (table.y.to_numpy(float) != np.round(table.y.to_numpy(float))).any():
        failed["outcomes"] = "non_integer_margin"
    v5 = table[["v5_mu", "v5_sigma"]].to_numpy(float)
    if not np.isfinite(v5).all() or (table.v5_sigma.to_numpy(float) <= 0).any():
        failed["V5"] = "invalid_stored_forecast"
    return failed


def arm_builders(
    models: FoldModels, rows: pd.DataFrame, built: Forecasts
) -> dict[str, list[Callable[[int], pl.MarginPmf]]]:
    """Each PMF arm's `build(half_width)` per game, on the scales the arm was built with."""
    mu = rows.mu.to_numpy(float)
    out = {}
    for name, scale in built.scales.items():
        if name not in built.pmfs:
            continue
        if name.endswith("unitbin"):
            out[name] = [pl.rounded_gaussian_builder(m, s) for m, s in zip(mu, scale)]
        else:
            model = models.d_models["D" if name == "D_perm" else name]
            out[name] = [pl.d_builder(model, m, s) for m, s in zip(mu, scale)]
    return out


def compute_scoring(env: Environment, ctx: Context, root: Path) -> dict:
    """Fit every fold from earlier seasons, build every arm and evaluate (after the ledger).

    Forecasts are frozen before outcomes are used; the scoring-time convergence
    check then scores each frozen PMF against a wider support. A failure marks the
    arm `integrity_failure` and never rebuilds the forecast.
    """
    evidence = evidence_table(ctx)
    table = scoring_table(env, ctx, root)
    pieces = {s: table.loc[table.season.eq(s)] for s in SCORED}
    folds, gaussians, pmfs, builders, recal = {}, {}, {}, {}, []
    sigma_b, boundaries = {}, {}
    construction_failures: dict[str, str] = {}
    for season in SCORED:
        part = pieces[season]
        earlier = evidence.loc[evidence.season.lt(season)]
        models = fit_fold_models(earlier, season)
        fit_recalibration(models, earlier, float(part.sigma_a.iloc[0]))
        built = construct_arms(models, part, strict=False)
        for name, reason in built.failures.items():
            construction_failures.setdefault(name, f"{season}: {reason}")
        folds[str(season)] = models.record()
        for name, value in built.gaussians.items():
            gaussians.setdefault(name, []).append(value)
        for name, value in built.pmfs.items():
            pmfs.setdefault(name, []).extend(value)
        for name, value in arm_builders(models, part, built).items():
            builders.setdefault(name, []).extend(value)
        sigma_b[str(season)] = built.gaussians["B"][1]
        boundaries[season] = [
            float(q)
            for q in np.quantile(np.abs(earlier.mu.to_numpy(float)), [0.25, 0.5, 0.75])
        ]
        a, b = models.recalibration
        recal.append(
            special.expit(
                a
                + b
                * special.logit(
                    np.clip(
                        pl.gaussian_home_win_probability(part.mu, part.sigma_a),
                        1e-6,
                        1 - 1e-6,
                    )
                )
            )
        )
        folds[str(season)]["scale_cv"] = pl.scale_cv(built.gaussians["B"][1])
        folds[str(season)]["scale_control_status"] = pl.scale_control_status(
            built.gaussians["B"][1]
        )
        folds[str(season)]["scale_a"] = float(part.sigma_a.iloc[0])
    for (
        name
    ) in construction_failures:  # an arm missing in any fold is not scored at all
        pmfs.pop(name, None)
        builders.pop(name, None)
    forecast_rows = table[
        [*d.KEYS, "home_team_id", "away_team_id", "mu", "mu_total", "g"]
    ].copy()
    shared = shared_input_failures(table)
    if shared:  # no score exists: V5 stands, forecasts and outcomes are preserved
        return {
            "metrics": {
                **blocked_metrics({**construction_failures, **shared}),
                "fbs_fcs": fcs_point_report(env, ctx, root),
            },
            "folds": folds,
            "forecast_rows": forecast_rows,
            "paired_scores": table[d.KEYS].copy(),
            "outcomes": table[[*d.KEYS, "actual_home", "actual_away"]],
        }
    y = table.y.to_numpy(float)
    v5_builders = [
        pl.rounded_gaussian_builder(m, s) for m, s in zip(table.v5_mu, table.v5_sigma)
    ]
    scores = {"V5": gaussian_scores(table.v5_mu, table.v5_sigma, y)}
    for name, parts in gaussians.items():
        scores[name] = gaussian_scores(
            np.concatenate([p[0] for p in parts]),
            np.concatenate([p[1] for p in parts]),
            y,
        )
    for name, value in pmfs.items():
        scores[name] = pmf_scores(value, y)
    v5_pmfs = [
        pl.rounded_gaussian_pmf(m, s) for m, s in zip(table.v5_mu, table.v5_sigma)
    ]
    scores["V5_unitbin"] = pmf_scores(v5_pmfs, y)
    summaries, failures = scoring_time_convergence(
        {**builders, "V5_unitbin": v5_builders},
        {**pmfs, "V5_unitbin": v5_pmfs},
        y,
    )
    wp = np.concatenate(recal)
    recalibration = ArmScores(
        np.zeros(len(y)), wp, scores["A"].lower, scores["A"].upper
    )
    result = evaluate_arms(
        table,
        scores,
        scale_status=scale_control_report(sigma_b),
        recalibration=recalibration,
        integrity={**construction_failures, **failures},
        gap_boundaries=boundaries,
    )
    result["integrity"]["scoring_convergence"] = summaries
    result["fbs_fcs"] = fcs_point_report(env, ctx, root)
    result["null_fwer_comparison"] = null_fwer_report()
    for arm, s in scores.items():
        forecast_rows[f"{arm}_win_prob"] = s.win_prob
        forecast_rows[f"{arm}_lower"] = s.lower
        forecast_rows[f"{arm}_upper"] = s.upper
    paired = table[d.KEYS].copy()
    for arm, s in scores.items():
        paired[f"{arm}_crps"] = s.crps
    return {
        "metrics": result,
        "folds": folds,
        "forecast_rows": forecast_rows,
        "paired_scores": paired,
        "outcomes": table[[*d.KEYS, "actual_home", "actual_away"]],
    }


# ------------------------------------------------------------------ the look
def register_look(env: Environment, config: dict, *, report: bool) -> dict:
    """Append ledger look 12 (family and arm below) or resume the registered one.

    Refuses unless exactly eleven earlier looks exist; runs before any candidate
    statistic is computed.
    """
    commit, storage = env.commit(), env.storage
    pid = env.protocol_id()
    looks = ledger.read_all(storage, pid)
    family = [e for e in looks if e["family"] == FAMILY]
    if report and not family:
        raise ValueError(f"{FAMILY} has no registered look; report registers none")
    run_id = f"phase-e-distributions-{commit[:12]}"
    declared = {
        "arms": config["arms"],
        "seeds": SEEDS,
        "seasons": list(SCORED),
        "contract": CONTRACT,
        "output_prefix": f"{RUNS}/{run_id}/",
        "preflight_stage": config["preflight_stage"],
        "stages": config["stages"],
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
    }
    if not family:
        if len(looks) != LOOKS_BEFORE:
            raise ValueError(
                f"Expected {LOOKS_BEFORE} earlier ledger looks, found {len(looks)}"
            )
        protocol_bytes = env.protocol_reader(commit)
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=run_id,
                commit=commit,
                protocol_hash=sha256(protocol_bytes),
                family=FAMILY,
                arm=ARM,
                look_count=EXPECTED_LOOK,
                protocol_id=pid,
                metadata=declared,
            ),
            protocol_reader=env.protocol_reader,
        )
        family = [e for e in ledger.read_all(storage, pid) if e["family"] == FAMILY]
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
    return entry


def verify_before_look(
    env: Environment, root: Path, config: dict, payload: dict
) -> Context:
    """Every refusal that must precede the ledger append, with no outcome statistic."""
    check_declaration(env, root, config, payload)
    ctx = env.load_context(root, env.storage)
    if not outcome_hash_receipt(ctx)["passed"] or not means_receipt(ctx)["passed"]:
        raise ValueError("Parent means or outcome hash disagree with look 11")
    return ctx


OUTPUT_NAMES = (
    "forecast_rows.parquet",
    "outcomes.parquet",
    "paired_scores.parquet",
    "folds.json",
    "metrics.json",
    "decision.json",
)


def serialize_outputs(result: dict, entry: dict) -> dict[str, bytes]:
    """The scientific outputs as bytes; no timestamp, duration or path enters them."""
    metrics = {
        **result["metrics"],
        "ledger": {
            k: entry[k]
            for k in (
                "run_id",
                "commit",
                "protocol_hash",
                "family",
                "arm",
                "look_count",
            )
        },
    }
    decision = {
        **metrics["decision"],
        "integrity": {
            k: metrics["integrity"][k] for k in ("failed", "invalidated_claims")
        },
        "parent_adoption_status": PARENT_ADOPTION_STATUS,
        "exploratory": True,
    }

    def dump(value) -> bytes:
        return canonical_json(signals._json(value))

    return {
        "forecast_rows.parquet": benchmarks._parquet(result["forecast_rows"]),
        "outcomes.parquet": benchmarks._parquet(result["outcomes"]),
        "paired_scores.parquet": benchmarks._parquet(result["paired_scores"]),
        "folds.json": dump(result["folds"]),
        "metrics.json": dump(metrics),
        "decision.json": dump(decision),
    }


def _scoring_metadata(entry: dict, commit: str, config: dict) -> dict:
    return {
        "ledger_entry": entry,
        "commit": commit,
        "preflight_stage": config["preflight_stage"],
        "parent_stage": PHASE_D_STAGES["parent"],
    }


def run(env: Environment, root: Path, *, report: bool) -> dict:
    """The one look (`score`), or the verified recomputation of it (`report`).

    `score` registers or resumes look 12, refuses a second completed scoring and
    writes the scientific outputs plus a separate `runtime.json`. `report`
    registers nothing, needs a completed scoring stage, recomputes in memory and
    refuses unless every output hash equals the registered one; it writes nothing.
    """
    started = time.perf_counter()
    commit, storage = env.commit(), env.storage
    config = load_config(env)
    _, payload = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    ctx = verify_before_look(env, root, config, payload)
    entry = register_look(env, config, report=report)  # before statistics
    prefix = entry["metadata"]["output_prefix"]
    scoring_key = f"{prefix}scoring.json"
    try:
        registered = benchmarks.load_stage(storage, scoring_key)
    except FileNotFoundError:
        registered = None
    if report and registered is None:
        raise ValueError(
            f"{entry['run_id']} has no completed scoring stage; report needs a score"
        )
    if not report and registered is not None:
        raise ValueError(
            f"{entry['run_id']} is complete; a second scoring look is refused"
        )
    result = compute_scoring(env, ctx, root)
    outputs = serialize_outputs(result, entry)
    hashes = {name: sha256(data) for name, data in outputs.items()}
    metadata = _scoring_metadata(entry, commit, config)
    decision = json.loads(outputs["decision.json"])
    receipt = {
        "run_id": entry["run_id"],
        "commit": commit,
        "look_count": entry["look_count"],
        "finalists": decision["finalists"],
        "arms": decision["arms"],
        "integrity_failures": decision["integrity"]["failed"],
        "output_sha256": hashes,
    }
    if report:
        stage_ref, stage_payload = registered
        stored = {
            c["key"].rsplit("/", 1)[-1]: c["sha256"] for c in stage_payload["children"]
        }
        differing = sorted(
            n for n in {*stored, *hashes} if stored.get(n) != hashes.get(n)
        )
        if differing or stage_payload["metadata"] != json.loads(
            canonical_json(metadata)
        ):
            raise ValueError(
                f"report does not reproduce the registered outputs: {differing or 'metadata'}"
            )
        return {
            **receipt,
            "reproduced": True,
            "scoring_stage": {"key": stage_ref.key, "sha256": stage_ref.sha256},
            "runtime": {"wall_seconds": time.perf_counter() - started},
        }
    saved = [
        storage.write(key=f"{prefix}{name}", data=outputs[name])
        for name in OUTPUT_NAMES
    ]
    stage = storage.publish_stage(
        stage="scoring", identity=entry["run_id"], children=saved, metadata=metadata
    )
    runtime = storage.write(
        key=f"{prefix}runtime.json",
        data=canonical_json(
            {"command": "score", "wall_seconds": time.perf_counter() - started}
        ),
    )
    return {
        **receipt,
        "outputs": [ref.as_dict() for ref in (*saved, stage)],
        "scoring_stage": {"key": stage.key, "sha256": stage.sha256},
        "runtime": {"key": runtime.key, "sha256": runtime.sha256},
    }


def score(env: Environment, root: Path) -> dict:
    """Register look 12 and score; refuses a second completed scoring."""
    return run(env, root, report=False)


def report(env: Environment, root: Path) -> dict:
    """Recompute the registered run and verify every output hash; registers no look."""
    return run(env, root, report=True)


# ------------------------------------------------------------------ finalist export
DISPOSITION_NO_FINALIST = "V5 stands"


def export(env: Environment, root: Path) -> dict:
    """The finalist handoff, or the `V5 stands` disposition when no arm advanced.

    Only from a completed registered look and a ready gate. Both stages carry the
    parent, the power declaration, the exposure statement and the adoption status.
    """
    commit, storage = env.commit(), env.storage
    config = load_config(env)
    _, payload = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    receipts = check_declaration(env, root, config, payload)
    family = [
        e for e in ledger.read_all(storage, env.protocol_id()) if e["family"] == FAMILY
    ]
    if len(family) != 1:
        raise ValueError(f"{FAMILY} has {len(family)} looks; export needs exactly one")
    (entry,) = family
    try:
        scoring_ref, scoring_payload = benchmarks.load_stage(
            storage, f"{RUNS}/{entry['run_id']}/scoring.json"
        )
    except FileNotFoundError:
        raise ValueError(
            f"The registered look {entry['run_id']} is not complete; nothing to export"
        ) from None
    decision = json.loads(
        benchmarks.stage_child(storage, scoring_payload, "decision.json")
    )
    metrics = json.loads(
        benchmarks.stage_child(storage, scoring_payload, "metrics.json")
    )
    folds = json.loads(benchmarks.stage_child(storage, scoring_payload, "folds.json"))
    finalists = decision["finalists"]
    parent_ref, _ = benchmarks.load_stage(
        storage, PHASE_D_STAGES["parent"]["key"], PHASE_D_STAGES["parent"]["sha256"]
    )
    common = {
        "parent": {
            "stage": {"key": parent_ref.key, "sha256": parent_ref.sha256},
            "retained_candidate": PARENT_ARM,
            "means_sha256": receipts["verify-parent"]["means"]["means_sha256"],
        },
        "power_declaration": {
            "stage": config["stages"]["power"],
            "joint_power": receipts["power"].get("joint_power", "unknown"),
            "statement": receipts["power"]["advancement_simulation"]["statement"],
        },
        "exposure_statement": EXPOSURE_STATEMENT,
        "parent_adoption_status": PARENT_ADOPTION_STATUS,
        "look": {"run_id": entry["run_id"], "look_count": entry["look_count"]},
        "scoring_stage": {"key": scoring_ref.key, "sha256": scoring_ref.sha256},
        "exploratory": True,
    }
    if not finalists:
        identity = f"phase-e-disposition-{commit[:12]}"
        handoff = {
            "disposition": DISPOSITION_NO_FINALIST,
            "finalists": [],
            "arm_decisions": decision["arms"],
            "notes": decision.get("notes", []),
            "integrity": decision.get("integrity", {}),
            **common,
        }
        saved = [
            storage.write(
                key=f"{RUNS}/{identity}/handoff.json",
                data=canonical_json(signals._json(handoff)),
            )
        ]
        stage = storage.publish_stage(
            stage="disposition",
            identity=identity,
            children=saved,
            metadata={"commit": commit, "ledger_entry": entry, "finalists": []},
        )
        return {
            "stage_key": stage.key,
            "stage_sha256": stage.sha256,
            "disposition": DISPOSITION_NO_FINALIST,
            "finalists": [],
            "outputs": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in saved},
        }
    forecast = _frame_child(storage, scoring_payload, "forecast_rows.parquet")
    columns = [*d.KEYS, "home_team_id", "away_team_id", "mu", "mu_total", "g"]
    columns += [
        f"{arm}_{kind}"
        for arm in ("V5", *finalists)
        for kind in ("win_prob", "lower", "upper")
    ]
    parameters = {
        season: {
            "scale_a": record["scale_a"],
            "scale_b": record["scale"],
            "d_models": record["d_models"],
            "training_seasons": record["training_seasons"],
        }
        for season, record in folds.items()
    }
    handoff = {
        "disposition": "finalists",
        "finalists": [
            {
                "rank": i + 1,
                "arm": arm,
                "registered_gain_vs_v5": metrics["comparisons"][f"{arm}>V5"],
                "v5_gates": metrics["v5_gates"][arm],
            }
            for i, arm in enumerate(finalists)
        ],
        "fitted_parameters_per_fold": parameters,
        "hypotheses": {
            "primary": "CRPS gain against Operational V5 stored sigma (registered)",
            "secondary": "home-win log loss under Amendment 18",
            "conventions": config["conventions"],
        },
        "incremental_findings": {
            k: metrics["comparisons"][k]
            for k in (*pl.LOWER_BOUND_KEYS, "D>D_noKey", "D_noKey>B_unitbin")
            if k in metrics["comparisons"]
        },
        "control_findings": {
            "controls_clearing_v5_gates": metrics[
                "amendment_16_controls_clearing_v5_gates"
            ],
            "scale_control": metrics["scale_control"],
            "d_vs_b_note": decision["notes"],
        },
        **common,
    }
    identity = f"phase-e-finalists-{commit[:12]}"
    saved = [
        storage.write(
            key=f"{RUNS}/{identity}/paired_rows.parquet",
            data=benchmarks._parquet(forecast[columns]),
        ),
        storage.write(
            key=f"{RUNS}/{identity}/handoff.json",
            data=canonical_json(signals._json(handoff)),
        ),
    ]
    stage = storage.publish_stage(
        stage="finalist-export",
        identity=identity,
        children=saved,
        metadata={"commit": commit, "ledger_entry": entry, "finalists": finalists},
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "disposition": "finalists",
        "finalists": finalists,
        "outputs": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in saved},
    }


# ------------------------------------------------------------------ command line
def publish_convention_offset(env: Environment) -> dict:
    return publish_synthetic(env, "convention-offset", convention_offset())


def publish_power(env: Environment, root: Path | None = None) -> dict:
    return publish_synthetic(env, "power", power_receipt(env, root))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        (
            "verify-parent",
            "stage, ledger, row and variance checks of the Phase D parent",
        ),
        ("verify-history", "variance evidence and the two leakage tests"),
        ("freeze-comparators", "V5, overtime, FCS and point-forecast receipts"),
        ("convention-offset", "analytic against integer-support CRPS, outcome-free"),
        ("power", "power table, projections and the bounded simulation"),
        ("preflight", "non-scoring fits and readiness gate"),
        ("score", "register ledger look 12 and score"),
        ("report", "recompute the registered run and verify every output hash"),
        ("export", "finalist handoff, or the V5 stands disposition"),
    ):
        commands.add_parser(name, help=text)
    pin = commands.add_parser("declare", help="write CONFIG from a preflight stage")
    pin.add_argument("--preflight-stage")
    pin.add_argument("--authorized", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "declare" and not args.authorized:
        parser.error("declare requires --authorized")
    env = Environment.real()
    handlers = {
        "verify-parent": verify_parent,
        "verify-history": verify_history,
        "freeze-comparators": freeze_comparators,
        "power": publish_power,
        "preflight": preflight,
        "score": score,
        "report": report,
        "export": export,
    }
    if args.command == "declare":
        result = declare(env, args.preflight_stage, authorized=True)
    elif args.command == "convention-offset":
        result = publish_convention_offset(env)
    else:
        root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
        result = handlers[args.command](env, root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
