"""Read-only probabilistic probes (P1-P4, P6) on the Operational V5 regular-season replay.

Inputs are two local lab parquet files (Operational V5 and priors-only replays,
2022-2025 regular season) plus the hash-verified P3 feature frame used only for
the FBS-vs-FBS flag. Nothing is written except one JSON report under
`<lab-root>/output/probabilistic-probes-2026-11-29/`. No 2026 file is opened.

    CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 \
        uv run python scripts/research/run_probabilistic_probes.py --check
    uv run python scripts/research/run_probabilistic_probes.py --lab-root ~/cfb_ratings_lab_v6

Anything fit on earlier seasons (recalibration, binned sigma) is expanding-window:
2023 on 2022, 2024 on 2022-2023, 2025 on 2022-2024, scored on 2023-2025 only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import minimize

OPERATIONAL = (
    "output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet"
)
PRIORS = "output/step3-2026-11-15/predictions_preseason_prior_only.parquet"
OPERATIONAL_SHA_PREFIX = "5651b023a440838b"
EXPECTED_MAE = 13.34
EXPECTED_N = 2998
SEASONS = (2022, 2023, 2024, 2025)
SCORED = (2023, 2024, 2025)
OUTPUT_DIR = "output/probabilistic-probes-2026-11-29"
BOOTSTRAPS = 2000
SEED = 20261129
EPS = 1e-9
Z_POWER = 1.96 + 0.8416  # two-sided 5% test at 80% power


def resolve_root(arg: str | None) -> Path:
    value = arg or os.environ.get("CFB_LAB_LOCAL_ROOT")
    if not value:
        raise SystemExit("set --lab-root or CFB_LAB_LOCAL_ROOT; no default is assumed")
    return Path(value).expanduser()


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fbs_flags(root: Path) -> pd.DataFrame:
    """FBS-vs-FBS flag per game, using the P3 replay's feature-frame definition."""
    path = Path(__file__).with_name("replay_frozen_p3.py")
    spec = importlib.util.spec_from_file_location("replay_frozen_p3", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["replay_frozen_p3"] = module
    spec.loader.exec_module(module)
    frame = module._load_frame(root, SEASONS)
    return frame[["season", "game_id", "FCS"]].assign(fbs=lambda d: d.FCS.eq(0))[
        ["season", "game_id", "fbs"]
    ]


def load_wide(root: Path, relative: str, flags: pd.DataFrame) -> pd.DataFrame:
    """One row per game with margin and total columns plus the FBS flag."""
    raw = pd.read_parquet(root / relative)
    keys = ["season", "week", "game_id", "completed_game_stage"]
    wide = None
    for target in ("margin", "total"):
        part = raw.loc[raw.target.eq(target)].set_index(keys)[
            ["actual", "prediction", "variance", "gaussian_crps"]
        ]
        part.columns = [f"{target}_{c}" for c in part.columns]
        wide = part if wide is None else wide.join(part, how="inner")
    wide = wide.reset_index().merge(flags, on=["season", "game_id"], how="left")
    if wide.fbs.isna().any():
        raise SystemExit("games missing from the P3 feature frame; stopping")
    wide["fbs"] = wide.fbs.astype(bool)
    wide["block"] = wide.season * 100 + wide.week
    return wide


def check(wide: pd.DataFrame) -> dict:
    sub = wide.loc[wide.fbs]
    mae = float((sub.margin_actual - sub.margin_prediction).abs().mean())
    if len(sub) != EXPECTED_N or round(mae, 2) != EXPECTED_MAE:
        raise SystemExit(f"reproduction failed: n={len(sub)} mae={mae:.4f}; stopping")
    return {"fbs_vs_fbs_games": len(sub), "margin_mae": mae, "all_games": len(wide)}


# ---------------------------------------------------------------- scores
def wp(mu, var):
    return stats.norm.cdf(np.asarray(mu) / np.sqrt(var))


def brier(p, y):
    return (p - y) ** 2


def logloss(p, y):
    p = np.clip(p, EPS, 1 - EPS)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def crps(mu, var, y):
    s = np.sqrt(var)
    z = (y - mu) / s
    return s * (
        z * (2 * stats.norm.cdf(z) - 1) + 2 * stats.norm.pdf(z) - 1 / np.sqrt(np.pi)
    )


def logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def fit_logistic(x, y):
    """Return (intercept, slope) of y ~ logistic(a + b x) by maximum likelihood."""

    def nll(w):
        return logloss(stats.logistic.cdf(w[0] + w[1] * x), y).sum()

    res = minimize(nll, [0.0, 1.0], method="BFGS")
    return float(res.x[0]), float(res.x[1])


def fit_temperature(x, y):
    res = minimize(
        lambda t: logloss(stats.logistic.cdf(t[0] * x), y).sum(),
        [1.0],
        method="Nelder-Mead",
    )
    return float(res.x[0])


# ---------------------------------------------------------------- probes
def decisive(d: pd.DataFrame) -> pd.DataFrame:
    return d.loc[d.margin_actual != 0].copy()


def p1(wide: pd.DataFrame) -> dict:
    out = {}
    for label, mask in (("fbs_vs_fbs", wide.fbs), ("fcs_involved", ~wide.fbs)):
        d = decisive(wide.loc[mask & wide.season.isin(SCORED)])
        if d.empty:
            continue
        y = (d.margin_actual > 0).astype(float).to_numpy()
        p = wp(d.margin_prediction, d.margin_variance)
        a, b = fit_logistic(logit(p), y)
        deciles = pd.qcut(p, 10, labels=False, duplicates="drop")
        rel = (
            pd.DataFrame({"p": p, "y": y, "bin": deciles})
            .groupby("bin")
            .agg(n=("y", "size"), mean_p=("p", "mean"), win_rate=("y", "mean"))
            .round(4)
            .reset_index()
            .to_dict("records")
        )
        z = (d.margin_actual - d.margin_prediction) / np.sqrt(d.margin_variance)
        out[label] = {
            "n": len(d),
            "seasons": list(SCORED),
            "brier": float(brier(p, y).mean()),
            "log_loss": float(logloss(p, y).mean()),
            "base_rate_log_loss": float(logloss(np.full_like(p, y.mean()), y).mean()),
            "recalibration_intercept": a,
            "recalibration_slope": b,
            "reliability_deciles": rel,
            "pit_coverage": {
                str(level): float((np.abs(z) <= stats.norm.ppf(0.5 + level / 2)).mean())
                for level in (0.5, 0.8, 0.9, 0.95)
            },
            "pit_mean_std": [
                float(stats.norm.cdf(z).mean()),
                float(stats.norm.cdf(z).std()),
            ],
        }
    out["post_hoc_recalibration_fbs_vs_fbs"] = recalibration(wide)
    return out


def recalibration(wide: pd.DataFrame) -> dict:
    """Platt and temperature fit on strictly earlier seasons, scored out of sample."""
    base = decisive(wide.loc[wide.fbs])
    rows = {"raw": [], "platt": [], "temperature": []}
    ys = []
    for season in SCORED:
        train = base.loc[base.season < season]
        test = base.loc[base.season == season]
        ytr = (train.margin_actual > 0).astype(float).to_numpy()
        xtr = logit(wp(train.margin_prediction, train.margin_variance))
        yte = (test.margin_actual > 0).astype(float).to_numpy()
        pte = wp(test.margin_prediction, test.margin_variance)
        xte = logit(pte)
        a, b = fit_logistic(xtr, ytr)
        t = fit_temperature(xtr, ytr)
        rows["raw"].append(pte)
        rows["platt"].append(stats.logistic.cdf(a + b * xte))
        rows["temperature"].append(stats.logistic.cdf(t * xte))
        ys.append(yte)
    y = np.concatenate(ys)
    result = {"n": int(len(y)), "seasons": list(SCORED)}
    for name, parts in rows.items():
        p = np.concatenate(parts)
        result[name] = {
            "log_loss": float(logloss(p, y).mean()),
            "brier": float(brier(p, y).mean()),
        }
    return result


def p2(wide: pd.DataFrame) -> dict:
    d = wide.loc[wide.fbs].copy()
    d["e"] = d.margin_actual - d.margin_prediction
    d["gap"] = d.margin_prediction.abs()
    d["gap_bucket"] = pd.qcut(d.gap, 4, duplicates="drop").astype(str)
    d["total_bucket"] = pd.qcut(d.total_prediction, 4, duplicates="drop").astype(str)

    def table(col):
        g = d.groupby(col).e
        return (
            pd.DataFrame(
                {
                    "n": g.size(),
                    "resid_sd": g.std(),
                    "resid_mae": g.apply(lambda s: s.abs().mean()),
                }
            )
            .round(3)
            .reset_index()
            .to_dict("records")
        )

    fcs = wide.loc[~wide.fbs]
    return {
        "population": "FBS-vs-FBS 2022-2025 regular season",
        "n": len(d),
        "by_predicted_total": table("total_bucket"),
        "by_abs_margin_prediction": table("gap_bucket"),
        "by_completed_game_stage": table("completed_game_stage"),
        "stored_sigma_by_season": {
            int(s): float(np.sqrt(v))
            for s, v in wide.groupby("season").margin_variance.first().items()
        },
        "fcs_involved": {
            "n": len(fcs),
            "resid_sd": float((fcs.margin_actual - fcs.margin_prediction).std()),
            "fbs_resid_sd": float(d.e.std()),
        },
    }


def p3(wide: pd.DataFrame) -> dict:
    d = wide.loc[wide.fbs]
    e = d.margin_actual - d.margin_prediction
    a = d.margin_actual.abs()
    out = {
        "population": "FBS-vs-FBS 2022-2025 regular season",
        "n": len(d),
        "abs_final_margin_share": {
            str(k): float((a == k).mean()) for k in (1, 2, 3, 4, 6, 7, 8, 10, 14)
        },
        "share_abs_margin_le_3": float((a <= 3).mean()),
        "residual_skew": float(stats.skew(e)),
        "residual_excess_kurtosis": float(stats.kurtosis(e)),
        "exact_ties": int((d.margin_actual == 0).sum()),
    }
    # Normal-model mass for |margin| <= 3 around each game's prediction (continuity-corrected).
    s = np.sqrt(d.margin_variance)
    mu = d.margin_prediction
    mass = stats.norm.cdf((3.5 - mu) / s) - stats.norm.cdf((-3.5 - mu) / s)
    out["normal_model_share_abs_margin_le_3"] = float(mass.mean())
    return out


def p4(wide: pd.DataFrame, overtime_ids: set | None) -> dict:
    d = wide.loc[wide.fbs].copy()
    em = d.margin_actual - d.margin_prediction
    et = d.total_actual - d.total_prediction
    cov_ha = 0.25 * (et.var() - em.var())
    out = {
        "population": "FBS-vs-FBS 2022-2025 regular season",
        "n": len(d),
        "corr_margin_total_residual": float(np.corrcoef(em, et)[0, 1]),
        "implied_cov_home_away_error": float(cov_ha),
        # Var(e_h) + Var(e_a) = (Var(e_t) + Var(e_m)) / 2; equal split assumed.
        "implied_corr_home_away_error": float(cov_ha / ((et.var() + em.var()) / 4)),
        "corr_abs_margin_error_total_error": float(np.corrcoef(em.abs(), et)[0, 1]),
    }
    d["em"], d["et"] = em, et
    d["gap_bucket"] = pd.qcut(d.margin_prediction.abs(), 4, duplicates="drop").astype(
        str
    )
    out["by_abs_margin_prediction"] = [
        {
            "bucket": k,
            "n": len(g),
            "corr": float(np.corrcoef(g.em, g.et)[0, 1]),
            "mean_total_error": float(g.et.mean()),
        }
        for k, g in d.groupby("gap_bucket")
    ]
    if overtime_ids is not None:
        ot = d.game_id.isin(overtime_ids)
        out["overtime"] = {
            "games": int(ot.sum()),
            "share": float(ot.mean()),
            "mean_total_error_ot": float(d.et[ot].mean()),
            "mean_total_error_regulation": float(d.et[~ot].mean()),
            "corr_regulation": float(np.corrcoef(d.em[~ot], d.et[~ot])[0, 1]),
        }
    return out


# ---------------------------------------------------------------- P6 power
def binned_sigma(wide: pd.DataFrame) -> pd.Series:
    """Sigma^2 per game from a stage x |mu| tercile bin fit on strictly earlier seasons."""
    base = wide.loc[wide.fbs].copy()
    base["stage"] = np.where(base.completed_game_stage <= 3, "early", "late")
    base["res2"] = (base.margin_actual - base.margin_prediction) ** 2
    out = pd.Series(np.nan, index=base.index)
    for season in SCORED:
        train = base.loc[base.season < season]
        test_idx = base.index[base.season == season]
        edges = np.quantile(train.margin_prediction.abs(), [1 / 3, 2 / 3])
        gb = np.digitize(train.margin_prediction.abs(), edges)
        cells = train.groupby(["stage", gb]).res2.agg(["mean", "size"])
        fallback = train.res2.mean()
        for i in test_idx:
            g = int(np.digitize(abs(base.at[i, "margin_prediction"]), edges))
            key = (base.at[i, "stage"], g)
            if key in cells.index and cells.loc[key, "size"] >= 100:
                out[i] = cells.loc[key, "mean"]
            else:
                out[i] = fallback
    return out.dropna()


def paired_stats(diff: np.ndarray, blocks: np.ndarray, rng) -> dict:
    n = len(diff)
    sd = float(diff.std(ddof=1))
    uniq, inv = np.unique(blocks, return_inverse=True)
    sums = np.bincount(inv, weights=diff)
    counts = np.bincount(inv).astype(float)
    k = len(uniq)
    boots = np.empty(BOOTSTRAPS)
    for b in range(BOOTSTRAPS):
        pick = rng.integers(0, k, k)
        boots[b] = sums[pick].sum() / counts[pick].sum()
    block_se = float(boots.std())
    game_se = sd / np.sqrt(n)
    scale = np.sqrt(EXPECTED_N / n)
    return {
        "n": n,
        "mean_diff": float(diff.mean()),
        "per_game_sd": sd,
        "game_level_se": game_se,
        "season_week_block_se": block_se,
        "block_ci95": [
            float(np.quantile(boots, 0.025)),
            float(np.quantile(boots, 0.975)),
        ],
        "design_effect_se_ratio": block_se / game_se,
        "mde_80pct_at_n_2998_game_level": float(Z_POWER * sd / np.sqrt(EXPECTED_N)),
        "mde_80pct_at_n_2998_block": float(Z_POWER * block_se * scale),
    }


def score_vectors(mu, var, y_margin):
    d = y_margin != 0
    y = (y_margin > 0).astype(float)
    p = wp(mu, var)
    return {
        "log_loss": logloss(p, y)[d],
        "brier": brier(p, y)[d],
        "crps": crps(mu, var, y_margin),
        "mae": np.abs(y_margin - mu),
    }, d


def p6(wide: pd.DataFrame, priors: pd.DataFrame, flags: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    result = {"population": "FBS-vs-FBS, scored seasons 2023-2025", "z_power": Z_POWER}

    # (a) V5 vs priors-only: mu changes.
    pri = load_wide_from(priors, flags)
    key = ["season", "game_id"]
    a = wide.loc[wide.fbs & wide.season.isin(SCORED)].merge(
        pri[key + ["margin_prediction", "margin_variance"]].rename(
            columns={"margin_prediction": "pmu", "margin_variance": "pvar"}
        ),
        on=key,
        how="inner",
    )
    sv, _ = score_vectors(
        a.margin_prediction.to_numpy(),
        a.margin_variance.to_numpy(),
        a.margin_actual.to_numpy(),
    )
    sp, _ = score_vectors(
        a.pmu.to_numpy(), a.pvar.to_numpy(), a.margin_actual.to_numpy()
    )
    dec = (a.margin_actual != 0).to_numpy()
    result["a_v5_vs_priors_only"] = {
        "n_games": len(a),
        "metrics_v5": {k: float(v.mean()) for k, v in sv.items()},
        "metrics_priors": {k: float(v.mean()) for k, v in sp.items()},
        "paired_priors_minus_v5": {
            name: paired_stats(
                (sp[name] - sv[name]),
                a.block.to_numpy()[dec]
                if name in ("log_loss", "brier")
                else a.block.to_numpy(),
                rng,
            )
            for name in sv
        },
    }

    # (b) fixed mu: constant sigma vs binned sigma, binned fit on earlier seasons.
    sig2 = binned_sigma(wide)
    b = wide.loc[sig2.index].copy()
    b["bvar"] = sig2
    sc, _ = score_vectors(
        b.margin_prediction.to_numpy(),
        b.margin_variance.to_numpy(),
        b.margin_actual.to_numpy(),
    )
    sb, _ = score_vectors(
        b.margin_prediction.to_numpy(), b.bvar.to_numpy(), b.margin_actual.to_numpy()
    )
    dec = (b.margin_actual != 0).to_numpy()
    result["b_constant_vs_binned_sigma"] = {
        "n_games": len(b),
        "metrics_constant": {k: float(v.mean()) for k, v in sc.items()},
        "metrics_binned": {k: float(v.mean()) for k, v in sb.items()},
        "paired_constant_minus_binned": {
            name: paired_stats(
                (sc[name] - sb[name]),
                b.block.to_numpy()[dec]
                if name in ("log_loss", "brier")
                else b.block.to_numpy(),
                rng,
            )
            for name in sc
        },
    }
    return result


def load_wide_from(priors: pd.DataFrame, flags: pd.DataFrame) -> pd.DataFrame:
    keys = ["season", "week", "game_id", "completed_game_stage"]
    part = priors.loc[priors.target.eq("margin")].set_index(keys)[
        ["prediction", "variance"]
    ]
    part.columns = ["margin_prediction", "margin_variance"]
    return part.reset_index().merge(flags, on=["season", "game_id"], how="left")


# ---------------------------------------------------------------- P5 (lake, read-only)
def _lake_source():
    """Read-only Preview source; run through scripts/ops/with_preview_env.sh."""
    from dotenv import find_dotenv, load_dotenv

    from cks_picks_cfb.ratings_lab.artifacts import R2LabStore, ReadOnlySource

    load_dotenv(find_dotenv(usecwd=True))
    names = ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
    config = {n: os.getenv(f"CFB_R2_PREVIEW_{n}", "") for n in names}
    if not all(config.values()):
        raise SystemExit(
            "CFB_R2_PREVIEW_{BUCKET,ACCOUNT_ID,ACCESS_KEY,SECRET_KEY} not set"
        )
    return ReadOnlySource(
        R2LabStore(
            bucket=config["BUCKET"],
            account=config["ACCOUNT_ID"],
            access=config["ACCESS_KEY"],
            secret=config["SECRET_KEY"],
            endpoint=os.getenv("CFB_R2_PREVIEW_ENDPOINT"),
        )
    )


def p5(root: Path) -> tuple[dict, list[int]]:
    from cks_picks_cfb.data.lake import read_dataset
    from cks_picks_cfb.ratings.possession_rating_materializer import (
        _core_eligibility_refs,
    )
    from cks_picks_cfb.ratings_lab.artifacts import LocalLabStore, ResearchStorage
    from cks_picks_cfb.ratings_lab.corpus import _load_manifest

    source = _lake_source()
    storage = ResearchStorage(source, LocalLabStore(root / "output"))
    refs = _core_eligibility_refs(source, _load_manifest(storage, "repair"))
    play_fields = [
        "period",
        "clock_minutes",
        "clock_seconds",
        "down",
        "distance",
        "yards_to_goal",
        "offense_score",
        "defense_score",
        "offense_timeouts",
        "defense_timeouts",
        "ppa",
    ]
    box_fields = [
        "total_yards",
        "turnovers",
        "rushing_attempts",
        "possession_time",
        "first_downs",
    ]
    seasons, overtime = {}, []
    for season in SEASONS:
        games = read_dataset(source, refs[season]["fbs_involved_games"])
        games = games.loc[
            games.season_type.eq("regular") & games.completed.astype(bool)
        ]
        plays = read_dataset(source, refs[season]["plays"])
        plays = plays.loc[plays.game_id.isin(games.game_id)]
        box = read_dataset(source, refs[season]["team_game_stats"])
        box = box.loc[box.game_id.isin(games.game_id)]
        ot_ids = plays.loc[plays.period >= 5, "game_id"].unique().tolist()
        overtime += [int(i) for i in ot_ids]
        margin = games.home_points - games.away_points
        wp_home = games.home_postgame_win_probability
        valid = wp_home.notna() & margin.ne(0)
        y = (margin[valid] > 0).astype(float).to_numpy()
        pw = wp_home[valid].to_numpy(float)
        seasons[int(season)] = {
            "regular_season_games": len(games),
            "games_with_plays": int(plays.game_id.nunique()),
            "plays": len(plays),
            "play_field_completeness": {
                f: float(plays[f].notna().mean()) for f in play_fields
            },
            "games_with_box_score_both_teams": int(
                (box.groupby("game_id").size() == 2).sum()
            ),
            "box_field_completeness": {
                f: float(box[f].notna().mean()) for f in box_fields if f in box
            },
            "overtime_games": len(ot_ids),
            "cfbd_postgame_wp": {
                "coverage": float(wp_home.notna().mean()),
                "corr_with_final_margin": float(np.corrcoef(pw, margin[valid])[0, 1]),
                "log_loss_home_win": float(
                    logloss(np.clip(pw, 1e-3, 1 - 1e-3), y).mean()
                ),
                "brier_home_win": float(brier(pw, y).mean()),
                "accuracy": float(((pw > 0.5) == (y == 1)).mean()),
                "n_scored": int(valid.sum()),
            },
        }
    return {
        "population": "all completed regular-season games in fbs_involved_games (includes FCS-involved)",
        "seasons": seasons,
    }, sorted(set(overtime))


# ---------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", help="defaults to CFB_LAB_LOCAL_ROOT")
    parser.add_argument(
        "--check", action="store_true", help="verify hash and MAE, then stop"
    )
    parser.add_argument(
        "--overtime-ids",
        help="optional JSON list of overtime game ids (written by the P5 lake probe)",
    )
    parser.add_argument(
        "--p5",
        action="store_true",
        help="run only P5 (read-only Preview lake); writes p5_report.json and overtime_ids.json",
    )
    args = parser.parse_args()
    root = resolve_root(args.lab_root)
    if args.p5:
        report, ot_ids = p5(root)
        out_dir = root / OUTPUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "p5_report.json").write_text(
            json.dumps(report, indent=2, default=float)
        )
        (out_dir / "overtime_ids.json").write_text(json.dumps(ot_ids))
        print(f"wrote P5 report and {len(ot_ids)} overtime game ids to {out_dir}")
        return

    operational = root / OPERATIONAL
    digest = sha256(operational)
    if not digest.startswith(OPERATIONAL_SHA_PREFIX):
        raise SystemExit(f"Operational V5 hash mismatch: {digest}; stopping")
    priors_path = root / PRIORS
    if not priors_path.exists():
        raise SystemExit(f"missing {priors_path}; stopping")

    flags = fbs_flags(root)
    wide = load_wide(root, OPERATIONAL, flags)
    reproduction = check(wide)
    inputs = {
        "operational_v5_sha256": digest,
        "priors_only_sha256": sha256(priors_path),
    }
    print(json.dumps({"reproduction": reproduction, "inputs": inputs}, indent=2))
    if args.check:
        return

    overtime = None
    if args.overtime_ids:
        overtime = set(json.loads(Path(args.overtime_ids).read_text()))
    priors = pd.read_parquet(priors_path)
    report = {
        "reproduction": reproduction,
        "inputs": inputs,
        "P1": p1(wide),
        "P2": p2(wide),
        "P3": p3(wide),
        "P4": p4(wide, overtime),
        "P6": p6(wide, priors, flags),
    }
    out_dir = root / OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "probe_report.json"
    with target.open("w") as stream:
        json.dump(report, stream, indent=2, default=float)
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
