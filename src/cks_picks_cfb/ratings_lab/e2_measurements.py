"""E2 feasibility measurements (contract section 3): inputs only, never scores.

Pure functions over already-loaded pandas frames; no file or network I/O.
Schemas: G (games) and P (plays) as in the E2 interface notes.  Every spec
number is a module-level constant.  The only outcome-free statistics are play
situations, success flags and pass/rush calls.
"""

from __future__ import annotations

import warnings
from collections import defaultdict, namedtuple
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.ratings_lab.adjusted_game import four_pass_graph

# ------------------------------------------------------------------ constants
EXCLUDED_SEASON = 2020
FIRST_SEASON = 2015
FIRST_PROE_SEASON = 2016  # 2015 has no M_2015
FIRST_MODELED_SEASON = 2018
LAG2_SEASON = 2021  # prior comes from 2019, lag 2
LAG2_PRIOR_SEASON = 2019
AVAILABILITY_DELAY = timedelta(hours=6)  # v5_later_week_6h_v1

INPUTS = ("PROE_O", "C_O", "X20_O", "V_D", "X20_D")
COMPONENTS = (
    "pass_sr_off",
    "rush_sr_off",
    "x20_off",
    "proe_off",
    "pass_sr_def",
    "rush_sr_def",
    "x20_def",
)
INPUT_COMPONENTS = {
    "PROE_O": ("proe_off",),
    "C_O": ("pass_sr_off", "rush_sr_off"),
    "X20_O": ("x20_off",),
    "V_D": ("pass_sr_def", "rush_sr_def"),
    "X20_D": ("x20_def",),
}
STATES = ("data_informed", "thin", "prior_only", "unavailable")
BANDS = ("0-1", "2-3", "4-5", "6-7", "8+")

# section 3: success thresholds by down, 20+ yards
SUCCESS_FRACTION = {1: 0.50, 2: 0.70, 3: 1.00, 4: 1.00}
EXPLOSIVE_YARDS = 20.0
# section 3 / 12: ambiguity cap, garbage agreement
AMBIGUOUS_CAP_SEASON = 0.030
AMBIGUOUS_CAP_POOLED = 0.020
GARBAGE_AGREEMENT_FLOOR = 0.999

# section 3.1: expected-pass model
EXPECTED_PASS_ESTIMATOR_PARAMS = {
    "penalty": "l2",
    "C": 1.0,
    "solver": "lbfgs",
    "fit_intercept": True,
    "max_iter": 1000,
    "tol": 1e-8,
}
DISTANCE_CLIP = (1.0, 25.0)
DISTANCE_HINGES = (3.0, 7.0, 10.0, 15.0)
YARDS_TO_GOAL_CLIP = (1.0, 99.0)
YARDS_TO_GOAL_HINGES = (10.0, 20.0, 40.0, 60.0, 80.0)
DIFF_CLIP = (-14.0, 14.0)
DIFF_HINGES = (-7.0, 0.0, 7.0)
EXPECTED_PASS_FEATURE_NAMES = (
    ("down2", "distance")
    + tuple(f"distance_h{int(c)}" for c in DISTANCE_HINGES)
    + ("yards_to_goal",)
    + tuple(f"yards_to_goal_h{int(c)}" for c in YARDS_TO_GOAL_HINGES)
    + ("diff",)
    + tuple(f"diff_h{int(c)}" for c in DIFF_HINGES)
    + ("q2", "q3", "down2_x_distance")
)
MODEL_DOWNS = (1, 2)
MODEL_QUARTERS = (1, 2, 3)

# section 3.3 / 3.4: construction
MIN_HALF_PLAYS = 40
MIN_RELIABILITY_GAMES = 6
MIN_TEAM_SEASONS = 200
MIN_LAMBDA_PAIRS = 100
PRIOR_ONLY_R_MAX = 0.05

# section 3.6: coverage floors
COVERAGE_FLOOR_POOLED = 0.70
COVERAGE_FLOOR_BAND = 0.50
BANDS_WITH_FLOOR = ("2-3", "4-5", "6-7", "8+")

# section 3.7: acceptance reliability
ACCEPTANCE_SEASONS = (2015, 2016, 2017, 2018, 2019, 2021)
ACCEPTANCE_SEGMENT1_GAMES = 4
ACCEPTANCE_MIN_GAMES = 8
ACCEPTANCE_MIN_PLAYS = 40
ACCEPTANCE_MIN_TEAM_SEASONS = 300
ACCEPTANCE_RESAMPLES = 2000
ACCEPTANCE_SEED = 20260928

# per-game aggregate columns
_PASS_N, _PASS_S, _RUSH_N, _RUSH_S, _ALL_N, _X20_S, _PROE_N, _PROE_SUM = range(8)
_MEASURES = (
    ("pass_sr", _PASS_S, _PASS_N),
    ("rush_sr", _RUSH_S, _RUSH_N),
    ("x20", _X20_S, _ALL_N),
)
_Row = namedtuple("_Row", "team unit_role opponent numerator denominator game_id")


class InputUnavailable(RuntimeError):  # noqa: N818 (name frozen by the interface)
    """A construction minimum, reliability or model prerequisite failed (a stop)."""

    def __init__(
        self,
        input: str,
        season: int,
        reason: str,
        value: float | int | None = None,
    ) -> None:
        super().__init__(f"{input} unavailable for {season}: {reason} ({value})")
        self.input = input
        self.season = season
        self.reason = reason
        self.value = value


class ExpectedPassNotConverged(RuntimeError):  # noqa: N818
    """The expected-pass logistic fit did not converge (a stop)."""


# ------------------------------------------------------------ eligible plays
def _unique_fbs_game_keys(games: pd.DataFrame) -> pd.MultiIndex:
    fbs = games[games["home_fbs"].astype(bool) & games["away_fbs"].astype(bool)]
    fbs = fbs[fbs["season"] != EXCLUDED_SEASON]
    return pd.MultiIndex.from_frame(fbs[["season", "game_id"]].drop_duplicates())


def _needed_yards(distance: np.ndarray, to_goal: np.ndarray) -> np.ndarray:
    return np.where(
        (distance <= 0) | ((to_goal > 0) & (distance >= to_goal)), to_goal, distance
    )


def eligible_plays(
    plays: pd.DataFrame, games: pd.DataFrame
) -> tuple[pd.DataFrame, dict]:
    """Section 3 filter.  Adds ``is_pass``, ``is_rush``, ``ambiguous``, ``success``, ``x20``.

    Ambiguous plays (``rush_attempt + dropback != 1``) stay in the returned frame,
    flagged, because the cap is measured against all eligible plays; every
    consumer here excludes them from rates and from the expected-pass model.
    """
    counts: dict = {"seasons": {}}
    garbage_agrees = plays["garbage"].to_numpy() == plays["garbage_check"].to_numpy()
    sack_ok = plays["dropback"].to_numpy() == 1
    for season in sorted(plays["season"].unique()):
        in_season = plays["season"].to_numpy() == season
        sacks = in_season & plays["sack_text"].to_numpy(dtype=bool)
        counts["seasons"][int(season)] = {
            "n_plays": int(in_season.sum()),
            "garbage_agreement_share": float(garbage_agrees[in_season].mean()),
            "n_sacks": int(sacks.sum()),
            "sack_dropback_share": float(sack_ok[sacks].mean()) if sacks.any() else 1.0,
        }

    fbs_keys = _unique_fbs_game_keys(games)
    in_fbs = pd.MultiIndex.from_frame(plays[["season", "game_id"]]).isin(fbs_keys)
    candidates = plays[in_fbs]
    v5 = scrimmage_play_mask(
        candidates
    )  # regulation, st/penalty/twopoint/garbage, live
    v5_plays = candidates[v5.to_numpy()]
    dead_by_flag = v5_plays["kneel"].astype(bool) | v5_plays["spike"].astype(bool)
    kept = v5_plays[~dead_by_flag.to_numpy()]

    down = kept["down"].to_numpy(dtype=float)
    needed = _needed_yards(
        kept["distance"].to_numpy(dtype=float),
        kept["yards_to_goal"].to_numpy(dtype=float),
    )
    valid = np.isin(down, (1, 2, 3, 4)) & (needed > 0)
    kept = kept[valid].copy()
    down, needed = down[valid], needed[valid]

    fraction = np.array([SUCCESS_FRACTION[int(d)] for d in down]) if len(kept) else down
    yards = kept["yards_gained"].to_numpy(dtype=float)
    rush = kept["rush_attempt"].to_numpy(dtype=float)
    dropback = kept["dropback"].to_numpy(dtype=float)
    kept["success"] = (yards >= fraction * needed).astype(np.int8)
    kept["x20"] = (yards >= EXPLOSIVE_YARDS).astype(np.int8)
    kept["is_pass"] = (dropback == 1) & (rush == 0)
    kept["is_rush"] = (rush == 1) & (dropback == 0)
    kept["ambiguous"] = ~(kept["is_pass"] | kept["is_rush"])

    for season, block in kept.groupby("season", sort=True):
        entry = counts["seasons"][int(season)]
        n_eligible = len(block)
        n_v5 = int((v5_plays["season"] == season).sum())
        in_block = v5_plays["season"] == season
        rushes = block["is_rush"]
        entry.update(
            n_eligible=n_eligible,
            n_ambiguous=int(block["ambiguous"].sum()),
            ambiguous_share=float(block["ambiguous"].mean()),
            kneel_share=float(
                v5_plays.loc[in_block, "kneel"].astype(bool).sum() / n_v5
            ),
            spike_share=float(
                v5_plays.loc[in_block, "spike"].astype(bool).sum() / n_v5
            ),
            scramble_text_share=(
                float(block.loc[rushes, "scramble_text"].astype(bool).mean())
                if rushes.any()
                else 0.0
            ),
        )
    kept_seasons = kept["season"]
    for season in counts["seasons"]:
        counts["seasons"][season].setdefault(
            "n_eligible", int((kept_seasons == season).sum())
        )
    return kept, counts


def check_play_counts(counts: dict) -> dict:
    """Contract section 12 items 3-5, from ``eligible_plays`` counts (2020 ignored)."""
    seasons = {s: c for s, c in counts["seasons"].items() if s != EXCLUDED_SEASON}
    played = {s: c for s, c in seasons.items() if c.get("n_eligible", 0) > 0}
    pooled_ambiguous = sum(c["n_ambiguous"] for c in played.values())
    pooled_eligible = sum(c["n_eligible"] for c in played.values())
    pooled_share = pooled_ambiguous / pooled_eligible if pooled_eligible else 0.0
    ambiguous_ok = {
        s: c["ambiguous_share"] <= AMBIGUOUS_CAP_SEASON for s, c in played.items()
    }
    garbage_ok = {
        s: c["garbage_agreement_share"] >= GARBAGE_AGREEMENT_FLOOR
        for s, c in seasons.items()
    }
    sacks_ok = {s: c["sack_dropback_share"] == 1.0 for s, c in seasons.items()}
    pooled_ok = pooled_share <= AMBIGUOUS_CAP_POOLED
    return {
        "ambiguous_season_ok": ambiguous_ok,
        "ambiguous_pooled_share": pooled_share,
        "ambiguous_pooled_ok": pooled_ok,
        "garbage_agreement_ok": garbage_ok,
        "sack_dropback_ok": sacks_ok,
        "all_ok": bool(
            all(ambiguous_ok.values())
            and pooled_ok
            and all(garbage_ok.values())
            and all(sacks_ok.values())
        ),
    }


# ------------------------------------------------------------ expected pass
def _hinge(x: np.ndarray, knot: float) -> np.ndarray:
    return np.maximum(x - knot, 0.0)


def expected_pass_features(plays: pd.DataFrame) -> np.ndarray:
    """The section 3.1 fixed basis (unstandardized)."""
    down2 = (plays["down"].to_numpy() == 2).astype(float)
    distance = np.clip(plays["distance"].to_numpy(dtype=float), *DISTANCE_CLIP)
    to_goal = np.clip(plays["yards_to_goal"].to_numpy(dtype=float), *YARDS_TO_GOAL_CLIP)
    diff = np.clip(plays["diff_clip"].to_numpy(dtype=float), *DIFF_CLIP)
    quarter = plays["quarter"].to_numpy()
    columns = (
        [down2, distance]
        + [_hinge(distance, c) for c in DISTANCE_HINGES]
        + [to_goal]
        + [_hinge(to_goal, c) for c in YARDS_TO_GOAL_HINGES]
        + [diff]
        + [_hinge(diff, c) for c in DIFF_HINGES]
        + [(quarter == 2).astype(float), (quarter == 3).astype(float), down2 * distance]
    )
    features = np.column_stack(columns)
    if not np.isfinite(features).all():
        raise ValueError(
            "expected-pass features are not finite (neutral plays need diff_clip)"
        )
    return features


def _model_domain(plays: pd.DataFrame) -> pd.Series:
    return (
        plays["neutral"].astype(bool)
        & ~plays["ambiguous"]
        & plays["down"].isin(MODEL_DOWNS)
        & plays["quarter"].isin(MODEL_QUARTERS)
    )


def expected_pass_training_seasons(u: int) -> tuple[int, ...]:
    return tuple(s for s in range(FIRST_SEASON, u) if s != EXCLUDED_SEASON)


def make_expected_pass_estimator() -> LogisticRegression:
    return LogisticRegression(**EXPECTED_PASS_ESTIMATOR_PARAMS)


@dataclass(frozen=True)
class ExpectedPassModel:
    u: int
    train_seasons: tuple[int, ...]
    n_train: int
    mean: np.ndarray
    scale: np.ndarray
    estimator: LogisticRegression
    n_iter: int
    converged: bool

    @property
    def coef(self) -> np.ndarray:
        return self.estimator.coef_[0]

    def predict(self, plays: pd.DataFrame) -> np.ndarray:
        """p-hat that the play is a pass (plays must carry diff_clip)."""
        z = (expected_pass_features(plays) - self.mean) / self.scale
        return self.estimator.predict_proba(z)[:, 1]

    def calibration_offset(self, plays: pd.DataFrame) -> float | None:
        """Mean p-hat minus mean pass on season-u model-domain plays (None if none)."""
        season_plays = plays[(plays["season"] == self.u) & _model_domain(plays)]
        if season_plays.empty:
            return None
        return float(self.predict(season_plays).mean() - season_plays["is_pass"].mean())

    def report(self, plays: pd.DataFrame | None = None) -> dict:
        return {
            "season": self.u,
            "train_seasons": list(self.train_seasons),
            "n_train": self.n_train,
            "n_iter": self.n_iter,
            "converged": self.converged,
            "coefficients": [float(c) for c in self.coef],
            "intercept": float(self.estimator.intercept_[0]),
            "calibration_offset": None
            if plays is None
            else self.calibration_offset(plays),
        }


def fit_expected_pass(plays: pd.DataFrame, u: int) -> ExpectedPassModel:
    """Train M_u on neutral, eligible, unambiguous plays of [2015, u) minus 2020."""
    seasons = expected_pass_training_seasons(u)
    train = plays[plays["season"].isin(seasons) & _model_domain(plays)]
    if train.empty:
        raise InputUnavailable("PROE_O", u, "no_expected_pass_training_data", 0)
    features = expected_pass_features(train)
    mean = features.mean(axis=0)
    scale = features.std(axis=0)
    scale = np.where(scale > 0, scale, 1.0)
    estimator = make_expected_pass_estimator()
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(
                (features - mean) / scale, train["is_pass"].to_numpy(dtype=int)
            )
        except ConvergenceWarning as exc:
            raise ExpectedPassNotConverged(f"M_{u} did not converge") from exc
    n_iter = int(np.max(estimator.n_iter_))
    return ExpectedPassModel(
        u=u,
        train_seasons=seasons,
        n_train=len(train),
        mean=mean,
        scale=scale,
        estimator=estimator,
        n_iter=n_iter,
        converged=n_iter < estimator.max_iter,
    )


# ------------------------------------------------------------------- states
def weaker_state(a: str, b: str) -> str:
    return max(a, b, key=STATES.index)


def classify_state(
    games_with_plays: int,
    exposure: float,
    *,
    prior_only_branch: bool = False,
    prior_available: bool = True,
) -> str:
    """Section 3.5 state of one component."""
    if not prior_available:
        return "unavailable"
    if prior_only_branch or exposure <= 0:
        return "prior_only"
    return "data_informed" if games_with_plays >= 2 else "thin"


def games_band(games_played: float) -> str:
    if not games_played >= 2:
        return BANDS[0]
    return BANDS[min(int(games_played) // 2, 4)]


# --------------------------------------------------------------- season data
@dataclass
class _Evaluation:
    """Per-component adjusted rate, exposure, games with plays, and league sums."""

    a: dict[str, dict[str, float]] = field(default_factory=dict)
    n: dict[str, dict[str, float]] = field(default_factory=dict)
    g: dict[str, dict[str, int]] = field(default_factory=dict)
    league: dict[str, tuple[float, float]] = field(default_factory=dict)


class _SeasonData:
    """One season's FBS-vs-FBS games with per-game play aggregates."""

    def __init__(
        self,
        season: int,
        games: pd.DataFrame,
        plays: pd.DataFrame,
        model: ExpectedPassModel | None,
    ) -> None:
        self.season = season
        games = games.sort_values(
            ["kickoff_utc", "game_id"], kind="stable"
        ).reset_index(drop=True)
        self.games = games
        self.teams = sorted(set(games["home_team"]) | set(games["away_team"]))
        self.game_ids = games["game_id"].to_numpy()
        self.weeks = games["week"].to_numpy()
        self.kickoffs = pd.DatetimeIndex(games["kickoff_utc"])
        self.available = self.kickoffs + AVAILABILITY_DELAY
        self.has_proe = model is not None
        self.agg = self._aggregate(plays, model)
        self.rows = {
            name: [self._game_rows(i, num, den) for i in range(len(games))]
            for name, num, den in _MEASURES
        }
        self._evals: dict[bytes, _Evaluation] = {}

    def _aggregate(
        self, plays: pd.DataFrame, model: ExpectedPassModel | None
    ) -> list[dict[str, np.ndarray]]:
        unambiguous = plays[~plays["ambiguous"]]
        frame = pd.DataFrame(
            {
                "game_id": unambiguous["game_id"].to_numpy(),
                "offense": unambiguous["offense"].to_numpy(),
                _PASS_N: unambiguous["is_pass"].to_numpy(dtype=float),
                _PASS_S: (unambiguous["is_pass"] * unambiguous["success"]).to_numpy(
                    dtype=float
                ),
                _RUSH_N: unambiguous["is_rush"].to_numpy(dtype=float),
                _RUSH_S: (unambiguous["is_rush"] * unambiguous["success"]).to_numpy(
                    dtype=float
                ),
                _ALL_N: 1.0,
                _X20_S: unambiguous["x20"].to_numpy(dtype=float),
                _PROE_N: 0.0,
                _PROE_SUM: 0.0,
            }
        )
        if model is not None:
            domain = _model_domain(unambiguous).to_numpy()
            if domain.any():
                p_hat = model.predict(unambiguous[domain])
                frame.loc[domain, _PROE_N] = 1.0
                frame.loc[domain, _PROE_SUM] = (
                    unambiguous.loc[domain, "is_pass"].to_numpy(dtype=float) - p_hat
                )
        sums = frame.groupby(["game_id", "offense"], sort=False).sum()
        lookup = {key: row.to_numpy() for key, row in sums.iterrows()}
        zeros = np.zeros(8)
        return [
            {team: lookup.get((gid, team), zeros) for team in (home, away)}
            for gid, home, away in zip(
                self.game_ids,
                self.games["home_team"],
                self.games["away_team"],
                strict=True,
            )
        ]

    def _game_rows(self, i: int, num: int, den: int) -> list[_Row]:
        home, away = self.games["home_team"].iat[i], self.games["away_team"].iat[i]
        gid = self.game_ids[i]
        rows: list[_Row] = []
        for offense, defense in ((home, away), (away, home)):
            values = self.agg[i][offense]
            if values[den] > 0:
                rows.append(
                    _Row(offense, "offense", defense, values[num], values[den], gid)
                )
                rows.append(
                    _Row(defense, "defense", offense, values[num], values[den], gid)
                )
        return rows

    def opponent(self, i: int, team: str) -> str:
        home = self.games["home_team"].iat[i]
        return self.games["away_team"].iat[i] if team == home else home

    def evaluate(self, indices: Sequence[int]) -> _Evaluation:
        key = np.asarray(indices, dtype=np.int64).tobytes()
        cached = self._evals.get(key)
        if cached is not None:
            return cached
        out = _Evaluation()
        for name, _num, den in _MEASURES:
            rows = [row for i in indices for row in self.rows[name][i]]
            adjusted = four_pass_graph(rows).adjusted if rows else {}
            exposure: dict[tuple[str, str], float] = defaultdict(float)
            played: dict[tuple[str, str], int] = defaultdict(int)
            league_num = league_den = 0.0
            for row in rows:
                exposure[(row.team, row.unit_role)] += row.denominator
                played[(row.team, row.unit_role)] += 1
                if row.unit_role == "offense":
                    league_num += row.numerator
                    league_den += row.denominator
            for side, role in (("off", "offense"), ("def", "defense")):
                comp = f"{name}_{side}"
                out.a[comp] = {t: v for (t, r), v in adjusted.items() if r == role}
                out.n[comp] = {t: v for (t, r), v in exposure.items() if r == role}
                out.g[comp] = {t: v for (t, r), v in played.items() if r == role}
                out.league[comp] = (league_num, league_den)
        proe_sum: dict[str, float] = defaultdict(float)
        proe_n: dict[str, float] = defaultdict(float)
        proe_g: dict[str, int] = defaultdict(int)
        for i in indices:
            for team, values in self.agg[i].items():
                if values[_PROE_N] > 0:
                    proe_sum[team] += values[_PROE_SUM]
                    proe_n[team] += values[_PROE_N]
                    proe_g[team] += 1
        out.a["proe_off"] = {t: proe_sum[t] / proe_n[t] for t in proe_n}
        out.n["proe_off"] = dict(proe_n)
        out.g["proe_off"] = dict(proe_g)
        out.league["proe_off"] = (sum(proe_sum.values()), sum(proe_n.values()))
        self._evals[key] = out
        return out

    @property
    def end(self) -> _Evaluation:
        return self.evaluate(list(range(len(self.games))))

    def team_series(self, comp: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """Chronological per-game (numerator, denominator) per team for one component."""
        if comp == "proe_off":
            num_i, den_i = _PROE_SUM, _PROE_N
        else:
            name = comp.rsplit("_", 1)[0]
            num_i, den_i = next((n, d) for m, n, d in _MEASURES if m == name)
        use_opponent = comp.endswith("_def")
        out: dict[str, list[tuple[float, float]]] = {t: [] for t in self.teams}
        for i, sides in enumerate(self.agg):
            for team in sides:
                values = sides[self.opponent(i, team)] if use_opponent else sides[team]
                out[team].append((values[num_i], values[den_i]))
        return {
            t: (np.array([v[0] for v in s]), np.array([v[1] for v in s]))
            for t, s in out.items()
        }


def _fbs_season_games(games: pd.DataFrame, season: int) -> pd.DataFrame:
    selected = games[
        (games["season"] == season)
        & games["home_fbs"].astype(bool)
        & games["away_fbs"].astype(bool)
    ]
    return selected.drop_duplicates("game_id")


def _build_seasons(
    plays: pd.DataFrame, games: pd.DataFrame, seasons: Iterable[int]
) -> tuple[dict[int, _SeasonData], dict[int, ExpectedPassModel]]:
    models: dict[int, ExpectedPassModel] = {}
    data: dict[int, _SeasonData] = {}
    for season in sorted(s for s in seasons if s != EXCLUDED_SEASON):
        model = (
            fit_expected_pass(plays, season) if season >= FIRST_PROE_SEASON else None
        )
        if model is not None:
            models[season] = model
        data[season] = _SeasonData(
            season,
            _fbs_season_games(games, season),
            plays[plays["season"] == season],
            model,
        )
    return data, models


# ------------------------------------------------------------- reliability
def _half_rates(
    sd: _SeasonData, comp: str, min_games: int, min_plays: int
) -> tuple[np.ndarray, np.ndarray, list[float]]:
    odd, even, exposures = [], [], []
    for num, den in sd.team_series(comp).values():
        if len(num) < min_games:
            continue
        halves = [
            (num[0::2].sum(), den[0::2].sum()),
            (num[1::2].sum(), den[1::2].sum()),
        ]
        if min(h[1] for h in halves) < min_plays:
            continue
        odd.append(halves[0][0] / halves[0][1])
        even.append(halves[1][0] / halves[1][1])
        exposures += [halves[0][1], halves[1][1]]
    return np.array(odd), np.array(even), exposures


def construction_reliability(
    data: dict[int, _SeasonData],
    comp: str,
    season: int,
    *,
    min_team_seasons: int = MIN_TEAM_SEASONS,
) -> tuple[float, float, int]:
    """Section 3.3: (r_S, m_bar_S, team-seasons).  Raises when not usable."""
    first = FIRST_PROE_SEASON if comp == "proe_off" else FIRST_SEASON
    odd_all, even_all, exposures = [], [], []
    for u in range(first, season):
        if u == EXCLUDED_SEASON or u not in data:
            continue
        odd, even, exp = _half_rates(
            data[u], comp, MIN_RELIABILITY_GAMES, MIN_HALF_PLAYS
        )
        if len(odd):
            odd_all.append(odd - odd.mean())
            even_all.append(even - even.mean())
            exposures += exp
    odd_x = np.concatenate(odd_all) if odd_all else np.array([])
    even_x = np.concatenate(even_all) if even_all else np.array([])
    if len(odd_x) < min_team_seasons:
        raise InputUnavailable(
            comp, season, "fewer_than_minimum_team_seasons", len(odd_x)
        )
    denominator = float(np.sqrt((odd_x**2).sum() * (even_x**2).sum()))
    if not denominator > 0:
        raise InputUnavailable(comp, season, "r_undefined", len(odd_x))
    r = float((odd_x * even_x).sum() / denominator)
    if not r > 0:
        raise InputUnavailable(comp, season, "r_nonpositive", r)
    return r, float(np.median(exposures)), len(odd_x)


def pseudo_count(m_bar: float, r: float) -> float:
    """k_S = m_bar (1 - r) / r, guarded against r <= 0 and negative k."""
    if not (np.isfinite(r) and r > 0):
        raise ValueError(f"pseudo-count needs r > 0, got {r}")
    k = m_bar * (1.0 - r) / r
    if not (np.isfinite(k) and k >= 0):
        raise ValueError(f"invalid pseudo-count {k}")
    return float(k)


def _league_rate(sd: _SeasonData, comp: str) -> float:
    num, den = sd.end.league[comp]
    return num / den if den > 0 else float("nan")


def season_profile(sd: _SeasonData, comp: str, k: float) -> dict[str, float]:
    """F_u^(S) = (n a + k L_u) / (n + k) for every team with exposure."""
    end = sd.end
    league = _league_rate(sd, comp)
    return {
        team: (n * end.a[comp][team] + k * league) / (n + k)
        for team, n in end.n[comp].items()
        if n > 0
    }


def prior_regression_coefficient(
    profiles: dict[int, dict[str, float]],
    leagues: dict[int, float],
    pairs: Sequence[tuple[int, int]],
    comp: str,
    season: int,
    *,
    min_pairs: int = MIN_LAMBDA_PAIRS,
) -> tuple[float, int]:
    """Section 3.4 lambda_S: pooled OLS slope truncated to [0, 1]; (lambda, n pairs)."""
    xs, ys = [], []
    for u, v in pairs:
        if u not in profiles or v not in profiles:
            continue
        for team in sorted(profiles[u].keys() & profiles[v].keys()):
            xs.append(profiles[u][team] - leagues[u])
            ys.append(profiles[v][team] - leagues[v])
    if len(xs) < min_pairs:
        raise InputUnavailable(comp, season, "fewer_than_minimum_pairs", len(xs))
    x, y = np.array(xs), np.array(ys)
    spread = float(((x - x.mean()) ** 2).sum())
    if not spread > 0:
        raise InputUnavailable(comp, season, "lambda_undefined", len(xs))
    return float(
        np.clip(((x - x.mean()) * (y - y.mean())).sum() / spread, 0.0, 1.0)
    ), len(xs)


def prior_season(season: int) -> int:
    return LAG2_PRIOR_SEASON if season == LAG2_SEASON else season - 1


def lambda_pairs(season: int, comp: str) -> list[tuple[int, int]]:
    first = FIRST_PROE_SEASON if comp == "proe_off" else FIRST_SEASON
    lag = 2 if season == LAG2_SEASON else 1
    return [
        (u, u + lag)
        for u in range(first, season)
        if u + lag < season and EXCLUDED_SEASON not in (u, u + lag)
    ]


@dataclass(frozen=True)
class _Construction:
    comp: str
    season: int
    r_s: float
    m_bar_s: float
    k_s: float
    n_team_seasons: int
    lambda_coef: float
    n_pairs: int
    prior_only_branch: bool
    f_prev: dict[str, float]
    l_prev: float

    def record(self) -> dict:
        return {
            "input": self.comp,
            "season": self.season,
            "r_s": self.r_s,
            "m_bar_s": self.m_bar_s,
            "k_s": self.k_s,
            "n_team_seasons": self.n_team_seasons,
            "lambda_coef": self.lambda_coef,
            "n_pairs": self.n_pairs,
            "prior_season": prior_season(self.season),
            "n_prior_teams": len(self.f_prev),
            "branch": "prior_only" if self.prior_only_branch else "standard",
        }


def construct_component(
    data: dict[int, _SeasonData],
    comp: str,
    season: int,
    *,
    min_team_seasons: int = MIN_TEAM_SEASONS,
    min_pairs: int = MIN_LAMBDA_PAIRS,
) -> _Construction:
    """Sections 3.3-3.4 for one component and measurement season (seasons < S only)."""
    r, m_bar, n_ts = construction_reliability(
        data, comp, season, min_team_seasons=min_team_seasons
    )
    k = pseudo_count(m_bar, r)
    first = FIRST_PROE_SEASON if comp == "proe_off" else FIRST_SEASON
    pool = [u for u in range(first, season) if u != EXCLUDED_SEASON and u in data]
    profiles = {u: season_profile(data[u], comp, k) for u in pool}
    leagues = {u: _league_rate(data[u], comp) for u in pool}
    lam, n_pairs = prior_regression_coefficient(
        profiles, leagues, lambda_pairs(season, comp), comp, season, min_pairs=min_pairs
    )
    prev = prior_season(season)
    return _Construction(
        comp=comp,
        season=season,
        r_s=r,
        m_bar_s=m_bar,
        k_s=k,
        n_team_seasons=n_ts,
        lambda_coef=lam,
        n_pairs=n_pairs,
        prior_only_branch=r <= PRIOR_ONLY_R_MAX,
        f_prev=profiles.get(prev, {}),
        l_prev=leagues.get(prev, float("nan")),
    )


# ---------------------------------------------------------------- profiles
@dataclass
class MeasurementResult:
    profiles: pd.DataFrame
    construction: list[dict]
    models: list[dict]
    counts: dict
    reconstruction: dict


def _profile_columns() -> list[str]:
    columns = [
        "season",
        "week",
        "cutoff_utc",
        "team",
        "games_played",
        "inputs_available_at",
    ]
    for comp in COMPONENTS:
        columns += [comp, f"{comp}_n", f"{comp}_state", f"{comp}_prior_source"]
    return columns


def _cutoff_profile_rows(
    sd: _SeasonData,
    prev: _SeasonData | None,
    constructions: dict[str, _Construction],
    week: int,
    cutoff: pd.Timestamp,
) -> pd.DataFrame:
    indices = [
        i
        for i in range(len(sd.games))
        if sd.weeks[i] < week and sd.available[i] <= cutoff
    ]
    ev = sd.evaluate(indices)
    prev_end = prev.end if prev is not None else None
    teams = sd.teams
    out: dict[str, object] = {
        "season": sd.season,
        "week": week,
        "cutoff_utc": cutoff,
        "team": teams,
        "games_played": [
            sum(1 for i in indices if team in sd.agg[i]) for team in teams
        ],
        "inputs_available_at": sd.available[indices].max() if indices else pd.NaT,
    }
    for comp in COMPONENTS:
        con = constructions[comp]
        cur_num, cur_den = ev.league[comp]
        if comp == "proe_off":
            league_now = cur_num / cur_den if cur_den > 0 else 0.0
        else:
            prev_num, prev_den = prev_end.league[comp] if prev_end else (0.0, 0.0)
            den = cur_den + prev_den
            league_now = (cur_num + prev_num) / den if den > 0 else float("nan")
        a = np.array([ev.a[comp].get(t, np.nan) for t in teams])
        n = np.array([ev.n[comp].get(t, 0.0) for t in teams])
        g = [ev.g[comp].get(t, 0) for t in teams]
        has_prior = np.array([t in con.f_prev for t in teams])
        f_prev = np.array([con.f_prev.get(t, np.nan) for t in teams])
        pi = np.where(
            has_prior, league_now + con.lambda_coef * (f_prev - con.l_prev), league_now
        )
        available = np.isfinite(pi)
        if con.prior_only_branch:
            x_hat = pi
        else:
            x_hat = np.where(
                n > 0, (n * np.nan_to_num(a) + con.k_s * pi) / (n + con.k_s), pi
            )
        out[comp] = np.where(available, x_hat, np.nan)
        out[f"{comp}_n"] = n
        out[f"{comp}_state"] = [
            classify_state(
                g[j],
                n[j],
                prior_only_branch=con.prior_only_branch,
                prior_available=available[j],
            )
            for j in range(len(teams))
        ]
        out[f"{comp}_prior_source"] = np.where(
            ~available, "none", np.where(has_prior, "history", "league")
        )
    return pd.DataFrame(out)


def build_profiles(
    plays: pd.DataFrame,
    games: pd.DataFrame,
    *,
    cutoffs: pd.DataFrame,
    seasons: Iterable[int] = range(FIRST_SEASON, 2026),
    min_team_seasons: int = MIN_TEAM_SEASONS,
    min_pairs: int = MIN_LAMBDA_PAIRS,
    first_modeled_season: int = FIRST_MODELED_SEASON,
) -> MeasurementResult:
    """Point-in-time profile table T for every team at every supplied cutoff.

    ``cutoffs`` carries ``season``, ``week`` and ``cutoff_utc`` (or
    ``kickoff_utc``).  Construction minimums apply to every modeled season and
    are never checked for warm-up seasons (which cannot be requested).
    """
    seasons = sorted(set(seasons) - {EXCLUDED_SEASON})
    cutoff_column = "cutoff_utc" if "cutoff_utc" in cutoffs.columns else "kickoff_utc"
    keys = (
        cutoffs[["season", "week", cutoff_column]]
        .drop_duplicates()
        .sort_values(["season", "week", cutoff_column], kind="stable")
    )
    modeled = sorted(keys["season"].unique())
    if any(
        s < first_modeled_season or s == EXCLUDED_SEASON or s not in seasons
        for s in modeled
    ):
        raise ValueError(
            f"cutoffs must be for modeled seasons >= {first_modeled_season}, not 2020"
        )

    elig, counts = eligible_plays(plays, games)
    data, models = _build_seasons(elig, games, seasons)
    frames: list[pd.DataFrame] = []
    construction: list[dict] = []
    reconstruction: dict = {}
    for season in modeled:
        constructions = {
            comp: construct_component(
                data,
                comp,
                season,
                min_team_seasons=min_team_seasons,
                min_pairs=min_pairs,
            )
            for comp in COMPONENTS
        }
        construction += [constructions[c].record() for c in COMPONENTS]
        reconstruction[season] = {
            comp: {
                "pairs": lambda_pairs(season, comp),
                "k_s": con.k_s,
                "l_prev": con.l_prev,
                "n_prior_teams": len(con.f_prev),
            }
            for comp, con in constructions.items()
        }
        sd, prev = data[season], data.get(prior_season(season))
        for week, cutoff in keys.loc[
            keys["season"] == season, ["week", cutoff_column]
        ].itertuples(index=False):
            frames.append(
                _cutoff_profile_rows(sd, prev, constructions, int(week), cutoff)
            )
    profiles = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=_profile_columns())
    )
    model_reports = [m.report(elig) for _, m in sorted(models.items())]
    return MeasurementResult(
        profiles, construction, model_reports, counts, reconstruction
    )


# -------------------------------------------------------- game-row inputs
def _input_values(
    profiles: pd.DataFrame, input_name: str
) -> tuple[pd.Series, pd.Series]:
    comps = INPUT_COMPONENTS[input_name]
    if len(comps) == 1:
        value = profiles[comps[0]]
        return value, profiles[f"{comps[0]}_state"].fillna("unavailable")
    value = profiles[comps[0]] - profiles[comps[1]]
    first, second = (profiles[f"{c}_state"].fillna("unavailable") for c in comps)
    return value, first.combine(second, weaker_state)


def game_row_inputs(profiles: pd.DataFrame, rows: pd.DataFrame) -> pd.DataFrame:
    """Schema X: the five inputs for each row, joined at the row's own cutoff."""
    key = ["season", "week", "cutoff_utc"]
    base = rows[["season", "week", "game_id", "kickoff_utc", "team", "opponent"]].copy()
    base["cutoff_utc"] = base["kickoff_utc"]
    pieces = {}
    for side, team_column in (("off", "team"), ("def", "opponent")):
        side_profiles = profiles.rename(columns={"team": team_column})
        pieces[side] = base[[*key, team_column]].merge(
            side_profiles, on=[*key, team_column], how="left", sort=False
        )
    out = base[["season", "game_id", "team"]].copy()
    for input_name in INPUTS:
        side = "off" if input_name.endswith("_O") else "def"
        value, state = _input_values(pieces[side], input_name)
        out[input_name] = value.to_numpy()
        out[f"{input_name}_state"] = state.fillna("unavailable").to_numpy()
    for side, suffix in (("off", "off"), ("def", "def")):
        played = pieces[side]["games_played"].fillna(0).to_numpy()
        out[f"games_played_{suffix}"] = played.astype(int)
        out[f"band_{suffix}"] = [games_band(p) for p in played]
    out["band_opp"] = out["band_def"]
    out["inputs_available_at"] = (
        pd.concat(
            [
                pieces["off"]["inputs_available_at"],
                pieces["def"]["inputs_available_at"],
            ],
            axis=1,
        )
        .max(axis=1)
        .to_numpy()
    )
    return out.reset_index(drop=True)


def coverage(
    x: pd.DataFrame, rows: pd.DataFrame, *, seasons: Iterable[int]
) -> pd.DataFrame:
    """Section 3.6: share of rows whose input is data_informed, pooled and by band.

    ``rows`` defines the denominator universe (rows absent from ``x`` count as
    unavailable); the band is the band of the team whose profile the input uses.
    """
    seasons = set(seasons)
    universe = rows.loc[rows["season"].isin(seasons), ["season", "game_id", "team"]]
    merged = universe.merge(x, on=["season", "game_id", "team"], how="left", sort=False)
    records = []
    for input_name in INPUTS:
        band_column = "band_off" if input_name.endswith("_O") else "band_def"
        state = merged[f"{input_name}_state"].fillna("unavailable")
        scopes = [("pooled", np.ones(len(merged), dtype=bool), COVERAGE_FLOOR_POOLED)]
        scopes += [
            (
                band,
                (merged[band_column] == band).to_numpy(),
                COVERAGE_FLOOR_BAND if band in BANDS_WITH_FLOOR else None,
            )
            for band in BANDS
        ]
        for scope, mask, floor in scopes:
            n_rows = int(mask.sum())
            counts = {s: int((state[mask] == s).sum()) for s in STATES}
            share = counts["data_informed"] / n_rows if n_rows else float("nan")
            records.append(
                {
                    "input": input_name,
                    "scope": scope,
                    "n_rows": n_rows,
                    **{f"n_{s}": c for s, c in counts.items()},
                    "covered_share": share,
                    "floor": floor,
                    "meets_floor": True if floor is None else bool(share >= floor),
                }
            )
    return pd.DataFrame(records)


# --------------------------------------------------- acceptance reliability
def _segment_value(
    sd: _SeasonData,
    team: str,
    comp: str,
    indices: Sequence[int],
    graphs: dict[str, tuple[dict, float]] | None,
) -> tuple[float, float]:
    """(opponent-adjusted raw segment rate, qualifying plays) for one component."""
    num = den = weight = shift = 0.0
    if comp == "proe_off":
        for i in indices:
            values = sd.agg[i][team]
            num, den = num + values[_PROE_SUM], den + values[_PROE_N]
        return (num / den if den > 0 else float("nan")), den
    name = comp.rsplit("_", 1)[0]
    num_i, den_i = next((n, d) for m, n, d in _MEASURES if m == name)
    adjusted, center = graphs[name]
    role = "defense" if comp.endswith("_def") else "offense"
    opponent_role = "offense" if role == "defense" else "defense"
    for i in indices:
        opponent = sd.opponent(i, team)
        values = sd.agg[i][opponent if role == "defense" else team]
        num, den = num + values[num_i], den + values[den_i]
        opp_value = adjusted.get((opponent, opponent_role))
        if opp_value is not None and values[den_i] > 0:
            weight += values[den_i]
            shift += (opp_value - center) * values[den_i]
    if den <= 0:
        return float("nan"), 0.0
    return num / den - (shift / weight if weight > 0 else 0.0), den


def segment_input_table(
    plays: pd.DataFrame,
    games: pd.DataFrame,
    *,
    seasons: Iterable[int] = ACCEPTANCE_SEASONS,
    min_games: int = ACCEPTANCE_MIN_GAMES,
    min_plays: int = ACCEPTANCE_MIN_PLAYS,
) -> pd.DataFrame:
    """Section 3.7 per-team-season segment values (long: season, team, input, seg1, seg2)."""
    seasons = sorted(set(seasons) - {EXCLUDED_SEASON})
    elig, _ = eligible_plays(plays, games)
    data, _ = _build_seasons(elig, games, [s for s in seasons if s >= FIRST_SEASON])
    records = []
    for season in seasons:
        sd = data[season]
        for team in sd.teams:
            mine = [i for i in range(len(sd.games)) if team in sd.agg[i]]
            if len(mine) < min_games:
                continue
            segments = (
                mine[:ACCEPTANCE_SEGMENT1_GAMES],
                mine[ACCEPTANCE_SEGMENT1_GAMES:],
            )
            keep = [i for i in range(len(sd.games)) if team not in sd.agg[i]]
            graphs = {}
            for name, _num, _den in _MEASURES:
                rows = [row for i in keep for row in sd.rows[name][i]]
                adjusted = four_pass_graph(rows).adjusted
                league_num = sum(r.numerator for r in rows if r.unit_role == "offense")
                league_den = sum(
                    r.denominator for r in rows if r.unit_role == "offense"
                )
                graphs[name] = (
                    adjusted,
                    league_num / league_den if league_den else float("nan"),
                )
            values = [
                {
                    comp: _segment_value(sd, team, comp, seg, graphs)
                    for comp in COMPONENTS
                }
                for seg in segments
            ]
            for input_name, comps in INPUT_COMPONENTS.items():
                if input_name == "PROE_O" and not sd.has_proe:
                    continue
                seg_values = []
                for segment in values:
                    qualifying = min(segment[c][1] for c in comps)
                    rate = segment[comps[0]][0] - (
                        segment[comps[1]][0] if len(comps) > 1 else 0.0
                    )
                    seg_values.append(rate if qualifying >= min_plays else float("nan"))
                records.append(
                    {
                        "season": season,
                        "team": team,
                        "input": input_name,
                        "segment1": seg_values[0],
                        "segment2": seg_values[1],
                    }
                )
    return pd.DataFrame(
        records, columns=["season", "team", "input", "segment1", "segment2"]
    )


def _correlation_rows(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    xc = x - x.mean(axis=-1, keepdims=True)
    yc = y - y.mean(axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (xc * yc).sum(-1) / np.sqrt((xc**2).sum(-1) * (yc**2).sum(-1))


def acceptance_reliability(
    plays: pd.DataFrame,
    games: pd.DataFrame,
    *,
    resamples: int = ACCEPTANCE_RESAMPLES,
    seed: int = ACCEPTANCE_SEED,
    seasons: Iterable[int] = ACCEPTANCE_SEASONS,
    min_games: int = ACCEPTANCE_MIN_GAMES,
    min_plays: int = ACCEPTANCE_MIN_PLAYS,
    min_team_seasons: int = ACCEPTANCE_MIN_TEAM_SEASONS,
) -> dict:
    """Section 3.7: segment-1 vs segment-2 correlation with a team-season cluster bootstrap."""
    table = segment_input_table(
        plays, games, seasons=seasons, min_games=min_games, min_plays=min_plays
    )
    report: dict = {}
    for input_name in INPUTS:
        block = table[table["input"] == input_name].dropna(
            subset=["segment1", "segment2"]
        )
        x, y = block["segment1"].to_numpy(), block["segment2"].to_numpy()
        n = len(block)
        entry: dict = {"n_team_seasons": n, "correlation": None}
        if n >= 3:
            entry["correlation"] = float(_correlation_rows(x, y))
            rng = np.random.default_rng(seed)
            draws = rng.integers(0, n, size=(resamples, n))
            boot = _correlation_rows(x[draws], y[draws])
            lower, upper = np.nanpercentile(boot, [2.5, 97.5])
            entry["reliability_lower"] = float(lower)
            entry["reliability_upper"] = float(upper)
        ok = n >= min_team_seasons and entry.get("reliability_lower", -1.0) > 0
        entry["status"] = "ok" if ok else "unavailable"
        entry["stop"] = not ok
        report[input_name] = entry
    return report
