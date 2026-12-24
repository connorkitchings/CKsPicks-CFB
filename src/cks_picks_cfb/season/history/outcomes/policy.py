"""Allowlist for the one authorized outcome read; everything else is refused.

This is separate from the outcome-blind ``HistoryReadPolicy``, which stays unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

from cks_picks_cfb.season.archive.coverage_lake import DenySet, parse_lake_uri
from cks_picks_cfb.season.archive.coverage_sources import CoverageSourceError
from cks_picks_cfb.season.history.errors import HistoryForbiddenReadError
from cks_picks_cfb.season.history.outcomes.pins import LAKE_2025
from cks_picks_cfb.season.history.outcomes.population import Population

G4A_REFERENCE: Final = "G4a:020efa99"


def _cols(text: str) -> frozenset[str]:
    return frozenset(text.split())


_GRADE_COLUMNS = (
    "run_id game_id target market_snapshot_id market_quote_id side result "
    "profit_units grading_version graded_at"
)

TABLE_COLUMNS: Final[Mapping[str, frozenset[str]]] = {
    "season_release_game_results": _cols(
        "release_id game_id home_points away_points completion_state "
        "source_dataset_version_id scored_at"
    ),
    "season_release_prediction_grades": _cols("release_id " + _GRADE_COLUMNS),
    "game_results": _cols("game_id home_points away_points scored_at"),
    "prediction_grades": _cols(_GRADE_COLUMNS),
    # Identity tables: join and filter only.
    "season_release_games": _cols("release_id game_id season week"),
    "games": _cols("game_id season week"),
    "prediction_runs": _cols("run_id season week"),
    "season_releases": _cols(
        "release_id environment season active_week status created_at activated_at"
    ),
    "ops.activation_history": _cols(
        "activation_id environment season week run_id action activated_at"
    ),
    "catalog.dataset_versions": _cols("dataset version_id uri content_sha state as_of"),
}


def _refuse(reason: str) -> HistoryForbiddenReadError:
    return HistoryForbiddenReadError(f"forbidden_read:{reason}")


@dataclass(frozen=True)
class OutcomeReadPolicy:
    authorization: str
    held: DenySet
    population: Population

    def __post_init__(self) -> None:
        if self.authorization != G4A_REFERENCE:
            raise _refuse("not_authorized")
        if self.held.unavailable_reason is not None:
            raise _refuse("held_keys_unavailable")

    def assert_table_columns(self, table: str, columns: Iterable[str]) -> None:
        allowed = TABLE_COLUMNS.get(table)
        requested = tuple(columns)
        if allowed is None:
            raise _refuse("table_not_allowlisted")
        if not requested or "*" in requested:
            raise _refuse("projection_required")
        if not set(requested) <= allowed:
            raise _refuse("column_not_allowlisted")

    def assert_key_allowed(self, uri_or_key: str) -> None:
        """Only the pinned lake object (bare key or ``s3://``/``r2://`` URI)."""
        key = uri_or_key
        if "://" in uri_or_key:
            try:
                _, key = parse_lake_uri(uri_or_key)
            except CoverageSourceError:
                raise _refuse("key_malformed") from None
        if key in self.held:
            raise _refuse("held_key")
        if key != LAKE_2025["key"]:
            raise _refuse("key_not_pinned")
