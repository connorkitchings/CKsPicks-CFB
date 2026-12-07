"""Pure game-level facts for the V6 research foundation.

Two read-only derivations over development-season, regular-season games:

* `build_game_facts`: overtime and regulation-margin facts from line scores,
  cross-checked against certified finals and play periods.
* `build_team_crosswalk` / `build_game_population`: season-specific team
  classification and the FBS-vs-FBS / FBS-vs-FCS population of each game.

Nothing here performs I/O except `load_team_pulls`, which reads pinned source
bytes through `ResearchStorage.read_source`. Builders own all persistence.
CFBD postgame win probability, Elo and excitement columns are never projected.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from cks_picks_cfb.data.data_first_phase2d import (
    DEVELOPMENT_SEASONS,
    FORBIDDEN_SEASONS,
)

from .artifacts import ResearchStorage

REFUSED_SEASONS = frozenset(FORBIDDEN_SEASONS) | {2026}
REGULATION_PERIODS = 4

GAME_COLUMNS = (
    "season",
    "week",
    "game_id",
    "season_type",
    "completed",
    "home_id",
    "away_id",
    "home_team",
    "away_team",
    "home_points",
    "away_points",
    "home_line_scores",
    "away_line_scores",
)
OUTCOME_COLUMNS = ("season", "game_id", "home_points", "away_points")
PLAY_COLUMNS = ("game_id", "period")
CLASSIFICATION_GAME_COLUMNS = (
    "season",
    "week",
    "game_id",
    "season_type",
    "home_id",
    "away_id",
    "home_classification",
    "away_classification",
)
CLASSIFICATION_OPTIONAL_COLUMNS = ("population", "classification_unresolved")

FACT_COLUMNS = (
    "season",
    "week",
    "game_id",
    "home_id",
    "away_id",
    "home_team",
    "away_team",
    "home_points",
    "away_points",
    "home_line_scores",
    "away_line_scores",
    "n_periods",
    "overtime",
    "ot_periods",
    "regulation_home_points",
    "regulation_away_points",
    "regulation_margin",
    "final_margin",
    "plays_max_period",
    "evidence",
    "status",
    "quarantine_reason",
)
INT_FACT_COLUMNS = (
    "home_points",
    "away_points",
    "n_periods",
    "ot_periods",
    "regulation_home_points",
    "regulation_away_points",
    "regulation_margin",
    "final_margin",
    "plays_max_period",
)

TEAM_CLASSIFICATIONS = frozenset({"fbs", "fcs", "ii", "iii"})
BELOW_FCS = frozenset({"ii", "iii"})


# ------------------------------------------------------------------ guards
def _require_columns(frame: pd.DataFrame, columns: Sequence[str], label: str) -> None:
    if missing := [c for c in columns if c not in frame.columns]:
        raise ValueError(f"{label} is missing columns: {missing}")


def _require_development_regular(games: pd.DataFrame, label: str) -> None:
    seasons = {int(s) for s in pd.to_numeric(games["season"], errors="raise").unique()}
    if refused := seasons & REFUSED_SEASONS:
        raise ValueError(f"{label}: refused seasons {sorted(refused)}")
    if outside := seasons - set(DEVELOPMENT_SEASONS):
        raise ValueError(f"{label}: non-development seasons {sorted(outside)}")
    kinds = games["season_type"].astype(str).str.casefold()
    if bad := sorted(set(kinds) - {"regular"}):
        raise ValueError(f"{label}: only regular-season games are allowed, got {bad}")


def _require_unique_keys(frame: pd.DataFrame, keys: list[str], label: str) -> None:
    if frame.duplicated(keys).any():
        raise ValueError(f"{label} contains duplicate {keys} keys")


# ------------------------------------------------------------- line scores
def parse_line_scores(value: Any) -> list[int] | None:
    """Return non-negative integer period scores, or None if unusable."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if not isinstance(value, (list, tuple)) or not value:
        return None
    parsed: list[int] = []
    for item in value:
        if isinstance(item, (bool, np.bool_)) or item is None:
            return None
        if isinstance(item, (int, np.integer)):
            number = int(item)
        elif isinstance(item, (float, np.floating)) and math.isfinite(item):
            if not float(item).is_integer():
                return None
            number = int(item)
        else:
            return None
        if number < 0:
            return None
        parsed.append(number)
    return parsed


def _int_or_none(value: Any) -> int | None:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number) or not float(number).is_integer():
        return None
    return int(number)


# ------------------------------------------------------------ overtime facts
def _fact_row(game: Mapping[str, Any], outcome: Mapping[str, Any] | None, plays_max):
    home_ls = parse_line_scores(game["home_line_scores"])
    away_ls = parse_line_scores(game["away_line_scores"])
    home_final = away_final = None
    if outcome is not None:
        home_final = _int_or_none(outcome["home_points"])
        away_final = _int_or_none(outcome["away_points"])
    row: dict[str, Any] = {
        "season": int(game["season"]),
        "week": int(game["week"]),
        "game_id": int(game["game_id"]),
        "home_id": _int_or_none(game["home_id"]),
        "away_id": _int_or_none(game["away_id"]),
        "home_team": game["home_team"],
        "away_team": game["away_team"],
        "home_points": home_final,
        "away_points": away_final,
        "home_line_scores": None if home_ls is None else json.dumps(home_ls),
        "away_line_scores": None if away_ls is None else json.dumps(away_ls),
        "n_periods": None,
        "overtime": None,
        "ot_periods": None,
        "regulation_home_points": None,
        "regulation_away_points": None,
        "regulation_margin": None,
        "final_margin": None,
        "plays_max_period": plays_max,
        "evidence": "line_scores_only" if plays_max is None else "line_scores+plays",
        "status": "quarantined",
        "quarantine_reason": None,
    }

    def quarantine(reason: str) -> dict[str, Any]:
        row["quarantine_reason"] = reason
        return row

    if home_ls is None or away_ls is None:
        return quarantine("line_scores_unparseable")
    if len(home_ls) != len(away_ls) or len(home_ls) < REGULATION_PERIODS:
        return quarantine("line_score_period_count_invalid")
    n = len(home_ls)
    reg_home, reg_away = (
        sum(home_ls[:REGULATION_PERIODS]),
        sum(away_ls[:REGULATION_PERIODS]),
    )
    row.update(
        n_periods=n,
        overtime=n > REGULATION_PERIODS,
        ot_periods=n - REGULATION_PERIODS,
        regulation_home_points=reg_home,
        regulation_away_points=reg_away,
        regulation_margin=reg_home - reg_away,
    )
    if home_final is None or away_final is None:
        return quarantine("missing_certified_final")
    row["final_margin"] = home_final - away_final
    game_home = _int_or_none(game["home_points"])
    game_away = _int_or_none(game["away_points"])
    if (game_home, game_away) != (home_final, away_final):
        return quarantine("points_source_disagreement")
    if sum(home_ls) != home_final or sum(away_ls) != away_final:
        return quarantine("line_score_sum_mismatch")
    if n > REGULATION_PERIODS and reg_home != reg_away:
        return quarantine("overtime_without_tied_regulation")
    if n == REGULATION_PERIODS and home_final == away_final:
        return quarantine("regulation_game_tied_final")
    if plays_max is not None:
        if n == REGULATION_PERIODS and plays_max > REGULATION_PERIODS:
            return quarantine("plays_exceed_line_scores")
        if n > REGULATION_PERIODS and plays_max <= REGULATION_PERIODS:
            return quarantine("plays_missing_overtime")
    row["status"] = "verified"
    return row


def build_game_facts(
    games: pd.DataFrame, outcomes: pd.DataFrame, plays: pd.DataFrame
) -> pd.DataFrame:
    """One fact row per completed development-season regular-season game."""
    _require_columns(games, GAME_COLUMNS, "games")
    _require_columns(outcomes, OUTCOME_COLUMNS, "outcomes")
    _require_columns(plays, PLAY_COLUMNS, "plays")
    games = games.loc[:, list(GAME_COLUMNS)]
    outcomes = outcomes.loc[:, list(OUTCOME_COLUMNS)]
    _require_development_regular(games, "games")
    if not games["completed"].astype(bool).all():
        raise ValueError("games: only completed games are allowed")
    _require_unique_keys(games, ["season", "game_id"], "games")
    _require_unique_keys(outcomes, ["season", "game_id"], "outcomes")

    outcome_by_key = {
        (int(r["season"]), int(r["game_id"])): r for r in outcomes.to_dict("records")
    }
    plays_max = (
        pd.to_numeric(plays["period"], errors="coerce")
        .groupby(plays["game_id"].astype(int))
        .max()
        .dropna()
    )
    plays_max_by_game = {int(k): int(v) for k, v in plays_max.items()}

    rows = [
        _fact_row(
            game,
            outcome_by_key.get((int(game["season"]), int(game["game_id"]))),
            plays_max_by_game.get(int(game["game_id"])),
        )
        for game in games.to_dict("records")
    ]
    facts = pd.DataFrame(rows, columns=list(FACT_COLUMNS))
    for column in INT_FACT_COLUMNS:
        facts[column] = facts[column].astype("Int64")
    facts["overtime"] = facts["overtime"].astype("boolean")
    return facts.sort_values(["season", "game_id"], ignore_index=True)


def _count_reasons(frame: pd.DataFrame, reason: str) -> dict[str, int]:
    counts = frame[reason].dropna().value_counts()
    return {str(k): int(v) for k, v in sorted(counts.items())}


def summarize_facts(facts: pd.DataFrame) -> dict[str, Any]:
    """Per-season counts: games, overtime, verified, quarantined by reason."""
    seasons: dict[str, Any] = {}
    for season, part in facts.groupby("season", sort=True):
        seasons[str(int(season))] = {
            "games": int(len(part)),
            "overtime": int(part["overtime"].fillna(False).astype(bool).sum()),
            "verified": int(part["status"].eq("verified").sum()),
            "quarantined": int(part["status"].eq("quarantined").sum()),
            "quarantine_reasons": _count_reasons(part, "quarantine_reason"),
            "evidence": {
                str(k): int(v) for k, v in part["evidence"].value_counts().items()
            },
        }
    return seasons


def quarantine_games(facts: pd.DataFrame) -> list[dict[str, Any]]:
    held = facts.loc[facts["status"].eq("quarantined")]
    return [
        {
            "season": int(r.season),
            "game_id": int(r.game_id),
            "reason": str(r.quarantine_reason),
        }
        for r in held.itertuples(index=False)
    ]


# ------------------------------------------------------ classification
def _classification(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if value is pd.NA:
        return None
    normalized = str(value).strip().casefold()
    return normalized or None


def load_team_pulls(
    storage: ResearchStorage, pins: Mapping[int, tuple[str, str]]
) -> dict[int, list[dict[str, Any]]]:
    """Read pinned season team pulls; a checksum mismatch raises."""
    pulls: dict[int, list[dict[str, Any]]] = {}
    for season, (key, expected) in sorted(pins.items()):
        payload = json.loads(storage.read_source(key=key, expected_sha256=expected))
        if not isinstance(payload, list):
            raise ValueError(f"team pull {key} is not a list")
        pulls[int(season)] = payload
    return pulls


def build_team_crosswalk(pulls: Mapping[int, Sequence[Mapping[str, Any]]]):
    """`(season, team_id) -> school, classification, conference`; duplicates refused."""
    rows: list[dict[str, Any]] = []
    for season, teams in sorted(pulls.items()):
        if season not in DEVELOPMENT_SEASONS:
            raise ValueError(f"team pull for non-development season {season}")
        for team in teams:
            team_id = _int_or_none(team.get("id"))
            if team_id is None:
                raise ValueError(f"team without integer id in {season}: {team}")
            classification = _classification(team.get("classification"))
            if (
                classification is not None
                and classification not in TEAM_CLASSIFICATIONS
            ):
                raise ValueError(
                    f"unknown classification {classification!r} for {season}/{team_id}"
                )
            rows.append(
                {
                    "season": int(season),
                    "team_id": team_id,
                    "school": team.get("school"),
                    "classification": classification,
                    "conference": team.get("conference"),
                }
            )
    crosswalk = pd.DataFrame(
        rows, columns=["season", "team_id", "school", "classification", "conference"]
    )
    if crosswalk.duplicated(["season", "team_id"]).any():
        dupes = crosswalk.loc[
            crosswalk.duplicated(["season", "team_id"], keep=False),
            ["season", "team_id"],
        ]
        raise ValueError(f"duplicate team ids in crosswalk: {dupes.to_dict('records')}")
    return crosswalk.sort_values(["season", "team_id"], ignore_index=True)


def _resolve_game(
    game: Mapping[str, Any], lookup: Mapping[tuple[int, int], str | None]
) -> dict[str, Any]:
    season = int(game["season"])
    sides = {}
    for side in ("home", "away"):
        team_id = _int_or_none(game[f"{side}_id"])
        sides[side] = {
            "id": team_id,
            "game": _classification(game[f"{side}_classification"]),
            "known": (season, team_id) in lookup,
            "xwalk": lookup.get((season, team_id)),
        }
    captured = _classification(game.get("population"))
    row = {
        "season": season,
        "week": int(game["week"]),
        "game_id": int(game["game_id"]),
        "home_id": sides["home"]["id"],
        "away_id": sides["away"]["id"],
        "home_game_classification": sides["home"]["game"],
        "away_game_classification": sides["away"]["game"],
        "home_crosswalk_classification": sides["home"]["xwalk"],
        "away_crosswalk_classification": sides["away"]["xwalk"],
        "home_classification": None,
        "away_classification": None,
        "captured_population": captured,
        "population": "quarantined",
        "quarantine_reason": None,
    }

    def quarantine(reason: str) -> dict[str, Any]:
        row["quarantine_reason"] = reason
        return row

    if any(s["xwalk"] is None for s in sides.values()):
        return quarantine("team_missing_from_crosswalk")
    if any(s["game"] and s["game"] != s["xwalk"] for s in sides.values()):
        return quarantine("crosswalk_game_classification_disagree")
    # Game-level classification is primary; the crosswalk is the fallback.
    classes = {k: s["game"] or s["xwalk"] for k, s in sides.items()}
    row["home_classification"], row["away_classification"] = (
        classes["home"],
        classes["away"],
    )
    if any(c in BELOW_FCS for c in classes.values()):
        return quarantine("below_fcs")
    if captured == "unresolved" or _truthy(game.get("classification_unresolved")):
        return quarantine("classification_unresolved")
    if "fbs" not in classes.values():
        return quarantine("no_fbs_team")
    population = "fbs_fbs" if classes["home"] == classes["away"] == "fbs" else "fbs_fcs"
    if captured is not None and captured != population:
        return quarantine("population_disagrees_with_captured")
    row["population"] = population
    return row


def _truthy(value: Any) -> bool:
    if value is None or value is pd.NA:
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    if isinstance(value, str):
        return value.strip().casefold() in {"1", "true", "yes"}
    return bool(value)


def build_game_population(games: pd.DataFrame, crosswalk: pd.DataFrame) -> pd.DataFrame:
    """Population (`fbs_fbs`, `fbs_fcs` or `quarantined`) for each game."""
    _require_columns(games, CLASSIFICATION_GAME_COLUMNS, "games")
    present = [c for c in CLASSIFICATION_OPTIONAL_COLUMNS if c in games.columns]
    games = games.loc[:, [*CLASSIFICATION_GAME_COLUMNS, *present]]
    _require_development_regular(games, "games")
    _require_unique_keys(games, ["season", "game_id"], "games")
    lookup = {
        (int(r.season), int(r.team_id)): r.classification
        for r in crosswalk.itertuples(index=False)
    }
    rows = [_resolve_game(game, lookup) for game in games.to_dict("records")]
    columns = [
        "season",
        "week",
        "game_id",
        "home_id",
        "away_id",
        "home_game_classification",
        "away_game_classification",
        "home_crosswalk_classification",
        "away_crosswalk_classification",
        "home_classification",
        "away_classification",
        "captured_population",
        "population",
        "quarantine_reason",
    ]
    population = pd.DataFrame(rows, columns=columns)
    population["home_id"] = population["home_id"].astype("Int64")
    population["away_id"] = population["away_id"].astype("Int64")
    return population.sort_values(["season", "game_id"], ignore_index=True)


def summarize_population(population: pd.DataFrame) -> dict[str, Any]:
    """Counts by season: population and quarantine reason."""
    seasons: dict[str, Any] = {}
    for season, part in population.groupby("season", sort=True):
        seasons[str(int(season))] = {
            "games": int(len(part)),
            "population": {
                str(k): int(v)
                for k, v in sorted(part["population"].value_counts().items())
            },
            "quarantine_reasons": _count_reasons(part, "quarantine_reason"),
        }
    return seasons
