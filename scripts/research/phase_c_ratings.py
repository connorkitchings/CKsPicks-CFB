"""Phase C point-in-time power snapshots and conditional sampling uncertainty.

Rademacher wild bootstrap: perturb each pair of game scores by its two fitted
residuals times one common sign. Keep the schedule and PPP design fixed. Propagate
the same game draws through the preseason chain and the earlier-season F3 fit.
SDs describe estimate sensitivity, not the distribution of future game errors.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.linalg import cho_factor, cho_solve
from scipy.sparse import csr_matrix

from scripts.research import f3_possession as f3
from scripts.research import simple_benchmark_models as ridge

ARMS = ("r0", "a")
KEY = ["season", "week", "team"]
TOL = 1e-9


def _check(a, b, label: str) -> float:
    gap = float(np.max(np.abs(np.asarray(a) - np.asarray(b))))
    if not np.isfinite(gap) or gap > TOL:
        raise ValueError(f"{label} parity failure: {gap}")
    return gap


def _margin(rows, index, prior):
    """Sum/difference rotation of the two equal-weight score equations.

    Twice the paired loss is margin SSE + total SSE. The resulting penalty on
    the home margin term H=2h is 2(H/2)^2, and that on R=off-allowed is alpha.
    """
    k = len(index)
    x = np.zeros((len(rows), k + 1))
    x[:, 0] = (~rows.neutral).astype(float)
    for side, sign in (("home", 1), ("away", -1)):
        x[
            np.arange(len(rows)), 1 + rows[f"{side}_ent"].map(index).to_numpy(dtype=int)
        ] = sign
    target = (rows.home_points - rows.away_points).to_numpy()
    anchor = np.r_[2 * prior[1], prior[2 : 2 + k] - prior[2 + k :]]
    penalty = np.full(k + 1, ridge.RIDGE.alpha)
    penalty[0] = 0.5
    return np.linalg.solve(x.T @ x + np.diag(penalty), x.T @ target + penalty * anchor)


def _fit(rows, index, prior, signs):
    """First column is the frozen fit. Subsequent columns are bootstrap refits."""
    alpha = ridge.RIDGE.alpha
    if rows.empty:
        return prior.copy()
    theta = ridge._ridge_fit(rows, index, prior[:, 0], alpha)
    design = csr_matrix(ridge._design(rows, index))
    residual = np.r_[rows.home_points, rows.away_points] - design @ theta
    perturb = residual[:, None] * np.tile(signs[rows.index], (2, 1))
    penalty = np.full(len(prior), alpha)
    penalty[:2] = 1.0
    rhs = design.T @ perturb + penalty[:, None] * (prior[:, 1:] - prior[:, :1])
    gram = (design.T @ design).toarray() + np.diag(penalty)
    delta = cho_solve(cho_factor(gram), rhs)
    return np.column_stack((theta, theta[:, None] + delta))


def _correction(train_rows, season, sign_table):
    """Refit the frozen correction with matched wild residuals, conditioning on R0 inputs."""
    terms = f3.TERMS["a"]
    train, sds, design = f3.fold_design(train_rows, terms, season)
    expected = {s for s in (*f3.TRAIN_ONLY, *f3.SCORED) if s < season}
    if set(train.season) != expected:
        raise ValueError("Incomplete F3 training seasons")
    y = (train.actual - train.r0).to_numpy()
    keys = pd.MultiIndex.from_frame(train[["season", "game_id"]])
    noise = sign_table.loc[keys].to_numpy()
    beta = np.linalg.lstsq(design, y, rcond=None)[0]
    shock = (y - design @ beta)[:, None] * noise
    delta = cho_solve(cho_factor(design.T @ design), design.T @ shock)
    return sds, np.column_stack((beta, beta[:, None] + delta))


def _snapshot(part, theta, info, correction):
    k = len(part) + 1
    off = theta[3 : 2 + k].copy()
    allowed = theta[3 + k :].copy()
    is_a = part.arm.iat[0] == "a"
    if is_a and correction is not None:
        sds, betas = correction
        x = f3.design(part, f3.TERMS["a"], sds)
        off += x[:, :1] * betas[0]
        allowed += x[:, 1:] * betas[1]
    elif is_a:
        # Synthetic fixtures can supply fixed components without training rows.
        off += (part.O.to_numpy() - off[:, 0])[:, None]
        allowed += (-part.D.to_numpy() - allowed[:, 0])[:, None]
    mu = theta[0] + off.mean(axis=0) + allowed.mean(axis=0)
    off -= off.mean(axis=0)
    defense = allowed.mean(axis=0) - allowed
    values = {"O": off, "D": defense, "R": off + defense}
    checks = [_check(part.h, theta[1, 0], "venue")]
    if not is_a or correction is not None:
        checks.append(_check(part.mu, mu[0], "baseline"))
    for name, draws in values.items():
        checks.append(_check(part[name], draws[:, 0], name))
        info[f"sd_{name}"] = draws[:, 1:].std(axis=1, ddof=1)
        _check(draws.mean(axis=0), 0, "FBS centering")
    _check(part.mu, part.mu.iat[0], "shared baseline")
    _check(part.R, part.O + part.D, "component sum")
    out = part[[*KEY, "arm", "O", "D", "R", "mu", "h"]].copy()
    for field, column in info.items():
        out[field] = column
    n = out.completed_games
    out["coverage"] = n.gt(0).astype(float)
    if is_a and "n_ppp_offense" in part:
        usable = part[["n_ppp_offense", "n_ppp_defense"]].mean(axis=1)
        out["coverage"] = usable / n.clip(lower=1)
        if not out.coverage.between(0, 1).all():
            raise ValueError("PPP coverage outside [0,1]")
    return out, max(checks)


def build(games, components, *, draws=200, seed=20260928):
    """Return snapshots and parity diagnostics. Supply games.attrs['training_rows']
    from the pinned F3 stage for correction-coefficient uncertainty.
    """
    if draws < 2:
        raise ValueError("Require at least two draws")
    training = games.attrs.get("training_rows")
    games = games.copy(deep=False)
    games.attrs = {}
    schedule = ridge._prepare(games)
    identities = f3.team_identities(games)
    ids = identities[identities.fbs].set_index(["season", "id"]).team
    data = components.loc[components.arm.isin(ARMS)]
    if data.duplicated(["arm", *KEY]).any() or not set(data.season) <= set(f3.SCORED):
        raise ValueError("Invalid snapshot population")
    grouped = dict(tuple(data.groupby(["season", "week", "arm"])))
    rng = np.random.default_rng(seed)
    signs = rng.choice([-1.0, 1.0], size=(len(schedule), draws))
    sign_table = pd.DataFrame(
        signs, index=pd.MultiIndex.from_frame(schedule[["season", "game_id"]])
    )
    last = {}
    mean = fcs = np.zeros((2, draws + 1))
    anchor = np.repeat(
        [[ridge.RIDGE.intercept0], [ridge.RIDGE.home0]], draws + 1, axis=1
    )
    frames = []
    margin_gap = component_gap = 0.0
    previous_end = None
    for season, season_games in schedule.groupby("season"):
        if previous_end is not None and previous_end > season_games.kickoff_utc.min():
            raise ValueError("Unavailable prior-season evidence")
        previous_end = season_games.available_utc.max()
        fbs = ridge._fbs_ids(season_games)
        entities = [ridge.FCS, *fbs]
        index = {team: i for i, team in enumerate(entities)}
        priors = ridge._season_priors(
            fbs, season, last, mean, fcs, ridge.RIDGE.retention
        )
        prior = np.vstack(
            (anchor, *(np.stack([priors[t][j] for t in entities]) for j in range(2)))
        )
        if season in f3.SCORED:
            correction = (
                _correction(training, season, sign_table)
                if training is not None
                else None
            )
            names = [ids.loc[season, team] for team in fbs]
            for week, cutoff in season_games.groupby("week").kickoff_utc.min().items():
                rows = ridge._usable(season_games, week, cutoff)
                theta = _fit(rows, index, prior, signs)
                margin = _margin(rows, index, prior[:, 0])
                counts = (
                    pd.concat([rows.home_ent, rows.away_ent])
                    .value_counts()
                    .reindex(fbs, fill_value=0)
                    .to_numpy()
                )
                info = dict(
                    team_id=fbs,
                    cutoff_utc=cutoff,
                    completed_games=counts,
                    prior_weight=ridge.RIDGE.alpha / (ridge.RIDGE.alpha + counts),
                )
                for arm in ARMS:
                    key = (season, week, arm)
                    if key not in grouped or set(grouped[key].team) != set(names):
                        raise ValueError(f"Incomplete FBS population at {key}")
                    part = grouped.pop(key).set_index("team").loc[names].reset_index()
                    snapshot, gap = _snapshot(part, theta, info.copy(), correction)
                    component_gap = max(component_gap, gap)
                    if arm == "r0":
                        strength = margin[2:]
                        margin_gap = max(
                            margin_gap,
                            _check(part.R, strength - strength.mean(), "margin-only"),
                            _check(2 * part.h, margin[0], "home margin"),
                        )
                    frames.append(snapshot)
        final = _fit(season_games, index, prior, signs)
        anchor = final[:2]
        states = final[2:].reshape(2, len(entities), draws + 1)
        last.update({t: (season, states[:, index[t]]) for t in fbs})
        mean = states[:, 1:].mean(axis=1)
        fcs = states[:, 0]
    if grouped or not frames:
        raise ValueError("Unmatched weekly snapshots")
    snapshots = pd.concat(frames, ignore_index=True)
    if not np.isfinite(snapshots.select_dtypes(include="number")).all().all():
        raise ValueError("Nonfinite snapshot")
    return snapshots, {
        "margin_only_max_gap": margin_gap,
        "component_max_gap": component_gap,
        "draws": draws,
        "seed": seed,
        "refit_ppp": training is not None,
        "rows": len(snapshots),
    }
