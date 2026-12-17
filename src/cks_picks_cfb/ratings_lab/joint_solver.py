"""F1: the prior-anchored joint rating solver.

Contract: ``docs/plans/2026-12-15/f1-rating-solver.md``. Pure functions over
frames and arrays; no I/O. One season is solved at a time over the parameter
vector ``theta = [mu, h, o_1..o_P, d_1..d_P]``, where the ``P`` parameter columns
are teams (plus ``FCS_COMPOSITE`` for the tiered prior).
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import NamedTuple

import numpy as np
import pandas as pd
from scipy.linalg import cho_factor, cho_solve

from cks_picks_cfb.ratings.possession_intended_update import (
    AVAILABILITY_HOURS,
    usable_ppp_mask,
)
from cks_picks_cfb.ratings.possession_rating_materializer import build_terminal_tables
from cks_picks_cfb.ratings.possession_ratings import standardization


class JointSolverError(ValueError):
    """Inputs or states violate the F1 contract."""


SEASONS = (2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)
FIRST_SEASON = 2015
ROLES = ("offense", "defense")
FBS_TIERS = ("P4", "G5")
FCS_TIER = "FCS/other"
FCS_COMPOSITE = "FCS_COMPOSITE"
KAPPA_MU = 2000.0
KAPPA_H = 1000.0
SIGMA2_FLOOR = 1.0
V0_BOUNDS = (0.05, 2.0)
MIN_TIER_PAIRS = 10
MIN_SEASON_PAIRS = 2
# Amendment 2: 2015 standardizes with (0, 1), so its terminal "z" is raw PPP.
TIER_EXCLUDED_SEASONS = (2015,)
MIN_FCS_SEASONS = 3
FCS_DEFAULT_VARIANCE = 0.25
CONTROL_SEED = 20261215
CONTROL_STEPS = {"P-A": 1, "P-B": 2, "P-C": 3}
MAX_REDRAWS = 1000
MAX_UNPERMUTED_SHARE = 0.05


class Config(NamedTuple):
    k_off: float
    k_def: float
    gamma: float

    @property
    def id(self) -> str:
        return f"k_off={self.k_off:03g}_k_def={self.k_def:03g}_gamma={self.gamma:.2f}"


K_GRID = (8, 16, 32, 64, 128)
GAMMA_GRID = (1.00, 0.98, 0.95)
GRID = tuple(Config(*values) for values in product(K_GRID, K_GRID, GAMMA_GRID))


def require_development_seasons(seasons: Iterable[int]) -> None:
    """Refuse 2020, 2026 and anything else outside the development seasons."""
    if refused := sorted({int(s) for s in seasons} - set(SEASONS)):
        raise JointSolverError(f"refused seasons: {refused}")


def require_regular_season(
    frame: pd.DataFrame, postseason_keys: Collection[tuple[int, int]]
) -> None:
    """Refuse a frame (season, game_id) holding forbidden seasons or postseason games."""
    require_development_seasons(frame.season.unique())
    keys = pd.MultiIndex.from_frame(frame[["season", "game_id"]])
    if keys.isin([tuple(key) for key in postseason_keys]).any():
        raise JointSolverError("postseason games are refused")


# ------------------------------------------------------------ observations
def ppp_observations(
    observations: pd.DataFrame,
    games: pd.DataFrame,
    postseason_keys: Collection[tuple[int, int]],
) -> pd.DataFrame:
    """One usable offense observation per possession set, regular season only.

    ``observations`` is the V5 long table; ``games`` has ``season, game_id,
    home_team, away_team, neutral``. Returns ``season, week, game_id,
    kickoff_utc, team, opponent, venue, y, n``.
    """
    rows = observations[observations.measurement_id.eq("ppp")]
    require_development_seasons(rows.season.unique())
    keys = pd.MultiIndex.from_frame(rows[["season", "game_id"]])
    rows = rows[~keys.isin([tuple(key) for key in postseason_keys])]
    rows = rows[usable_ppp_mask(rows)]
    _check_mirror(rows)

    offense = rows[rows.unit_role.eq("offense")].merge(
        games[["season", "game_id", "home_team", "away_team", "neutral"]],
        on=["season", "game_id"],
        how="left",
        validate="many_to_one",
    )
    hosts = offense.team.eq(offense.home_team)
    visits = offense.team.eq(offense.away_team)
    if offense.neutral.isna().any() or not (hosts | visits).all():
        raise JointSolverError("observation without a matching game, team or venue")
    venue = np.where(offense.neutral.astype(bool), 0.0, np.where(hosts, 1.0, -1.0))
    numerator = pd.to_numeric(offense.numerator).astype(float)
    denominator = pd.to_numeric(offense.denominator).astype(float)
    result = offense[
        ["season", "week", "game_id", "kickoff_utc", "team", "opponent"]
    ].assign(venue=venue, y=numerator / denominator, n=denominator)
    return result.sort_values(["season", "week", "game_id", "team"], ignore_index=True)


def _check_mirror(rows: pd.DataFrame) -> None:
    """Every usable offense row must equal its opponent's defense row and back."""
    columns = ["season", "game_id", "team", "opponent", "numerator", "denominator"]
    offense = rows.loc[rows.unit_role.eq("offense"), columns]
    defense = rows.loc[rows.unit_role.eq("defense"), columns].rename(
        columns={"team": "opponent", "opponent": "team"}
    )
    keys = ["season", "game_id", "team", "opponent"]
    for side in (offense, defense):
        if side.duplicated(["season", "game_id", "team"]).any():
            raise JointSolverError("duplicate team-game-role PPP observation")
    both = offense.merge(defense, on=keys, how="outer", suffixes=("", "_mirror"))
    for column in ("numerator", "denominator"):
        values = pd.to_numeric(both[column])
        if not values.eq(pd.to_numeric(both[f"{column}_mirror"])).all():
            raise JointSolverError(f"defense mirror check failed on {column}")


# ------------------------------------------------------------ priors
class Scales(NamedTuple):
    """Previous-season centre and scale (c, s) of native PPP by unit."""

    c_off: float
    s_off: float
    c_def: float
    s_def: float


def season_scales(terminal: pd.DataFrame, season: int) -> Scales:
    require_development_seasons([season])
    values = [
        standardization(terminal, season=season, definition="ppp", role=role)
        for role in ROLES
    ]
    return Scales(*values[0], *values[1])


def terminal_z(terminal: pd.DataFrame) -> dict[tuple[int, str, str], float]:
    """V5's terminal z (quality-signed) by ``(season, team, role)``."""
    require_development_seasons(terminal.season.unique())
    tables = build_terminal_tables(terminal)
    return {
        (season, team, role): z
        for role in ROLES
        for season in SEASONS
        for team, (z, _) in tables[("ppp", role, season)]["teams"].items()
    }


def tier_learning_terms(
    z_term: Mapping[tuple[int, str, str], float],
) -> dict[tuple[int, str, str], float]:
    """The terminal z that the tiered priors may learn from (F1-B, B1, B2, P-B)."""
    return {k: z for k, z in z_term.items() if k[0] not in TIER_EXCLUDED_SEASONS}


@dataclass(frozen=True)
class SeasonPriors:
    """Prior (z0, v0) per parameter column and the team-to-column mapping."""

    season: int
    teams: tuple[str, ...]
    column: np.ndarray  # parameter column of each team
    fbs: np.ndarray  # bool per team
    labels: tuple[str, ...]  # parameter column names
    z0_off: np.ndarray
    z0_def: np.ndarray
    v0_off: np.ndarray
    v0_def: np.ndarray


Bundle = tuple[float, float, float, float]  # z0_off, z0_def, v0_off, v0_def


def _season_priors(
    season: int,
    teams: Sequence[str],
    fbs: np.ndarray,
    bundles: Mapping[str, Bundle],
    composite: Bundle | None = None,
) -> SeasonPriors:
    """Assemble columns; with ``composite``, non-FBS teams share one column."""
    labels = [t for t, is_fbs in zip(teams, fbs) if is_fbs or composite is None]
    values = [bundles[t] for t in labels]
    if composite is not None and not fbs.all():
        labels.append(FCS_COMPOSITE)
        values.append(composite)
    index = {label: i for i, label in enumerate(labels)}
    column = np.array([index.get(t, index.get(FCS_COMPOSITE)) for t in teams])
    array = np.array(values, dtype=float).reshape(-1, 4)
    if not np.isfinite(array).all() or (array[:, 2:] <= 0).any():
        raise JointSolverError("priors need finite means and positive variances")
    return SeasonPriors(
        season, tuple(teams), column, fbs, tuple(labels), *array.T.copy()
    )


def _certified(priors: pd.DataFrame, season: int) -> dict[str, dict[str, tuple]]:
    selected = priors[priors.season.eq(season)]
    if selected.duplicated(["team", "unit_role"]).any():
        raise JointSolverError("duplicate certified prior")
    result: dict[str, dict[str, tuple]] = {}
    for row in selected.itertuples(index=False):
        result.setdefault(str(row.team), {})[str(row.unit_role)] = (
            float(row.prior_mean),
            float(row.prior_variance),
        )
    return result


def with_neutral_fallbacks(
    priors: pd.DataFrame, season: int, teams: Iterable[str]
) -> tuple[pd.DataFrame, tuple[tuple[str, str], ...]]:
    """Add V5's no-predecessor prior (0, 1) for team-units absent from the table.

    The certified table can lack one role of a team as well as both. The added
    ``(team, role)`` pairs are returned so the caller can record them.
    """
    selected = priors[priors.season.eq(season)]
    have = set(zip(selected.team, selected.unit_role))
    added = tuple(
        (team, role)
        for team in sorted(set(teams))
        for role in ROLES
        if (team, role) not in have
    )
    rows = pd.DataFrame(
        [
            {
                "season": season,
                "team": team,
                "unit_role": role,
                "prior_mean": 0.0,
                "prior_variance": 1.0,
            }
            for team, role in added
        ]
    )
    return (pd.concat([priors, rows], ignore_index=True) if added else priors), added


def _v5_bundle(certified: Mapping, team: str) -> Bundle:
    try:
        (z_off, v_off), (z_def, v_def) = (certified[team][role] for role in ROLES)
    except KeyError as error:
        raise JointSolverError(f"no certified V5 prior for {team}") from error
    return z_off, z_def, v_off, v_def


def _teams_and_fbs(
    season: int, teams: Iterable[str], tiers: Mapping[tuple[int, str], str]
) -> tuple[list[str], np.ndarray]:
    require_development_seasons([season])
    names = sorted(set(teams))
    fbs = np.array([tiers.get((season, t), FCS_TIER) != FCS_TIER for t in names])
    if not fbs.any():
        raise JointSolverError("season has no FBS team")
    return names, fbs


def v5_priors(
    season: int,
    teams: Iterable[str],
    priors: pd.DataFrame,
    tiers: Mapping[tuple[int, str], str],
) -> SeasonPriors:
    """F1-A: the certified V5 priors, one parameter per team-unit."""
    names, fbs = _teams_and_fbs(season, teams, tiers)
    certified = _certified(priors, season)
    return _season_priors(
        season, names, fbs, {t: _v5_bundle(certified, t) for t in names}
    )


@dataclass(frozen=True)
class TierFit:
    """Learned tier means, carryover and prior variance for one unit."""

    mean: Mapping[str, float]
    rho: Mapping[str, float]
    v0: Mapping[str, float]
    pairs: Mapping[str, int]
    pooled: tuple[str, ...]
    season_pairs: int


def _fit_rho(current: np.ndarray, previous: np.ndarray, gap: np.ndarray) -> float:
    """Least squares of ``current = rho**gap * previous`` over rho in [0, 1]."""

    def loss(rho: float) -> float:
        return float(((current - rho**gap * previous) ** 2).sum())

    one, two = gap == 1, gap == 2
    if not (one | two).all():
        raise JointSolverError("season gaps other than 1 or 2 are unsupported")
    roots = np.roots(
        [
            4 * (previous[two] ** 2).sum(),
            0.0,
            2 * (previous[one] ** 2).sum() - 4 * (current * previous)[two].sum(),
            -2 * (current * previous)[one].sum(),
        ]
    )
    interior = [float(r.real) for r in roots if abs(r.imag) < 1e-9 and 0 < r.real < 1]
    return min([0.0, 1.0, *interior], key=loss)


def learn_tiers(
    z_term: Mapping[tuple[int, str, str], float],
    tiers: Mapping[tuple[int, str], str],
    season: int,
    role: str,
) -> TierFit:
    """Fit the tiered prior on data strictly before ``season``."""
    history = {
        (yr, team): z
        for (yr, team, unit), z in z_term.items()
        if unit == role and yr < season
    }
    by_tier: dict[str, list[float]] = {}
    for key, z in sorted(history.items()):
        by_tier.setdefault(tiers.get(key, FCS_TIER), []).append(z)
    mean = {tier: float(np.mean(values)) for tier, values in by_tier.items()}

    available = sorted({yr for yr, _ in history})
    season_pairs = [
        (prev, cur)
        for prev, cur in zip(SEASONS, SEASONS[1:])
        if prev in available and cur in available
    ]
    pairs: dict[str, list[tuple[float, float, int]]] = {tier: [] for tier in FBS_TIERS}
    for prev, cur in season_pairs:
        for (yr, team), z in sorted(history.items()):
            tier = tiers.get((yr, team), FCS_TIER)
            if yr != cur or tier not in pairs or (prev, team) not in history:
                continue
            prev_tier = tiers.get((prev, team), FCS_TIER)
            pairs[tier].append(
                (z - mean[tier], history[prev, team] - mean[prev_tier], cur - prev)
            )
    count = {tier: len(rows) for tier, rows in pairs.items()}
    if len(season_pairs) < MIN_SEASON_PAIRS:
        return TierFit(mean, {}, {}, count, (), len(season_pairs))

    rho, v0, pooled = {}, {}, []
    for tier in FBS_TIERS:
        rows = pairs[tier]
        if len(rows) < MIN_TIER_PAIRS:
            rows = [row for tier_rows in pairs.values() for row in tier_rows]
            pooled.append(tier)
        if not rows:
            raise JointSolverError("no FBS team pairs to learn the tiered prior")
        current, previous, gap = np.array(rows, dtype=float).T
        rho[tier] = _fit_rho(current, previous, gap)
        residual = current - rho[tier] ** gap * previous
        v0[tier] = float(np.clip((residual**2).mean(), *V0_BOUNDS))
    return TierFit(mean, rho, v0, count, tuple(pooled), len(season_pairs))


def _composite_bundle(
    season: int,
    teams: Sequence[str],
    fbs: np.ndarray,
    fits: Sequence[TierFit],
    certified: Mapping,
    z_term: Mapping[tuple[int, str, str], float],
    tiers: Mapping[tuple[int, str], str],
) -> Bundle:
    means, variances = [], []
    for index, (role, fit) in enumerate(zip(ROLES, fits)):
        if fit.season_pairs < MIN_SEASON_PAIRS:
            fcs = [t for t, is_fbs in zip(teams, fbs) if not is_fbs]
            means.append(float(np.mean([_v5_bundle(certified, t)[index] for t in fcs])))
        else:
            means.append(fit.mean[FCS_TIER])
        yearly: dict[int, list[float]] = {}
        for (yr, team, unit), z in z_term.items():
            if (
                unit == role
                and yr < season
                and tiers.get((yr, team), FCS_TIER) == FCS_TIER
            ):
                yearly.setdefault(yr, []).append(z)
        season_means = [np.mean(yearly[yr]) for yr in sorted(yearly)]
        variance = (
            np.var(season_means)
            if len(season_means) >= MIN_FCS_SEASONS
            else FCS_DEFAULT_VARIANCE
        )
        variances.append(float(np.clip(variance, *V0_BOUNDS)))
    return means[0], means[1], variances[0], variances[1]


def tiered_priors(
    season: int,
    teams: Iterable[str],
    priors: pd.DataFrame,
    tiers: Mapping[tuple[int, str], str],
    z_term: Mapping[tuple[int, str, str], float],
    *,
    variant: str = "B",
) -> SeasonPriors:
    """F1-B tiered priors, or the B1/B2 decompositions of §6.

    B1 is A with learned rho (carryover toward zero, V5 variance). B2 adds tier
    means and tier variances. B adds ``FCS_COMPOSITE``. With fewer than two
    season pairs every individual team keeps its V5 prior.
    """
    if variant not in ("B1", "B2", "B"):
        raise JointSolverError(f"unknown tiered prior variant {variant}")
    names, fbs = _teams_and_fbs(season, teams, tiers)
    certified = _certified(priors, season)
    fits = [learn_tiers(z_term, tiers, season, role) for role in ROLES]
    position = SEASONS.index(season)
    previous = SEASONS[position - 1] if position else None

    bundles: dict[str, Bundle] = {}
    for team, is_fbs in zip(names, fbs):
        if not is_fbs:
            if variant != "B":
                bundles[team] = _v5_bundle(certified, team)
            continue
        if fits[0].season_pairs < MIN_SEASON_PAIRS:
            bundles[team] = _v5_bundle(certified, team)
            continue
        tier = tiers[season, team]
        means, variances = [], []
        for index, (role, fit) in enumerate(zip(ROLES, fits)):
            z_prev = z_term.get((previous, team, role))
            if variant == "B1":
                v5 = _v5_bundle(certified, team)
                gap = season - previous
                mean = v5[index] if z_prev is None else fit.rho[tier] ** gap * z_prev
                variance = v5[index + 2]
            else:
                mean, variance = fit.mean[tier], fit.v0[tier]
                if z_prev is not None:
                    prev_tier = tiers.get((previous, team), FCS_TIER)
                    mean += fit.rho[tier] ** (season - previous) * (
                        z_prev - fit.mean[prev_tier]
                    )
            means.append(mean)
            variances.append(variance)
        bundles[team] = (means[0], means[1], variances[0], variances[1])

    composite = None
    if variant == "B" and not fbs.all():
        composite = _composite_bundle(
            season, names, fbs, fits, certified, z_term, tiers
        )
    return _season_priors(season, names, fbs, bundles, composite)


@dataclass(frozen=True)
class PriorSystem:
    """Prior means in PPP and the k-independent parts of the penalty."""

    priors: SeasonPriors
    scales: Scales
    mean: np.ndarray  # theta layout
    kappa_mu: float
    kappa_h: float

    def precision(self, config: Config) -> np.ndarray:
        """Diagonal of Lambda: the effective prior exposure in possessions."""
        return np.concatenate(
            [
                [self.kappa_mu, self.kappa_h],
                config.k_off / self.priors.v0_off,
                config.k_def / self.priors.v0_def,
            ]
        )


def prior_system(
    priors: SeasonPriors, scales: Scales, h_prior: float = 0.0
) -> PriorSystem:
    """Map z priors to PPP (§3.6). 2015 forces ``kappa_mu = 0`` and ``m_h = 0``."""
    first = priors.season == FIRST_SEASON
    m_mu = scales.c_off
    mean = np.concatenate(
        [
            [m_mu, 0.0 if first else h_prior],
            scales.c_off + scales.s_off * priors.z0_off - m_mu,
            m_mu - scales.c_def + scales.s_def * priors.z0_def,
        ]
    )
    return PriorSystem(priors, scales, mean, 0.0 if first else KAPPA_MU, KAPPA_H)


# ------------------------------------------------------------ design and solve
@dataclass(frozen=True)
class Design:
    """One season's observations encoded against a parameter space."""

    season: int
    size: int  # length of theta
    game_id: np.ndarray
    week: np.ndarray
    available_ns: np.ndarray
    y: np.ndarray
    n: np.ndarray
    columns: np.ndarray  # (rows, 4) theta indices of mu, h, o_i, d_j
    values: np.ndarray  # (rows, 4) design entries 1, v, 1, -1
    pairs: np.ndarray  # (rows, 16) flat indices into X'X
    products: np.ndarray  # (rows, 16) entries of x x'

    def dense(self) -> np.ndarray:
        x = np.zeros((len(self.y), self.size))
        np.put_along_axis(x, self.columns, self.values, axis=1)
        return x


def design(observations: pd.DataFrame, priors: SeasonPriors) -> Design:
    """Encode one season of :func:`ppp_observations` rows."""
    rows = observations[observations.season.eq(priors.season)]
    column = dict(zip(priors.teams, priors.column))
    offense, defense = rows.team.map(column), rows.opponent.map(column)
    if offense.isna().any() or defense.isna().any():
        raise JointSolverError("observation names a team without a prior")
    count, params = len(rows), len(priors.labels)
    size = 2 + 2 * params
    columns = np.column_stack(
        [
            np.zeros(count, dtype=np.int64),
            np.ones(count, dtype=np.int64),
            2 + offense.to_numpy(np.int64),
            2 + params + defense.to_numpy(np.int64),
        ]
    )
    values = np.column_stack(
        [np.ones(count), rows.venue.to_numpy(float), np.ones(count), -np.ones(count)]
    )
    available = pd.to_datetime(rows.kickoff_utc, utc=True) + pd.Timedelta(
        hours=AVAILABILITY_HOURS
    )
    return Design(
        season=priors.season,
        size=size,
        game_id=rows.game_id.to_numpy(np.int64),
        week=rows.week.to_numpy(np.int64),
        available_ns=available.dt.as_unit("ns").astype("int64").to_numpy(),
        y=rows.y.to_numpy(float),
        n=rows.n.to_numpy(float),
        columns=columns,
        values=values,
        pairs=(columns[:, :, None] * size + columns[:, None, :]).reshape(count, 16),
        products=(values[:, :, None] * values[:, None, :]).reshape(count, 16),
    )


def evidence_mask(
    data: Design, *, week: int, cutoff: pd.Timestamp, game_id: int | None = None
) -> np.ndarray:
    """§3.5: earlier source week, available by the cutoff, never the target game."""
    cutoff = pd.Timestamp(cutoff)
    if cutoff.tzinfo is None:
        raise JointSolverError("rating cutoff must have a timezone")
    mask = (data.week < week) & (data.available_ns <= cutoff.as_unit("ns").value)
    if game_id is not None:
        mask &= data.game_id != game_id
    return mask


def weights(data: Design, mask: np.ndarray, *, week: int, gamma: float) -> np.ndarray:
    """``W = n * gamma**(target_week - source_week)`` over the evidence rows."""
    return data.n[mask] * gamma ** (week - data.week[mask])


class Gram(NamedTuple):
    """``X'WX`` and ``X'Wy``; independent of k, so shared across the k grid."""

    matrix: np.ndarray
    moment: np.ndarray


def _cross_product(data: Design, mask: np.ndarray, weight: np.ndarray) -> np.ndarray:
    # bincount returns integers for empty evidence, hence the cast.
    return (
        np.bincount(
            data.pairs[mask].ravel(),
            weights=(data.products[mask] * weight[:, None]).ravel(),
            minlength=data.size**2,
        )
        .astype(float)
        .reshape(data.size, data.size)
    )


def gram(data: Design, mask: np.ndarray, weight: np.ndarray) -> Gram:
    moment = np.bincount(
        data.columns[mask].ravel(),
        weights=(data.values[mask] * (weight * data.y[mask])[:, None]).ravel(),
        minlength=data.size,
    )
    return Gram(_cross_product(data, mask, weight), moment.astype(float))


def _unidentified(system: PriorSystem, has_evidence: bool) -> bool:
    """Amendment 1 item 1: a 2015 cutoff without evidence is not solved."""
    return system.priors.season == FIRST_SEASON and not has_evidence


def _factor(matrix: np.ndarray, precision: np.ndarray):
    penalized = matrix.copy()
    penalized.flat[:: len(precision) + 1] += precision
    return cho_factor(penalized, lower=True, overwrite_a=True, check_finite=False)


def solve_gram(cross: Gram, system: PriorSystem, config: Config) -> np.ndarray:
    """``(X'WX + Lambda)^-1 (X'Wy + Lambda m)`` by Cholesky."""
    if _unidentified(system, cross.matrix[0, 0] > 0):
        return system.mean.copy()
    precision = system.precision(config)
    return cho_solve(
        _factor(cross.matrix, precision),
        cross.moment + precision * system.mean,
        check_finite=False,
    )


def solve(
    data: Design,
    mask: np.ndarray,
    system: PriorSystem,
    config: Config,
    *,
    week: int,
) -> np.ndarray:
    """Uncached point estimate at one cutoff."""
    weight = weights(data, mask, week=week, gamma=config.gamma)
    return solve_gram(gram(data, mask, weight), system, config)


def solve_dense(
    data: Design,
    mask: np.ndarray,
    system: PriorSystem,
    config: Config,
    *,
    week: int,
) -> np.ndarray:
    """Reference solution: ``lstsq`` on the augmented (data + prior) system."""
    if _unidentified(system, bool(mask.any())):
        return system.mean.copy()
    root = np.sqrt(weights(data, mask, week=week, gamma=config.gamma))
    prior_root = np.sqrt(system.precision(config))
    x = np.vstack([data.dense()[mask] * root[:, None], np.diag(prior_root)])
    y = np.concatenate([data.y[mask] * root, prior_root * system.mean])
    return np.linalg.lstsq(x, y, rcond=None)[0]


class SolveKey(NamedTuple):
    """Amendment 1 item 2."""

    season: int
    week: int
    config: Config
    prior_id: str
    control_id: str
    evidence_id: str


def evidence_id(data: Design, mask: np.ndarray) -> str:
    """Hash of the selected (game, offense) observation identities."""
    keys = np.column_stack([data.game_id[mask], data.columns[mask, 2]])
    return hashlib.sha256(keys.tobytes()).hexdigest()


class EvidenceGroup(NamedTuple):
    """Targets sharing a week and evidence set; solve once with these arguments."""

    week: int
    cutoff: pd.Timestamp
    game_id: int  # representative target
    game_ids: tuple[int, ...]


def group_targets(data: Design, targets: pd.DataFrame) -> list[EvidenceGroup]:
    """Group ``game_id, week, kickoff_utc`` targets by (week, evidence set)."""
    groups: dict[tuple[int, str], tuple[pd.Timestamp, list[int]]] = {}
    ordered = targets.sort_values(["week", "kickoff_utc", "game_id"])
    for row in ordered.itertuples(index=False):
        week, game_id = int(row.week), int(row.game_id)
        cutoff = pd.Timestamp(row.kickoff_utc)
        mask = evidence_mask(data, week=week, cutoff=cutoff, game_id=game_id)
        key = week, evidence_id(data, mask)
        groups.setdefault(key, (cutoff, []))[1].append(game_id)
    return [
        EvidenceGroup(week, cutoff, games[0], tuple(games))
        for (week, _), (cutoff, games) in groups.items()
    ]


class SeasonSolver:
    """Cached solves for one season, prior identity and control identity."""

    def __init__(
        self,
        data: Design,
        system: PriorSystem,
        *,
        prior_id: str,
        control_id: str = "none",
    ) -> None:
        if data.season != system.priors.season or data.size != len(system.mean):
            raise JointSolverError("design and priors describe different spaces")
        self.data = data
        self.system = system
        self.prior_id = prior_id
        self.control_id = control_id
        self.solutions: dict[SolveKey, np.ndarray] = {}
        self._grams: dict[tuple[int, str, float], Gram] = {}

    def theta(
        self,
        *,
        week: int,
        cutoff: pd.Timestamp,
        config: Config,
        game_id: int | None = None,
    ) -> np.ndarray:
        """Read-only theta for one target; reuses solves with the same key."""
        mask = evidence_mask(self.data, week=week, cutoff=cutoff, game_id=game_id)
        identity = evidence_id(self.data, mask)
        key = SolveKey(
            self.data.season,
            week,
            config,
            self.prior_id,
            self.control_id,
            identity,
        )
        if key not in self.solutions:
            gram_key = week, identity, config.gamma
            if gram_key not in self._grams:
                weight = weights(self.data, mask, week=week, gamma=config.gamma)
                self._grams[gram_key] = gram(self.data, mask, weight)
            solution = solve_gram(self._grams[gram_key], self.system, config)
            solution.flags.writeable = False
            self.solutions[key] = solution
        return self.solutions[key]


# ------------------------------------------------------------ uncertainty
class ResidualFit(NamedTuple):
    """The gamma = 1 end-of-season solve behind the next season's sigma2 and m_h."""

    theta: np.ndarray
    sigma2: float
    dof: float
    floored: bool

    @property
    def h(self) -> float:
        return float(self.theta[1])


def end_of_season_fit(
    data: Design, system: PriorSystem, *, k_off: float, k_def: float
) -> ResidualFit:
    """``sigma2 = sum(n r^2) / (N - tr(2H - HH'))``, floored at 1.0."""
    count = len(data.y)
    if not count:
        raise JointSolverError("end-of-season fit needs observations")
    config = Config(k_off, k_def, 1.0)
    cross = gram(data, np.ones(count, dtype=bool), data.n)
    factor = _factor(cross.matrix, system.precision(config))
    theta = solve_gram(cross, system, config)
    smoother = cho_solve(factor, cross.matrix, check_finite=False)
    # H = sqrt(n) X A^-1 X' sqrt(n): tr(H) = tr(M), tr(HH') = tr(MM), M = A^-1 G.
    dof = count - 2 * np.trace(smoother) + (smoother * smoother.T).sum()
    residual = data.y - (theta[data.columns] * data.values).sum(axis=1)
    raw = float((data.n * residual**2).sum() / dof)
    return ResidualFit(theta, max(raw, SIGMA2_FLOOR), float(dof), raw < SIGMA2_FLOOR)


def working_covariance(
    data: Design,
    mask: np.ndarray,
    system: PriorSystem,
    config: Config,
    *,
    week: int,
    sigma2: float,
) -> np.ndarray | None:
    """``sigma2 A^-1 (X'W D^-1 W X + Lambda) A^-1``; None at an unsolved 2015 cutoff."""
    if _unidentified(system, bool(mask.any())):
        return None
    weight = weights(data, mask, week=week, gamma=config.gamma)
    precision = system.precision(config)
    factor = _factor(_cross_product(data, mask, weight), precision)
    middle = _cross_product(data, mask, weight**2 / data.n[mask])
    middle.flat[:: data.size + 1] += precision
    half = cho_solve(factor, middle, check_finite=False)
    covariance = sigma2 * cho_solve(factor, half.T, check_finite=False)
    return (covariance + covariance.T) / 2


def prior_to_scale_ratio(
    sigma2: float, config: Config, scales: Scales
) -> tuple[float, float]:
    """``tau / (s sqrt(v0))`` for offense and defense, with tau^2 = sigma2 v0 / k."""
    return (
        float(np.sqrt(sigma2 / config.k_off) / scales.s_off),
        float(np.sqrt(sigma2 / config.k_def) / scales.s_def),
    )


# ------------------------------------------------------------ transforms
class LinearMap(NamedTuple):
    """``value = matrix @ theta + offset``."""

    matrix: np.ndarray
    offset: np.ndarray

    def __call__(self, theta: np.ndarray) -> np.ndarray:
        return self.matrix @ theta + self.offset

    def covariance(self, covariance: np.ndarray) -> np.ndarray:
        return self.matrix @ covariance @ self.matrix.T

    def variance(self, covariance: np.ndarray) -> np.ndarray:
        return ((self.matrix @ covariance) * self.matrix).sum(axis=1)


def linear_maps(priors: SeasonPriors, scales: Scales) -> dict[str, LinearMap]:
    """§3.8 transforms, one row per team (``mu_centred`` has one row).

    ``o, d`` are the raw strengths; ``O, D, R`` are centred on contemporaneous
    FBS teams; ``z_off, z_def`` are the uncentred, venue-free bridge inputs.
    """
    teams, params = len(priors.teams), len(priors.labels)
    size = 2 + 2 * params
    offense = np.zeros((teams, size))
    offense[np.arange(teams), 2 + priors.column] = 1.0
    defense = np.zeros((teams, size))
    defense[np.arange(teams), 2 + params + priors.column] = 1.0
    mu = np.zeros((1, size))
    mu[0, 0] = 1.0
    mean_off = offense[priors.fbs].mean(axis=0)
    mean_def = defense[priors.fbs].mean(axis=0)
    zero = np.zeros(teams)
    return {
        "o": LinearMap(offense, zero),
        "d": LinearMap(defense, zero),
        "O": LinearMap(offense - mean_off, zero),
        "D": LinearMap(defense - mean_def, zero),
        "R": LinearMap(offense - mean_off + defense - mean_def, zero),
        "mu_centred": LinearMap(mu + mean_off - mean_def, np.zeros(1)),
        "z_off": LinearMap(
            (mu + offense) / scales.s_off,
            np.full(teams, -scales.c_off / scales.s_off),
        ),
        "z_def": LinearMap(
            (defense - mu) / scales.s_def,
            np.full(teams, scales.c_def / scales.s_def),
        ),
    }


def game_difference(maps: Mapping[str, LinearMap], home: int, away: int) -> LinearMap:
    """``R_home - R_away`` by team row index."""
    rating = maps["R"]
    return LinearMap((rating.matrix[home] - rating.matrix[away])[None, :], np.zeros(1))


def rating_states(
    theta: np.ndarray, priors: SeasonPriors, scales: Scales
) -> pd.DataFrame:
    """One row per team. ``h`` enters no column."""
    maps = linear_maps(priors, scales)
    columns = {name: maps[name](theta) for name in maps if name != "mu_centred"}
    return pd.DataFrame(
        {
            "team": priors.teams,
            "fbs": priors.fbs,
            **columns,
            "mu_centred": maps["mu_centred"](theta)[0],
        }
    )


def require_venue_free(
    states: pd.DataFrame,
    theta: np.ndarray,
    priors: SeasonPriors,
    scales: Scales,
    tolerance: float = 1e-12,
) -> None:
    """Reject states that differ from the venue-free transform of theta."""
    expected = rating_states(theta, priors, scales).set_index("team")
    actual = states.set_index("team")
    if set(actual.index) != set(expected.index):
        raise JointSolverError("states cover a different team set")
    columns = [c for c in ("o", "d", "O", "D", "R", "z_off", "z_def") if c in actual]
    if not {"z_off", "z_def"} <= set(columns):
        raise JointSolverError("states lack bridge inputs")
    delta = (actual[columns] - expected.loc[actual.index, columns]).abs()
    if not (delta.to_numpy() <= tolerance).all():
        raise JointSolverError("states are not the venue-free transform of theta")


def priors_only_states(priors: SeasonPriors) -> pd.DataFrame:
    """Frozen priors-only arm: each team's states equal its prior z."""
    return pd.DataFrame(
        {
            "team": priors.teams,
            "fbs": priors.fbs,
            "z_off": priors.z0_off[priors.column],
            "z_def": priors.z0_def[priors.column],
        }
    )


# ------------------------------------------------------------ diagnostics
def _unit_totals(data: Design, column: int, values: np.ndarray, mask: np.ndarray):
    """Sum values by offense (column 2) or defense (column 3) parameter."""
    params = (data.size - 2) // 2
    start = 2 if column == 2 else 2 + params
    return np.bincount(
        data.columns[mask, column] - start, weights=values, minlength=params
    )


def independent_shrinkage(
    data: Design,
    mask: np.ndarray,
    system: PriorSystem,
    config: Config,
    *,
    week: int,
) -> np.ndarray:
    """ISE (§6): each team-unit against an average opponent; mu, h at prior means."""
    params = (data.size - 2) // 2
    m_mu, m_h = system.mean[0], system.mean[1]
    precision = system.precision(config)
    theta = system.mean.copy()
    weight = weights(data, mask, week=week, gamma=config.gamma)
    residual = data.y[mask] - m_mu - m_h * data.values[mask, 1]
    for column, sign, start in ((2, 1.0, 2), (3, -1.0, 2 + params)):
        unit = slice(start, start + params)
        exposure = _unit_totals(data, column, weight, mask)
        total = _unit_totals(data, column, sign * weight * residual, mask)
        theta[unit] = (precision[unit] * system.mean[unit] + total) / (
            precision[unit] + exposure
        )
    return theta


def prior_weight_proxy(
    data: Design,
    mask: np.ndarray,
    system: PriorSystem,
    config: Config,
    *,
    week: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Diagnostic proxy ``(k/v0) / (k/v0 + sum W)`` per parameter column."""
    precision = system.precision(config)[2:]
    weight = weights(data, mask, week=week, gamma=config.gamma)
    exposure = np.concatenate(
        [_unit_totals(data, column, weight, mask) for column in (2, 3)]
    )
    proxy = precision / (precision + exposure)
    return tuple(np.split(proxy, 2))


# ------------------------------------------------------------ negative controls
def _control_rng(control: str, season: int, week: int) -> np.random.Generator:
    return np.random.default_rng(
        [CONTROL_SEED, int(season), int(week), CONTROL_STEPS[control]]
    )


def permute_opponents(
    observations: pd.DataFrame, tiers: Mapping[tuple[int, str], str]
) -> tuple[pd.DataFrame, int]:
    """P-A: shuffle opponents within (season, week, FBS or FCS), never self-paired.

    Returns the permuted observations and the number of unpermuted rows.
    """
    result = observations.sort_values(
        ["season", "week", "game_id", "team"], ignore_index=True
    )
    opponent = result.opponent.to_numpy(copy=True)
    team = result.team.to_numpy()
    unpermuted = 0
    for (season, week), block in result.groupby(["season", "week"], sort=True):
        rng = _control_rng("P-A", season, week)
        fcs = np.array(
            [tiers.get((season, t), FCS_TIER) == FCS_TIER for t in block.opponent]
        )
        for stratum in (False, True):
            rows = block.index.to_numpy()[fcs == stratum]
            if not len(rows):
                continue
            for _ in range(MAX_REDRAWS if len(rows) > 1 else 0):
                draw = rng.permutation(opponent[rows])
                if (draw != team[rows]).all():
                    opponent[rows] = draw
                    break
            else:
                unpermuted += len(rows)
    result["opponent"] = opponent
    return result, unpermuted


def permute_prior_links(
    priors: SeasonPriors, tiers: Mapping[tuple[int, str], str]
) -> tuple[SeasonPriors, int]:
    """P-B: relink FBS teams to priors, keeping each tier's set of priors.

    Step 1 shuffles the P4/G5 labels among FBS teams (counts kept). Step 2 deals
    the priors of each real tier among the teams now carrying its label.
    Returns the permuted priors and the number of unpermuted teams.
    """
    rng = _control_rng("P-B", priors.season, 0)
    teams = np.flatnonzero(priors.fbs)
    real = np.array([tiers[priors.season, priors.teams[i]] for i in teams])
    pooled = np.array([(real == tier).sum() > 1 for tier in real])
    labels = real.copy()
    labels[pooled] = rng.permutation(real[pooled])
    donor = priors.column[teams].copy()
    for tier in FBS_TIERS:
        donors = np.flatnonzero(pooled & (real == tier))
        if len(donors):
            donor[pooled & (labels == tier)] = rng.permutation(
                priors.column[teams[donors]]
            )
    recipient = priors.column[teams]
    arrays = {}
    for name in ("z0_off", "z0_def", "v0_off", "v0_def"):
        values = getattr(priors, name).copy()
        values[recipient] = getattr(priors, name)[donor]
        arrays[name] = values
    return replace(priors, **arrays), int((~pooled).sum())


def permute_fcs_indicator(games: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """P-C: shuffle the ``FCS`` column across games within each (season, week)."""
    result = games.sort_values(["season", "week", "game_id"], ignore_index=True)
    values = result.FCS.to_numpy(copy=True)
    unpermuted = 0
    for (season, week), block in result.groupby(["season", "week"], sort=True):
        rows = block.index.to_numpy()
        if len(rows) < 2:
            unpermuted += len(rows)
            continue
        values[rows] = _control_rng("P-C", season, week).permutation(values[rows])
    result["FCS"] = values
    return result, unpermuted


def require_control_coverage(unpermuted: int, total: int) -> None:
    """Stop when more than 5% of a control stays unpermuted."""
    if total <= 0 or unpermuted > MAX_UNPERMUTED_SHARE * total:
        raise JointSolverError(f"control left {unpermuted} of {total} unpermuted")


# ------------------------------------------------------------ selection
def fold_seasons(scored_season: int) -> tuple[int, ...]:
    """Validation folds: 2018, 2019, 2021 and 2022 through ``scored_season - 1``."""
    if scored_season not in SEASONS or scored_season < 2022:
        raise JointSolverError(f"{scored_season} is not a scored season")
    return tuple(s for s in SEASONS if 2018 <= s < scored_season)


def select_configuration(mae: Mapping[Config, float]) -> Config:
    """Within 0.5% of the best: largest gamma, k_def, k_off, then lowest id."""
    if not mae or not all(np.isfinite(value) for value in mae.values()):
        raise JointSolverError("configuration scores are missing or non-finite")
    best = min(mae.values())
    tied = sorted((c for c in mae if mae[c] <= best * 1.005), key=lambda c: c.id)
    return max(tied, key=lambda c: (c.gamma, c.k_def, c.k_off))


def select_for_season(
    errors: pd.DataFrame,
    scored_season: int,
    configs: Sequence[Config] = GRID,
) -> tuple[Config, dict[Config, float]]:
    """Select from per-game FBS-vs-FBS rows ``config, season, abs_error``.

    ``config`` holds ``Config.id``. Every configuration must cover every fold
    with the same number of games. Returns the choice and the MAE surface.
    """
    folds = fold_seasons(scored_season)
    used = errors[errors.season.isin(folds)]
    counts = used.groupby(["config", "season"]).size().unstack(fill_value=0)
    if (
        set(counts.index) != {c.id for c in configs}
        or set(counts.columns) != set(folds)
        or (counts.nunique() != 1).any()
        or (counts == 0).any().any()
    ):
        raise JointSolverError("fold errors are incomplete or unbalanced")
    pooled = used.groupby("config").abs_error.mean()
    surface = {c: float(pooled[c.id]) for c in configs}
    return select_configuration(surface), surface


# ------------------------------------------------------------ decisions
STEPS = ("A", "B", "C")
DELTA = {"A": 0.15, "B": 0.10, "C": 0.05}
DELTA_EARLY = {"A": 0.30, "B": 0.15, "C": 0.10}
CONTROL_OF_STEP = {"A": "P-A", "B": "P-B", "C": "P-C"}
CUMULATIVE_DELTA = 0.15
# Amendment 2, Policy B+: inclusive limits on the two secondary point estimates.
TEAM_SCORE_LIMIT = -0.05
TOTAL_LIMIT = -0.10


class Comparison(NamedTuple):
    """Paired gain (MAE reduction), block 95% bounds and Holm-adjusted p."""

    gain: float
    lower: float
    upper: float
    p_holm: float = 1.0


@dataclass(frozen=True)
class StepEvidence:
    overall: Comparison  # step against its comparator
    early: Comparison  # calendar weeks 0-4
    control_lower: float  # real arm against its own control, block lower bound
    team_score_lower: float
    total_lower: float
    team_score_gain: float
    total_gain: float
    season_gains: Mapping[int, float]


def paused_controls(controls: Mapping[str, Comparison]) -> tuple[str, ...]:
    """§6 outcome 1. Each comparison is the control over its preceding comparator."""
    if set(controls) != set(CONTROL_OF_STEP.values()):
        raise JointSolverError("all three controls are required")
    return tuple(
        name
        for step, name in CONTROL_OF_STEP.items()
        if controls[name].gain >= DELTA[step]
        and controls[name].p_holm < 0.05
        and controls[name].lower > 0
    )


def step_outcome(step: str, evidence: StepEvidence, *, paused: bool) -> str:
    """§7.4, in order: paused, close, retain, early_specialist, inconclusive."""
    if paused:
        return "paused"
    overall, early = evidence.overall, evidence.early
    delta = DELTA[step]
    retain = (
        overall.gain >= delta
        and overall.p_holm < 0.05
        and overall.lower > 0
        and evidence.control_lower > 0
        and early.lower > -0.20
        and evidence.team_score_gain >= TEAM_SCORE_LIMIT
        and evidence.total_gain >= TOTAL_LIMIT
        and min(evidence.season_gains.values()) >= -0.20
    )
    specialist = (
        not retain
        and early.gain >= DELTA_EARLY[step]
        and early.p_holm < 0.05
        and early.lower > 0
        and overall.lower > -0.05
        and evidence.team_score_lower > -0.05
    )
    if overall.upper < delta and not specialist:
        return "close"
    if retain:
        return "retain"
    return "early_specialist" if specialist else "inconclusive"


class Cumulative(NamedTuple):
    """An arm against Operational V5."""

    gain: float
    lower: float
    early_lower: float
    team_gain: float
    total_gain: float


def eligible_arms(
    outcomes: Mapping[str, str],
    cumulative: Mapping[str, Cumulative],
    c_over_b_lower: float,
) -> tuple[str, ...]:
    """§8. A pause stops all arms; B does not depend on A; C requires B."""
    if "paused" in outcomes.values():
        return ()

    def passes(arm: str) -> bool:
        value = cumulative[arm]
        return (
            outcomes[arm] == "retain"
            and value.gain >= CUMULATIVE_DELTA
            and value.lower > 0
            and value.early_lower > -0.20
            and value.team_gain >= TEAM_SCORE_LIMIT
            and value.total_gain >= TOTAL_LIMIT
        )

    eligible = [arm for arm in ("A", "B") if passes(arm)]
    if "B" in eligible and passes("C") and c_over_b_lower > 0:
        eligible.append("C")
    return tuple(eligible)


def survivor(eligible: Sequence[str]) -> str | None:
    """The largest eligible arm."""
    return max(eligible, key=STEPS.index) if eligible else None
