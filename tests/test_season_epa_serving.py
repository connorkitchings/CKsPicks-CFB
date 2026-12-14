"""``resume_v2`` payload construction and set-aware validation (Increment 9)."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from cks_picks_cfb.charts.reconciliation import epa_problems
from cks_picks_cfb.charts.team_epa import (
    ADJUSTMENT_COLUMNS,
    SNAPSHOT_COLUMNS,
    TEAM_GAME_EPA_COLUMNS,
    TeamEpaError,
    build_team_epa_snapshots,
    build_team_game_epa,
)
from cks_picks_cfb.epa.team_metrics import team_game_metrics
from cks_picks_cfb.season import release, verification
from cks_picks_cfb.season.projection_charts import (
    PPA_GAME_COLUMNS,
    ChartProjectionError,
    build_charts,
    chart_keys,
)
from cks_picks_cfb.season.projection_common import (
    PPA_ROWS,
    PROJECTION_SETS,
    STAGING_PROJECTION_SET,
    clean_rows,
    epa_source,
)
from cks_picks_cfb.season.projection_football import build_football
from tests.season_candidates import as_resume_v2, epa_team_games, payload_for
from tests.season_fixtures import build_season
from tests.test_epa_team_metrics import SPEC, _frames

#: The (week, home, away) of games 1-3 in the Increment 7 synthetic spec.
GAMES = {1: (1, "A", "B"), 2: (2, "A", "C"), 3: (3, "A", "B")}
ACTIVE_WEEK = 4
#: Game 3 needs both offenses, as every real game has.
GAME_3_REPLY = (3, 3, "P7", "B", "A", "2", 1, 0, 1, True, 1.0)


def _metrics() -> pd.DataFrame:
    return team_game_metrics(*_frames([*SPEC, GAME_3_REPLY]))


def _game_stats() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "season": 2021,
                "week": week,
                "game_id": game,
                "team": team,
                "opponent": opponent,
                "site": site,
            }
            for game, (week, home, away) in GAMES.items()
            for team, opponent, site in ((home, away, "home"), (away, home, "away"))
        ]
    )


@pytest.fixture
def game_epa() -> pd.DataFrame:
    return build_team_game_epa(_metrics(), _game_stats())


@pytest.fixture
def snapshots(game_epa) -> list[dict]:
    frame = build_team_epa_snapshots(game_epa, season=2021, active_week=ACTIVE_WEEK)
    return clean_rows(frame, SNAPSHOT_COLUMNS)


def _snapshot(rows, as_of, team, role, metric) -> dict:
    (found,) = [
        r
        for r in rows
        if (r["as_of_week"], r["team"], r["role"], r["metric"])
        == (as_of, team, role, metric)
    ]
    return found


def test_registry_stages_resume_v2_and_keeps_the_retained_sets():
    old, new = PROJECTION_SETS["resume_v1"], PROJECTION_SETS["resume_v2"]
    assert set(new) == set(old) - {"team_adjusted_epa"} | {
        "team_game_epa",
        "team_epa_snapshots",
    }
    assert set(PROJECTION_SETS["charts_v3"]) == set(new) - {"team_resume"}
    assert STAGING_PROJECTION_SET == "resume_v2"
    assert [epa_source(s) for s in ("charts_v2", "resume_v1", "resume_v2")] == [
        "ppa",
        "ppa",
        "cfbfastr",
    ]
    assert set(verification.REQUIRED_CHECK_SETS["resume_v2"][0]) == set(
        verification.REQUIRED_CHECK_SETS["resume_v1"][0]
    ) | {"team_epa_reconciliation"}


def test_team_game_epa_widens_offense_and_mirrored_defense(game_epa):
    assert tuple(game_epa.columns) == TEAM_GAME_EPA_COLUMNS
    assert len(game_epa) == 6
    keyed = game_epa.set_index(["game_id", "team"])
    a, b = keyed.loc[(1, "A")], keyed.loc[(1, "B")]
    assert (a.off_epa_sum, a.off_retained_plays) == (1.0, 3)
    assert (a.off_pass_epa_sum, a.off_pass_retained_plays) == (0.5, 2)
    assert (a.off_rush_epa_sum, a.off_rush_retained_plays) == (0.5, 1)
    assert (a.off_early_epa_sum, a.off_early_retained_plays) == (1.5, 2)
    assert (b.off_retained_plays, b.off_incomplete_possessions) == (0, 1)
    assert (b.def_epa_sum, b.def_retained_plays) == (a.off_epa_sum, 3)


def test_team_game_epa_refuses_a_game_without_metrics():
    metrics = _metrics()
    with pytest.raises(TeamEpaError, match="lack EPA metrics"):
        build_team_game_epa(metrics[metrics.game_id != 2], _game_stats())


def test_snapshots_pool_earlier_weeks_and_adjust_two_metrics_from_week_3(snapshots):
    pooled = _snapshot(snapshots, 3, "A", "offense", "epa_per_play")
    assert (pooled["numerator"], pooled["denominator"], pooled["games"]) == (2.0, 4, 2)
    assert pooled["raw"] == 0.5
    assert pooled["retained_plays"] == 4

    for row in snapshots:
        adjusted = (
            row["as_of_week"] >= 3
            and row["metric"] in ("epa_per_play", "epa_per_possession")
            and row["denominator"] > 0
        )
        if adjusted:
            assert row["adjusted"] is not None
            assert row["raw"] - row["venue_correction"] - row[
                "opponent_adjustment"
            ] == pytest.approx(row["adjusted"], abs=1e-9)
        else:
            assert all(row[c] is None for c in ADJUSTMENT_COLUMNS)
        assert (row["raw"] is None) == (row["denominator"] == 0)
    assert {r["as_of_week"] for r in snapshots} == {2, 3, 4}


def _payload(tmp_path, projection_set="resume_v2"):
    season = build_season(tmp_path)
    team_games = build_charts(**season)["team_game_stats"]
    inputs = copy.copy(season["inputs"])
    object.__setattr__(inputs, "epa_team_games", epa_team_games(team_games))
    season = {**season, "inputs": inputs}
    charts = build_charts(**season, projection_set=projection_set)
    football = build_football(**season, projection_set=projection_set)
    return season, {**football, **charts}


def test_resume_v2_build_omits_ppa_rows_and_nulls_epa_columns(tmp_path):
    season, tables = _payload(tmp_path)
    ppa = build_football(**season, projection_set="resume_v1")

    assert set(chart_keys("resume_v2")) <= set(tables)
    assert "team_adjusted_epa" not in tables
    for table, (column, ids) in PPA_ROWS.items():
        assert not {r[column] for r in tables[table]} & set(ids), table
        kept = [r for r in ppa[table] if r[column] not in ids]
        assert len(tables[table]) == len(kept) < len(ppa[table]), table
    assert all(
        row[c] is None for row in tables["team_game_stats"] for c in PPA_GAME_COLUMNS
    )
    (publication,) = tables["matchup_data_publications"]
    assert publication["row_counts"] == {
        name: len(tables[name]) for name in publication["row_counts"]
    }
    active = int(season["identity"]["active_week"])
    problems, observed = epa_problems(tables, season=2026, active_week=active)
    assert problems == []
    assert observed["team_game_epa_rows"] == len(tables["team_game_stats"]) > 0


def test_resume_v2_build_without_epa_input_refused(tmp_path):
    with pytest.raises(ChartProjectionError, match="requires the pinned cfbfastR"):
        build_charts(
            **build_season(tmp_path, projection_set="resume_v1"),
            projection_set="resume_v2",
        )


@pytest.mark.parametrize(
    ("column", "value"),
    [("eligible_plays", 99), ("raw", 9.0), ("games", 7), ("numerator", -3.0)],
)
def test_reconciliation_detects_altered_snapshot_value(column, value):
    payload = as_resume_v2(payload_for("r1"))
    assert epa_problems(payload, season=2026, active_week=2)[0] == []

    payload["team_epa_snapshots"][0][column] = value

    problems, _ = epa_problems(payload, season=2026, active_week=2)
    assert any(column in problem for problem in problems)


def test_reconciliation_detects_unmirrored_team_game_epa():
    payload = as_resume_v2(payload_for("r1"))
    payload["team_game_epa"][0]["def_epa_sum"] += 1.0

    problems, _ = epa_problems(payload, season=2026, active_week=2)

    assert any("not mirrored" in problem for problem in problems)


@pytest.mark.parametrize(
    ("table", "column", "metric"),
    [
        (table, column, metric)
        for table, (column, ids) in PPA_ROWS.items()
        for metric in ids
    ],
)
def test_resume_v2_scope_refuses_each_ppa_row(table, column, metric):
    payload = as_resume_v2(payload_for("r1"))
    payload[table].append({**payload[table][0], column: metric})

    with pytest.raises(release.SeasonReleaseError, match=f"{table}: PPA rows"):
        release._check_chart_scope(payload, 2)


def test_week_3_adjusted_requirement_follows_the_set():
    v2 = as_resume_v2(payload_for("r1"))  # active week 2: no adjusted snapshot rows
    v1 = payload_for("r1")

    release._check_chart_scope(v2, 2)
    release._check_chart_scope(v1, 2)
    for payload in (v1, v2):
        with pytest.raises(release.SeasonReleaseError, match="from Week 3"):
            release._check_chart_scope(payload, 3)
    v2["team_epa_snapshots"][0]["adjusted"] = 0.1
    release._check_chart_scope(v2, 3)
