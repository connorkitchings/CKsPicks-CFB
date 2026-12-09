"""``build_measurements`` output is unchanged by the EPA aggregation work.

Inputs are the committed full-game 2021 fixture plays and an explicit game population (every
field ``build_measurements`` reads: season, game_id, week, kickoff_utc, home_team, away_team,
forecast_eligible). The baseline was captured by the same harness against the code at commit
825ff70f, before ``cks_picks_cfb.epa.aggregate`` existed (see ``harness.py`` for the command).

Limitation: the lab mirror holds only byplay, drives and plays, so there is no pinned,
verified 2021 games source. The population therefore carries no ``outcome_valid`` and no final
points (finals are never inferred from plays), and the final-score cap and the season
reconciliation gate are NOT exercised here.
"""

from __future__ import annotations

import json

from tests.fixtures.epa.aggregation.harness import (
    FIXTURE_DIR,
    FRAME_SORT,
    load_population,
    run_build_measurements,
)

BASELINE = FIXTURE_DIR / "build_measurements_baseline.json"


def test_population_carries_every_field_build_measurements_reads():
    population = load_population()
    assert {
        "season",
        "game_id",
        "week",
        "kickoff_utc",
        "home_team",
        "away_team",
        "forecast_eligible",
    } <= set(population.columns)
    assert "outcome_valid" not in population.columns


def test_four_frames_and_final_reconciliation_match_the_baseline():
    baseline = json.loads(BASELINE.read_text())
    current = run_build_measurements()
    assert set(current["digests"]) == set(FRAME_SORT)
    for name in FRAME_SORT:
        assert current["digests"][name] == baseline["digests"][name], name
    assert current["final_reconciliation_json"] == baseline["final_reconciliation_json"]
