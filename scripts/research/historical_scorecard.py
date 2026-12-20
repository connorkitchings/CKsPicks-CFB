"""Historical scorecard of the frozen V6 candidates (protocol amendment 20 readout).

A descriptive readout of predictions and outcomes already registered in ledger looks 11
to 13: tables T1 to T6 for Operational V5, F3-A, the Phase D blend and the E2 stack
(the look 13 `add` column). It fits nothing, adds no hypothesis, appends no ledger
look and changes no disposition. Every input is verified against the SHA-256 pinned in
the committed declaration (`conf/research/offseason_2027/historical_scorecard.json`)
and against its stage record before use; the readout reproduces the registered
statistics it overlaps (the reproduction anchors) before it reports anything.

Commands (`--lab-root` is the lab directory; storage is `<lab-root>/output`):

    declare   write the declaration for commit (refuses to overwrite)
    run       from the clean declaration commit: write outputs, receipt, register entry
    report    recompute and require byte-identical outputs; writes nothing

Interaction, placebo and control columns are excluded and never read.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import scoring

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_IN_REPO = "conf/research/offseason_2027/historical_scorecard.json"
MODULES = (
    "scripts/research/historical_scorecard.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
)
RUNS = "ratings-lab/v1/runs"
READOUTS = "ratings-lab/v1/readouts"
REGISTER = f"{READOUTS}/register"
LEDGER = "ratings-lab/v1/ledger"
PROTOCOL_ID = "offseason_2027_v1"
EXPECTED_LOOKS = 13
OUTPUT_NAMES = ("scorecard.json", "scorecard.md", "receipt.json")
BANNER = (
    "exploratory: 2022\u20132025 development seasons, produced after look 13, "
    "not independent confirmation, no effect on any disposition."
)
CLAUSE = "protocol amendment 20 (descriptive readout)"
TOLERANCE = 1e-9
MODELS = ("v5", "f3a", "blend", "stack")
MODEL_LABELS = {
    "v5": "V5",
    "f3a": "F3-A",
    "blend": "Blend",
    "stack": "Stack",
}
METRICS = ("team", "margin", "total")
METRIC_LABELS = {
    "team": "team-score MAE",
    "margin": "margin MAE",
    "total": "total MAE",
}
SEASONS = (2022, 2023, 2024, 2025)
EARLY_WEEK_MAX = 4
REPLICATES = 2000
SEED = scoring.DEFAULT_SEED

# stage label -> (stage identity, stage record file, files read from the stage)
INPUTS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "look13": (
        "e2-look13-scoring-ecf6be53c35c",
        "scoring.json",
        ("predictions.parquet", "outcomes.parquet", "evaluation.json"),
    ),
    "phase_d": (
        "phase-d-selection-70b2483344b4",
        "scoring.json",
        ("pairs.parquet", "outcomes.parquet", "metrics.json"),
    ),
    "phase_e_distributions": (
        "phase-e-distributions-c427fa518666",
        "scoring.json",
        ("forecast_rows.parquet", "outcomes.parquet", "metrics.json"),
    ),
    "phase_e_finalists": (
        "phase-e-finalists-c427fa518666",
        "finalist-export.json",
        ("paired_rows.parquet",),
    ),
}
# Columns read from the parquet inputs; interaction, placebo and control columns are
# never loaded.
LOOK13_COLUMNS = ["season", "week", "game_id", "is_home", "blend", "add", "v5"]
PAIRS_COLUMNS = [
    "season",
    "week",
    "game_id",
    "population",
    "v5_home",
    "v5_away",
    "f3a_home",
    "f3a_away",
    "blend_f3a_v5_home",
    "blend_f3a_v5_away",
]
EXCLUDED_COLUMNS = {
    "look13": ["int", "int_plc_*", "add_plc_*"],
    "phase_d": ["r0_*", "r1_*", "p_a_*", "blend_pa_v5_*", "p3_margin"],
    "phase_e_distributions": [
        "*_perm_*",
        "*_unitbin_*",
        "D_*",
        "A_* except A_win_prob",
    ],
}
ANCHORS = {
    "games": 2998,
    "early_games": 815,
    # V5 team MAE: the contract quotes 9.586, a double rounding of the registered
    # 9.58545. Owner decision 2026-12-20: the registered Phase D comparator_mae
    # (1e-9 match, checked below) is the gate, so no rounded figure is declared.
    "v5": {"team": None, "margin": 13.345, "total": 13.490},
    "v5_team_gate": "registered Phase D comparator_mae; the contract's 9.586 is the "
    "double-rounded 9.58545",
    "blend": {"team": 9.303, "margin": 13.096, "total": 12.932},
    "mae_decimals": 3,
    "h_add_gain": 0.0870,
    "h_add_decimals": 4,
}
TABLES = {
    "T1": "Headline: V5, F3-A, blend, stack on team-score, margin and total MAE, "
    "absolute and percent improvement over V5, stack over blend",
    "T2": "T1 by season, 2022 to 2025",
    "T3": "T1 for weeks 4 and earlier (815 games) and later weeks",
    "T4": "Uncertainty: registered intervals where they exist; new pairs on 2,000 "
    "season-week blocks, seed 20260928, one shared index, plus a game-level "
    "sensitivity interval. Descriptive, not a test",
    "T5": "Probabilistic: Phase E registered results with the forecast mean stated "
    "per row; V5 uses its own mean and stored sigma, A and B the frozen blend mean",
    "T6": "Plain language: average miss on margin and total, points and percent",
}
LEDGER_SPEC = {"protocol_id": PROTOCOL_ID, "expected_looks": EXPECTED_LOOKS}


# ------------------------------------------------------------------ errors
class ScorecardError(RuntimeError):
    """A refusal: nothing was written (or a failed anchor's evidence only)."""


class HashMismatchError(ScorecardError):
    """An input differs from its pinned SHA-256."""


class DeclarationError(ScorecardError):
    """The declaration, modules, tree or commit are not in the required state."""


class AnchorFailureError(ScorecardError):
    """A reproduction anchor did not reproduce; `checks` is the full evidence."""

    def __init__(self, checks: list[dict]):
        self.checks = checks
        failed = [c["name"] for c in checks if not c["passed"]]
        super().__init__(f"reproduction anchors failed: {failed}")


class OverwriteRefusedError(ScorecardError):
    """The readout already exists."""


class LedgerCountError(ScorecardError):
    """The ledger does not hold exactly the expected number of looks."""


class ReportMismatchError(ScorecardError):
    """A recomputation differs from the stored readout."""


# ------------------------------------------------------------------ environment
def _git(*args: str, repo_root: Path = REPO_ROOT) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=repo_root, check=True, capture_output=True
    ).stdout


def _require_clean(repo_root: Path = REPO_ROOT) -> str:
    dirty = _git("status", "--porcelain", "--untracked-files=all", repo_root=repo_root)
    if dirty.strip():
        raise DeclarationError("working tree is not clean; commit before running")
    return _git("rev-parse", "HEAD", repo_root=repo_root).decode().strip()


@dataclass(frozen=True)
class Env:
    """Everything read from the outside world, injected explicitly."""

    storage_root: Path
    repo_root: Path = REPO_ROOT
    config_path: Path = REPO_ROOT / CONFIG_IN_REPO
    commit: Callable[[], str] = _require_clean
    git_show: Callable[[str], bytes] = lambda spec: _git("show", spec)  # noqa: E731
    module_paths: tuple[str, ...] = MODULES
    inputs: Mapping = field(default_factory=lambda: INPUTS)
    anchors: Mapping = field(default_factory=lambda: ANCHORS)

    @classmethod
    def real(cls, lab_root: str | Path) -> Env:
        return cls(storage_root=Path(lab_root).expanduser() / "output")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_bytes(value) -> bytes:
    return json.dumps(
        _plain(value), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _plain(value):
    """JSON-safe copy: numpy converted, non-finite floats rejected by `allow_nan`."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return _plain(value.tolist())
    if isinstance(value, np.generic):
        return _plain(value.item())
    return value


# ------------------------------------------------------------------ declaration
def _file_hashes(env: Env) -> dict:
    """Hash every declared input file from storage, as the declaration pins them."""
    out = {}
    for label, (stage, record, files) in env.inputs.items():
        base = env.storage_root / RUNS / stage
        out[label] = {
            "stage": stage,
            "record": record,
            "record_sha256": sha256((base / record).read_bytes()),
            "files": {name: sha256((base / name).read_bytes()) for name in files},
        }
    return out


def module_hashes(env: Env) -> dict[str, str]:
    return {
        path: sha256((env.repo_root / path).read_bytes())
        for path in sorted(env.module_paths)
    }


def build_config(env: Env) -> dict:
    return {
        "schema_version": "historical_scorecard_declaration_v1",
        "readout": "historical-scorecard",
        "clause": CLAUSE,
        "banner": BANNER,
        "inputs": _file_hashes(env),
        "excluded_columns": EXCLUDED_COLUMNS,
        "constants": {
            "early_week_max": EARLY_WEEK_MAX,
            "replicates": REPLICATES,
            "seed": SEED,
            "seasons": list(SEASONS),
            "tolerance": TOLERANCE,
            "shared_block_label": "season * 100 + week",
            "game_level_interval": "mean +/- 1.96 * sd(ddof=1) / sqrt(n)",
        },
        "anchors": dict(env.anchors),
        "tables": TABLES,
        "outputs": list(OUTPUT_NAMES),
        "ledger": LEDGER_SPEC,
        "modules": module_hashes(env),
    }


def declare(env: Env) -> dict:
    """Write the declaration (create-once); the caller commits it."""
    config = build_config(env)
    try:
        with env.config_path.open("xb") as handle:
            handle.write(canonical_bytes(config) + b"\n")
    except FileExistsError:
        raise DeclarationError(f"{env.config_path} already exists") from None
    return config


def _at_commit(env: Env, commit: str, path: str) -> bytes:
    try:
        return env.git_show(f"{commit}:{path}")
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise DeclarationError(f"{path} is not committed at {commit[:12]}") from exc


def load_declaration(env: Env, commit: str) -> dict:
    """The declaration, required identical on disk, at `commit`, and to a rebuild."""
    disk = env.config_path.read_bytes()
    if _at_commit(env, commit, CONFIG_IN_REPO) != disk:
        raise DeclarationError("the declaration is not committed at HEAD unchanged")
    config = json.loads(disk)
    if disk != canonical_bytes(config) + b"\n":
        raise DeclarationError("the declaration is not in canonical form")
    if config != _plain(build_config(env)):
        raise DeclarationError(
            "the declaration differs from the live inputs, modules or code constants"
        )
    for path, digest in config["modules"].items():
        if sha256(_at_commit(env, commit, path)) != digest:
            raise DeclarationError(f"module SHA-256 mismatch for {path}")
    return config


# ------------------------------------------------------------------ inputs
def verify_inputs(env: Env, config: Mapping) -> dict[str, dict[str, bytes]]:
    """Read every declared file; refuse unless it matches the declaration and its record."""
    loaded: dict[str, dict[str, bytes]] = {}
    for label, spec in config["inputs"].items():
        base = env.storage_root / RUNS / spec["stage"]
        record_bytes = (base / spec["record"]).read_bytes()
        if sha256(record_bytes) != spec["record_sha256"]:
            raise HashMismatchError(
                f"{label}: stage record {spec['record']} hash differs"
            )
        children = {
            Path(c["key"]).name: c["sha256"]
            for c in json.loads(record_bytes)["children"]
        }
        loaded[label] = {}
        for name, digest in spec["files"].items():
            data = (base / name).read_bytes()
            if sha256(data) != digest:
                raise HashMismatchError(
                    f"{label}/{name}: differs from the declared SHA-256"
                )
            if children.get(name) != digest:
                raise HashMismatchError(
                    f"{label}/{name}: differs from its stage record"
                )
            loaded[label][name] = data
    return loaded


def _parquet(data: bytes, columns: list[str] | None = None) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(data), columns=columns)


# ------------------------------------------------------------------ anchors
class Checks:
    """Collects reproduction anchors; `require` raises with the full evidence."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, name: str, expected, observed, passed: bool) -> None:
        self.items.append(
            {
                "name": name,
                "expected": _plain(expected),
                "observed": _plain(observed),
                "passed": bool(passed),
            }
        )

    def close(self, name: str, expected: float, observed: float, tol: float) -> None:
        self.add(name, expected, observed, abs(observed - expected) <= tol)

    def equal(self, name: str, expected, observed) -> None:
        self.add(name, expected, observed, expected == observed)

    def require(self) -> None:
        if not all(c["passed"] for c in self.items):
            raise AnchorFailureError(self.items)


# ------------------------------------------------------------------ game table
def _wide(frame: pd.DataFrame, value: str, name: str) -> pd.DataFrame:
    """One row per game with `<name>_home` and `<name>_away` from team-side rows."""
    if frame.duplicated(["game_id", "is_home"]).any():
        raise ValueError("look 13 predictions: duplicated (game_id, is_home)")
    home = frame[frame["is_home"]].set_index("game_id")[value].rename(f"{name}_home")
    away = frame[~frame["is_home"]].set_index("game_id")[value].rename(f"{name}_away")
    return pd.concat([home, away], axis=1, join="outer")


def assemble_games(inputs: Mapping[str, Mapping[str, bytes]], checks: Checks):
    """One frame, sorted by game_id, with actuals and the four models' team forecasts."""
    look = _parquet(inputs["look13"]["predictions.parquet"], LOOK13_COLUMNS)
    look_out = _parquet(inputs["look13"]["outcomes.parquet"])
    pairs = _parquet(inputs["phase_d"]["pairs.parquet"], PAIRS_COLUMNS)
    pairs = pairs[pairs["population"] == "fbs_fbs"]
    d_out = _parquet(inputs["phase_d"]["outcomes.parquet"])
    e_out = _parquet(inputs["phase_e_distributions"]["outcomes.parquet"])

    meta = look[look["is_home"]].drop_duplicates("game_id")
    games = (
        meta[["game_id", "season", "week"]]
        .set_index("game_id")
        .join(_wide(look, "v5", "v5_look"))
        .join(_wide(look, "blend", "blend_look"))
        .join(_wide(look, "add", "stack"))
        .sort_index()
    )
    pairs = pairs.set_index("game_id").sort_index()
    same_games = (
        games.index.is_unique
        and len(games) == len(pairs)
        and bool((games.index.to_numpy() == pairs.index.to_numpy()).all())
    )
    checks.add(
        "game_set_equal_across_look13_and_phase_d",
        len(games),
        len(pairs) if not same_games else len(games),
        same_games,
    )
    checks.require()
    if not np.isfinite(games.drop(columns=["season", "week"]).to_numpy(float)).all():
        raise ValueError("look 13 predictions: non-finite value")

    for side in ("home", "away"):
        for name, pair_col in (("v5", "v5"), ("blend", "blend_f3a_v5")):
            diff = np.abs(
                games[f"{name}_look_{side}"].to_numpy()
                - pairs[f"{pair_col}_{side}"].to_numpy()
            ).max()
            checks.close(
                f"{name}_{side}_agrees_look13_phase_d", 0.0, float(diff), TOLERANCE
            )
    games["season_pairs"] = pairs["season"].to_numpy()
    checks.equal(
        "season_week_agree_look13_phase_d",
        True,
        bool(
            (games["season_pairs"].to_numpy() == games["season"].to_numpy()).all()
            and (pairs["week"].to_numpy() == games["week"].to_numpy()).all()
        ),
    )
    games = games.drop(columns="season_pairs")
    for name in ("v5", "blend"):
        for side in ("home", "away"):
            games[f"{name}_{side}"] = games.pop(f"{name}_look_{side}")
    for name in ("f3a",):
        for side in ("home", "away"):
            games[f"{name}_{side}"] = pairs[f"{name}_{side}"].to_numpy()

    look_home = (
        look_out[look_out["is_home"]].set_index("game_id")["points"].sort_index()
    )
    look_away = (
        look_out[~look_out["is_home"]].set_index("game_id")["points"].sort_index()
    )
    sources = {
        "phase_d": d_out[d_out["game_id"].isin(games.index)]
        .set_index("game_id")
        .sort_index(),
        "phase_e": e_out.set_index("game_id").sort_index(),
    }
    same_outcome_games = all(
        len(s) == len(games)
        and bool((s.index.to_numpy() == games.index.to_numpy()).all())
        for s in sources.values()
    ) and bool(
        (look_home.index.to_numpy() == games.index.to_numpy()).all()
        and (look_away.index.to_numpy() == games.index.to_numpy()).all()
    )
    checks.equal("outcome_game_sets_agree", True, same_outcome_games)
    checks.require()
    games["actual_home"] = look_home.to_numpy(float)
    games["actual_away"] = look_away.to_numpy(float)
    if not np.isfinite(games[["actual_home", "actual_away"]].to_numpy(float)).all():
        raise ValueError("look 13 outcomes: non-finite points")
    for label, source in sources.items():
        diff = max(
            np.abs(
                source["actual_home"].to_numpy() - games["actual_home"].to_numpy()
            ).max(),
            np.abs(
                source["actual_away"].to_numpy() - games["actual_away"].to_numpy()
            ).max(),
        )
        checks.close(f"outcomes_agree_look13_{label}", 0.0, float(diff), TOLERANCE)
    return games.reset_index()


def game_metrics(games: pd.DataFrame) -> dict[str, dict[str, np.ndarray]]:
    """Per-game absolute errors: team score (mean of both sides), margin, total."""
    ah, aa = games["actual_home"].to_numpy(), games["actual_away"].to_numpy()
    out = {}
    for model in MODELS:
        ph, pa = games[f"{model}_home"].to_numpy(), games[f"{model}_away"].to_numpy()
        out[model] = {
            "team": (np.abs(ah - ph) + np.abs(aa - pa)) / 2,
            "margin": np.abs((ah - aa) - (ph - pa)),
            "total": np.abs((ah + aa) - (ph + pa)),
        }
    return out


# ------------------------------------------------------------------ anchors on registered statistics
def _block_summary(diff, blocks, index) -> dict:
    boot = scoring.block_bootstrap(diff, blocks, index)
    n = len(diff)
    mean = float(np.mean(diff))
    half = scoring.Z_95 * float(np.std(diff, ddof=1)) / math.sqrt(n)
    return {
        "gain": mean,
        "block_ci95": boot["ci95"],
        "game_level_ci95": [mean - half, mean + half],
    }


def _blocks_numeric(games: pd.DataFrame) -> np.ndarray:
    return (games["season"] * 100 + games["week"]).to_numpy()


def _blocks_phase_d(games: pd.DataFrame) -> np.ndarray:
    """Phase D labelled blocks 'season-week' (string order), its registered convention."""
    return (games["season"].astype(str) + "-" + games["week"].astype(str)).to_numpy()


def check_registered(
    games: pd.DataFrame,
    metrics: Mapping,
    inputs: Mapping[str, Mapping[str, bytes]],
    anchors: Mapping,
    checks: Checks,
) -> dict:
    """Reproduce the registered MAEs, gains and intervals the readout overlaps."""
    mean = {m: {k: float(v.mean()) for k, v in metrics[m].items()} for m in MODELS}
    checks.equal("games", anchors["games"], len(games))
    checks.equal(
        "early_season_games",
        anchors["early_games"],
        int((games["week"] <= EARLY_WEEK_MAX).sum()),
    )
    half = 0.5 * 10 ** -anchors["mae_decimals"]
    for model in ("v5", "blend"):
        for metric in METRICS:
            if anchors[model][metric] is None:  # gated on the registered value only
                continue
            checks.close(
                f"{model}_{metric}_mae_declared",
                anchors[model][metric],
                mean[model][metric],
                half,
            )

    phase_d = json.loads(inputs["phase_d"]["metrics.json"])["comparisons"]
    registered = phase_d["blend_f3a_v5"]["v5"]
    labels = _blocks_phase_d(games)
    index = scoring.block_index_matrix(labels, REPLICATES, SEED)
    for metric in METRICS:
        reg = registered[metric]
        checks.close(
            f"blend_{metric}_mae_registered",
            reg["arm_mae"],
            mean["blend"][metric],
            TOLERANCE,
        )
        checks.close(
            f"v5_{metric}_mae_registered",
            reg["comparator_mae"],
            mean["v5"][metric],
            TOLERANCE,
        )
        diff = metrics["v5"][metric] - metrics["blend"][metric]
        got = _block_summary(diff, labels, index)
        checks.close(
            f"blend_over_v5_{metric}_gain", reg["mean_diff"], got["gain"], TOLERANCE
        )
        for end, name in enumerate(("lower", "upper")):
            checks.close(
                f"blend_over_v5_{metric}_block_{name}",
                reg["block_ci95"][end],
                got["block_ci95"][end],
                TOLERANCE,
            )
            checks.close(
                f"blend_over_v5_{metric}_game_{name}",
                reg["game_level_ci95"][end],
                got["game_level_ci95"][end],
                TOLERANCE,
            )
    f3a_registered = phase_d["f3a"]["v5"]
    for metric in METRICS:
        checks.close(
            f"f3a_{metric}_mae_registered",
            f3a_registered[metric]["arm_mae"],
            mean["f3a"][metric],
            TOLERANCE,
        )

    h_add = json.loads(inputs["look13"]["evaluation.json"])["comparisons"]["H_add"]
    blocks = _blocks_numeric(games)
    shared = scoring.block_index_matrix(blocks, REPLICATES, SEED)
    stack_gain = _block_summary(
        metrics["blend"]["team"] - metrics["stack"]["team"], blocks, shared
    )
    h_half = 0.5 * 10 ** -anchors["h_add_decimals"]
    checks.close(
        "h_add_gain_declared", anchors["h_add_gain"], stack_gain["gain"], h_half
    )
    checks.close("h_add_gain_registered", h_add["gain"], stack_gain["gain"], TOLERANCE)
    checks.close(
        "h_add_lower_registered", h_add["L"], stack_gain["block_ci95"][0], TOLERANCE
    )
    checks.close(
        "h_add_upper_registered", h_add["R"], stack_gain["block_ci95"][1], TOLERANCE
    )
    return {"phase_d_blend_over_v5": registered, "h_add": h_add}


# ------------------------------------------------------------------ tables
def _pct(gain: float, reference: float) -> float:
    return 100.0 * gain / reference


def _table_block(metrics: Mapping, mask: np.ndarray) -> dict:
    mae = {m: {k: float(v[mask].mean()) for k, v in metrics[m].items()} for m in MODELS}
    rows = []
    for model in MODELS:
        row = {"model": MODEL_LABELS[model]}
        for metric in METRICS:
            gain = mae["v5"][metric] - mae[model][metric]
            row[f"{metric}_mae"] = mae[model][metric]
            row[f"{metric}_gain_vs_v5"] = gain
            row[f"{metric}_pct_vs_v5"] = _pct(gain, mae["v5"][metric])
        rows.append(row)
    stack_over_blend = {}
    for metric in METRICS:
        gain = mae["blend"][metric] - mae["stack"][metric]
        stack_over_blend[metric] = {
            "gain": gain,
            "pct": _pct(gain, mae["blend"][metric]),
        }
    return {
        "n_games": int(mask.sum()),
        "rows": rows,
        "stack_over_blend": stack_over_blend,
    }


def table_t1(metrics, games) -> dict:
    return _table_block(metrics, np.ones(len(games), bool))


def table_t2(metrics, games) -> dict:
    return {
        str(season): _table_block(metrics, (games["season"] == season).to_numpy())
        for season in SEASONS
    }


def table_t3(metrics, games) -> dict:
    early = (games["week"] <= EARLY_WEEK_MAX).to_numpy()
    return {
        "weeks_le_4": _table_block(metrics, early),
        "weeks_gt_4": _table_block(metrics, ~early),
    }


PAIRS = (
    ("blend_over_v5", "v5", "blend"),
    ("stack_over_v5", "v5", "stack"),
    ("stack_over_blend", "blend", "stack"),
)


def table_t4(metrics, games, registered: Mapping) -> dict:
    blocks = _blocks_numeric(games)
    index = scoring.block_index_matrix(blocks, REPLICATES, SEED)
    rows = []
    for pair, reference, challenger in PAIRS:
        for metric in METRICS:
            diff = metrics[reference][metric] - metrics[challenger][metric]
            got = _block_summary(diff, blocks, index)
            row = {"pair": pair, "metric": metric, **got, "registered": None}
            if pair == "blend_over_v5":
                reg = registered["phase_d_blend_over_v5"][metric]
                row["registered"] = {
                    "source": "Phase D look 11 comparison blend_f3a_v5 vs v5",
                    "block_convention": "season-week string labels",
                    "gain": reg["mean_diff"],
                    "block_ci95": reg["block_ci95"],
                    "game_level_ci95": reg["game_level_ci95"],
                }
            if pair == "stack_over_blend" and metric == "team":
                reg = registered["h_add"]
                row["registered"] = {
                    "source": "E2 look 13 H_add",
                    "block_convention": "season * 100 + week",
                    "gain": reg["gain"],
                    "block_ci95": [reg["L"], reg["R"]],
                }
            rows.append(row)
    return {
        "index": {
            "replicates": REPLICATES,
            "seed": SEED,
            "blocks": int(len(np.unique(blocks))),
            "block_label": "season * 100 + week",
            "shared": True,
        },
        "gain_sign": "reference MAE minus challenger MAE; positive favors the challenger",
        "rows": rows,
    }


T5_ARMS = (
    ("V5", "V5 forecast mean with its stored sigma"),
    ("A", "frozen blend mean"),
    ("B", "frozen blend mean"),
)


def table_t5(games, inputs: Mapping, checks: Checks) -> dict:
    """Registered Phase E rows; log loss and Brier recomputed from the frozen probabilities."""
    metrics = json.loads(inputs["phase_e_distributions"]["metrics.json"])
    rows_in = _parquet(
        inputs["phase_e_distributions"]["forecast_rows.parquet"],
        ["game_id", "V5_win_prob", "A_win_prob", "B_win_prob"],
    ).sort_values("game_id")
    final = _parquet(
        inputs["phase_e_finalists"]["paired_rows.parquet"],
        ["game_id", "V5_win_prob", "B_win_prob"],
    ).sort_values("game_id")
    checks.equal(
        "finalist_games_equal_forecast_games",
        True,
        bool((final["game_id"].to_numpy() == rows_in["game_id"].to_numpy()).all()),
    )
    checks.require()
    checks.equal(
        "game_ids_agree_phase_e_look13",
        True,
        bool((rows_in["game_id"].to_numpy() == games["game_id"].to_numpy()).all()),
    )
    checks.require()
    for arm in ("V5", "B"):
        checks.close(
            f"finalist_{arm}_probability_agrees_distributions",
            0.0,
            float(
                np.abs(
                    final[f"{arm}_win_prob"].to_numpy()
                    - rows_in[f"{arm}_win_prob"].to_numpy()
                ).max()
            ),
            TOLERANCE,
        )
    won = (games["actual_home"] > games["actual_away"]).to_numpy(float)
    rows = []
    for arm, mean_source in T5_ARMS:
        registered = metrics["arms"][arm]
        probability = rows_in[f"{arm}_win_prob"].to_numpy()
        log_loss = float(scoring.log_loss(probability, won).mean())
        brier = float(scoring.brier(probability, won).mean())
        checks.close(
            f"phase_e_{arm}_log_loss", registered["log_loss"], log_loss, TOLERANCE
        )
        checks.close(f"phase_e_{arm}_brier", registered["brier"], brier, TOLERANCE)
        row = {
            "arm": arm,
            "forecast_mean": mean_source,
            "n": registered["n"],
            "log_loss": log_loss,
            "brier": brier,
            "crps_mean": registered["crps_mean"],
            "recalibration_slope": registered["recalibration_slope"],
            "recalibration_intercept": registered["recalibration_intercept"],
            "coverage_90": registered["coverage"],
            "mean_width_90": registered["mean_width"],
        }
        if arm != "V5":
            comparison = metrics["comparisons"][f"{arm}>V5"]
            row["registered_gain_vs_v5"] = {
                "crps": {
                    "mean": comparison["mean"],
                    "block_ci95": comparison["block_ci95"],
                },
                "log_loss": {
                    "mean": comparison["log_loss"]["mean"],
                    "block_ci95": comparison["log_loss"]["block_ci95"],
                },
                "brier": {
                    "mean": comparison["brier"]["mean"],
                    "block_ci95": comparison["brier"]["block_ci95"],
                },
            }
        rows.append(row)
    return {
        "mean_statement": "V5 uses its own forecast mean and stored-sigma Gaussian; "
        "arms A and B use the frozen blend mean",
        "no_probabilistic_evaluation": ["F3-A", "Stack"],
        "rows": rows,
    }


def _lower_or_higher(pct: float) -> str:
    return f"{abs(pct):.1f}% {'lower' if pct >= 0 else 'higher'}"


def table_t6(t1: Mapping) -> dict:
    rows = {r["model"]: r for r in t1["rows"]}
    out_rows = []
    for model in ("V5", "Blend", "Stack"):
        row = rows[model]
        out_rows.append(
            {
                "model": model,
                "margin_miss_points": row["margin_mae"],
                "margin_pct_vs_v5": row["margin_pct_vs_v5"],
                "total_miss_points": row["total_mae"],
                "total_pct_vs_v5": row["total_pct_vs_v5"],
            }
        )
    lines = []
    for metric, label in (("margin", "winning margin"), ("total", "combined total")):
        lines.append(
            f"On a game's {label}, the average miss is "
            f"{rows['V5'][f'{metric}_mae']:.2f} points for V5, "
            f"{rows['Blend'][f'{metric}_mae']:.2f} for the blend "
            f"({_lower_or_higher(rows['Blend'][f'{metric}_pct_vs_v5'])} than V5) and "
            f"{rows['Stack'][f'{metric}_mae']:.2f} for the stack "
            f"({_lower_or_higher(rows['Stack'][f'{metric}_pct_vs_v5'])} than V5)."
        )
    lines.append(
        "These are 2022\u20132025 development-season figures: exploratory, produced "
        "after look 13, not independent confirmation, and with no effect on any "
        "disposition."
    )
    return {
        "measure": "average miss on a team's final score, by margin and by total",
        "rows": out_rows,
        "reading": lines,
    }


def compute(games: pd.DataFrame, inputs: Mapping, anchors: Mapping) -> dict:
    """The scorecard and every anchor check; raises AnchorFailureError before any table."""
    checks = Checks()
    metrics = game_metrics(games)
    registered = check_registered(games, metrics, inputs, anchors, checks)
    t5 = table_t5(games, inputs, checks)
    checks.require()
    t1 = table_t1(metrics, games)
    tables = {
        "T1": t1,
        "T2": table_t2(metrics, games),
        "T3": table_t3(metrics, games),
        "T4": table_t4(metrics, games, registered),
        "T5": t5,
        "T6": table_t6(t1),
    }
    return {
        "banner": BANNER,
        "tables": {
            key: {"title": TABLES[key], "banner": BANNER, "content": value}
            for key, value in tables.items()
        },
        "anchors": checks.items,
    }


def build_scorecard(env: Env, config: Mapping) -> dict:
    inputs = verify_inputs(env, config)
    checks = Checks()
    games = assemble_games(inputs, checks)
    try:
        result = compute(games, inputs, config["anchors"])
    except AnchorFailureError as failure:
        raise AnchorFailureError(checks.items + failure.checks) from None
    result["anchors"] = checks.items + result["anchors"]
    return result


# ------------------------------------------------------------------ rendering
def _fmt(value, digits=3) -> str:
    return f"{value:.{digits}f}"


def _md_table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines + [""]


def _t1_lines(block: Mapping) -> list[str]:
    header = ["Model"]
    for metric in METRICS:
        label = METRIC_LABELS[metric]
        header += [label, "gain vs V5", "% vs V5"]
    rows = []
    for row in block["rows"]:
        cells = [row["model"]]
        for metric in METRICS:
            cells += [
                _fmt(row[f"{metric}_mae"], 4),
                _fmt(row[f"{metric}_gain_vs_v5"]),
                _fmt(row[f"{metric}_pct_vs_v5"], 2),
            ]
        rows.append(cells)
    sob = block["stack_over_blend"]
    rows.append(
        ["Stack over blend"]
        + [
            cell
            for metric in METRICS
            for cell in ("", _fmt(sob[metric]["gain"]), _fmt(sob[metric]["pct"], 2))
        ]
    )
    return [f"{block['n_games']} games", ""] + _md_table(header, rows)


def _interval(pair) -> str:
    return f"[{_fmt(pair[0])}, {_fmt(pair[1])}]"


def render_markdown(result: Mapping) -> bytes:
    t = {k: v["content"] for k, v in result["tables"].items()}
    out = ["# Historical scorecard", "", f"> {BANNER}", ""]

    def heading(key: str) -> None:
        out.extend(
            [f"## {key}: {result['tables'][key]['title']}", "", f"> {BANNER}", ""]
        )

    heading("T1")
    out += _t1_lines(t["T1"])
    heading("T2")
    for season, block in t["T2"].items():
        out += [f"### {season}", ""] + _t1_lines(block)
    heading("T3")
    for name, block in t["T3"].items():
        out += [f"### {name}", ""] + _t1_lines(block)
    heading("T4")
    idx = t["T4"]["index"]
    out += [
        f"{idx['replicates']} replicates over {idx['blocks']} blocks "
        f"({idx['block_label']}), seed {idx['seed']}, one shared index. "
        f"Gain: {t['T4']['gain_sign']}.",
        "",
    ]
    rows = []
    for r in t["T4"]["rows"]:
        reg = r["registered"]
        rows.append(
            [
                r["pair"],
                r["metric"],
                _fmt(r["gain"], 4),
                _interval(r["block_ci95"]),
                _interval(r["game_level_ci95"]),
                "none"
                if reg is None
                else f"{_interval(reg['block_ci95'])} ({reg['source']})",
            ]
        )
    out += _md_table(
        [
            "Pair",
            "Metric",
            "Gain",
            "Block 95%",
            "Game-level 95%",
            "Registered block 95%",
        ],
        rows,
    )
    heading("T5")
    out += [t["T5"]["mean_statement"] + ".", ""]
    rows = [
        [
            r["arm"],
            r["forecast_mean"],
            _fmt(r["log_loss"], 4),
            _fmt(r["brier"], 4),
            _fmt(r["crps_mean"], 3),
            _fmt(r["recalibration_slope"], 3),
            _fmt(r["coverage_90"], 3),
        ]
        for r in t["T5"]["rows"]
    ]
    out += _md_table(
        ["Arm", "Forecast mean", "Log loss", "Brier", "CRPS", "Slope", "90% coverage"],
        rows,
    )
    out += ["No probabilistic evaluation exists for F3-A or the stack.", ""]
    heading("T6")
    rows = [
        [
            r["model"],
            _fmt(r["margin_miss_points"], 2),
            _fmt(r["margin_pct_vs_v5"], 1),
            _fmt(r["total_miss_points"], 2),
            _fmt(r["total_pct_vs_v5"], 1),
        ]
        for r in t["T6"]["rows"]
    ]
    out += _md_table(
        ["Model", "Margin miss (points)", "% vs V5", "Total miss (points)", "% vs V5"],
        rows,
    )
    out += [f"- {line}" for line in t["T6"]["reading"]] + [""]
    return "\n".join(out).encode()


# ------------------------------------------------------------------ ledger and storage
def count_ledger(env: Env) -> int:
    """Looks in the ledger: entries 000001..N must be contiguous."""
    directory = env.storage_root / LEDGER / PROTOCOL_ID
    names = sorted(p.name for p in directory.glob("*.json"))
    expected = [f"{i:06d}.json" for i in range(1, len(names) + 1)]
    if names != expected:
        raise LedgerCountError(f"ledger entries are not contiguous: {names}")
    return len(names)


def require_ledger(env: Env, config: Mapping) -> int:
    looks = count_ledger(env)
    if looks != config["ledger"]["expected_looks"]:
        raise LedgerCountError(
            f"ledger holds {looks} looks; expected {config['ledger']['expected_looks']}"
        )
    return looks


def readout_id(commit: str) -> str:
    return f"historical-scorecard-{commit[:12]}"


def _create_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)


def _register_entries(env: Env) -> list[tuple[dict, str]]:
    directory = env.storage_root / REGISTER
    out = []
    for path in sorted(directory.glob("*.json")) if directory.exists() else []:
        data = path.read_bytes()
        out.append((json.loads(data), sha256(data)))
    return out


def build_outputs(
    env: Env, config: Mapping, commit: str, looks: int
) -> dict[str, bytes]:
    """Deterministic bytes of every output; the receipt names the other two."""
    result = build_scorecard(env, config)
    scorecard = canonical_bytes(result)
    markdown = render_markdown(result)
    receipt = {
        "schema_version": "historical_scorecard_receipt_v1",
        "readout_id": readout_id(commit),
        "clause": CLAUSE,
        "statement": BANNER,
        "code_commit": commit,
        "declaration": {
            "path": CONFIG_IN_REPO,
            "sha256": sha256(env.config_path.read_bytes()),
        },
        "inputs": config["inputs"],
        "modules": config["modules"],
        "outputs": {
            name: {"sha256": sha256(data), "size": len(data)}
            for name, data in (
                ("scorecard.json", scorecard),
                ("scorecard.md", markdown),
            )
        },
        "anchors_passed": len(result["anchors"]),
        "ledger": {
            "protocol_id": PROTOCOL_ID,
            "looks_before": looks,
            "looks_after": looks,
        },
        "command": "uv run python scripts/research/historical_scorecard.py "
        "--lab-root <lab-root> run",
    }
    return {
        "scorecard.json": scorecard,
        "scorecard.md": markdown,
        "receipt.json": canonical_bytes(receipt) + b"\n",
    }


def _preflight(env: Env, commit: str | None) -> tuple[str, dict, int]:
    head = env.commit()
    commit = commit or head
    config = load_declaration(env, commit)
    return commit, config, require_ledger(env, config)


def run(env: Env) -> dict:
    """Write the readout from the clean declaration commit; refuses to overwrite."""
    commit, config, looks = _preflight(env, None)
    target = env.storage_root / READOUTS / readout_id(commit)
    if target.exists():
        raise OverwriteRefusedError(f"{target.name} already exists")
    try:
        outputs = build_outputs(env, config, commit, looks)
    except AnchorFailureError as failure:
        _create_once(
            env.storage_root
            / READOUTS
            / f"{readout_id(commit)}-anchor-failure"
            / "anchors.json",
            canonical_bytes({"code_commit": commit, "checks": failure.checks}) + b"\n",
        )
        raise
    try:
        target.mkdir(parents=True)
    except FileExistsError:
        raise OverwriteRefusedError(f"{target.name} already exists") from None
    for name in OUTPUT_NAMES:
        _create_once(target / name, outputs[name])
    chain = _register_entries(env)
    entry = {
        "schema_version": "readout_register_entry_v1",
        "readout_id": readout_id(commit),
        "clause": CLAUSE,
        "code_commit": commit,
        "receipt_key": f"{READOUTS}/{readout_id(commit)}/receipt.json",
        "receipt_sha256": sha256(outputs["receipt.json"]),
        "sequence": len(chain) + 1,
        "previous_entry_sha256": chain[-1][1] if chain else None,
    }
    _create_once(
        env.storage_root / REGISTER / f"{entry['sequence']:06d}.json",
        canonical_bytes(entry) + b"\n",
    )
    if count_ledger(env) != looks:
        raise LedgerCountError("the ledger changed during the readout")
    return {
        "readout_id": entry["readout_id"],
        "outputs": {n: sha256(d) for n, d in outputs.items()},
        "ledger_looks": looks,
    }


def report(env: Env, commit: str | None = None) -> dict:
    """Recompute and require byte-identical stored outputs; writes nothing."""
    commit, config, looks = _preflight(env, commit)
    target = env.storage_root / READOUTS / readout_id(commit)
    outputs = build_outputs(env, config, commit, looks)
    for name in OUTPUT_NAMES:
        stored = (target / name).read_bytes() if (target / name).exists() else None
        if stored != outputs[name]:
            raise ReportMismatchError(f"{name} differs from the recomputation")
    registered = {e["receipt_sha256"] for e, _ in _register_entries(env)}
    if sha256(outputs["receipt.json"]) not in registered:
        raise ReportMismatchError("the readout register has no entry for this receipt")
    return {
        "readout_id": readout_id(commit),
        "identical": True,
        "outputs": {n: sha256(d) for n, d in outputs.items()},
        "ledger_looks": looks,
    }


# ------------------------------------------------------------------ command line
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("declare")
    commands.add_parser("run")
    sub = commands.add_parser("report")
    sub.add_argument("--commit", help="declaration commit of the stored readout")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    env = Env.real(args.lab_root)
    if args.command == "declare":
        result = declare(env)
    elif args.command == "run":
        result = run(env)
    else:
        if args.commit and not re.fullmatch(r"[0-9a-f]{40}", args.commit):
            parser.error("--commit must be a 40-hex SHA")
        result = report(env, args.commit)
    print(json.dumps(_plain(result), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
