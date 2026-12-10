"""Chart tables of the ``charts_v2``/``charts_v3`` season release payloads.

``team_season_roster``, ``team_game_stats``, ``team_adjusted_epa`` and
``team_game_yardage`` (``charts_v3`` sets: ``team_game_epa`` and ``team_epa_snapshots``
in place of ``team_adjusted_epa``, with the ``team_game_stats`` EPA columns NULL) are descriptive reconstructions from the revision's pinned inputs (see
:mod:`cks_picks_cfb.charts`). They live apart from ``projection_football`` so the
existing ``core_v1`` builders stay untouched. Team names are provider (game)
names, as in ``team_season_stats``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from cks_picks_cfb.charts.adjusted_epa import (
    ADJUSTED_COLUMNS,
    build_team_adjusted_epa,
)
from cks_picks_cfb.charts.roster import (
    ROSTER_COLUMNS,
    RosterError,
    build_team_season_roster,
)
from cks_picks_cfb.charts.team_epa import (
    SNAPSHOT_COLUMNS,
    SNAPSHOT_INTEGER_COLUMNS,
    TEAM_GAME_EPA_COLUMNS,
    TEAM_GAME_INTEGER_COLUMNS,
    TeamEpaError,
    build_team_epa_snapshots,
    build_team_game_epa,
)
from cks_picks_cfb.charts.team_game_stats import (
    TEAM_GAME_COLUMNS,
    build_team_game_stats,
)
from cks_picks_cfb.charts.team_game_yardage import (
    YARDAGE_COLUMNS,
    TeamGameYardageError,
    build_team_game_yardage,
)
from cks_picks_cfb.data.game_venues import build_game_venue_rows
from cks_picks_cfb.season.projection_common import (
    CHART_TABLES,
    EPA_TABLES,
    STAGING_PROJECTION_SET,
    clean_rows,
    epa_source,
)

CHART_KEYS = (*CHART_TABLES, "team_game_yardage")
#: Chart tables of a cfbfastR set (``charts_v3``/``resume_v2``), in registry order.
CHART_KEYS_CFBFASTR = (
    "team_season_roster",
    "team_game_stats",
    *EPA_TABLES,
    "team_game_yardage",
)
SEASON = 2026
#: ``team_game_stats`` PPA EPA columns, written NULL by a cfbfastR set.
PPA_GAME_COLUMNS = (
    "off_epa_n",
    "off_epa_sum",
    "def_epa_n",
    "def_epa_sum",
)

#: table -> natural key (``release.PROJECTION_KEYS``) used for row order.
ROW_KEYS = {
    "team_season_roster": ("season", "team"),
    "team_game_stats": ("season", "game_id", "team"),
    "team_adjusted_epa": ("season", "as_of_week", "team", "role"),
    "team_game_yardage": ("season", "game_id", "team"),
    "team_game_epa": ("season", "game_id", "team"),
    "team_epa_snapshots": ("season", "as_of_week", "team", "role", "metric"),
}
#: INTEGER columns per table (migrations 0026, 0027, 0029); builders may yield floats.
INTEGER_COLUMNS = {
    "team_season_roster": ("season",),
    "team_game_stats": (
        "season",
        "week",
        "game_id",
        "points_for",
        "points_against",
        "off_plays",
        "off_success_n",
        "off_epa_n",
        "def_plays",
        "def_success_n",
        "def_epa_n",
        "off_success_ot_n",
    ),
    "team_adjusted_epa": (
        "season",
        "as_of_week",
        "epa_n",
        "games",
        "adjusted_rank",
        "cohort_size",
    ),
    "team_game_yardage": (
        "season",
        "game_id",
        "off_yards_n",
        "off_explosive_n",
        "off_success_yards_n",
        "def_yards_n",
        "def_explosive_n",
        "def_success_yards_n",
    ),
    "team_game_epa": TEAM_GAME_INTEGER_COLUMNS,
    "team_epa_snapshots": SNAPSHOT_INTEGER_COLUMNS,
}
COLUMNS = {
    "team_season_roster": ROSTER_COLUMNS,
    "team_game_stats": TEAM_GAME_COLUMNS,
    "team_adjusted_epa": ADJUSTED_COLUMNS,
    "team_game_yardage": YARDAGE_COLUMNS,
    "team_game_epa": TEAM_GAME_EPA_COLUMNS,
    "team_epa_snapshots": SNAPSHOT_COLUMNS,
}


def chart_keys(projection_set: str) -> tuple[str, ...]:
    """The chart tables ``build_charts`` returns for ``projection_set``."""
    return (
        CHART_KEYS_CFBFASTR if epa_source(projection_set) == "cfbfastr" else CHART_KEYS
    )


class ChartProjectionError(ValueError):
    """The inputs cannot produce the chart tables of a season release."""


def build_charts(
    *,
    frames: Mapping[str, pd.DataFrame],
    inputs: Any,
    revision: Mapping[str, Any],
    identity: Mapping[str, Any],
    ratings_id: str,
    measurement_id: str,
    projection_set: str = STAGING_PROJECTION_SET,
) -> dict[str, list[dict]]:
    """Return ``{key: rows}`` for exactly ``chart_keys(projection_set)``.

    Arguments are as for ``projection_football.build_football``; only the pinned
    inputs and ``identity['active_week']`` are read. A cfbfastR set also reads
    ``inputs.epa_team_games``: the ``epa.team_metrics.team_game_metrics`` frame of the
    revision's ``byplay_v2``/``byplay_epa`` datasets.
    """
    active_week = int(identity["active_week"])
    roster, game_stats = _team_games(inputs, active_week)
    yardage = _yardage(inputs, game_stats)
    if epa_source(projection_set) == "cfbfastr":
        metrics = getattr(inputs, "epa_team_games", None)
        if metrics is None:
            raise ChartProjectionError(
                f"{projection_set} requires the pinned cfbfastR team-game EPA metrics"
            )
        try:
            game_epa = build_team_game_epa(metrics, game_stats)
            snapshots = build_team_epa_snapshots(
                game_epa, season=SEASON, active_week=active_week
            )
        except TeamEpaError as error:
            raise ChartProjectionError(str(error)) from error
        game_stats = game_stats.assign(**dict.fromkeys(PPA_GAME_COLUMNS, np.nan))
        tables = {
            "team_season_roster": roster,
            "team_game_stats": game_stats,
            "team_game_epa": game_epa,
            "team_epa_snapshots": snapshots,
            "team_game_yardage": yardage,
        }
    else:
        adjusted = pd.DataFrame(
            build_team_adjusted_epa(
                game_stats, set(roster["team"]), season=SEASON, active_week=active_week
            ),
            columns=list(ADJUSTED_COLUMNS),
        )
        tables = {
            "team_season_roster": roster,
            "team_game_stats": game_stats,
            "team_adjusted_epa": adjusted,
            "team_game_yardage": yardage,
        }
    return {key: _rows(key, tables[key]) for key in chart_keys(projection_set)}


def build_yardage_rows(inputs: Any, active_week: int) -> list[dict]:
    """``team_game_yardage`` payload rows recomputed from the pinned inputs alone.

    The ``chart_yardage_recomputed`` prepare check compares the candidate's rows
    with these; ``inputs.byplay`` is the checksum-verified pinned byplay frame.
    """
    _, game_stats = _team_games(inputs, active_week)
    return _rows("team_game_yardage", _yardage(inputs, game_stats))


def _team_games(inputs: Any, active_week: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The roster and the ``team_game_stats`` frame (provider team names)."""
    try:
        roster = build_team_season_roster(inputs.teams, SEASON)
    except RosterError as error:
        raise ChartProjectionError(str(error)) from error
    schedule = inputs.schedule.copy()
    for side in ("home_team", "away_team"):
        schedule[side] = schedule[side + "_provider"]
    game_stats = build_team_game_stats(
        byplay=inputs.byplay,
        games=schedule,
        finals=inputs.finals,
        fbs_teams=set(roster["team"]),
        neutral_game_ids=_neutral_game_ids(inputs, schedule),
        season=SEASON,
        active_week=active_week,
    )
    return roster, game_stats


def _yardage(inputs: Any, game_stats: pd.DataFrame) -> pd.DataFrame:
    try:
        return build_team_game_yardage(byplay=inputs.byplay, team_games=game_stats)
    except TeamGameYardageError as error:
        raise ChartProjectionError(str(error)) from error


def _neutral_game_ids(inputs: Any, schedule: pd.DataFrame) -> set[int]:
    if inputs.venue_games is None or inputs.venues is None:
        return set()
    rows, _ = build_game_venue_rows(
        inputs.venue_games, inputs.venues, schedule.game_id.astype(int)
    )
    return {int(row["game_id"]) for row in rows if row["neutral_site"] is True}


def _rows(key: str, frame: pd.DataFrame) -> list[dict]:
    frame = frame.copy()
    for column in INTEGER_COLUMNS[key]:
        frame[column] = pd.to_numeric(frame[column]).astype("Int64")
    rows = clean_rows(frame, COLUMNS[key])
    names = ROW_KEYS[key]
    return sorted(rows, key=lambda row: tuple(row[name] for name in names))
