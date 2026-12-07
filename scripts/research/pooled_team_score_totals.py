"""Pooled team-score totals diagnostic (S1 additive, S2 log-link) against V5.

Contract: docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md.
`power` fits no candidate and writes nothing. `score` registers a ledger look
before any candidate fit and writes create-once lab outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.optimize import minimize
from sklearn.linear_model import Ridge

from cks_picks_cfb.forecast.heads import FEATURES, _design, _fit_one
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    canonical_json,
    open_research_storage,
    sha256,
)
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    block_bootstrap,
    block_index_matrix,
    mde,
    paired_summary,
)
from scripts.research import verify_v5_total_replay
from scripts.research.replay_frozen_p3 import SEASONS
from scripts.research.verify_v5_total_replay import (
    HEADLINE,
    KEYS,
    Baseline,
    load_baseline_frame,
    read_frame,
)

WINDOWS = {"selection": (2018, 2019, 2021), "headline": HEADLINE}
ALPHA = 10.0
FLOOR = 1e-6
TEAM_FEATURES = ("own_offense", "opp_defense", "role")
ARMS = ("v5", "s1", "s2", "train_mean")
HEADLINE_FBS_FBS = 2998
ADVANCE_GAIN = 0.20
CLOSE_GAIN = 0.05
CORRELATION_BAND = 0.03
FAMILY = "v6_pooled_team_score_totals"
CONTRACT = "docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md#results"


def _file_sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def population(games: pd.DataFrame) -> pd.Series:
    fbs = games.home_fbs.astype(int) + games.away_fbs.astype(int)
    return fbs.map({2: "fbs_fbs", 1: "fbs_fcs", 0: "other"})


def long_rows(games: pd.DataFrame) -> pd.DataFrame:
    """Two team-game rows per game; role +1 home offense, -1 away offense."""
    half_total, half_margin = games.offset_total / 2, games.offset_margin / 2
    home = games[KEYS].assign(
        own_offense=games.home_offense,
        opp_defense=games.away_defense,
        role=1.0,
        points=games.home_points,
        offset=half_total + half_margin,
    )
    away = games[KEYS].assign(
        own_offense=games.away_offense,
        opp_defense=games.home_defense,
        role=-1.0,
        points=games.away_points,
        offset=half_total - half_margin,
    )
    return pd.concat([home, away], ignore_index=True)


def fit_s2(
    x: np.ndarray, points: np.ndarray, offset: np.ndarray
) -> tuple[np.ndarray, dict]:
    """Minimize sum (points - offset - exp(b0 + x b))^2 + alpha |b|^2, b0 free."""
    n = len(points)
    design = np.column_stack([np.ones(n), x])
    penalty = np.r_[0.0, np.full(x.shape[1], ALPHA)]

    def objective(theta):
        # Overlong trial steps can overflow; the line search backtracks from inf.
        with np.errstate(all="ignore"):
            mu = np.exp(design @ theta)
            residual = points - offset - mu
            value = residual @ residual + penalty @ theta**2
            gradient = -2 * design.T @ (residual * mu) + 2 * penalty * theta
        return value / n, gradient / n  # rescaled for conditioning; same minimizer

    start = np.r_[
        np.log(max(float(np.mean(points - offset)), 1.0)), np.zeros(x.shape[1])
    ]
    result = minimize(
        objective,
        start,
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": 10_000, "ftol": 1e-12, "gtol": 1e-8},
    )
    if not result.success or not np.isfinite(result.x).all():
        raise RuntimeError(f"S2 failed to converge: {result.message}")
    return result.x, {"iterations": int(result.nit), "objective": float(result.fun * n)}


def team_scores(rows: pd.DataFrame, arm: str) -> pd.DataFrame:
    """Pivot an arm's team-row predictions to one row per game, keyed by KEYS."""
    pairing = rows.groupby(KEYS).role.agg(["size", "sum"])
    if not (pairing["size"].eq(2) & pairing["sum"].eq(0)).all():
        raise ValueError("Each game needs exactly one home and one away row")
    home = rows.loc[rows.role.eq(1.0)].set_index(KEYS)[arm]
    away = rows.loc[rows.role.eq(-1.0)].set_index(KEYS)[arm].reindex(home.index)
    return pd.DataFrame(
        {f"{arm}_home": home, f"{arm}_away": away, f"{arm}_total": home + away}
    )


def baseline_fold(frame: pd.DataFrame, season: int) -> tuple[pd.DataFrame, dict]:
    """V5 bridge, training-mean comparator and the declared slice threshold."""
    train = frame.loc[frame.season.lt(season)]
    test = frame.loc[frame.season.eq(season)].copy()
    if train.empty or test.empty:
        raise ValueError(f"Fold {season} lacks training or test games")

    def v5(target: str, rows: pd.DataFrame) -> np.ndarray:
        signal, _ = _fit_one(
            train, rows, target=target, alpha=ALPHA, floor=FLOOR, features=FEATURES
        )
        return signal + rows[f"offset_{target}"].to_numpy(float)

    train_fbs = train.loc[population(train).eq("fbs_fbs")]
    threshold = float(np.percentile(v5("total", train_fbs), 75))
    test["v5_total"] = v5("total", test)
    test["v5_margin"] = v5("margin", test)
    test["v5_home"] = (test.v5_total + test.v5_margin) / 2
    test["v5_away"] = (test.v5_total - test.v5_margin) / 2
    test["train_mean_total"] = float(train.actual_total.mean())
    test["high_forecast_total"] = test.v5_total > threshold
    test["slice_threshold"] = threshold
    info = {
        "season": season,
        "training_seasons": sorted(int(s) for s in train.season.unique()),
        "training_games": len(train),
        "slice_threshold": threshold,
    }
    return test, info


def candidate_fold(frame: pd.DataFrame, season: int) -> tuple[pd.DataFrame, dict]:
    """S1 and S2 team-score fits on strictly earlier seasons, one row per game."""
    train = long_rows(frame.loc[frame.season.lt(season)])
    test = long_rows(frame.loc[frame.season.eq(season)])
    x_train, x_test, _ = _design(train, test, floor=FLOOR, features=TEAM_FEATURES)
    points, offset = train.points.to_numpy(float), train.offset.to_numpy(float)
    s1 = Ridge(alpha=ALPHA).fit(x_train, points - offset)
    theta, info = fit_s2(x_train, points, offset)
    rows = test.assign(
        s1=test.offset + s1.predict(x_test),
        s2=test.offset + np.exp(theta[0] + x_test @ theta[1:]),
    )
    games = team_scores(rows, "s1").join(team_scores(rows, "s2"), validate="1:1")
    return games, {"season": season, "s1_role_coef": float(s1.coef_[-1]), **info}


def comparators(
    frame: pd.DataFrame, seasons: tuple[int, ...]
) -> tuple[pd.DataFrame, list[dict]]:
    games, infos = zip(*(baseline_fold(frame, season) for season in seasons))
    return pd.concat(games, ignore_index=True), list(infos)


def score_window(
    frame: pd.DataFrame, seasons: tuple[int, ...]
) -> tuple[pd.DataFrame, list[dict]]:
    """Every arm on every validation game of the window, with invariant checks."""
    if not set(frame.season) <= set(SEASONS) or not set(seasons) <= set(frame.season):
        raise ValueError("Frame or window seasons outside the development window")
    if frame.duplicated(KEYS).any():
        raise ValueError("Duplicate game keys")
    base, infos = comparators(frame, seasons)
    candidates = [candidate_fold(frame, season) for season in seasons]
    fitted = pd.concat([games for games, _ in candidates])
    results = base.merge(
        fitted.reset_index(), on=KEYS, how="outer", validate="1:1", indicator=True
    )
    if not results.pop("_merge").eq("both").all():
        raise ValueError("Arms cover different game keys")
    for info, (_, fit) in zip(infos, candidates):
        info.update(fit)
    results["population"] = population(results)
    numeric = results[[f"{arm}_total" for arm in ARMS] + ["v5_margin"]]
    if not np.isfinite(numeric.to_numpy(float)).all():
        raise ValueError("Nonfinite prediction")
    for arm in ("v5", "s1", "s2"):
        total = results[f"{arm}_home"] + results[f"{arm}_away"]
        if not np.allclose(total, results[f"{arm}_total"], rtol=0, atol=1e-9):
            raise ValueError(f"{arm} total differs from the sum of team scores")
    if not set(results.season) <= set(seasons):
        raise ValueError("Scored season outside the window")
    return results.sort_values(KEYS, ignore_index=True), infos


def check_parity(games: pd.DataFrame, stored: pd.DataFrame) -> dict:
    """Headline V5 total and margin must match the stored forecasts to 1e-9."""
    games = games.assign(population=population(games))
    maxima = {}
    for target in ("total", "margin"):
        paired = games[KEYS + [f"v5_{target}", "population"]].merge(
            stored.loc[stored.target.eq(target)],
            on=KEYS,
            how="outer",
            validate="one_to_one",
            indicator=True,
        )
        if (
            not paired._merge.eq("both").all()
            or len(paired) != 3483
            or paired.population.eq("fbs_fbs").sum() != HEADLINE_FBS_FBS
        ):
            raise ValueError(f"V5 {target} game-key or population mismatch")
        gap = (paired[f"v5_{target}"] - paired.prediction).abs().to_numpy(float)
        if not np.isfinite(gap).all() or gap.max() > 1e-9:
            raise ValueError(f"V5 {target} parity failed: {gap.max()}")
        maxima[target] = float(gap.max())
    return maxima


def _corr(prediction: pd.Series, actual: pd.Series) -> float | None:
    if len(prediction) < 2 or prediction.std() == 0:
        return None
    return float(np.corrcoef(prediction, actual)[0, 1])


def _team_errors(rows: pd.DataFrame, arm: str) -> dict:
    home = rows[f"{arm}_home"] - rows.home_points
    away = rows[f"{arm}_away"] - rows.away_points
    out = {}
    for name, error in (
        ("pooled", pd.concat([home, away])),
        ("home", home),
        ("away", away),
    ):
        out[name] = {
            "mae": float(error.abs().mean()),
            "mean_signed": float(error.mean()),
        }
    return out


def population_metrics(rows: pd.DataFrame) -> dict:
    errors = {arm: (rows[f"{arm}_total"] - rows.actual_total).abs() for arm in ARMS}
    gains = {arm: errors["v5"] - errors[arm] for arm in ARMS[1:]}
    blocks = (rows.season.astype(str) + "-" + rows.week.astype(str)).to_numpy()
    index = block_index_matrix(blocks, 2000, DEFAULT_SEED)
    slices = {}
    for name, mask in (
        ("inside", rows.high_forecast_total),
        ("outside", ~rows.high_forecast_total),
    ):
        slices[name] = {"n": int(mask.sum())}
        for arm in ("s1", "s2"):
            gain = gains[arm][mask]
            slices[name][f"{arm}_gain"] = float(gain.mean()) if len(gain) else None
            slices[name][f"{arm}_gain_game_se"] = (
                float(gain.std() / np.sqrt(len(gain))) if len(gain) > 1 else None
            )
    return {
        "games": len(rows),
        "games_by_season": {
            str(s): int(n) for s, n in rows.season.value_counts().items()
        },
        "arms": {
            arm: {
                "total_mae": float(errors[arm].mean()),
                "predicted_total_sd": float(rows[f"{arm}_total"].std()),
                "correlation_with_actual": _corr(
                    rows[f"{arm}_total"], rows.actual_total
                ),
            }
            for arm in ARMS
        },
        "gains_vs_v5": {
            arm: paired_summary(
                gain,
                blocks,
                index,
                rows.home_team,
                rows.away_team,
                n_target=HEADLINE_FBS_FBS,
            )
            for arm, gain in gains.items()
        },
        "by_season": {
            str(season): {
                "n": int(mask.sum()),
                "mae": {arm: float(errors[arm][mask].mean()) for arm in ARMS},
                "gain": {arm: float(gains[arm][mask].mean()) for arm in gains},
            }
            for season, mask in (
                (s, rows.season.eq(s)) for s in sorted(rows.season.unique())
            )
        },
        "team_scores": {arm: _team_errors(rows, arm) for arm in ("v5", "s1", "s2")},
        "high_forecast_total_slice": slices,
    }


def metrics(results: pd.DataFrame, window: str) -> dict:
    out = {
        population_name: population_metrics(rows.reset_index(drop=True))
        for population_name, rows in results.groupby("population")
        if population_name != "other" and len(rows) > 1
    }
    s2 = out["fbs_fbs"]
    gain = s2["gains_vs_v5"]["s2"]["mean_diff"]
    corr_s2 = s2["arms"]["s2"]["correlation_with_actual"]
    corr_v5 = s2["arms"]["v5"]["correlation_with_actual"]
    return {
        "window": window,
        "seasons": list(WINDOWS[window]),
        "populations": out,
        "s2_decision_components_fbs_fbs": {
            "gain": gain,
            "block_ci_lower_above_zero": s2["gains_vs_v5"]["s2"]["block_ci95"][0] > 0,
            "gain_at_least_advance": gain >= ADVANCE_GAIN,
            "gain_below_close": gain < CLOSE_GAIN,
            "correlation_within_band": (
                None
                if corr_s2 is None or corr_v5 is None
                else abs(corr_s2 - corr_v5) <= CORRELATION_BAND
            ),
        },
    }


def _hashes(baseline: Baseline) -> dict:
    return {
        "runner_sha256": _file_sha256(__file__),
        "baseline_loader_sha256": _file_sha256(verify_v5_total_replay.__file__),
        "input_and_recipe_sha256": {
            ref["path"]: ref["sha256"] for ref in baseline.refs
        },
    }


def power(baseline: Baseline) -> dict:
    """Proxy power from V5 vs the training mean; fits no candidate."""
    games, _ = comparators(baseline.frame, WINDOWS["selection"])
    rows = games.loc[population(games).eq("fbs_fbs")]
    diff = (rows.v5_total - rows.actual_total).abs() - (
        rows.train_mean_total - rows.actual_total
    ).abs()
    blocks = (rows.season.astype(str) + "-" + rows.week.astype(str)).to_numpy()
    block_se = block_bootstrap(
        diff, blocks, block_index_matrix(blocks, 2000, DEFAULT_SEED)
    )["se"]
    n = len(rows)
    projected = mde(block_se, n, n_target=HEADLINE_FBS_FBS)
    return {
        "basis": "proxy: |V5 total error| - |training-mean total error|, "
        "selection window FBS-vs-FBS; no candidate fitted",
        "n_selection": n,
        "mean_diff": float(diff.mean()),
        "per_game_sd": float(diff.std(ddof=1)),
        "season_week_block_se": block_se,
        "mde_at_selection_n": mde(block_se, n),
        "mde_projected_headline_fbs_fbs": projected,
        "n_target": HEADLINE_FBS_FBS,
        "advance_threshold": ADVANCE_GAIN,
        "advance_threshold_below_projected_mde": ADVANCE_GAIN < projected,
        **_hashes(baseline),
    }


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ledger.REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout


def score(window: str, root: Path) -> dict:
    if _git("status", "--porcelain", "--untracked-files=all").strip():
        raise RuntimeError("Working tree is not clean; commit before scoring")
    commit = _git("rev-parse", "HEAD").strip()
    storage = open_research_storage()
    baseline = load_baseline_frame(root)
    seasons = WINDOWS[window]
    identity = f"pooled-team-score-totals-{window}-{commit[:12]}"
    prefix = f"ratings-lab/v1/runs/{identity}/"
    hashes = _hashes(baseline)
    parity = None
    if window == "headline":  # comparator parity before any look or candidate fit
        stored = read_frame(
            baseline.predictions, KEYS + ["target", "prediction"], HEADLINE
        )
        parity = check_parity(comparators(baseline.frame, seasons)[0], stored)

    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    looks = ledger.read_all(storage, protocol_id)
    if any(entry["run_id"] == identity for entry in looks):
        raise ValueError(f"{identity} already registered a look; refusing a re-run")
    look = ledger.append(
        storage,
        ledger.LedgerEntry(
            run_id=identity,
            commit=commit,
            protocol_hash=sha256(protocol_bytes),
            family=FAMILY,
            arm="s2",
            look_count=len(looks) + 1,
            protocol_id=protocol_id,
            metadata={
                "window": window,
                "seasons": list(seasons),
                "populations": ["fbs_fbs", "fbs_fcs"],
                "contract_results": CONTRACT,
                "control_arms": ["s1", "training_mean"],
                "output_prefix": prefix,
                **hashes,
            },
        ),
    )

    results, folds = score_window(baseline.frame, seasons)
    columns = KEYS + [
        "home_team",
        "away_team",
        "population",
        "home_points",
        "away_points",
        "actual_total",
        *(f"v5_{c}" for c in ("total", "margin", "home", "away")),
        *(f"{arm}_{c}" for arm in ("s1", "s2") for c in ("total", "home", "away")),
        "train_mean_total",
        "high_forecast_total",
        "slice_threshold",
    ]
    buffer = io.BytesIO()
    results[columns].to_parquet(buffer, index=False)
    children = [
        storage.write(key=f"{prefix}predictions.parquet", data=buffer.getvalue()),
        storage.write(
            key=f"{prefix}metrics.json", data=canonical_json(metrics(results, window))
        ),
    ]
    stage = storage.publish_stage(
        stage="scoring",
        identity=identity,
        children=children,
        metadata={
            "ledger_look": look.as_dict(),
            "commit": commit,
            "folds": folds,
            "parity_max_absolute_difference": parity,
            **hashes,
        },
    )
    return {
        "identity": identity,
        "outputs": [ref.as_dict() for ref in (*children, stage)],
        "ledger_look": look.as_dict(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("power", help="proxy power; fits no candidate, writes nothing")
    run = commands.add_parser("score", help="register a ledger look and score")
    run.add_argument("--window", choices=sorted(WINDOWS), required=True)
    args = parser.parse_args()
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    if args.command == "power":
        result = power(load_baseline_frame(root))
    else:
        result = score(args.window, root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
