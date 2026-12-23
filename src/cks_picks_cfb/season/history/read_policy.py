"""Choke point for every read feeding the ledger (Tracks P and L are outcome-blind).

Adapters must obtain their table, column and R2 key decisions from a
:class:`HistoryReadPolicy`; nothing else may name a source. The policy refuses:

* any table not on the allowlist, and every outcome-bearing table
  (``prediction_grades``, ``game_results``, ``game_outcomes`` and their release twins);
* ``season_release_history`` (held, ``NOT_VERIFIED, held``);
* any column not allowlisted for its table, and any outcome-bearing column;
* an empty column list or ``*`` (column projection is mandatory, also for serving-row CSV
  exports and R2 datasets);
* held R2 keys (Weeks 9 to 12 objects, supplied as a ``DenySet``) and outcome datasets.

Stage 3 may extend the allowlist by passing a different ``columns`` mapping.
Columns left out on purpose (ambiguous or wall-clock, to be decided by the owner):
``season_releases.projection_checks``, ``ops.activation_history.metadata``,
``prediction_runs.validation``, ``prediction_runs.input_dataset_refs``,
``prediction_runs.scored_at``, DB-assigned ``created_at`` of prediction, selection and
snapshot tables, ``games`` market lines and ``inserted_at``/``updated_at``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from cks_picks_cfb.season.archive.coverage import (
    OUTCOME_BEARING_COLUMNS,
    OUTCOME_BEARING_DATASETS,
    OUTCOME_BEARING_TABLES,
)
from cks_picks_cfb.season.archive.coverage_lake import DenySet
from cks_picks_cfb.season.history.errors import HistoryForbiddenReadError

HELD_TABLES: Final = frozenset({"season_release_history"})
OUTCOME_TABLES: Final = OUTCOME_BEARING_TABLES | frozenset(
    {
        "prediction_grades",
        "season_release_prediction_grades",
        "game_results",
        "season_release_game_results",
        "game_outcomes",
    }
)

_FORECAST_COLUMNS = (
    "home_team_spread_line total_line predicted_spread predicted_total "
    "predicted_spread_std_dev predicted_total_std_dev spread_lean total_lean "
    "edge_spread edge_total high_confidence high_confidence_eligible "
    "home_completed_games away_completed_games regime spread_model_version "
    "total_model_version market_snapshot_id"
)
_QUOTE_COLUMNS = (
    "quote_id game_id provider captured_at spread total source_capture_id "
    "home_spread_price away_spread_price over_price under_price quote_updated_at "
    "source_event_id"
)
_SNAPSHOT_COLUMNS = (
    "snapshot_id game_id captured_at spread total spread_rule total_rule "
    "spread_provider_count total_provider_count source_quote_ids policy_version"
)
_SELECTION_COLUMNS = (
    "run_id game_id target snapshot_id quote_id side point price edge policy_version"
)


def _cols(text: str) -> frozenset[str]:
    return frozenset(text.split())


DEFAULT_TABLE_COLUMNS: Final[Mapping[str, frozenset[str]]] = {
    "season_release_market_quotes": _cols("release_id " + _QUOTE_COLUMNS),
    "season_release_market_snapshots": _cols("release_id " + _SNAPSHOT_COLUMNS),
    "season_release_market_snapshot_quotes": _cols(
        "release_id snapshot_id quote_id target"
    ),
    "season_release_prediction_market_selections": _cols(
        "release_id " + _SELECTION_COLUMNS
    ),
    "season_release_predictions": _cols(
        "release_id run_id game_id " + _FORECAST_COLUMNS
    ),
    "season_releases": _cols(
        "release_id environment season model_manifest_sha256 revision_manifest_sha256 "
        "workflow_version grading_policy_sha256 code_sha config_sha run_manifest_uri "
        "run_manifest_sha256 verification_uri verification_sha256 active_week status "
        "created_at activated_at"
    ),
    "season_release_policies": _cols(
        "environment season model_manifest_sha256 workflow_version "
        "grading_policy_sha256 enabled decision_ref installed_at"
    ),
    "ops.activation_history": _cols(
        "activation_id environment season week run_id action activated_at"
    ),
    "market_quotes": _cols(_QUOTE_COLUMNS),
    "market_snapshots": _cols(_SNAPSHOT_COLUMNS),
    "market_snapshot_quotes": _cols("snapshot_id quote_id target"),
    "prediction_market_selections": _cols(_SELECTION_COLUMNS),
    # Legacy identity and flat forecast columns only.
    "prediction_runs": _cols(
        "run_id season week state expected_games predicted_games lined_games "
        "data_as_of source_config system_name model_id code_sha config_sha "
        "model_bundle_sha256 rating_manifest_sha256 artifact_uri artifact_sha256 "
        "evidence_class created_at published_at frozen_at"
    ),
    "predictions": _cols("run_id game_id " + _FORECAST_COLUMNS),
    # Freeze records (A4): the registered row only; the receipt itself is never fetched.
    "prospective_week_records": _cols(
        "run_id week freeze_receipt_uri freeze_receipt_sha256 frozen_at "
        "first_kickoff_utc decision_ref"
    ),
    "games": _cols(
        "game_id season week start_date home_team away_team predicted_spread "
        "predicted_total predicted_spread_std_dev predicted_total_std_dev spread_lean "
        "total_lean edge_spread edge_total high_confidence source_config system_name "
        "model_id"
    ),
}


def _normalize_table(table: str) -> str:
    name = table.strip().replace('"', "").lower()
    return name.removeprefix("public.")


@dataclass(frozen=True, slots=True)
class HistoryReadPolicy:
    """``held`` is the deny set of held R2 keys; an unavailable set refuses every key."""

    held: DenySet
    columns: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: DEFAULT_TABLE_COLUMNS
    )

    def assert_table_columns(self, table: str, columns: Iterable[str]) -> None:
        name = _normalize_table(table)
        requested = tuple(columns)
        if name.rpartition(".")[2] in HELD_TABLES:
            raise HistoryForbiddenReadError("forbidden_read:held_table")
        if name.rpartition(".")[2] in OUTCOME_TABLES:
            raise HistoryForbiddenReadError("forbidden_read:outcome_source")
        allowed = self.columns.get(name)
        if allowed is None:
            raise HistoryForbiddenReadError("forbidden_read:table_not_allowlisted")
        if not requested or "*" in requested:
            raise HistoryForbiddenReadError("forbidden_read:projection_required")
        if any(c.lower() in OUTCOME_BEARING_COLUMNS for c in requested):
            raise HistoryForbiddenReadError("forbidden_read:outcome_column")
        if not set(requested) <= allowed:
            raise HistoryForbiddenReadError("forbidden_read:column_not_allowlisted")

    def project_columns(
        self, table: str, columns: Iterable[str] | None = None
    ) -> tuple[str, ...]:
        """Validated, sorted projection; ``None`` selects the table's full allowlist."""
        name = _normalize_table(table)
        requested = (
            tuple(columns) if columns is not None else tuple(self.columns.get(name, ()))
        )
        self.assert_table_columns(table, requested)
        return tuple(sorted(set(requested)))

    def assert_key_allowed(self, key: str) -> None:
        """Refuse held keys (bare key or ``s3://bucket/key``) and outcome datasets."""
        if self.held.unavailable_reason is not None:
            raise HistoryForbiddenReadError("forbidden_read:held_keys_unavailable")
        if key in self.held:
            raise HistoryForbiddenReadError("forbidden_read:held_key")
        parts = {p for p in key.split("/") if p}
        if parts & (OUTCOME_BEARING_DATASETS | OUTCOME_TABLES):
            raise HistoryForbiddenReadError("forbidden_read:outcome_source")
