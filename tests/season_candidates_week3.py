"""Sealed Week 3 candidates whose PPA release holds values in every PPA table.

The shared Week 2 fixture has PPA values only in ``team_game_stats``. Here
``synthetic_payload`` is advanced one week (game 4 goes final, game 5 is predicted),
which opens the first opponent-adjusted window, so the season, possession and
adjusted PPA rows are sealed before staging, under the same verification.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from cks_picks_cfb.charts.adjusted_epa import build_team_adjusted_epa
from cks_picks_cfb.season import projection_charts
from cks_picks_cfb.season import verification as v
from cks_picks_cfb.season.projection_common import (
    PPA_ROWS,
    benchmark_grading_version,
    weekly_run_id,
)
from tests.season_candidates import as_resume_v2, identity_for, seal
from tests.test_season_verification import (
    OUTPUT_REFS,
    TEAMS,
    _sorted,
    _t,
    synthetic_payload,
)

WEEK3 = {"through_week": 2, "active_week": 3, "as_of": "2026-09-20T12:00:00Z"}
POSSESSION_METRICS = ("ppp", "epa_per_play", "epa_per_possession")

_STAMP = _t(13, 12)  # the synthetic payload's row timestamp
_WINDOW_CUTOFF = _t(20, 12)
_WEEK3_CUTOFF = _t(26, 10)
_POST_TWO_PERIOD = "2026-09-26T10:00:00.000Z"
#: ``team: (completed, wins, scheduled)`` once game 4 (B 20, D 13) is final.
_POST_TWO_RECORDS = {"A": (2, 1, 3), "B": (2, 1, 2), "C": (2, 2, 2), "D": (2, 0, 3)}
#: Game 4, home then away: offense (plays, success_n, success_sum, epa_n, epa_sum)
#: and yardage (yards_n, explosive_n, success_yards_n, success_yards_sum).
_GAME_4_OFFENSE = ((6, 5, 3.0, 6, 0.9), (7, 6, 2.0, 6, -0.3))
_GAME_4_YARDAGE = ((6, 1, 3, 25.0), (7, 1, 4, 30.0))
_PREDICTION_GAME_COLUMNS = (
    *("home_team_spread_line", "total_line", "predicted_spread", "predicted_total"),
    *("predicted_spread_std_dev", "predicted_total_std_dev", "spread_lean"),
    *("total_lean", "edge_spread", "edge_total"),
)


def identity_week3(label: str) -> dict:
    """``identity_for(label)`` moved to through Week 2, active Week 3."""
    return {**identity_for(label), **WEEK3}


def payload_week3(
    label: str,
    *,
    ppa: bool = True,
    possession_metrics: tuple[str, ...] = POSSESSION_METRICS,
) -> dict[str, list[dict]]:
    """The consistent Week 3 payload of ``label``'s run.

    ``ppa=False`` leaves out the season and possession PPA rows (the base of an EPA
    successor); ``possession_metrics`` keeps only those possession metrics.
    """
    identity = identity_week3(label)
    release_id = v.run_id_for(identity)
    lineage = v.lineage_identities(identity, OUTPUT_REFS)
    payload = synthetic_payload(
        release_id, lineage["rating"], lineage["measurement"], as_of=identity["as_of"]
    )
    _finish_game_4(payload, release_id)
    _publish_week_3(payload, release_id)
    _add_rating_snapshots(payload, release_id)
    _add_game_4_chart_rows(payload)
    _rebuild_season_stats(payload, ppa)
    _rebuild_possession_stats(payload, ppa, possession_metrics)
    for row in payload["team_possession_adjusted"]:
        row.update(as_of_week=3, as_of_cutoff=_WINDOW_CUTOFF)
    for row in payload["team_rating_components"]:
        row["as_of_week"] = 3
    # The production path, over the rows in their served order.
    adjusted = build_team_adjusted_epa(
        _sorted("team_game_stats", payload["team_game_stats"]),
        set(TEAMS),
        season=2026,
        active_week=3,
    )
    payload["team_adjusted_epa"] = projection_charts._rows(
        "team_adjusted_epa", pd.DataFrame(adjusted)
    )
    _add_post_week_2_resume(payload, lineage["rating"])
    (publication,) = payload["matchup_data_publications"]
    publication["as_of_weeks"] = [3]
    publication["row_counts"] = {
        table: len(payload[table]) for table in publication["row_counts"]
    }
    return {name: _sorted(name, rows) for name, rows in payload.items()}


def candidate_week3(
    label: str,
    *,
    projection_set: str = "resume_v1",
    edit_payload: Callable[[dict], None] | None = None,
    **payload_kwargs,
) -> dict[str, bytes]:
    """A sealed Week 3 candidate; ``resume_v2`` is built without PPA rows."""
    if projection_set == "resume_v2":
        base = payload_week3(label, ppa=False, **payload_kwargs)
        payload = as_resume_v2(base, active_week=3)
    else:
        payload = payload_week3(label, **payload_kwargs)
    if edit_payload:
        edit_payload(payload)
    return seal(label, payload, identity=identity_week3(label))


def _finish_game_4(payload: dict, release_id: str) -> None:
    """B beats D 20-13, so the retained home +2.5 selection at -120 wins."""
    payload["game_results"].append(
        {
            "completion_state": "completed",
            "source_dataset_version_id": "finals-v1",
            "game_id": 4,
            "home_points": 20,
            "away_points": 13,
            "spread_result": "win",
            "total_result": None,
            "scored_at": _STAMP,
        }
    )
    payload["prediction_grades"].append(
        {
            "run_id": weekly_run_id(release_id, 2),
            "game_id": 4,
            "target": "spread",
            "market_snapshot_id": "s4",
            "market_quote_id": "q5",
            "side": "home",
            "result": "win",
            "profit_units": 0.8333,
            "grading_version": benchmark_grading_version("retained_prekickoff"),
            "graded_at": _STAMP,
        }
    )
    (stats,) = payload["system_stats"]
    stats.update(as_of_week=2, spread_wins=2, spread_profit_units=1.7424)


def _publish_week_3(payload: dict, release_id: str) -> None:
    """Week 2 becomes a scored replay; game 5 is predicted without a line."""
    week_2, week_3 = (weekly_run_id(release_id, week) for week in (2, 3))
    no_line = (
        *("market_snapshot_id", "home_team_spread_line", "total_line"),
        *("spread_lean", "total_lean", "edge_spread", "edge_total"),
    )
    prediction = {
        **next(row for row in payload["predictions"] if row["game_id"] == 4),
        **dict.fromkeys(no_line),
        "run_id": week_3,
        "game_id": 5,
        "predicted_spread": 3.0,
        "predicted_total": 49.0,
        "home_completed_games": 2,
        "away_completed_games": 2,
        "regime": "two_games",
    }
    payload["predictions"].append(prediction)
    next(row for row in payload["games"] if row["game_id"] == 5).update(
        {column: prediction[column] for column in _PREDICTION_GAME_COLUMNS},
        source_config="season_workflow_v1",
        system_name="V5",
        model_id="v5-intended-update-2026-v1",
    )
    run = next(row for row in payload["prediction_runs"] if row["run_id"] == week_2)
    payload["prediction_runs"].append(
        {
            **run,
            "run_id": week_3,
            "week": 3,
            "expected_games": 1,
            "predicted_games": 1,
            "lined_games": 0,
            "artifact_uri": f"season-run:{release_id}#w3",
        }
    )
    run.update(state="scored", scored_at=_STAMP, evidence_class="replay")
    payload["site_week_selections"].append(
        {
            "season": 2026,
            "week": 3,
            "run_id": week_3,
            "selected_at": _STAMP,
            "reason": "season_release",
        }
    )


def _add_rating_snapshots(payload: dict, release_id: str) -> None:
    """Pregame Week 3 and post-Week-2 snapshots, repeating the Week 2 ratings."""
    week_2 = [
        row
        for row in payload["v5_rating_snapshots"]
        if row["snapshot_class"] == "pregame" and row["week"] == 2
    ]
    for row in week_2:
        team = row["team"]
        payload["v5_rating_snapshots"] += [
            {
                **row,
                "snapshot_id": f"{release_id}:pregame:{team}:week-3",
                "week": 3,
                "cutoff_utc": _WEEK3_CUTOFF,
            },
            {
                **row,
                "snapshot_id": f"{release_id}:current:post-week-2:{team}",
                "week": 2,
                "snapshot_class": "current",
                "cutoff_utc": _WEEK3_CUTOFF,
            },
        ]


def _mirrored(fields: tuple[str, ...], values: tuple, side: int) -> dict:
    """The ``off_*`` and ``def_*`` columns of one side of a two-team game."""
    return {
        **{f"off_{name}": x for name, x in zip(fields, values[side], strict=True)},
        **{f"def_{name}": x for name, x in zip(fields, values[1 - side], strict=True)},
    }


def _add_game_4_chart_rows(payload: dict) -> None:
    """Mirrored ``team_game_stats`` and ``team_game_yardage`` rows of game 4."""
    stat_fields = ("plays", "success_n", "success_sum", "epa_n", "epa_sum")
    yard_fields = ("yards_n", "explosive_n", "success_yards_n", "success_yards_sum")
    sides = (("B", "D", "home", 20, 13), ("D", "B", "away", 13, 20))
    for side, (team, opponent, site, scored, allowed) in enumerate(sides):
        key = {"season": 2026, "game_id": 4, "team": team}
        stats = _mirrored(stat_fields, _GAME_4_OFFENSE, side)
        payload["team_game_stats"].append(
            {
                **key,
                "week": 2,
                "opponent": opponent,
                "site": site,
                "points_for": scored,
                "points_against": allowed,
                **stats,
                # No overtime in the synthetic games.
                "off_success_ot_n": stats["off_success_n"],
                "off_success_ot_sum": stats["off_success_sum"],
            }
        )
        payload["team_game_yardage"].append(
            {**key, **_mirrored(yard_fields, _GAME_4_YARDAGE, side)}
        )


def _offense_epa(payload: dict, team: str) -> tuple[float, int]:
    """``team``'s offensive EPA sum and play count over its completed games."""
    games = [row for row in payload["team_game_stats"] if row["team"] == team]
    return (
        sum(row["off_epa_sum"] for row in games),
        sum(row["off_epa_n"] for row in games),
    )


def _rebuild_season_stats(payload: dict, ppa: bool) -> None:
    """The Week 3 window, in which every team has played two games."""
    template = payload["team_season_stats"][0]
    rows = []
    for team in TEAMS:
        window = {**template, "as_of_week": 3, "team": team, "games": 2}
        rows.append({**window, "metric": "points_per_game", "value": 20.0, "n": 2})
        if ppa:
            total, plays = _offense_epa(payload, team)
            rows += [
                {**window, "metric": metric, "value": total / plays, "n": plays}
                for metric in PPA_ROWS["team_season_stats"][1]
            ]
    payload["team_season_stats"] = rows


def _rebuild_possession_stats(
    payload: dict, ppa: bool, metrics: tuple[str, ...]
) -> None:
    """Eight possessions a game; B's ``ppp`` still excludes game 1."""
    template = payload["team_possession_stats"][0]

    def row(team, metric, numerator, denominator, excluded=()):
        return {
            **template,
            "as_of_week": 3,
            "as_of_cutoff": _WINDOW_CUTOFF,
            "team": team,
            "metric": metric,
            "value": numerator / denominator,
            "numerator": numerator,
            "denominator": denominator,
            "n": denominator,
            "games": 2 - len(excluded),
            "games_excluded": len(excluded),
            "excluded": [{"game_id": g, "reason": "missing_plays"} for g in excluded],
        }

    rows = []
    for team in TEAMS:
        excluded = (1,) if team == "B" else ()
        possessions = 8.0 * (2 - len(excluded))
        rows.append(row(team, "ppp", possessions, possessions, excluded))
        if ppa:
            total, plays = _offense_epa(payload, team)
            rows.append(row(team, "epa_per_play", total, float(plays)))
            rows.append(row(team, "epa_per_possession", total, 16.0))
    payload["team_possession_stats"] = [r for r in rows if r["metric"] in metrics]


def _add_post_week_2_resume(payload: dict, rating: str) -> None:
    """The post-Week-2 résumé period, derived from the post-Week-1 rows."""
    post_one = [row for row in payload["team_resume"] if row["post_week"] == 1]
    for row in post_one:
        completed, wins, scheduled = _POST_TWO_RECORDS[row["team"]]
        remaining = 50.0 if scheduled > completed else None
        payload["team_resume"].append(
            {
                **row,
                "period_id": f"{rating}@{_POST_TWO_PERIOD}",
                "cutoff_utc": _WEEK3_CUTOFF,
                "post_week": 2,
                "completed_games": completed,
                "scheduled_games": scheduled,
                "wins": wins,
                "losses": completed - wins,
                "sos_remaining_elite": remaining,
                "sos_remaining_average": remaining,
            }
        )
