"""Scores-only reference forecasters: prior-anchored ridge and margin-of-victory Elo.

Contract: docs/plans/2026-12-02/simple-benchmarks.md. Pure logic with no I/O.
Every fit sees only scores whose assumed availability (kickoff + 6 h) is at or
before the week cutoff (the earliest kickoff of that season and week). FBS teams
keep their own state; every FCS participant shares one entity, ``"FCS"``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.contracts import Game
from cks_picks_cfb.ratings_lab.reanchoring import filter_cutoff_games

KEYS = ["season", "week", "game_id"]
INPUT_COLUMNS = KEYS + [
    "kickoff_utc",
    "home_id",
    "away_id",
    "home_fbs",
    "away_fbs",
    "neutral",
    "home_points",
    "away_points",
    "season_type",
]
AVAILABILITY_HOURS = 6.0
PERMUTATION_SEED = 20261203
FCS = "FCS"
SEASON_END_STREAM = 99
POINTS = ["home_points", "away_points"]


@dataclass(frozen=True)
class RidgeConfig:
    alpha: float = 10.0
    retention: float = 0.5
    intercept0: float = 24.0
    home0: float = 0.0


@dataclass(frozen=True)
class EloConfig:
    k: float = 20.0
    home_advantage: float = 55.0
    retention: float = 0.5
    initial: float = 1500.0


RIDGE = RidgeConfig()
ELO = EloConfig()


# --------------------------------------------------------------------------- inputs


def validate_games(games: pd.DataFrame) -> pd.DataFrame:
    """Fail closed on anything outside the regular-season, scores-only contract."""
    missing = set(INPUT_COLUMNS) - set(games.columns)
    if missing:
        raise ValueError(f"missing input columns: {sorted(missing)}")
    df = games[INPUT_COLUMNS].copy()
    if df.isna().any().any():
        raise ValueError("null input values")
    if not isinstance(df["kickoff_utc"].dtype, pd.DatetimeTZDtype):
        raise ValueError("kickoff_utc must be timezone-aware")
    df["kickoff_utc"] = df["kickoff_utc"].dt.tz_convert("UTC")
    seasons = df["season"]
    if (seasons == 2020).any() or (seasons < 2015).any() or (seasons > 2025).any():
        raise ValueError("seasons must be 2015-2019 or 2021-2025")
    if (df["season_type"] != "regular").any():
        raise ValueError("postseason or unknown season_type rows refused")
    if df.duplicated(KEYS).any() or df.duplicated(["season", "game_id"]).any():
        raise ValueError("duplicate game keys")
    if (df["home_id"] == df["away_id"]).any():
        raise ValueError("a team cannot play itself")
    points = df[POINTS].to_numpy(dtype=float)
    if not np.isfinite(points).all() or (points < 0).any():
        raise ValueError("points must be finite and non-negative")
    df[POINTS] = points
    for column in ("home_fbs", "away_fbs", "neutral"):
        df[column] = df[column].astype(bool)
    if (~df["home_fbs"] & ~df["away_fbs"]).any():
        raise ValueError("FCS-vs-FCS games refused")
    sides = pd.concat(
        [
            df[["season", "home_id", "home_fbs"]].set_axis(
                ["season", "team", "fbs"], axis=1
            ),
            df[["season", "away_id", "away_fbs"]].set_axis(
                ["season", "team", "fbs"], axis=1
            ),
        ]
    )
    if (sides.groupby(["season", "team"])["fbs"].nunique() > 1).any():
        raise ValueError("team classification changes within a season")
    cutoffs = _cutoffs(df)
    if not cutoffs.groupby("season")["cutoff_utc"].apply(_strictly_increasing).all():
        raise ValueError("week cutoffs must strictly increase with week")
    return df.sort_values(KEYS).reset_index(drop=True)


def week_cutoffs(games: pd.DataFrame) -> pd.DataFrame:
    """Cutoff per (season, week): the earliest kickoff of that week."""
    return _cutoffs(validate_games(games))


def usable(games: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    """Games of `season` from earlier weeks whose assumed availability <= the week cutoff."""
    df = validate_games(games)
    season_games = df[df["season"] == season]
    week_games = season_games[season_games["week"] == week]
    if week_games.empty:
        raise ValueError(f"no games in season {season} week {week}")
    rows = _usable(season_games, week, week_games["kickoff_utc"].min())
    return rows[INPUT_COLUMNS]


def _cutoffs(df: pd.DataFrame) -> pd.DataFrame:
    grouped = df.groupby(["season", "week"], as_index=False)["kickoff_utc"].min()
    return grouped.rename(columns={"kickoff_utc": "cutoff_utc"}).sort_values(
        ["season", "week"]
    )


def _strictly_increasing(values: pd.Series) -> bool:
    return bool(values.is_monotonic_increasing and values.is_unique)


def _prepare(games: pd.DataFrame) -> pd.DataFrame:
    df = validate_games(games)
    for side in ("home", "away"):
        df[f"{side}_ent"] = [
            int(team) if fbs else FCS
            for team, fbs in zip(df[f"{side}_id"], df[f"{side}_fbs"])
        ]
    df["available_utc"] = df["kickoff_utc"] + pd.Timedelta(hours=AVAILABILITY_HOURS)
    return df


def _usable(
    season_games: pd.DataFrame, week: int, cutoff: pd.Timestamp
) -> pd.DataFrame:
    earlier = season_games[season_games["week"] < week]
    candidates = [
        Game(
            season=int(row.season),
            week=int(row.week),
            game_id=int(row.game_id),
            kickoff_utc=row.kickoff_utc.isoformat(),
            home_team=str(row.home_id),
            away_team=str(row.away_id),
        )
        for row in earlier.itertuples(index=False)
    ]
    kept = filter_cutoff_games(
        candidates, cutoff.to_pydatetime(), availability_buffer_hours=AVAILABILITY_HOURS
    )
    return earlier[earlier["game_id"].isin({g.game_id for g in kept})]


def _fbs_ids(season_games: pd.DataFrame) -> list[int]:
    home = season_games.loc[season_games["home_fbs"], "home_id"]
    away = season_games.loc[season_games["away_fbs"], "away_id"]
    return sorted(int(t) for t in set(home) | set(away))


def _season_priors(fbs_ids, season, last_fbs, mean, fcs, retention) -> dict:
    """Revert each team's last FBS state toward the class mean once per elapsed offseason.

    Teams never seen as FBS enter at the carried FCS state. Works for Elo
    (floats) and ridge (offense/defense arrays) alike.
    """
    priors = {FCS: fcs}
    for team in fbs_ids:
        if team in last_fbs:
            last_season, state = last_fbs[team]
            priors[team] = mean + retention ** (season - last_season) * (state - mean)
        else:
            priors[team] = fcs
    return priors


def _permute_scores(
    rows: pd.DataFrame, seed: int, season: int, stream: int
) -> pd.DataFrame:
    """Jointly permute (home_points, away_points) pairs; identities and roles stay put."""
    rows = rows.sort_values(KEYS).reset_index(drop=True)
    order = np.random.default_rng([seed, season, stream]).permutation(len(rows))
    rows[POINTS] = rows[POINTS].to_numpy()[order]
    return rows


# ---------------------------------------------------------------------------- ridge


def ridge_forecasts(
    games: pd.DataFrame, cfg: RidgeConfig = RIDGE, permutation_seed: int | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Expected home/away team points from a weekly prior-anchored ridge refit."""
    forecasts, fits, _ = _ridge_chain(games, cfg, permutation_seed)
    return forecasts, fits


def _ridge_chain(games, cfg, seed):
    """Run the ridge chain season by season.

    Each weekly fit starts from the season's preseason prior and uses only that
    cutoff's usable games; the contract's "previous values" for the intercept
    and home coefficient are read as the preseason (carried) values, not the
    previous week's fit. The season-end fit (all season games, same prior)
    only seeds the next season. Returns forecasts, fits and per-season states.
    """
    df = _prepare(games)
    cutoffs = _cutoffs(df)
    last_fbs: dict = {}
    mean, fcs = np.zeros(2), np.zeros(2)
    b0, h = cfg.intercept0, cfg.home0
    forecasts, fits, states = [], [], {}
    for season, season_games in df.groupby("season"):
        fbs = _fbs_ids(season_games)
        priors = _season_priors(fbs, season, last_fbs, mean, fcs, cfg.retention)
        entities = [FCS, *fbs]
        index = {e: i for i, e in enumerate(entities)}
        prior = np.concatenate(
            [
                [b0, h],
                [priors[e][0] for e in entities],
                [priors[e][1] for e in entities],
            ]
        )
        for week, cutoff in cutoffs.loc[
            cutoffs["season"] == season, ["week", "cutoff_utc"]
        ].itertuples(index=False):
            rows = _usable(season_games, week, cutoff)
            if seed is not None:
                rows = _permute_scores(rows, seed, season, week)
            latest = rows["available_utc"].max()
            if not rows.empty and latest > cutoff:
                raise AssertionError(
                    f"fit {season}/{week} uses a score after its cutoff"
                )
            theta = _ridge_fit(rows, index, prior, cfg.alpha)
            target = season_games[season_games["week"] == week]
            predicted = _design(target, index) @ theta
            forecasts.append(
                target[KEYS].assign(
                    home=predicted[: len(target)], away=predicted[len(target) :]
                )
            )
            fits.append((season, week, "weekly", cutoff, len(rows), latest, *theta[:2]))
        rows = season_games
        if seed is not None:
            rows = _permute_scores(rows, seed, season, SEASON_END_STREAM)
        theta = _ridge_fit(rows, index, prior, cfg.alpha)
        fits.append(
            (
                season,
                -1,
                "season_end",
                pd.NaT,
                len(rows),
                rows["available_utc"].max(),
                *theta[:2],
            )
        )
        k = len(entities)
        end = {e: np.array([theta[2 + i], theta[2 + k + i]]) for e, i in index.items()}
        states[season] = {"prior": priors, "end": end}
        last_fbs.update({team: (season, end[team]) for team in fbs})
        mean = np.mean([end[team] for team in fbs], axis=0)
        fcs = end[FCS]
        b0, h = theta[:2]
    fit_columns = [
        "season",
        "week",
        "kind",
        "cutoff_utc",
        "games",
        "max_availability_utc",
        "b0",
        "h",
    ]
    forecast_frame = pd.concat(forecasts).sort_values(KEYS).reset_index(drop=True)
    return forecast_frame, pd.DataFrame(fits, columns=fit_columns), states


def _design(rows: pd.DataFrame, index: dict) -> np.ndarray:
    """Two team rows per game: home rows first, then away rows (same game order).

    Columns: intercept, home role, offense per entity, defense per entity.
    """
    n, k = len(rows), len(index)
    home = rows["home_ent"].map(index).to_numpy(dtype=int)
    away = rows["away_ent"].map(index).to_numpy(dtype=int)
    role = np.where(rows["neutral"].to_numpy(), 0.0, 1.0)
    first, second = np.arange(n), np.arange(n, 2 * n)
    x = np.zeros((2 * n, 2 + 2 * k))
    x[:, 0] = 1.0
    x[first, 1], x[second, 1] = role, -role
    x[first, 2 + home], x[first, 2 + k + away] = 1.0, 1.0
    x[second, 2 + away], x[second, 2 + k + home] = 1.0, 1.0
    return x


def _ridge_fit(
    rows: pd.DataFrame, index: dict, prior: np.ndarray, alpha: float
) -> np.ndarray:
    """Minimize row residuals plus prior deviations; an empty fold returns the prior."""
    if rows.empty:
        return prior.copy()
    x = _design(rows, index)
    y = np.concatenate([rows["home_points"].to_numpy(), rows["away_points"].to_numpy()])
    penalty = np.full(len(prior), alpha)
    penalty[:2] = 1.0
    delta = np.linalg.solve(x.T @ x + np.diag(penalty), x.T @ (y - x @ prior))
    return prior + delta


# ------------------------------------------------------------------------------ Elo


def elo_forecasts(
    games: pd.DataFrame, cfg: EloConfig = ELO
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pregame home-adjusted rating gap `d`, win probability `p` and expected margin."""
    forecasts, slopes, _ = _elo_chain(games, cfg)
    return forecasts, slopes


def _elo_chain(games, cfg):
    df = _prepare(games)
    cutoffs = _cutoffs(df)
    last_fbs: dict = {}
    mean = fcs = cfg.initial
    forecasts, slopes, states = [], [], {}
    for season, season_games in df.groupby("season"):
        history = pd.concat(forecasts) if forecasts else None
        if history is None:
            slopes.append((season, np.nan, 0))
        else:
            d, margin = history["d"].to_numpy(), history["actual_margin"].to_numpy()
            slopes.append((season, float(d @ margin / (d @ d)), len(history)))
        ratings = _season_priors(
            _fbs_ids(season_games), season, last_fbs, mean, fcs, cfg.retention
        )
        states[season] = {"prior": dict(ratings)}
        processed: set = set()
        for week, cutoff in cutoffs.loc[
            cutoffs["season"] == season, ["week", "cutoff_utc"]
        ].itertuples(index=False):
            rows = _usable(season_games, week, cutoff)
            ids = set(rows["game_id"])
            if not processed <= ids:
                raise AssertionError(f"usable sets are not nested at {season}/{week}")
            _elo_advance(ratings, rows[~rows["game_id"].isin(processed)], cfg)
            processed = ids
            target = season_games[season_games["week"] == week]
            d = _elo_d(ratings, target, cfg)
            forecasts.append(
                target[KEYS].assign(
                    d=d,
                    p=_elo_p(d),
                    actual_margin=(
                        target["home_points"] - target["away_points"]
                    ).to_numpy(),
                )
            )
        _elo_advance(
            ratings, season_games[~season_games["game_id"].isin(processed)], cfg
        )
        states[season]["end"] = dict(ratings)
        fbs = _fbs_ids(season_games)
        last_fbs.update({team: (season, ratings[team]) for team in fbs})
        mean = float(np.mean([ratings[team] for team in fbs]))
        fcs = ratings[FCS]
    slope_frame = pd.DataFrame(slopes, columns=["season", "slope", "games"])
    frame = pd.concat(forecasts).merge(slope_frame[["season", "slope"]], on="season")
    frame["margin"] = frame["slope"] * frame["d"]
    frame = frame[KEYS + ["d", "p", "margin"]].sort_values(KEYS).reset_index(drop=True)
    return frame, slope_frame, states


def _elo_d(ratings: dict, rows: pd.DataFrame, cfg: EloConfig) -> np.ndarray:
    home = rows["home_ent"].map(ratings).to_numpy(dtype=float)
    away = rows["away_ent"].map(ratings).to_numpy(dtype=float)
    return home - away + np.where(rows["neutral"].to_numpy(), 0.0, cfg.home_advantage)


def _elo_p(d):
    return 1.0 / (1.0 + 10.0 ** (-d / 400.0))


def _elo_advance(ratings: dict, rows: pd.DataFrame, cfg: EloConfig) -> None:
    """Apply games in assumed-availability order (ties by game_id) to `ratings` in place."""
    for row in rows.sort_values(["available_utc", "game_id"]).itertuples(index=False):
        d = ratings[row.home_ent] - ratings[row.away_ent]
        d += 0.0 if row.neutral else cfg.home_advantage
        margin = row.home_points - row.away_points
        result = 1.0 if margin > 0 else 0.0 if margin < 0 else 0.5
        multiplier = max(1.0, np.log1p(abs(margin)))
        if result != 0.5:
            winner_gap = d if result == 1.0 else -d
            multiplier *= 2.2 / (0.001 * winner_gap + 2.2)
        delta = cfg.k * multiplier * (result - _elo_p(d))
        ratings[row.home_ent] += delta
        ratings[row.away_ent] -= delta


# ------------------------------------------------------------------ invariance check


def _synthetic_games() -> pd.DataFrame:
    """Fixed schedule: 2018, 2019, 2021; a returning team, a new FBS team, a promotion."""
    rng = np.random.default_rng(11)
    rosters = {
        2018: [1, 2, 3, 4, 5, 6, 7, 8],
        2019: [1, 2, 3, 4, 5, 6, 7, 9],
        2021: [1, 2, 3, 4, 5, 6, 7, 8, 101],
    }
    fcs_pool = [101, 102, 103]
    rows = []
    for season, roster in rosters.items():
        opponents = [t for t in fcs_pool if t not in roster]
        game_id = season * 1000
        for week in range(1, 7):
            start = pd.Timestamp(f"{season}-09-01 16:00", tz="UTC") + pd.Timedelta(
                weeks=week - 1
            )
            order = list(rng.permutation(roster))
            if len(order) % 2:
                order.append(opponents[week % len(opponents)])
            order += [
                roster[week % len(roster)],
                opponents[(week + 1) % len(opponents)],
            ]
            for slot, (home, away) in enumerate(zip(order[::2], order[1::2])):
                game_id += 1
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": game_id,
                        "kickoff_utc": start + pd.Timedelta(hours=slot),
                        "home_id": int(home),
                        "away_id": int(away),
                        "home_fbs": int(home) in roster,
                        "away_fbs": int(away) in roster,
                        "neutral": game_id % 5 == 0,
                        "home_points": float(
                            max(0, round(rng.normal(30 - home % 7, 8)))
                        ),
                        "away_points": float(
                            max(0, round(rng.normal(27 - away % 7, 8)))
                        ),
                        "season_type": "regular",
                    }
                )
    return pd.DataFrame(rows)


def synthetic_invariance_check() -> dict:
    """Changing one result must leave every forecast cut off before it bit-identical."""
    games = _synthetic_games()
    changed_id = int(
        games.loc[(games["season"] == 2019) & (games["week"] == 5), "game_id"].iloc[0]
    )
    changed = games.copy()
    changed.loc[changed["game_id"] == changed_id, "home_points"] += 17.0
    available = games.loc[games["game_id"] == changed_id, "kickoff_utc"].iloc[
        0
    ] + pd.Timedelta(hours=AVAILABILITY_HOURS)
    cutoffs = week_cutoffs(games)
    early = cutoffs[cutoffs["cutoff_utc"] < available][["season", "week"]]
    runs = {
        "ridge": lambda g: ridge_forecasts(g)[0],
        "elo": lambda g: elo_forecasts(g)[0],
        "ridge_permuted": lambda g: ridge_forecasts(
            g, permutation_seed=PERMUTATION_SEED
        )[0],
    }
    compared = {}
    for name, run in runs.items():
        base, other = run(games), run(changed)
        values = [c for c in base.columns if c not in KEYS]
        is_early = base[["season", "week"]].merge(early, how="left", indicator=True)[
            "_merge"
        ]
        mask = (is_early == "both").to_numpy()
        before, after = (
            base.loc[mask, values].to_numpy(),
            other.loc[mask, values].to_numpy(),
        )
        assert np.array_equal(before, after, equal_nan=True), (
            f"{name}: earlier forecast moved"
        )
        later_b, later_a = (
            base.loc[~mask, values].to_numpy(),
            other.loc[~mask, values].to_numpy(),
        )
        assert not np.array_equal(later_b, later_a, equal_nan=True), (
            f"{name}: change had no effect"
        )
        compared[name] = int(mask.sum())
    return compared
