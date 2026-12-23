"""Behavior tests for the outcome-blind read choke point."""

from __future__ import annotations

import pytest

from cks_picks_cfb.season.archive.coverage import ForbiddenReadError
from cks_picks_cfb.season.archive.coverage_lake import DenySet
from cks_picks_cfb.season.history import (
    DEFAULT_TABLE_COLUMNS,
    HistoryForbiddenReadError,
    HistoryReadPolicy,
)

HELD_KEY = "lake/predictions/week09/served.parquet"


@pytest.fixture
def policy() -> HistoryReadPolicy:
    return HistoryReadPolicy(held=DenySet([HELD_KEY]))


@pytest.mark.parametrize(
    "table",
    [
        "season_release_market_quotes",
        "season_release_market_snapshots",
        "season_release_market_snapshot_quotes",
        "season_release_prediction_market_selections",
        "season_release_predictions",
        "season_releases",
        "season_release_policies",
        "ops.activation_history",
        "market_quotes",
        "market_snapshots",
        "market_snapshot_quotes",
        "prediction_market_selections",
        "prediction_runs",
        "predictions",
        "games",
    ],
)
def test_allowlisted_tables_project_their_full_non_outcome_columns(
    policy: HistoryReadPolicy, table: str
) -> None:
    columns = policy.project_columns(table)

    assert columns == tuple(sorted(DEFAULT_TABLE_COLUMNS[table]))
    assert columns


def test_projection_of_a_subset_is_sorted_and_deduplicated(
    policy: HistoryReadPolicy,
) -> None:
    assert policy.project_columns(
        "public.predictions", ["game_id", "run_id", "game_id"]
    ) == (
        "game_id",
        "run_id",
    )


@pytest.mark.parametrize(
    "table",
    [
        "prediction_grades",
        "season_release_prediction_grades",
        "game_results",
        "season_release_game_results",
        "game_outcomes",
        "public.game_results",
        '"prediction_grades"',
    ],
)
def test_outcome_tables_are_refused(policy: HistoryReadPolicy, table: str) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="outcome_source"):
        policy.assert_table_columns(table, ["game_id"])


def test_held_production_release_history_table_is_refused(
    policy: HistoryReadPolicy,
) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="held_table"):
        policy.assert_table_columns("season_release_history", ["release_id"])


@pytest.mark.parametrize(
    "column",
    [
        "home_points",
        "away_points",
        "spread_result",
        "total_result",
        "result",
        "profit_units",
    ],
)
def test_outcome_columns_are_refused_even_in_allowlisted_tables(
    policy: HistoryReadPolicy, column: str
) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="outcome_column"):
        policy.assert_table_columns("games", ["game_id", column])


def test_unknown_tables_and_columns_and_unprojected_reads_are_refused(
    policy: HistoryReadPolicy,
) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="table_not_allowlisted"):
        policy.assert_table_columns("teams", ["team"])
    with pytest.raises(HistoryForbiddenReadError, match="column_not_allowlisted"):
        policy.assert_table_columns("games", ["game_id", "home_team_spread_line"])
    with pytest.raises(HistoryForbiddenReadError, match="projection_required"):
        policy.assert_table_columns("games", ["*"])
    with pytest.raises(HistoryForbiddenReadError, match="projection_required"):
        policy.assert_table_columns("games", [])


def test_ambiguous_json_and_wall_clock_columns_are_not_allowlisted(
    policy: HistoryReadPolicy,
) -> None:
    for table, column in (
        ("season_releases", "projection_checks"),
        ("ops.activation_history", "metadata"),
        ("prediction_runs", "validation"),
        ("prediction_runs", "scored_at"),
        ("season_release_predictions", "created_at"),
    ):
        with pytest.raises(HistoryForbiddenReadError):
            policy.assert_table_columns(table, [column])


def test_serving_row_exports_need_an_explicit_allowlisted_projection(
    policy: HistoryReadPolicy,
) -> None:
    custom = HistoryReadPolicy(
        held=DenySet([HELD_KEY]),
        columns={"serving_rows": frozenset({"game_id", "predicted_spread"})},
    )

    assert custom.project_columns("serving_rows") == ("game_id", "predicted_spread")
    with pytest.raises(HistoryForbiddenReadError, match="outcome_column"):
        custom.project_columns("serving_rows", ["game_id", "home_points"])
    with pytest.raises(HistoryForbiddenReadError, match="table_not_allowlisted"):
        policy.project_columns("serving_rows")


def test_held_keys_are_refused_bare_or_as_uris_and_other_keys_pass(
    policy: HistoryReadPolicy,
) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="held_key"):
        policy.assert_key_allowed(HELD_KEY)
    with pytest.raises(HistoryForbiddenReadError, match="held_key"):
        policy.assert_key_allowed(f"s3://some-bucket/{HELD_KEY}")
    policy.assert_key_allowed("lake/predictions/week08/served.parquet")


@pytest.mark.parametrize(
    "key",
    [
        "lake/x/finals.parquet",
        "lake/x/grades.parquet",
        "lake/game_outcomes/part-0",
        "a/game_results/b",
    ],
)
def test_outcome_datasets_are_refused(policy: HistoryReadPolicy, key: str) -> None:
    with pytest.raises(HistoryForbiddenReadError, match="outcome_source"):
        policy.assert_key_allowed(key)


def test_unavailable_held_set_refuses_every_key() -> None:
    policy = HistoryReadPolicy(held=DenySet.unavailable("lake_deny_set_unavailable"))
    with pytest.raises(HistoryForbiddenReadError, match="held_keys_unavailable"):
        policy.assert_key_allowed("anything")


def test_policy_errors_are_forbidden_read_errors(policy: HistoryReadPolicy) -> None:
    with pytest.raises(ForbiddenReadError):
        policy.assert_table_columns("game_results", ["game_id"])
