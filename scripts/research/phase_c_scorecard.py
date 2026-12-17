"""Independent rating scorecard, Phase C. No fitting, ledger access or file I/O."""

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import multiple_comparisons as mc
from cks_picks_cfb.ratings_lab.scoring import block_bootstrap
from scripts.research import f3_possession as f3
from scripts.research import repeatable_signals as signals
from scripts.research import success_rate_ridge as ridge

CONTROLS = {"r0": "control", "a": "p_a"}
KEY = ["season", "week", "game_id"]
BANDS = [0, 3, 7, 14, 21, np.inf]
LABELS = ["0-3", "3-7", "7-14", "14-21", "21+"]


def _finite(frame, columns):
    if not np.isfinite(frame[columns].to_numpy(float)).all():
        raise ValueError(f"Missing or nonfinite data in {columns}")


def _movement(s):
    """Use next-cutoff movement only as a diagnostic, never as a forecast input."""
    result = {}
    for unit in ("O", "D", "R"):
        delta = s.groupby(["season", "team_id"])[unit].diff().abs()
        sd = s["sd_" + unit]
        later = delta.groupby([s.season, s.team_id]).shift(-1)
        result[unit] = {
            "mean_sd": sd.mean(),
            "median_abs_change": delta.median(),
            "p90_abs_change": delta.quantile(0.9),
            "mean_next_abs_change_by_sd_quartile": {
                str(q): {
                    "n": len(group),
                    "mean_sd": group.sd.mean(),
                    "next_change": group.later.mean(),
                }
                for q, group in pd.DataFrame({"sd": sd, "later": later})
                .dropna()
                .groupby(pd.qcut(sd, 4, duplicates="drop"), observed=True)
            },
        }
    ranks = s.groupby(["season", "week"]).R.rank(ascending=False)
    churn = ranks.groupby([s.season, s.team_id]).diff().abs()
    result["rank"] = {"median": churn.median(), "p90": churn.quantile(0.9)}
    result["weekly"] = {
        f"{season}-{week}": {
            "teams": len(part),
            "prior_weight": part.prior_weight.mean(),
            "coverage": part.coverage.mean(),
            "completed_games": part.completed_games.mean(),
            "median_rank_change": churn.loc[part.index].median()
            if churn.loc[part.index].notna().any()
            else None,
        }
        for (season, week), part in s.groupby(["season", "week"])
    }
    return result


def _evidence(games, states, arm):
    """Compare each state to frozen team scores on exactly the same keys."""
    s = states.sort_values(["season", "week", "team_id"], ignore_index=True).copy()
    _finite(
        s,
        [
            "O",
            "D",
            "R",
            "mu",
            "h",
            "sd_O",
            "sd_D",
            "sd_R",
            "completed_games",
            "coverage",
            "prior_weight",
        ],
    )
    if (s[["sd_O", "sd_D", "sd_R"]] < 0).any().any():
        raise ValueError("Invalid component uncertainty")
    team = s.groupby(["season", "team_id"])
    s["prior"] = team.R.transform("first")
    s["previous"] = team.R.shift().fillna(s.R)
    s["baseline"] = s.mu
    s["home_term"] = s.h
    fields = [
        "O",
        "D",
        "R",
        "prior",
        "previous",
        "completed_games",
        "sd_R",
        "prior_weight",
        "coverage",
        "baseline",
        "home_term",
    ]
    keys = ["season", "week", "team_id"]
    g = games.copy()
    for side in ("home", "away"):
        g = g.merge(
            s[keys + fields].rename(
                columns={"team_id": side + "_id", **{c: side + "_" + c for c in fields}}
            ),
            on=["season", "week", side + "_id"],
            how="left",
            validate="many_to_one",
        )
        _finite(g, [side + "_" + c for c in fields])
    if not (
        g.home_baseline.eq(g.away_baseline) & g.home_home_term.eq(g.away_home_term)
    ).all():
        raise ValueError("Inconsistent scoring environments")
    mu = g.home_baseline
    h = g.home_home_term * (~g.neutral.astype(bool))
    home = mu + h + g.home_O - g.away_D
    away = mu - h + g.away_O - g.home_D
    for side, value in (("home", home), ("away", away)):
        if not np.allclose(value, g[arm + "_" + side], atol=1e-9, rtol=0):
            raise ValueError(f"{arm} {side} failed frozen score parity")
    g["arm"] = arm
    g["gap"] = g.home_R - g.away_R
    g["venue"] = 2 * h
    g["margin"] = g.gap + g.venue
    if not np.allclose(g.margin, home - away, atol=1e-9, rtol=0):
        raise ValueError("Rating gap identity failed")
    g["actual_margin"] = g.actual_home - g.actual_away
    g["error"] = g.margin - g.actual_margin
    g["margin_loss"] = g.error.abs()
    g["total_loss"] = (home + away - g.actual_home - g.actual_away).abs()
    g["halfwidth"] = g["margin_halfwidth_" + arm]
    if (g.halfwidth <= 0).any():
        raise ValueError("Expected positive interval halfwidth")
    g["covered"] = g.margin_loss <= g.halfwidth
    g["uncertainty"] = np.hypot(g.home_sd_R, g.away_sd_R)
    g["experience"] = g[["home_completed_games", "away_completed_games"]].min(axis=1)
    for when in ("prior", "previous"):
        baseline = g["home_" + when] - g["away_" + when] + g.venue
        g[when + "_gain"] = (baseline - g.actual_margin).abs() - g.margin_loss
    he, ae = home - g.actual_home, away - g.actual_away
    g["team_loss"] = (he.abs() + ae.abs()) / 2
    g["offense_gain"] = (
        (he - g.home_O).abs() + (ae - g.away_O).abs()
    ) / 2 - g.team_loss
    g["defense_gain"] = (
        (he + g.away_D).abs() + (ae + g.home_D).abs()
    ) / 2 - g.team_loss
    return g, _movement(s)


def _metrics(g):
    if g.empty:
        return {"games": 0}
    x = g.gap - g.gap.mean()
    y = g.actual_margin - g.venue
    denom = x.pow(2).sum()
    slope = (x * (y - y.mean())).sum() / denom if denom > 1e-12 else None
    return {
        "games": len(g),
        "mae": g.margin_loss.mean(),
        "rmse": np.sqrt(g.error.pow(2).mean()),
        "bias": g.error.mean(),
        "slope": slope,
        "intercept": None if slope is None else y.mean() - slope * g.gap.mean(),
        "coverage_90": g.covered.mean(),
        "width_90": 2 * g.halfwidth.mean(),
        "team_mae": g.team_loss.mean(),
        "total_mae": g.total_loss.mean(),
        "offense_gain": g.offense_gain.mean(),
        "defense_gain": g.defense_gain.mean(),
        "over_preseason": g.prior_gain.mean(),
        "over_previous": g.previous_gain.mean(),
        "margin_mae_by_model": {
            model: (g[name] - g.actual_margin).abs().mean()
            for model, name in (
                ("r0", "ridge_margin"),
                ("v5", "v5_margin"),
                ("p3", "p3_margin"),
                ("elo", "elo_margin"),
            )
        },
    }


def _paired(games, diff, blocks, index):
    values = np.asarray(diff, dtype=float)
    report = f3._summary(values, games, blocks, index)
    reps = block_bootstrap(values, blocks, index)["replicates"]
    gain = float(values.mean())
    se = values.std(ddof=1) / np.sqrt(len(values))
    return report | {
        "gain": gain,
        "p": f3.p_value(reps),
        "game_level_ci95": [gain - 1.96 * se, gain + 1.96 * se],
    }


def _gates(overall, vs_v5, vs_placebo):
    slope = overall["slope"]
    return {
        "bias": abs(overall["bias"]) <= 1,
        "slope": slope is not None and 0.85 <= slope <= 1.15,
        "intercept": slope is not None and abs(overall["intercept"]) <= 1,
        "noninferior_to_v5": vs_v5["block_ci95"][0] > -0.25,
        "offense": overall["offense_gain"] > 0,
        "defense": overall["defense_gain"] > 0,
        "coverage": 0.87 <= overall["coverage_90"] <= 0.93,
        "beats_placebo": vs_placebo["block_ci95"][0] > 0,
    }


def _choose(passing, increment, blocked):
    if blocked or not passing:
        return None
    if len(passing) == 1:
        return passing[0]
    better = (
        increment["gain"] >= 0.15
        and increment["block_ci95"][0] > 0
        and increment["holm_p"] < 0.05
    )
    return "a" if better else "r0"


def _fcs(games):
    """FCS opponents are pooled by the benchmark and have no FBS snapshots."""
    fcs = games.loc[games.population.eq("fbs_fcs")]
    if fcs.empty:
        return {"games": 0}
    fcs = fcs.assign(
        actual_home=fcs.home_points,
        actual_away=fcs.away_points,
        r0_home=fcs.ridge_home,
        r0_away=fcs.ridge_away,
    )
    _finite(
        fcs,
        [
            model + "_" + side
            for model in ("actual", "v5", "r0", "a")
            for side in ("home", "away")
        ],
    )
    return {
        "games": len(fcs),
        "mae": {
            arm: {
                target: losses.mean()
                for target, losses in ridge._losses(fcs, arm).items()
            }
            for arm in ("r0", "a", "v5")
        },
    }


def evaluate(games: pd.DataFrame, snapshots: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Run once on matched regular-season games after ledger registration."""
    if not set(games.season) <= set(range(2022, 2026)) or games.duplicated(KEY).any():
        raise ValueError("Invalid evaluation seasons or duplicate games")
    if "season_type" in games and not games.season_type.eq("regular").all():
        raise ValueError("Postseason games are forbidden")
    g = games.loc[games.population.eq("fbs_fbs")].sort_values(KEY, ignore_index=True)
    if g.empty or g.neutral.isna().any() or not g.week.le(4).any():
        raise ValueError("Incomplete headline population")
    g = g.assign(
        actual_home=g.home_points,
        actual_away=g.away_points,
        r0_home=g.ridge_home,
        r0_away=g.ridge_away,
    )
    _finite(
        g,
        [
            "actual_home",
            "actual_away",
            "ridge_margin",
            "p3_margin",
            "v5_margin",
            "elo_margin",
            "margin_halfwidth_r0",
            "margin_halfwidth_a",
            *(
                model + "_" + side
                for model in ("r0", "a", "v5", "control", "p_a")
                for side in ("home", "away")
            ),
        ],
    )
    if not games.population.isin(["fbs_fbs", "fbs_fcs"]).all():
        raise ValueError("Unexpected game population")
    blocks, index = f3.shared_index(g)

    def compare(diff):
        return _paired(g, diff, blocks, index)

    actual = g.actual_home - g.actual_away
    errors = {
        m: ridge._losses(g, m)["margin"] for m in ("r0", "a", "v5", "control", "p_a")
    }
    errors.update(p3=(actual - g.p3_margin).abs(), elo=(actual - g.elo_margin).abs())
    placebos = {p: f3.v5_gates(g, p, blocks, index) for p in CONTROLS.values()}
    blocked = any(test["passed"] for test in placebos.values())
    primary = {arm: compare(errors[p] - errors[arm]) for arm, p in CONTROLS.items()}
    primary["a_over_r0"] = compare(errors["r0"] - errors["a"])
    for name, p in signals.holm({k: v["p"] for k, v in primary.items()}).items():
        primary[name]["holm_p"] = p
    arms, frames = {}, []
    for arm in CONTROLS:
        evidence, movement = _evidence(g, snapshots.loc[snapshots.arm.eq(arm)], arm)
        frames.append(evidence)
        overall = _metrics(evidence)
        comparisons = {
            model: compare(errors[model] - errors[arm]) for model in ("v5", "p3", "elo")
        }
        reference = "r0" if arm == "a" else "v5"
        slices = {
            "by_gap": pd.cut(evidence.gap.abs(), BANDS, labels=LABELS, right=False),
            "by_season": evidence.season,
            "by_experience": pd.cut(
                evidence.experience,
                [0, 1, 2, 4, 6, 8, np.inf],
                labels=["0", "1", "2-3", "4-5", "6-7", "8+"],
                right=False,
            ),
            "by_rating_uncertainty": pd.qcut(
                evidence.uncertainty, 4, duplicates="drop"
            ),
        }
        arms[arm] = {
            "overall": overall,
            "gates": _gates(overall, comparisons["v5"], primary[arm]),
            "early": _metrics(evidence.loc[evidence.week.le(4)]),
            "later": _metrics(evidence.loc[evidence.week.gt(4)]),
            **{
                name: {
                    str(k): _metrics(part)
                    for k, part in evidence.groupby(groups, observed=False)
                }
                for name, groups in slices.items()
            },
            "updates": {
                item: compare(evidence[item + "_gain"])
                for item in ("offense", "defense", "prior", "previous")
            },
            "uncertainty": movement,
            "margin_comparisons": comparisons,
            "total_comparisons": {
                model: compare(ridge._losses(g, model)["total"] - evidence.total_loss)
                for model in sorted({"v5", reference})
            },
        }
    passing = [arm for arm in CONTROLS if all(arms[arm]["gates"].values())]
    selected = _choose(passing, primary["a_over_r0"], blocked)
    losses = {k: errors[k].to_numpy() for k in ("r0", "a", "v5", "p3", "elo")}
    return signals._json(
        {
            "games": len(g),
            "blocks": len(index.blocks),
            "fbs_fcs": _fcs(games),
            "disposition": "validated" if selected else "not validated",
            "selected": selected,
            "arms": arms,
            "primary": primary,
            "controls": placebos,
            "blocked_by_control": blocked,
            "spa": mc.spa(
                losses["v5"],
                {k: v for k, v in losses.items() if k != "v5"},
                blocks,
                index,
            ),
            "mcs": mc.mcs(losses, blocks, index, alpha=0.10),
        }
    ), pd.concat(frames, ignore_index=True)
