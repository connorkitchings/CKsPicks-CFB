"""Outcome reads from Neon, restricted in SQL to explicit (season, game_id) lists.

Held games never leave the database: every outcome query filters the identity join and
the outcome table itself on the authorized ids, with all values cast to text.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from cks_picks_cfb.season.history.outcomes.policy import OutcomeReadPolicy

SEASONS = (2025, 2026)
_TIMESTAMPS = frozenset(
    {"scored_at", "graded_at", "created_at", "activated_at", "as_of"}
)
_TS_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'

_RELEASE_JOIN = (
    "JOIN season_release_games g ON g.release_id=t.release_id AND g.game_id=t.game_id "
    "JOIN season_releases r ON r.release_id=t.release_id AND r.season=g.season "
    "WHERE g.season=%s AND g.game_id=ANY(%s) AND t.game_id=ANY(%s)"
)
#: outcome table -> (join and filter, identity tables used, number of season params)
_OUTCOME_QUERIES: dict[str, tuple[str, tuple[tuple[str, str], ...], int]] = {
    "season_release_game_results": (
        _RELEASE_JOIN,
        (
            ("season_release_games", "release_id game_id season week"),
            ("season_releases", "release_id season"),
        ),
        1,
    ),
    "season_release_prediction_grades": (
        _RELEASE_JOIN,
        (
            ("season_release_games", "release_id game_id season week"),
            ("season_releases", "release_id season"),
        ),
        1,
    ),
    "game_results": (
        "JOIN games g ON g.game_id=t.game_id "
        "WHERE g.season=%s AND g.game_id=ANY(%s) AND t.game_id=ANY(%s)",
        (("games", "game_id season week"),),
        1,
    ),
    "prediction_grades": (
        "JOIN prediction_runs p ON p.run_id=t.run_id "
        "JOIN games g ON g.game_id=t.game_id AND g.season=p.season "
        "WHERE p.season=%s AND g.season=%s AND g.game_id=ANY(%s) "
        "AND t.game_id=ANY(%s)",
        (("prediction_runs", "run_id season"), ("games", "game_id season week")),
        2,
    ),
}

_OUTCOME_COLUMNS = {
    "season_release_game_results": (
        "release_id game_id home_points away_points completion_state "
        "source_dataset_version_id scored_at"
    ),
    "season_release_prediction_grades": (
        "release_id run_id game_id target market_snapshot_id market_quote_id side "
        "result profit_units grading_version graded_at"
    ),
    "game_results": "game_id home_points away_points scored_at",
    "prediction_grades": (
        "run_id game_id target market_snapshot_id market_quote_id side result "
        "profit_units grading_version graded_at"
    ),
}


class Cursor(Protocol):
    def execute(self, query: str, params: Sequence[Any]) -> Any: ...

    def fetchall(self) -> Sequence[Sequence[Any]]: ...


def _cast(alias: str, column: str) -> str:
    source = f"{alias}.{column}"
    if column in _TIMESTAMPS:
        return f"to_char({source} AT TIME ZONE 'UTC', '{_TS_FORMAT}') AS {column}"
    return f"{source}::text AS {column}"


def _fetch(
    cursor: Cursor, query: str, params: Sequence[Any], names: Sequence[str]
) -> list[dict[str, str | None]]:
    cursor.execute(query, params)
    return [dict(zip(names, raw, strict=True)) for raw in cursor.fetchall()]


def _sorted(rows: list[dict[str, str | None]]) -> list[dict[str, str | None]]:
    return sorted(
        rows, key=lambda r: tuple((v is None, v or "") for _, v in sorted(r.items()))
    )


def _plain(
    cursor: Cursor,
    policy: OutcomeReadPolicy,
    table: str,
    columns: str,
    where: str,
    params: Sequence[Any],
) -> list[dict[str, str | None]]:
    names = columns.split()
    policy.assert_table_columns(table, names)
    select = ", ".join(_cast("t", c) for c in names)
    query = f"SELECT {select} FROM {table} t WHERE {where}"  # noqa: S608
    return _sorted(_fetch(cursor, query, params, names))


def read_neon_outcomes(cursor: Cursor, policy: OutcomeReadPolicy) -> dict[str, Any]:
    population = policy.population
    ids = {season: list(population.ids(season)) for season in SEASONS}
    every_id = sorted(i for season in SEASONS for i in ids[season])
    result: dict[str, Any] = {}
    excluded: dict[str, int] = {}

    for table, (join, identity, season_params) in _OUTCOME_QUERIES.items():
        columns = _OUTCOME_COLUMNS[table].split()
        policy.assert_table_columns(table, columns)
        for identity_table, identity_columns in identity:
            policy.assert_table_columns(identity_table, identity_columns.split())
        select = ", ".join(
            [_cast("t", c) for c in columns]
            + [_cast("g", "season"), _cast("g", "week")]
        )
        query = f"SELECT {select} FROM {table} t {join}"  # noqa: S608
        rows: list[dict[str, str | None]] = []
        for season in SEASONS:
            params = [season] * season_params + [ids[season], ids[season]]
            rows += _fetch(cursor, query, params, [*columns, "season", "week"])
        for row in rows:
            population.require(int(row["season"]), int(row["game_id"]))
        result[table] = _sorted(rows)

        # Identity-only count: allowlisted games the exact association join left out.
        count = f"SELECT count(game_id)::text FROM {table} WHERE game_id=ANY(%s)"  # noqa: S608
        cursor.execute(count, [every_id])
        excluded[table] = int(cursor.fetchall()[0][0]) - len(rows)

    result["season_releases"] = _plain(
        cursor,
        policy,
        "season_releases",
        "release_id environment season active_week status created_at activated_at",
        "t.season=ANY(%s)",
        [list(SEASONS)],
    )
    result["ops.activation_history"] = _plain(
        cursor,
        policy,
        "ops.activation_history",
        "activation_id environment season week run_id action activated_at",
        "t.season=ANY(%s)",
        [list(SEASONS)],
    )
    result["catalog.dataset_versions"] = _plain(
        cursor,
        policy,
        "catalog.dataset_versions",
        "dataset version_id uri content_sha state as_of",
        "t.dataset=%s",
        ["game_outcomes"],
    )
    result["diagnostics"] = {"excluded_by_association": excluded}
    return result
