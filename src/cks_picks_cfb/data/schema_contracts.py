"""Executable dataset schemas for immutable Silver and Gold datasets."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from typing import Any, Mapping

import pandas as pd

from cks_picks_cfb.data.data_first_forecast_v1 import (
    CANDIDATE_MANIFEST_COLUMNS,
    FORECAST_CALIBRATION_COLUMNS,
    FORECAST_DATASETS,
    FORECAST_MODEL_COLUMNS,
    FORECAST_PREDICTION_COLUMNS,
    FORECAST_REGISTRY_COLUMNS,
    FORECAST_SELECTION_COLUMNS,
    WINDOW_COMPARISON_COLUMNS,
)
from cks_picks_cfb.data.data_first_live_forecast_v1 import (
    LIVE_FORECAST_COLUMNS,
    LIVE_FORECAST_DATASET,
)
from cks_picks_cfb.data.data_first_phase3 import (
    PHASE3_ADJUSTED_COLUMNS,
    PHASE3_ADJUSTED_DATASET,
    PHASE3_ADJUSTED_SCHEMA,
    PHASE3_ATTRIBUTION_COLUMNS,
    PHASE3_ATTRIBUTION_DATASET,
    PHASE3_ATTRIBUTION_SCHEMA,
    PHASE3_OBSERVATION_DATASET,
    PHASE3_OBSERVATION_SCHEMA,
    PHASE3_PREDICTION_COLUMNS,
    PHASE3_PREDICTION_DATASET,
    PHASE3_PREDICTION_SCHEMA,
)
from cks_picks_cfb.data.data_first_phase3_v2 import (
    ATTRIBUTION_COLUMNS_V2,
    HISTORY_COLUMNS_V2,
    OBSERVATION_COLUMNS_V2,
    PHASE3_V2_DATASETS,
    PREDICTION_COLUMNS_V2,
    SNAPSHOT_COLUMNS_V2,
    TERMINAL_COLUMNS_V2,
)
from cks_picks_cfb.data.data_first_phase3_v2 import (
    POPULATION_COLUMNS as PHASE3_V2_POPULATION_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4a import (
    ATTRIBUTION_COLUMNS as PHASE4A_ATTRIBUTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4a import (
    PHASE4A_ATTRIBUTION_DATASET,
    PHASE4A_ATTRIBUTION_SCHEMA,
    PHASE4A_PREDICTION_DATASET,
    PHASE4A_PREDICTION_SCHEMA,
    PHASE4A_RATING_STATE_DATASET,
    PHASE4A_RATING_STATE_SCHEMA,
    PHASE4A_TEAM_STATE_DATASET,
    PHASE4A_TEAM_STATE_SCHEMA,
)
from cks_picks_cfb.data.data_first_phase4a import (
    PREDICTION_COLUMNS as PHASE4A_PREDICTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4a import (
    RATING_STATE_COLUMNS as PHASE4A_RATING_STATE_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4a import (
    TEAM_STATE_COLUMNS as PHASE4A_TEAM_STATE_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4b import (
    ATTRIBUTION_COLUMNS as PHASE4B_ATTRIBUTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4b import (
    COVERAGE_COLUMNS as PHASE4B_COVERAGE_COLUMNS,
)
from cks_picks_cfb.data.data_first_phase4b import (
    PHASE4B_ATTRIBUTION_DATASET,
    PHASE4B_ATTRIBUTION_SCHEMA,
    PHASE4B_COVERAGE_DATASET,
    PHASE4B_COVERAGE_SCHEMA,
    PHASE4B_PREDICTION_DATASET,
    PHASE4B_PREDICTION_SCHEMA,
)
from cks_picks_cfb.data.data_first_phase4b import (
    PREDICTION_COLUMNS as PHASE4B_PREDICTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    ATTRIBUTION_COLUMNS as POSSESSION_RATING_ATTRIBUTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    NOISE_FIT_COLUMNS as POSSESSION_RATING_NOISE_FIT_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    PREDICTION_COLUMNS as POSSESSION_RATING_PREDICTION_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    PRIOR_COLUMNS as POSSESSION_RATING_PRIOR_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    RATING_DATASETS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    RATING_REGISTRY_COLUMNS as POSSESSION_RATING_REGISTRY_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    RATING_STATE_COLUMNS as POSSESSION_RATING_STATE_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_rating_v1 import (
    TEAM_STATE_COLUMNS as POSSESSION_RATING_TEAM_STATE_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    COVERAGE_COLUMNS as POSSESSION_COVERAGE_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    HISTORY_COLUMNS as POSSESSION_HISTORY_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    OBSERVATION_COLUMNS as POSSESSION_OBSERVATION_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    POPULATION_COLUMNS as POSSESSION_POPULATION_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    POSSESSION_COLUMNS as POSSESSION_LEDGER_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    POSSESSION_DATASETS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    SCORING_EVENT_COLUMNS as POSSESSION_SCORING_EVENT_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    SNAPSHOT_COLUMNS as POSSESSION_SNAPSHOT_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v1 import (
    TERMINAL_COLUMNS as POSSESSION_TERMINAL_COLUMNS,
)
from cks_picks_cfb.data.data_first_possession_v2 import (
    POSSESSION_COLUMNS_V2,
    POSSESSION_DATASETS_V2,
    SCORING_EVENT_COLUMNS_V2,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    AUXILIARY_COLUMNS as REPAIR_AUXILIARY_COLUMNS,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    CAPTURE_PLAN_COLUMNS as REPAIR_CAPTURE_PLAN_COLUMNS,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    COVERAGE_COLUMNS as REPAIR_COVERAGE_COLUMNS,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    ISSUE_COLUMNS as REPAIR_ISSUE_COLUMNS,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    POPULATION_COLUMNS as REPAIR_POPULATION_COLUMNS,
)
from cks_picks_cfb.data.data_first_repair_v2 import (
    REPAIR_AUXILIARY_DATASET,
    REPAIR_AUXILIARY_SCHEMA,
    REPAIR_CAPTURE_PLAN_DATASET,
    REPAIR_CAPTURE_PLAN_SCHEMA,
    REPAIR_COVERAGE_DATASET,
    REPAIR_COVERAGE_SCHEMA,
    REPAIR_ISSUE_DATASET,
    REPAIR_ISSUE_SCHEMA,
    REPAIR_POPULATION_DATASET,
    REPAIR_POPULATION_SCHEMA,
)
from cks_picks_cfb.data.data_first_shadow_v1 import (
    EVIDENCE_COUNTER_COLUMNS,
    READINESS_COLUMNS,
    SHADOW_DATASETS,
    SHADOW_EVALUATION_COLUMNS,
    SHADOW_FREEZE_COLUMNS,
    SHADOW_PREDICTION_COLUMNS,
    SHADOW_REHEARSAL_COLUMNS,
)
from cks_picks_cfb.data.play_order import UNRESOLVED_REASONS
from cks_picks_cfb.ratings.contracts import (
    OBSERVATION_COLUMNS,
    OBSERVATION_KEYS,
    OBSERVATION_SCHEMA_VERSION,
    SNAPSHOT_COLUMNS,
    SNAPSHOT_KEYS,
    SNAPSHOT_SCHEMA_VERSION,
    TERMINAL_SNAPSHOT_COLUMNS,
    TERMINAL_SNAPSHOT_KEYS,
    TERMINAL_SNAPSHOT_SCHEMA_VERSION,
)
from cks_picks_cfb.ratings.state_contracts import (
    MEASUREMENT_STATE_COLUMNS,
    MEASUREMENT_STATE_DATASET,
    MEASUREMENT_STATE_KEYS,
    MEASUREMENT_STATE_SCHEMA_VERSION,
    TEAM_STATE_COLUMNS,
    TEAM_STATE_DATASET,
    TEAM_STATE_KEYS,
    TEAM_STATE_SCHEMA_VERSION,
)

_IDENTIFIER_TEXT = re.compile(r"-?\d+")

# Historical V4 benchmark dataset registered for readers of stored artifacts.
V4_BENCHMARK_SCHEMA_VERSION = "rating_v4_historical_predictions_v1"
BENCHMARK_COLUMNS = (
    "season",
    "game_id",
    "target",
    "regime",
    "actual",
    "v4_prediction",
    "training_max_year",
    "route_candidate",
    "source_kind",
    "feature_ref_version_id",
    "feature_ref_content_sha",
    "selection_design_sha",
    "v4_bundle_id",
    "benchmark_schema_version",
    "benchmark_design_id",
    "replay_engine_commit",
    "recovery_code_sha",
)
BENCHMARK_KEYS = ("season", "game_id", "target")


class DatasetSchemaError(ValueError):
    """Raised when a frame does not satisfy its published schema contract."""


RECONSTRUCTED_TIMING_CLASS = "historically_reconstructed"
LIVE_TIMING_CLASS = "live"
# Timing admission is scoped by the producer/validator layer, not by this
# registry alone: historical datasets require reconstructed rows, while the
# Repair-2026 and 2026 possession runs admit live rows on their own eight
# (repair population/auxiliary/coverage) plus eight (possession) datasets.
# Every other registry below stays reconstructed-only.
RECONSTRUCTED_ONLY_TIMING = (RECONSTRUCTED_TIMING_CLASS,)
RECONSTRUCTED_OR_LIVE_TIMING = (RECONSTRUCTED_TIMING_CLASS, LIVE_TIMING_CLASS)


@dataclass(frozen=True)
class DatasetSchema:
    dataset: str
    schema_version: str
    required: tuple[str, ...]
    keys: tuple[str, ...]
    integer_columns: tuple[str, ...] = ()
    boolean_columns: tuple[str, ...] = ()
    timestamp_columns: tuple[str, ...] = ()
    nonnullable: tuple[str, ...] = ()
    allowed_values: Mapping[str, tuple[Any, ...]] | None = None
    dynamic_features: bool = False
    #: Columns holding exact provider identifiers as integer text (never floats).
    identifier_columns: tuple[str, ...] = ()

    def json(self) -> dict[str, Any]:
        body = self._json_body()
        if self.identifier_columns:
            # Emitted only when set so every pre-existing schema keeps its published hash.
            body["identifier_columns"] = list(self.identifier_columns)
        return body

    def _json_body(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "schema_version": self.schema_version,
            "required": list(self.required),
            "keys": list(self.keys),
            "integer_columns": list(self.integer_columns),
            "boolean_columns": list(self.boolean_columns),
            "timestamp_columns": list(self.timestamp_columns),
            "nonnullable": list(self.nonnullable),
            "allowed_values": {
                key: list(values) for key, values in (self.allowed_values or {}).items()
            },
            "dynamic_features": self.dynamic_features,
        }

    @property
    def sha256(self) -> str:
        return hashlib.sha256(
            json.dumps(self.json(), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


_SILVER_REQUIRED: dict[str, tuple[str, ...]] = {
    "teams": ("team_id", "team"),
    "team_aliases": ("provider", "provider_name", "team"),
    "venues": ("venue_id", "name"),
    "schedule_revisions": ("season", "game_id", "kickoff_utc"),
    "games": (
        "season",
        "game_id",
        "week",
        "provider_week",
        "kickoff_utc",
        "home_team",
        "away_team",
    ),
    "fbs_involved_games": (
        "season",
        "game_id",
        "week",
        "provider_week",
        "kickoff_utc",
        "home_team",
        "away_team",
        "season_type",
        "population",
        "classification_unresolved",
    ),
    "schedule_week_policy": (
        "season",
        "game_id",
        "provider_week",
        "canonical_week",
        "kickoff_utc",
    ),
    "game_outcomes": ("season", "game_id", "completed", "home_points", "away_points"),
    "plays": ("season", "week", "game_id", "play_id"),
    "team_game_stats": ("season", "week", "game_id", "team"),
    "reconciled_team_game": ("season", "game_id", "team"),
    "market_quotes": ("quote_id", "game_id", "provider", "captured_at"),
    "market_snapshots": ("market_snapshot_id", "game_id", "market_captured_at"),
    "legacy_market_references": (
        "season",
        "game_id",
        "provider",
        "provider_week",
        "source_capture_id",
        "source_uri",
        "source_sha256",
        "timestamp_status",
        "exact_replay_eligible",
        "grading_eligible",
        "lean_eligible",
    ),
    "weather_observations": ("game_id", "observed_at"),
    "preseason_team_inputs": ("season", "team", "as_of"),
    "data_corrections": (
        "correction_id",
        "dataset",
        "record_key",
        "changed_field",
        "old_value",
        "new_value",
        "reason",
        "source",
        "approved_by",
        "approved_at",
    ),
}

_SILVER_KEYS: dict[str, tuple[str, ...]] = {
    "teams": ("team_id",),
    "team_aliases": ("provider", "provider_name"),
    "venues": ("venue_id",),
    "schedule_revisions": ("season", "game_id", "captured_at"),
    "games": ("season", "game_id"),
    "fbs_involved_games": ("season", "game_id"),
    "schedule_week_policy": ("season", "game_id"),
    "game_outcomes": ("season", "game_id"),
    "plays": ("game_id", "play_id"),
    "team_game_stats": ("season", "game_id", "team"),
    "reconciled_team_game": ("season", "game_id", "team"),
    "market_quotes": ("quote_id",),
    "market_snapshots": ("market_snapshot_id",),
    "legacy_market_references": ("game_id", "provider", "source_capture_id"),
    "weather_observations": ("game_id", "observed_at"),
    "preseason_team_inputs": ("season", "team", "as_of"),
    "data_corrections": ("correction_id",),
}

_GOLD_REQUIRED: dict[str, tuple[str, ...]] = {
    "temporal_matchup_inputs": ("season", "game_id"),
    "point_in_time_team_features": ("season", "game_id", "team"),
    "point_in_time_matchups": ("season", "game_id"),
    "baseline_predictions_oof": ("season", "game_id"),
    "v4_preseason_team_features": ("season", "team"),
    "point_in_time_matchups_v5": ("season", "game_id"),
}

#: Closed vocabulary of ``byplay_epa_v1.epa_missing_reason``; ``cks_picks_cfb.epa.fields``
#: re-exports it. Defined here because importing the ``epa`` package would import this module.
EPA_MISSING_REASONS = (
    "overtime",
    "not_a_play",
    "unresolved_order",
    "unresolved_transition",
    *(
        f"missing_input:{field}"
        for field in (
            "clock",
            "play_text",
            "play_type",
            "down",
            "distance",
            "yards_to_goal",
            "yards_gained",
            "offense",
            "score",
            "pos_score_diff_start",
            "new_distance",
            "new_yardline",
            "new_pos_score_diff_start",
        )
    ),
)

_DERIVED_SILVER_SCHEMAS: dict[str, DatasetSchema] = {
    "byplay": DatasetSchema(
        dataset="byplay",
        schema_version="byplay_v1",
        required=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "play_number",
            "offense",
            "defense",
            "st",
            "penalty",
            "twopoint",
            "play_type",
            "garbage",
            "ppa",
            "success",
            "yards_gained",
            "turnover",
            "quarter",
            "offense_score",
            "defense_score",
        ),
        keys=("game_id", "drive_number", "play_number"),
        integer_columns=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "play_number",
            "quarter",
        ),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "play_number",
            "offense",
            "defense",
            "quarter",
        ),
    ),
    "drives": DatasetSchema(
        dataset="drives",
        schema_version="drives_v1",
        required=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "offense",
            "defense",
            "start_yards_to_goal",
            "had_scoring_opportunity",
            "points",
            "points_on_opps",
        ),
        keys=("game_id", "drive_number", "offense", "defense"),
        integer_columns=("season", "week", "game_id", "drive_number"),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "offense",
            "defense",
        ),
    ),
    "source_reconciliation": DatasetSchema(
        dataset="source_reconciliation",
        schema_version="reconciliation_v1",
        required=(
            "reconciliation_id",
            "season",
            "game_id",
            "classification",
            "blocking",
            "details",
            "policy_version",
        ),
        keys=("reconciliation_id",),
        integer_columns=("season", "game_id"),
        boolean_columns=("blocking",),
        nonnullable=(
            "reconciliation_id",
            "season",
            "game_id",
            "classification",
            "blocking",
            "details",
            "policy_version",
        ),
        allowed_values={
            "classification": (
                "exact_match",
                "incomplete_source",
                "blocking_conflict",
            )
        },
    ),
    "byplay_epa": DatasetSchema(
        dataset="byplay_epa",
        schema_version="byplay_epa_v1",
        required=(
            "season",
            "game_id",
            "source_play_id",
            "ppa",
            "ep_before",
            "ep_after",
            "epa",
            "epa_eligible",
            "epa_missing_reason",
            "epa_model_version",
        ),
        keys=("season", "game_id", "source_play_id"),
        integer_columns=("season", "game_id"),
        boolean_columns=("epa_eligible",),
        nonnullable=(
            "season",
            "game_id",
            "source_play_id",
            "epa_eligible",
            "epa_model_version",
        ),
        allowed_values={"epa_missing_reason": EPA_MISSING_REASONS},
        identifier_columns=("source_play_id",),
    ),
}

_BYPLAY_V1 = _DERIVED_SILVER_SCHEMAS["byplay"]
_DRIVES_V1 = _DERIVED_SILVER_SCHEMAS["drives"]
_DRIVE_ID_SOURCES = ("provider", "derived")

#: Provider-keyed play identity (contract 2026-10-09/01). Registered beside v1, which stays
#: readable as superseded evidence. ``source_play_id`` and ``drive_id`` are exact strings.
_DERIVED_SILVER_SCHEMA_REVISIONS: dict[tuple[str, str], DatasetSchema] = {
    ("byplay", "byplay_v2"): replace(
        _BYPLAY_V1,
        schema_version="byplay_v2",
        required=(
            *_BYPLAY_V1.required,
            "source_play_id",
            "drive_id",
            "drive_id_source",
            "drive_ambiguous",
            "play_order_unresolved",
            "play_order_reason",
        ),
        keys=("season", "game_id", "source_play_id"),
        boolean_columns=("drive_ambiguous", "play_order_unresolved"),
        nonnullable=(
            *_BYPLAY_V1.nonnullable,
            "source_play_id",
            "drive_id",
            "drive_id_source",
            "drive_ambiguous",
            "play_order_unresolved",
        ),
        allowed_values={
            "drive_id_source": _DRIVE_ID_SOURCES,
            "play_order_reason": UNRESOLVED_REASONS,
        },
        identifier_columns=("source_play_id", "drive_id"),
    ),
    ("drives", "drives_v2"): replace(
        _DRIVES_V1,
        schema_version="drives_v2",
        required=(
            *_DRIVES_V1.required,
            "drive_id",
            "drive_id_source",
            "drive_ambiguous",
        ),
        keys=("season", "game_id", "drive_id", "offense", "defense"),
        boolean_columns=("drive_ambiguous",),
        nonnullable=(
            *_DRIVES_V1.nonnullable,
            "drive_id",
            "drive_id_source",
            "drive_ambiguous",
        ),
        allowed_values={"drive_id_source": _DRIVE_ID_SOURCES},
        identifier_columns=("drive_id",),
    ),
}

_PHASE2E_SCHEMAS: dict[str, DatasetSchema] = {
    "phase2e_recruiting": DatasetSchema(
        dataset="phase2e_recruiting",
        schema_version="phase2e_recruiting_v1",
        required=(
            "season",
            "team",
            "recruiting_4yr",
            "recruiting_current",
            "recruiting_trend",
            "missing_reason",
            "timing_class",
        ),
        keys=("season", "team"),
        integer_columns=("season",),
        nonnullable=("season", "team", "timing_class"),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    "phase2e_returning_production": DatasetSchema(
        dataset="phase2e_returning_production",
        schema_version="phase2e_returning_production_v1",
        required=(
            "season",
            "team",
            "return_total_ppa",
            "return_passing_ppa",
            "return_rushing_ppa",
            "return_receiving_ppa",
            "return_percent_ppa",
            "return_passing_usage",
            "return_rushing_usage",
            "missing_reason",
            "timing_class",
        ),
        keys=("season", "team"),
        integer_columns=("season",),
        nonnullable=("season", "team", "timing_class"),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    "phase2e_coaching": DatasetSchema(
        dataset="phase2e_coaching",
        schema_version="phase2e_coaching_v1",
        required=(
            "season",
            "team",
            "coach_tenure",
            "coach_new",
            "missing_reason",
            "timing_class",
        ),
        keys=("season", "team"),
        integer_columns=("season",),
        boolean_columns=("coach_new",),
        nonnullable=("season", "team", "timing_class"),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    "phase2e_roster_continuity": DatasetSchema(
        dataset="phase2e_roster_continuity",
        schema_version="phase2e_roster_continuity_v1",
        required=(
            "season",
            "team",
            "roster_size",
            "roster_returning_share",
            "roster_returning_qb_count",
            "identity_exclusion_count",
            "missing_reason",
            "timing_class",
        ),
        keys=("season", "team"),
        integer_columns=("season", "identity_exclusion_count"),
        nonnullable=("season", "team", "identity_exclusion_count", "timing_class"),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    "phase2e_lagged_rankings": DatasetSchema(
        dataset="phase2e_lagged_rankings",
        schema_version="phase2e_lagged_rankings_v1",
        required=(
            "season",
            "week",
            "game_id",
            "team",
            "lagged_ap_rank",
            "lagged_coaches_rank",
            "lagged_ranked_either",
            "missing_reason",
            "timing_class",
        ),
        keys=("season", "game_id", "team"),
        integer_columns=("season", "week", "game_id"),
        nonnullable=("season", "week", "game_id", "team", "timing_class"),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    "phase2e_market_references": DatasetSchema(
        dataset="phase2e_market_references",
        schema_version="phase2e_market_references_v1",
        required=(
            "game_id",
            "spread_line",
            "total_line",
            "market_policy_version",
            "spread_selection_rule",
            "total_selection_rule",
            "spread_provider_count",
            "total_provider_count",
            "source_quote_ids",
            "market_snapshot_id",
            "market_captured_at",
            "timing_class",
            "usage",
        ),
        keys=("market_snapshot_id",),
        integer_columns=("game_id", "spread_provider_count", "total_provider_count"),
        timestamp_columns=("market_captured_at",),
        nonnullable=(
            "game_id",
            "market_policy_version",
            "source_quote_ids",
            "market_snapshot_id",
            "market_captured_at",
            "timing_class",
            "usage",
        ),
        allowed_values={
            "timing_class": ("historically_reconstructed",),
            "usage": ("post_phase5_diagnostic_only",),
        },
    ),
}

_REPAIR_V2_SCHEMAS: dict[str, DatasetSchema] = {
    REPAIR_POPULATION_DATASET: DatasetSchema(
        dataset=REPAIR_POPULATION_DATASET,
        schema_version=REPAIR_POPULATION_SCHEMA,
        required=REPAIR_POPULATION_COLUMNS,
        keys=("season", "game_id"),
        integer_columns=("season", "week", "game_id", "measurement_exposure"),
        boolean_columns=(
            "schedule_completed",
            "outcome_valid",
            "forecast_eligible",
            "measurement_usable",
        ),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "home_team",
            "away_team",
            "schedule_completed",
            "outcome_valid",
            "forecast_eligible",
            "measurement_usable",
            "measurement_exposure",
            "missing_measurement_sources",
            "disposition",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    REPAIR_AUXILIARY_DATASET: DatasetSchema(
        dataset=REPAIR_AUXILIARY_DATASET,
        schema_version=REPAIR_AUXILIARY_SCHEMA,
        required=REPAIR_AUXILIARY_COLUMNS,
        keys=("family", "season", "team"),
        integer_columns=("season",),
        boolean_columns=(
            "historical_eligible",
            "live_eligible",
            "coach_tenure_censored",
            "coach_new",
        ),
        nonnullable=(
            "family",
            "season",
            "team",
            "timing_class",
            "historical_eligible",
            "live_eligible",
            "permitted_role",
            "source_capture_ids",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    REPAIR_COVERAGE_DATASET: DatasetSchema(
        dataset=REPAIR_COVERAGE_DATASET,
        schema_version=REPAIR_COVERAGE_SCHEMA,
        required=REPAIR_COVERAGE_COLUMNS,
        keys=("family", "season", "slice"),
        integer_columns=(
            "season",
            "required_rows",
            "non_null_rows",
            "missing_rows",
            "distinct_values",
            "ambiguity_rows",
            "structural_missing_rows",
        ),
        boolean_columns=("constant_warning", "historical_eligible", "live_eligible"),
        nonnullable=REPAIR_COVERAGE_COLUMNS,
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    REPAIR_ISSUE_DATASET: DatasetSchema(
        dataset=REPAIR_ISSUE_DATASET,
        schema_version=REPAIR_ISSUE_SCHEMA,
        required=REPAIR_ISSUE_COLUMNS,
        keys=("issue_id", "affected_key"),
        boolean_columns=("outcome_valid", "core_blocker", "resolved"),
        nonnullable=(
            "issue_id",
            "affected_key",
            "category",
            "core_blocker",
            "resolved",
            "details",
        ),
    ),
    REPAIR_CAPTURE_PLAN_DATASET: DatasetSchema(
        dataset=REPAIR_CAPTURE_PLAN_DATASET,
        schema_version=REPAIR_CAPTURE_PLAN_SCHEMA,
        required=REPAIR_CAPTURE_PLAN_COLUMNS,
        keys=("request_id",),
        integer_columns=(
            "max_attempts",
            "max_total_requests",
            "attempt_count",
            "row_count",
        ),
        nonnullable=(
            "request_id",
            "provider",
            "entity",
            "endpoint",
            "parameters",
            "reason",
            "existing_captures_checked",
            "max_attempts",
            "max_total_requests",
            "state",
            "attempt_count",
            "timing_class",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
}

_PHASE3_V2_SCHEMAS: dict[str, DatasetSchema] = {
    PHASE3_V2_DATASETS["population"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["population"][0],
        schema_version=PHASE3_V2_DATASETS["population"][1],
        required=PHASE3_V2_POPULATION_COLUMNS,
        keys=("season", "game_id"),
        integer_columns=("season", "week", "game_id"),
        boolean_columns=("forecast_eligible", "measurement_usable", "outer_validation"),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "home_team",
            "away_team",
            "forecast_eligible",
            "measurement_usable",
            "timing_class",
            "outer_validation",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    PHASE3_V2_DATASETS["observations"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["observations"][0],
        schema_version=PHASE3_V2_DATASETS["observations"][1],
        required=OBSERVATION_COLUMNS_V2,
        keys=("season", "game_id", "team", "measurement_id", "unit_role"),
        integer_columns=("season", "week", "game_id"),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "team",
            "opponent",
            "side",
            "measurement_id",
            "unit_role",
            "numerator",
            "denominator",
            "exposure_unit",
            "coverage_status",
            "timing_class",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    PHASE3_V2_DATASETS["pregame_snapshots"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["pregame_snapshots"][0],
        schema_version=PHASE3_V2_DATASETS["pregame_snapshots"][1],
        required=SNAPSHOT_COLUMNS_V2,
        keys=(
            "season",
            "week",
            "as_of_game_id",
            "team",
            "measurement_id",
            "unit_role",
            "recency_mode",
            "adjustment_iteration",
        ),
        integer_columns=("season", "week", "as_of_game_id", "adjustment_iteration"),
        timestamp_columns=("as_of_kickoff_utc", "target_week_cutoff_utc"),
        nonnullable=(
            "season",
            "week",
            "as_of_game_id",
            "as_of_kickoff_utc",
            "target_week_cutoff_utc",
            "team",
            "measurement_id",
            "unit_role",
            "recency_mode",
            "adjustment_iteration",
            "primary_exposure",
            "games_exposure",
            "source_game_count",
            "timing_class",
            "availability_policy",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    PHASE3_V2_DATASETS["adjusted_history"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["adjusted_history"][0],
        schema_version=PHASE3_V2_DATASETS["adjusted_history"][1],
        required=HISTORY_COLUMNS_V2,
        keys=(
            "season",
            "week",
            "as_of_game_id",
            "source_season",
            "source_game_id",
            "team",
            "measurement_id",
            "unit_role",
            "recency_mode",
        ),
        integer_columns=(
            "season",
            "week",
            "as_of_game_id",
            "source_season",
            "source_week",
            "source_game_id",
        ),
        boolean_columns=("included",),
        timestamp_columns=(
            "as_of_kickoff_utc",
            "target_week_cutoff_utc",
            "source_kickoff_utc",
            "source_available_utc",
        ),
        nonnullable=(
            "season",
            "week",
            "as_of_game_id",
            "target_week_cutoff_utc",
            "source_season",
            "source_week",
            "source_game_id",
            "source_kickoff_utc",
            "source_available_utc",
            "team",
            "opponent",
            "measurement_id",
            "unit_role",
            "recency_mode",
            "numerator",
            "denominator",
            "included",
            "timing_class",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    PHASE3_V2_DATASETS["terminal"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["terminal"][0],
        schema_version=PHASE3_V2_DATASETS["terminal"][1],
        required=TERMINAL_COLUMNS_V2,
        keys=("season", "team", "measurement_id", "unit_role", "recency_mode"),
        integer_columns=("season", "games_exposure", "source_game_count"),
        nonnullable=(
            "season",
            "team",
            "measurement_id",
            "unit_role",
            "recency_mode",
            "primary_exposure",
            "games_exposure",
            "source_game_count",
            "timing_class",
        ),
        allowed_values={"timing_class": ("historically_reconstructed",)},
    ),
    PHASE3_V2_DATASETS["predictions"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["predictions"][0],
        schema_version=PHASE3_V2_DATASETS["predictions"][1],
        required=PREDICTION_COLUMNS_V2,
        keys=("season", "game_id", "candidate", "recency_mode", "target"),
        integer_columns=("season", "week", "game_id", "fallback_count"),
        boolean_columns=("feature_fallback",),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "candidate",
            "recency_mode",
            "target",
            "actual",
            "prediction",
            "absolute_error",
            "fold_id",
            "training_seasons",
            "feature_fallback",
            "fallback_count",
        ),
    ),
    PHASE3_V2_DATASETS["attribution"][0]: DatasetSchema(
        dataset=PHASE3_V2_DATASETS["attribution"][0],
        schema_version=PHASE3_V2_DATASETS["attribution"][1],
        required=ATTRIBUTION_COLUMNS_V2,
        keys=("candidate",),
        integer_columns=("component_count", "validation_rows", "validation_games"),
        boolean_columns=(
            "bootstrap_excludes_zero",
            "coverage_equal",
            "seasonal_gate_passed",
            "sensitivity_gate_passed",
            "primary_gate_passed",
            "selected",
        ),
        nonnullable=ATTRIBUTION_COLUMNS_V2,
    ),
}

_POSSESSION_SCHEMAS: dict[str, DatasetSchema] = {
    POSSESSION_DATASETS["population"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["population"][0],
        schema_version=POSSESSION_DATASETS["population"][1],
        required=POSSESSION_POPULATION_COLUMNS,
        keys=("season", "game_id"),
        integer_columns=("season", "week", "game_id"),
        boolean_columns=(
            "schedule_completed",
            "outcome_valid",
            "forecast_eligible",
            "measurement_usable",
        ),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "home_team",
            "away_team",
            "schedule_completed",
            "outcome_valid",
            "forecast_eligible",
            "measurement_usable",
            "population_disposition",
            "measurement_disposition",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["possessions"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["possessions"][0],
        schema_version=POSSESSION_DATASETS["possessions"][1],
        required=POSSESSION_LEDGER_COLUMNS,
        keys=("season", "game_id", "drive_number", "offense"),
        integer_columns=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "eligible_play_count",
            "ineligible_play_count",
        ),
        boolean_columns=("mixed_eligibility", "possession_eligible"),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "offense",
            "period_class",
            "eligible_play_count",
            "ineligible_play_count",
            "mixed_eligibility",
            "possession_eligible",
            "source_play_ids",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["scoring_events"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["scoring_events"][0],
        schema_version=POSSESSION_DATASETS["scoring_events"][1],
        required=POSSESSION_SCORING_EVENT_COLUMNS,
        keys=("season", "game_id", "source_event_id", "team"),
        integer_columns=("season", "game_id", "drive_number", "score_increment"),
        nonnullable=(
            "season",
            "game_id",
            "source_event_id",
            "team",
            "score_increment",
            "scoring_category",
            "unit_category",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["observations"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["observations"][0],
        schema_version=POSSESSION_DATASETS["observations"][1],
        required=POSSESSION_OBSERVATION_COLUMNS,
        keys=("season", "game_id", "team", "measurement_id", "unit_role"),
        integer_columns=("season", "week", "game_id"),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "team",
            "opponent",
            "side",
            "measurement_id",
            "unit_role",
            "numerator",
            "denominator",
            "usable_exposure",
            "exposure_unit",
            "coverage_status",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["snapshots"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["snapshots"][0],
        schema_version=POSSESSION_DATASETS["snapshots"][1],
        required=POSSESSION_SNAPSHOT_COLUMNS,
        keys=(
            "season",
            "week",
            "as_of_game_id",
            "team",
            "measurement_id",
            "unit_role",
            "adjustment_iteration",
        ),
        integer_columns=("season", "week", "as_of_game_id", "adjustment_iteration"),
        timestamp_columns=("as_of_kickoff_utc", "target_week_cutoff_utc"),
        nonnullable=(
            "season",
            "week",
            "as_of_game_id",
            "as_of_kickoff_utc",
            "target_week_cutoff_utc",
            "team",
            "measurement_id",
            "unit_role",
            "adjustment_iteration",
            "primary_exposure",
            "games_exposure",
            "source_game_count",
            "timing_class",
            "availability_policy",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["adjusted_history"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["adjusted_history"][0],
        schema_version=POSSESSION_DATASETS["adjusted_history"][1],
        required=POSSESSION_HISTORY_COLUMNS,
        keys=(
            "season",
            "week",
            "as_of_game_id",
            "source_season",
            "source_game_id",
            "team",
            "measurement_id",
            "unit_role",
            "adjustment_iteration",
        ),
        integer_columns=(
            "season",
            "week",
            "as_of_game_id",
            "source_season",
            "source_week",
            "source_game_id",
            "adjustment_iteration",
        ),
        timestamp_columns=(
            "target_week_cutoff_utc",
            "source_kickoff_utc",
            "source_available_utc",
        ),
        boolean_columns=("included",),
        nonnullable=(
            "season",
            "week",
            "as_of_game_id",
            "target_week_cutoff_utc",
            "source_season",
            "source_week",
            "source_game_id",
            "source_kickoff_utc",
            "source_available_utc",
            "team",
            "opponent",
            "measurement_id",
            "unit_role",
            "adjustment_iteration",
            "numerator",
            "denominator",
            "included",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["terminal"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["terminal"][0],
        schema_version=POSSESSION_DATASETS["terminal"][1],
        required=POSSESSION_TERMINAL_COLUMNS,
        keys=("season", "team", "measurement_id", "unit_role", "adjustment_iteration"),
        integer_columns=("season", "adjustment_iteration"),
        nonnullable=(
            "season",
            "team",
            "measurement_id",
            "unit_role",
            "adjustment_iteration",
            "primary_exposure",
            "games_exposure",
            "source_game_count",
            "timing_class",
        ),
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
    POSSESSION_DATASETS["coverage"][0]: DatasetSchema(
        dataset=POSSESSION_DATASETS["coverage"][0],
        schema_version=POSSESSION_DATASETS["coverage"][1],
        required=POSSESSION_COVERAGE_COLUMNS,
        keys=("season", "slice", "measurement_id"),
        integer_columns=(
            "season",
            "schedule_games",
            "scoreable_games",
            "usable_team_games",
            "quarantined_team_games",
        ),
        nonnullable=POSSESSION_COVERAGE_COLUMNS,
        allowed_values={"timing_class": RECONSTRUCTED_OR_LIVE_TIMING},
    ),
}

_POSSESSION_RATING_SCHEMAS: dict[str, DatasetSchema] = {
    RATING_DATASETS["rating_registry"][0]: DatasetSchema(
        RATING_DATASETS["rating_registry"][0],
        RATING_DATASETS["rating_registry"][1],
        POSSESSION_RATING_REGISTRY_COLUMNS,
        ("candidate_id",),
        nonnullable=POSSESSION_RATING_REGISTRY_COLUMNS,
    ),
    RATING_DATASETS["priors"][0]: DatasetSchema(
        RATING_DATASETS["priors"][0],
        RATING_DATASETS["priors"][1],
        POSSESSION_RATING_PRIOR_COLUMNS,
        ("candidate_id", "season", "team", "unit_role"),
        integer_columns=("season", "annual_decay_steps"),
        nonnullable=(
            "candidate_id",
            "season",
            "team",
            "unit_role",
            "prior_mean",
            "prior_variance",
            "prior_source",
            "annual_decay_steps",
        ),
    ),
    RATING_DATASETS["noise_fits"][0]: DatasetSchema(
        RATING_DATASETS["noise_fits"][0],
        RATING_DATASETS["noise_fits"][1],
        POSSESSION_RATING_NOISE_FIT_COLUMNS,
        ("candidate_id", "season", "unit_role"),
        integer_columns=("season",),
        boolean_columns=("converged", "cold_start"),
        nonnullable=(
            "candidate_id",
            "season",
            "unit_role",
            "q",
            "r",
            "converged",
            "cold_start",
            "training_seasons",
        ),
    ),
    RATING_DATASETS["rating_states"][0]: DatasetSchema(
        RATING_DATASETS["rating_states"][0],
        RATING_DATASETS["rating_states"][1],
        POSSESSION_RATING_STATE_COLUMNS,
        ("candidate_id", "season", "game_id", "team", "unit_role"),
        integer_columns=("season", "week", "game_id", "completed_games"),
        timestamp_columns=("cutoff_utc",),
        nonnullable=tuple(
            c for c in POSSESSION_RATING_STATE_COLUMNS if c != "fallback_reason"
        ),
    ),
    RATING_DATASETS["team_states"][0]: DatasetSchema(
        RATING_DATASETS["team_states"][0],
        RATING_DATASETS["team_states"][1],
        POSSESSION_RATING_TEAM_STATE_COLUMNS,
        ("candidate_id", "season", "game_id", "team"),
        integer_columns=("season", "week", "game_id"),
        timestamp_columns=("cutoff_utc",),
        nonnullable=tuple(
            c for c in POSSESSION_RATING_TEAM_STATE_COLUMNS if c != "fallback_reason"
        ),
    ),
    RATING_DATASETS["bridge_predictions"][0]: DatasetSchema(
        RATING_DATASETS["bridge_predictions"][0],
        RATING_DATASETS["bridge_predictions"][1],
        POSSESSION_RATING_PREDICTION_COLUMNS,
        ("candidate_id", "season", "game_id", "target"),
        integer_columns=("season", "week", "game_id", "completed_game_stage"),
        boolean_columns=("venue_unknown",),
        nonnullable=POSSESSION_RATING_PREDICTION_COLUMNS,
    ),
    RATING_DATASETS["attribution"][0]: DatasetSchema(
        RATING_DATASETS["attribution"][0],
        RATING_DATASETS["attribution"][1],
        POSSESSION_RATING_ATTRIBUTION_COLUMNS,
        ("candidate_id",),
        boolean_columns=(
            "full_gate",
            "early_gate",
            "regression_gate",
            "valid",
            "selected",
        ),
        nonnullable=POSSESSION_RATING_ATTRIBUTION_COLUMNS,
    ),
}

_FORECAST_SCHEMAS: dict[str, DatasetSchema] = {
    FORECAST_DATASETS["forecast_registry"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["forecast_registry"][0],
        schema_version=FORECAST_DATASETS["forecast_registry"][1],
        required=FORECAST_REGISTRY_COLUMNS,
        keys=("horizon", "target"),
        nonnullable=FORECAST_REGISTRY_COLUMNS,
    ),
    FORECAST_DATASETS["forecast_model"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["forecast_model"][0],
        schema_version=FORECAST_DATASETS["forecast_model"][1],
        required=FORECAST_MODEL_COLUMNS,
        keys=("horizon", "target", "outer_season", "head"),
        integer_columns=("outer_season",),
        boolean_columns=("inner_fallback", "retained"),
        nonnullable=tuple(
            column for column in FORECAST_MODEL_COLUMNS if column != "fallback_reason"
        ),
    ),
    FORECAST_DATASETS["forecast_prediction"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["forecast_prediction"][0],
        schema_version=FORECAST_DATASETS["forecast_prediction"][1],
        required=FORECAST_PREDICTION_COLUMNS,
        keys=("horizon", "head", "target", "season", "game_id"),
        integer_columns=("season", "week", "game_id", "completed_game_stage"),
        boolean_columns=("venue_unknown",),
        nonnullable=FORECAST_PREDICTION_COLUMNS,
    ),
    FORECAST_DATASETS["forecast_calibration"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["forecast_calibration"][0],
        schema_version=FORECAST_DATASETS["forecast_calibration"][1],
        required=FORECAST_CALIBRATION_COLUMNS,
        keys=("target", "season"),
        integer_columns=("season", "residual_count"),
        nonnullable=tuple(
            column
            for column in FORECAST_CALIBRATION_COLUMNS
            if column != "fallback_reason"
        ),
    ),
    FORECAST_DATASETS["window_comparison"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["window_comparison"][0],
        schema_version=FORECAST_DATASETS["window_comparison"][1],
        required=WINDOW_COMPARISON_COLUMNS,
        keys=("target", "metric"),
        boolean_columns=("passes",),
        nonnullable=WINDOW_COMPARISON_COLUMNS,
    ),
    FORECAST_DATASETS["forecast_selection"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["forecast_selection"][0],
        schema_version=FORECAST_DATASETS["forecast_selection"][1],
        required=FORECAST_SELECTION_COLUMNS,
        keys=("selected_horizon", "target"),
        nonnullable=FORECAST_SELECTION_COLUMNS,
    ),
    FORECAST_DATASETS["candidate_manifest"][0]: DatasetSchema(
        dataset=FORECAST_DATASETS["candidate_manifest"][0],
        schema_version=FORECAST_DATASETS["candidate_manifest"][1],
        required=CANDIDATE_MANIFEST_COLUMNS,
        keys=("identity_sha256",),
        nonnullable=CANDIDATE_MANIFEST_COLUMNS,
    ),
    LIVE_FORECAST_DATASET[0]: DatasetSchema(
        dataset=LIVE_FORECAST_DATASET[0],
        schema_version=LIVE_FORECAST_DATASET[1],
        required=LIVE_FORECAST_COLUMNS,
        keys=("run_id", "season", "week", "game_id", "target"),
        integer_columns=("season", "week", "game_id", "completed_game_stage"),
        nonnullable=LIVE_FORECAST_COLUMNS,
        allowed_values={"target": ("margin", "total"), "timing_class": ("live",)},
    ),
}

_SHADOW_SCHEMAS: dict[str, DatasetSchema] = {
    SHADOW_DATASETS["readiness"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["readiness"][0],
        schema_version=SHADOW_DATASETS["readiness"][1],
        required=READINESS_COLUMNS,
        keys=("candidate", "season", "week", "source"),
        integer_columns=("season", "week"),
        nonnullable=tuple(
            column for column in READINESS_COLUMNS if column != "blocked_reason"
        ),
    ),
    SHADOW_DATASETS["shadow_freeze"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["shadow_freeze"][0],
        schema_version=SHADOW_DATASETS["shadow_freeze"][1],
        required=SHADOW_FREEZE_COLUMNS,
        keys=("candidate", "season", "week", "run_id"),
        integer_columns=(
            "season",
            "week",
            "lead_seconds",
            "paired_count",
            "broader_count",
            "excluded_count",
        ),
        nonnullable=SHADOW_FREEZE_COLUMNS,
    ),
    SHADOW_DATASETS["shadow_prediction"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["shadow_prediction"][0],
        schema_version=SHADOW_DATASETS["shadow_prediction"][1],
        required=SHADOW_PREDICTION_COLUMNS,
        keys=("candidate", "season", "week", "game_id", "target"),
        integer_columns=("season", "week", "game_id"),
        nonnullable=SHADOW_PREDICTION_COLUMNS,
    ),
    SHADOW_DATASETS["shadow_evaluation"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["shadow_evaluation"][0],
        schema_version=SHADOW_DATASETS["shadow_evaluation"][1],
        required=SHADOW_EVALUATION_COLUMNS,
        keys=("candidate", "season", "week", "outcome_version", "game_id", "target"),
        integer_columns=("season", "week", "game_id"),
        boolean_columns=("coverage_95",),
        nonnullable=SHADOW_EVALUATION_COLUMNS,
    ),
    SHADOW_DATASETS["evidence_counter"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["evidence_counter"][0],
        schema_version=SHADOW_DATASETS["evidence_counter"][1],
        required=EVIDENCE_COUNTER_COLUMNS,
        keys=("candidate", "season", "week"),
        integer_columns=("season", "week"),
        boolean_columns=("qualifying",),
        nonnullable=tuple(
            column for column in EVIDENCE_COUNTER_COLUMNS if column != "evaluation_ref"
        ),
    ),
    SHADOW_DATASETS["shadow_rehearsal"][0]: DatasetSchema(
        dataset=SHADOW_DATASETS["shadow_rehearsal"][0],
        schema_version=SHADOW_DATASETS["shadow_rehearsal"][1],
        required=SHADOW_REHEARSAL_COLUMNS,
        keys=("candidate", "run_id"),
        integer_columns=("cases_passed", "cases_failed"),
        boolean_columns=("diagnostic_only",),
        nonnullable=SHADOW_REHEARSAL_COLUMNS,
    ),
}

_RATING_SCHEMA_BASES: dict[str, DatasetSchema] = {
    "rating_measurement_observations": DatasetSchema(
        dataset="rating_measurement_observations",
        schema_version=OBSERVATION_SCHEMA_VERSION,
        required=OBSERVATION_COLUMNS,
        keys=OBSERVATION_KEYS,
        integer_columns=("season", "week", "game_id"),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "team",
            "opponent",
            "side",
            "measurement_id",
            "unit_role",
            "numerator",
            "denominator",
            "exposure_unit",
            "temporal_status",
            "coverage_status",
            "measurement_schema_version",
            "measurement_design_id",
            "parent_ref_shas",
            "code_sha",
            "config_sha",
        ),
        allowed_values={
            "side": ("home", "away"),
            "unit_role": ("offense", "defense"),
            "temporal_status": ("reconstructed", "authentic"),
            "coverage_status": ("observed", "missing"),
            "exposure_unit": ("plays", "drives", "opportunities"),
        },
    ),
    "rating_adjusted_measurement_snapshots": DatasetSchema(
        dataset="rating_adjusted_measurement_snapshots",
        schema_version=SNAPSHOT_SCHEMA_VERSION,
        required=SNAPSHOT_COLUMNS,
        keys=SNAPSHOT_KEYS,
        integer_columns=(
            "season",
            "week",
            "as_of_game_id",
            "games_exposure",
            "included_observations",
            "adjustment_iteration",
        ),
        timestamp_columns=("as_of_kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "as_of_game_id",
            "as_of_kickoff_utc",
            "team",
            "measurement_id",
            "unit_role",
            "games_exposure",
            "primary_exposure",
            "included_observations",
            "adjustment_method",
            "adjustment_iteration",
            "coverage_status",
            "measurement_schema_version",
            "measurement_design_id",
            "parent_observation_version_id",
            "parent_ref_shas",
            "code_sha",
            "config_sha",
        ),
        allowed_values={
            "unit_role": ("offense", "defense"),
            "coverage_status": ("observed", "missing"),
            "adjustment_method": (
                "iterative_additive_league_centered",
                "none",
            ),
        },
    ),
    "rating_adjusted_measurement_terminal_snapshots": DatasetSchema(
        dataset="rating_adjusted_measurement_terminal_snapshots",
        schema_version=TERMINAL_SNAPSHOT_SCHEMA_VERSION,
        required=TERMINAL_SNAPSHOT_COLUMNS,
        keys=TERMINAL_SNAPSHOT_KEYS,
        integer_columns=(
            "season",
            "games_exposure",
            "included_observations",
            "adjustment_iteration",
        ),
        timestamp_columns=("terminal_at_utc",),
        nonnullable=(
            "season",
            "terminal_at_utc",
            "team",
            "measurement_id",
            "unit_role",
            "games_exposure",
            "primary_exposure",
            "included_observations",
            "adjustment_method",
            "adjustment_iteration",
            "coverage_status",
            "measurement_schema_version",
            "measurement_design_id",
            "parent_observation_version_id",
            "parent_ref_shas",
            "code_sha",
            "config_sha",
        ),
        allowed_values={
            "unit_role": ("offense", "defense"),
            "coverage_status": ("observed", "missing"),
            "adjustment_method": ("iterative_additive_league_centered", "none"),
        },
    ),
    MEASUREMENT_STATE_DATASET: DatasetSchema(
        dataset=MEASUREMENT_STATE_DATASET,
        schema_version=MEASUREMENT_STATE_SCHEMA_VERSION,
        required=MEASUREMENT_STATE_COLUMNS,
        keys=MEASUREMENT_STATE_KEYS,
        integer_columns=("season", "week", "completed_games"),
        timestamp_columns=("as_of_utc",),
        nonnullable=(
            "state_id",
            "state_kind",
            "season",
            "week",
            "as_of_utc",
            "team",
            "measurement_id",
            "unit_role",
            "standardization_center",
            "standardization_scale",
            "primary_exposure",
            "completed_games",
            "prior_mean",
            "prior_variance",
            "prior_precision",
            "observation_precision",
            "prior_weight",
            "observed_weight",
            "posterior_mean",
            "posterior_variance",
            "posterior_sd",
            "state_schema_version",
            "state_design_id",
            "parent_measurement_refs",
            "code_sha",
            "config_sha",
        ),
        allowed_values={
            "state_kind": ("pregame", "season_terminal"),
            "unit_role": ("offense", "defense"),
        },
    ),
    TEAM_STATE_DATASET: DatasetSchema(
        dataset=TEAM_STATE_DATASET,
        schema_version=TEAM_STATE_SCHEMA_VERSION,
        required=TEAM_STATE_COLUMNS,
        keys=TEAM_STATE_KEYS,
        integer_columns=("season", "week", "completed_games", "component_count"),
        timestamp_columns=("as_of_utc",),
        nonnullable=(
            "state_id",
            "state_kind",
            "season",
            "week",
            "as_of_utc",
            "team",
            "offense_mean",
            "offense_sd",
            "defense_mean",
            "defense_sd",
            "overall_mean",
            "overall_sd",
            "completed_games",
            "offense_observed_weight",
            "defense_observed_weight",
            "component_count",
            "state_schema_version",
            "state_design_id",
            "parent_measurement_refs",
            "code_sha",
            "config_sha",
        ),
        allowed_values={"state_kind": ("pregame", "season_terminal")},
    ),
    "rating_shadow_measurement_states": DatasetSchema(
        dataset="rating_shadow_measurement_states",
        schema_version="rating_shadow_measurement_states_v1",
        required=MEASUREMENT_STATE_COLUMNS,
        keys=MEASUREMENT_STATE_KEYS,
        integer_columns=("season", "week", "completed_games"),
        timestamp_columns=("as_of_utc",),
        nonnullable=(
            "state_id",
            "season",
            "week",
            "as_of_utc",
            "team",
            "measurement_id",
            "unit_role",
        ),
    ),
    "rating_shadow_team_states": DatasetSchema(
        dataset="rating_shadow_team_states",
        schema_version="rating_shadow_team_states_v1",
        required=TEAM_STATE_COLUMNS,
        keys=TEAM_STATE_KEYS,
        integer_columns=("season", "week", "completed_games", "component_count"),
        timestamp_columns=("as_of_utc",),
        nonnullable=("state_id", "season", "week", "as_of_utc", "team"),
    ),
}

# Historical rating datasets were sealed under schema versions this registry
# never learned: the lake write path tolerates unknown versions and records
# ``schema_sha: null``, which left the objects writable but unregistrable.
# The corrected Phase 1 audit reproduced those registration gaps, so each
# additional version below reuses its dataset's sealed column contract, and
# the four datasets after the version map were derived from the sealed
# objects' parquet columns and their writer contracts.
_RATING_SCHEMA_EXTRA_VERSIONS: dict[str, tuple[str, ...]] = {
    "rating_measurement_observations": ("rating_measurement_observations_v3",),
    "rating_adjusted_measurement_snapshots": (
        "rating_adjusted_measurement_snapshots_v3",
    ),
    "rating_adjusted_measurement_terminal_snapshots": (
        "rating_adjusted_measurement_terminal_snapshots_v2",
    ),
    MEASUREMENT_STATE_DATASET: (
        "rating_measurement_states_v2",
        "rating_measurement_states_v3",
    ),
    TEAM_STATE_DATASET: ("rating_team_states_v2", "rating_team_states_v3"),
}

_SCORE_PREDICTION_COLUMNS = (
    "season",
    "week",
    "game_id",
    "kickoff_utc",
    "home_state_id",
    "away_state_id",
    "home_completed_games",
    "away_completed_games",
    "home_pace_source",
    "away_pace_source",
    "fold_id",
    "score_model_family",
    "predicted_home_score",
    "predicted_away_score",
    "home_score_sd",
    "away_score_sd",
    "score_covariance",
    "distribution_family",
    "target",
    "actual",
    "prediction_mean",
    "prediction_sd",
    "interval_50_lower",
    "interval_50_upper",
    "interval_80_lower",
    "interval_80_upper",
    "interval_95_lower",
    "interval_95_upper",
)

_SCORE_PREDICTION_NONNULLABLE = (
    "season",
    "week",
    "game_id",
    "kickoff_utc",
    "home_state_id",
    "away_state_id",
    "fold_id",
    "score_model_family",
    "predicted_home_score",
    "predicted_away_score",
    "distribution_family",
    "target",
    "prediction_mean",
    "prediction_sd",
)

_RATING_SCHEMA_BASES.update(
    {
        PHASE3_OBSERVATION_DATASET: DatasetSchema(
            dataset=PHASE3_OBSERVATION_DATASET,
            schema_version=PHASE3_OBSERVATION_SCHEMA,
            required=OBSERVATION_COLUMNS,
            keys=OBSERVATION_KEYS,
            integer_columns=("season", "week", "game_id"),
            timestamp_columns=("kickoff_utc",),
            nonnullable=(
                "season",
                "week",
                "game_id",
                "kickoff_utc",
                "team",
                "opponent",
                "side",
                "measurement_id",
                "unit_role",
                "numerator",
                "denominator",
                "exposure_unit",
                "temporal_status",
                "coverage_status",
                "measurement_schema_version",
                "measurement_design_id",
                "parent_ref_shas",
                "code_sha",
                "config_sha",
            ),
            allowed_values={
                "unit_role": ("offense", "defense"),
                "coverage_status": ("observed", "missing"),
            },
        ),
        PHASE3_ADJUSTED_DATASET: DatasetSchema(
            dataset=PHASE3_ADJUSTED_DATASET,
            schema_version=PHASE3_ADJUSTED_SCHEMA,
            required=PHASE3_ADJUSTED_COLUMNS,
            keys=(
                "season",
                "as_of_game_id",
                "team",
                "measurement_id",
                "unit_role",
                "recency_mode",
                "adjustment_iteration",
            ),
            integer_columns=(
                "season",
                "week",
                "as_of_game_id",
                "games_exposure",
                "adjustment_iteration",
            ),
            timestamp_columns=("as_of_kickoff_utc",),
            nonnullable=(
                "season",
                "week",
                "as_of_game_id",
                "as_of_kickoff_utc",
                "team",
                "measurement_id",
                "unit_role",
                "recency_mode",
                "adjustment_iteration",
                "numerator",
                "denominator",
                "primary_exposure",
                "games_exposure",
                "coverage_status",
                "parent_identity_sha",
                "code_sha",
                "config_sha",
            ),
            allowed_values={
                "unit_role": ("offense", "defense"),
                "recency_mode": ("primary", "half_life_4_games"),
                "coverage_status": ("observed", "missing"),
            },
        ),
        PHASE3_PREDICTION_DATASET: DatasetSchema(
            dataset=PHASE3_PREDICTION_DATASET,
            schema_version=PHASE3_PREDICTION_SCHEMA,
            required=PHASE3_PREDICTION_COLUMNS,
            keys=("season", "game_id", "candidate", "recency_mode", "target"),
            integer_columns=("season", "week", "game_id", "fallback_count"),
            timestamp_columns=("kickoff_utc",),
            boolean_columns=("feature_fallback",),
            nonnullable=PHASE3_PREDICTION_COLUMNS,
            allowed_values={
                "recency_mode": ("primary", "half_life_4_games"),
                "target": ("margin", "total"),
            },
        ),
        PHASE3_ATTRIBUTION_DATASET: DatasetSchema(
            dataset=PHASE3_ATTRIBUTION_DATASET,
            schema_version=PHASE3_ATTRIBUTION_SCHEMA,
            required=PHASE3_ATTRIBUTION_COLUMNS,
            keys=("candidate",),
            integer_columns=(
                "component_count",
                "validation_rows",
                "validation_games",
                "fallback_rows",
            ),
            boolean_columns=(
                "bootstrap_excludes_zero",
                "coverage_equal",
                "seasonal_gate_passed",
                "sensitivity_gate_passed",
                "primary_gate_passed",
                "selected",
            ),
            nonnullable=PHASE3_ATTRIBUTION_COLUMNS,
        ),
        PHASE4A_RATING_STATE_DATASET: DatasetSchema(
            dataset=PHASE4A_RATING_STATE_DATASET,
            schema_version=PHASE4A_RATING_STATE_SCHEMA,
            required=PHASE4A_RATING_STATE_COLUMNS,
            keys=("candidate", "season", "game_id", "team", "unit_role"),
            integer_columns=(
                "season",
                "week",
                "game_id",
                "annual_decay_steps",
                "completed_games",
            ),
            boolean_columns=("fallback_used",),
            timestamp_columns=("kickoff_utc",),
            nonnullable=(
                "candidate",
                "season",
                "week",
                "game_id",
                "kickoff_utc",
                "team",
                "unit_role",
                "prior_source",
                "annual_decay_steps",
                "standardization_center",
                "standardization_scale",
                "effective_exposure",
                "completed_games",
                "prior_mean",
                "prior_variance",
                "prior_precision",
                "observed_precision",
                "posterior_mean",
                "posterior_variance",
                "posterior_sd",
                "movement",
                "fallback_used",
                "parent_identity_sha",
                "code_sha",
                "config_sha",
            ),
            allowed_values={
                "unit_role": ("offense", "defense"),
                "prior_source": ("neutral", "fixed_rho"),
            },
        ),
        PHASE4A_TEAM_STATE_DATASET: DatasetSchema(
            dataset=PHASE4A_TEAM_STATE_DATASET,
            schema_version=PHASE4A_TEAM_STATE_SCHEMA,
            required=PHASE4A_TEAM_STATE_COLUMNS,
            keys=("candidate", "season", "game_id", "team"),
            integer_columns=("season", "week", "game_id"),
            boolean_columns=("offense_fallback", "defense_fallback"),
            timestamp_columns=("kickoff_utc",),
            nonnullable=PHASE4A_TEAM_STATE_COLUMNS,
        ),
        PHASE4A_PREDICTION_DATASET: DatasetSchema(
            dataset=PHASE4A_PREDICTION_DATASET,
            schema_version=PHASE4A_PREDICTION_SCHEMA,
            required=PHASE4A_PREDICTION_COLUMNS,
            keys=("candidate", "season", "game_id", "target"),
            integer_columns=("season", "week", "game_id", "fallback_count"),
            boolean_columns=("feature_fallback",),
            timestamp_columns=("kickoff_utc",),
            nonnullable=PHASE4A_PREDICTION_COLUMNS,
            allowed_values={"target": ("margin", "total")},
        ),
        PHASE4A_ATTRIBUTION_DATASET: DatasetSchema(
            dataset=PHASE4A_ATTRIBUTION_DATASET,
            schema_version=PHASE4A_ATTRIBUTION_SCHEMA,
            required=PHASE4A_ATTRIBUTION_COLUMNS,
            keys=("candidate",),
            integer_columns=("mechanism_count", "validation_rows", "validation_games"),
            boolean_columns=(
                "bootstrap_excludes_zero",
                "coverage_equal",
                "seasonal_gate_passed",
                "primary_gate_passed",
                "selected",
            ),
            nonnullable=PHASE4A_ATTRIBUTION_COLUMNS,
        ),
        PHASE4B_PREDICTION_DATASET: DatasetSchema(
            dataset=PHASE4B_PREDICTION_DATASET,
            schema_version=PHASE4B_PREDICTION_SCHEMA,
            required=PHASE4B_PREDICTION_COLUMNS,
            keys=("family", "target", "season", "game_id"),
            integer_columns=("season", "week", "game_id", "fallback_count"),
            boolean_columns=("feature_fallback",),
            timestamp_columns=("kickoff_utc",),
            nonnullable=PHASE4B_PREDICTION_COLUMNS,
            allowed_values={"target": ("margin", "total")},
        ),
        PHASE4B_ATTRIBUTION_DATASET: DatasetSchema(
            dataset=PHASE4B_ATTRIBUTION_DATASET,
            schema_version=PHASE4B_ATTRIBUTION_SCHEMA,
            required=PHASE4B_ATTRIBUTION_COLUMNS,
            keys=("target", "family"),
            integer_columns=("feature_count", "validation_rows", "validation_games"),
            boolean_columns=(
                "bootstrap_excludes_zero",
                "coverage_equal",
                "seasonal_gate_passed",
                "primary_gate_passed",
                "selected",
            ),
            nonnullable=PHASE4B_ATTRIBUTION_COLUMNS,
            allowed_values={"target": ("margin", "total")},
        ),
        PHASE4B_COVERAGE_DATASET: DatasetSchema(
            dataset=PHASE4B_COVERAGE_DATASET,
            schema_version=PHASE4B_COVERAGE_SCHEMA,
            required=PHASE4B_COVERAGE_COLUMNS,
            keys=("family", "target", "season"),
            integer_columns=("total_rows", "complete_rows", "imputed_rows"),
            nonnullable=PHASE4B_COVERAGE_COLUMNS,
            allowed_values={"target": ("margin", "total")},
        ),
        "rating_score_models": DatasetSchema(
            dataset="rating_score_models",
            schema_version="rating_score_models_v3",
            required=(
                "family",
                "training_seasons",
                "feature_names",
                "coefficients",
                "residual_covariance",
                "dispersion",
                "optimizer_success",
                "model_stage",
                "fold_id",
            ),
            keys=("family", "model_stage", "fold_id"),
            boolean_columns=("optimizer_success",),
            nonnullable=(
                "family",
                "training_seasons",
                "feature_names",
                "coefficients",
                "optimizer_success",
                "model_stage",
                "fold_id",
            ),
        ),
        "rating_score_predictions": DatasetSchema(
            dataset="rating_score_predictions",
            schema_version="rating_score_predictions_v3",
            required=_SCORE_PREDICTION_COLUMNS,
            keys=(
                "season",
                "game_id",
                "target",
                "fold_id",
                "score_model_family",
            ),
            integer_columns=(
                "season",
                "week",
                "game_id",
                "home_completed_games",
                "away_completed_games",
            ),
            timestamp_columns=("kickoff_utc",),
            nonnullable=_SCORE_PREDICTION_NONNULLABLE,
        ),
        "rating_shadow_predictions": DatasetSchema(
            dataset="rating_shadow_predictions",
            schema_version="rating_shadow_predictions_v1",
            required=_SCORE_PREDICTION_COLUMNS,
            keys=(
                "season",
                "game_id",
                "target",
                "fold_id",
                "score_model_family",
            ),
            integer_columns=(
                "season",
                "week",
                "game_id",
                "home_completed_games",
                "away_completed_games",
            ),
            timestamp_columns=("kickoff_utc",),
            nonnullable=_SCORE_PREDICTION_NONNULLABLE,
        ),
        "rating_shadow_evidence": DatasetSchema(
            dataset="rating_shadow_evidence",
            schema_version="rating_shadow_evidence_v1",
            required=_SCORE_PREDICTION_COLUMNS
            + (
                "v4_prediction",
                "source_kind",
                "rehearsal_only",
                "freeze_manifest_sha256",
                "scored_at",
                "candidate_absolute_error",
                "v4_absolute_error",
            ),
            keys=(
                "season",
                "game_id",
                "target",
                "fold_id",
                "score_model_family",
                "source_kind",
            ),
            integer_columns=(
                "season",
                "week",
                "game_id",
                "home_completed_games",
                "away_completed_games",
            ),
            boolean_columns=("rehearsal_only",),
            timestamp_columns=("kickoff_utc", "scored_at"),
            nonnullable=_SCORE_PREDICTION_NONNULLABLE
            + (
                "v4_prediction",
                "source_kind",
                "freeze_manifest_sha256",
                "scored_at",
            ),
        ),
        "rating_v4_historical_predictions": DatasetSchema(
            dataset="rating_v4_historical_predictions",
            schema_version=V4_BENCHMARK_SCHEMA_VERSION,
            required=BENCHMARK_COLUMNS,
            keys=BENCHMARK_KEYS,
            integer_columns=("season", "game_id"),
            nonnullable=(
                "season",
                "game_id",
                "target",
                "regime",
                "actual",
                "v4_prediction",
                "source_kind",
                "benchmark_schema_version",
                "benchmark_design_id",
            ),
        ),
    }
)

_RATING_SCHEMAS: dict[str, dict[str, DatasetSchema]] = {
    dataset: {
        base.schema_version: base,
        **{
            version: replace(base, schema_version=version)
            for version in _RATING_SCHEMA_EXTRA_VERSIONS.get(dataset, ())
        },
    }
    for dataset, base in _RATING_SCHEMA_BASES.items()
}


# ---------------------------------------------------------------------------
# Gold measurement datasets (Window 2 Step 5B). Lists and maps are stored as canonical JSON
# text (the frame validator rejects nested values), nullable numbers are checked by the
# semantic validators in ``cks_picks_cfb.metrics.contracts``.
# ---------------------------------------------------------------------------

_GOLD_TIMING = RECONSTRUCTED_OR_LIVE_TIMING
_PERIOD_CLASSES = ("regulation", "overtime", "unknown")
_UNIT_CATEGORIES = ("offense", "non_offense", "unknown")

_GOLD_METRIC_SCHEMAS: dict[str, DatasetSchema] = {
    "team_game_metrics": DatasetSchema(
        dataset="team_game_metrics",
        schema_version="team_game_metrics_v1",
        required=(
            "season",
            "week",
            "game_id",
            "team",
            "opponent",
            "season_type",
            "role",
            "side",
            "opponent_fbs",
            "kickoff_utc",
            "metric",
            "definition_version",
            "population_id",
            "numerator",
            "denominator",
            "value",
            "eligible_count",
            "observed_count",
            "coverage_unit",
            "coverage_status",
            "missing_reason",
            "quality_flags",
            "timing_class",
            "source_versions",
        ),
        keys=("season", "game_id", "team", "role", "metric"),
        integer_columns=("season", "week", "game_id"),
        boolean_columns=("opponent_fbs",),
        timestamp_columns=("kickoff_utc",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "team",
            "opponent",
            "season_type",
            "role",
            "side",
            "opponent_fbs",
            "kickoff_utc",
            "metric",
            "definition_version",
            "population_id",
            "coverage_unit",
            "coverage_status",
            "quality_flags",
            "timing_class",
            "source_versions",
        ),
        allowed_values={
            "role": ("offense", "defense"),
            "side": ("home", "away"),
            "coverage_unit": ("plays", "possessions", "drives", "events", "games"),
            "coverage_status": ("observed", "missing"),
            "timing_class": _GOLD_TIMING,
        },
    ),
    "team_game_epa": DatasetSchema(
        dataset="team_game_epa",
        schema_version="team_game_epa_v1",
        required=(
            "season",
            "game_id",
            "week",
            "team",
            "opponent",
            "role",
            "metric",
            "numerator",
            "denominator",
            "value",
            "eligible_plays",
            "valued_plays",
            "retained_plays",
            "complete_possessions",
            "incomplete_possessions",
            "zero_eligible_possessions",
        ),
        keys=("season", "game_id", "team", "role", "metric"),
        integer_columns=(
            "season",
            "game_id",
            "week",
            "eligible_plays",
            "valued_plays",
            "retained_plays",
            "complete_possessions",
            "incomplete_possessions",
            "zero_eligible_possessions",
        ),
        nonnullable=(
            "season",
            "game_id",
            "week",
            "team",
            "opponent",
            "role",
            "metric",
            "numerator",
            "denominator",
            "eligible_plays",
            "valued_plays",
            "retained_plays",
            "complete_possessions",
            "incomplete_possessions",
            "zero_eligible_possessions",
        ),
        allowed_values={"role": ("offense", "defense")},
    ),
    "season_level_features": DatasetSchema(
        dataset="season_level_features",
        schema_version="season_level_features_v1",
        required=(
            "season",
            "team",
            "role",
            "metric",
            "population",
            "games",
            "games_missing",
            "numerator",
            "denominator",
            "value",
            "coverage_status",
            "missing_reason",
            "as_of_week",
        ),
        keys=("season", "team", "role", "metric", "population"),
        integer_columns=("season", "games", "games_missing", "as_of_week"),
        nonnullable=(
            "season",
            "team",
            "role",
            "metric",
            "population",
            "games",
            "games_missing",
            "coverage_status",
            "as_of_week",
        ),
        allowed_values={
            "population": ("website", "v5"),
            "role": ("offense", "defense"),
            "coverage_status": ("observed", "missing"),
        },
    ),
    "football_possessions": DatasetSchema(
        dataset="football_possessions",
        schema_version="football_possessions_v1",
        required=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "possession_id",
            "offense",
            "defense",
            "period_class",
            "eligible_play_count",
            "ineligible_play_count",
            "mixed_eligibility",
            "possession_eligible",
            "scoring_opportunity",
            "start_yards_to_goal",
            "source_play_ids",
            "quality_reason",
            "timing_class",
            "source_versions",
        ),
        keys=("season", "game_id", "drive_number", "offense"),
        integer_columns=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "eligible_play_count",
            "ineligible_play_count",
        ),
        boolean_columns=(
            "mixed_eligibility",
            "possession_eligible",
            "scoring_opportunity",
        ),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "drive_number",
            "possession_id",
            "offense",
            "period_class",
            "eligible_play_count",
            "ineligible_play_count",
            "mixed_eligibility",
            "possession_eligible",
            "source_play_ids",
            "timing_class",
            "source_versions",
        ),
        allowed_values={"period_class": _PERIOD_CLASSES, "timing_class": _GOLD_TIMING},
    ),
    "football_scoring_ledger": DatasetSchema(
        dataset="football_scoring_ledger",
        schema_version="football_scoring_ledger_v1",
        required=(
            "season",
            "game_id",
            "source_event_id",
            "team",
            "drive_number",
            "quarter",
            "play_number",
            "period_class",
            "score_increment",
            "scoring_category",
            "unit_category",
            "associated_possession_id",
            "conversion_for_event_id",
            "raw_score_before",
            "raw_score_after",
            "envelope_before",
            "envelope_after",
            "certified_final",
            "quality_reason",
            "rule_version",
            "allocation_group_id",
            "admission",
            "evidence_ids",
            "timing_class",
            "source_versions",
        ),
        keys=("season", "game_id", "source_event_id", "team"),
        integer_columns=("season", "game_id", "drive_number", "quarter", "play_number"),
        nonnullable=(
            "season",
            "game_id",
            "source_event_id",
            "team",
            "drive_number",
            "quarter",
            "play_number",
            "period_class",
            "scoring_category",
            "unit_category",
            "rule_version",
            "allocation_group_id",
            "admission",
            "evidence_ids",
            "timing_class",
            "source_versions",
        ),
        allowed_values={
            "period_class": _PERIOD_CLASSES,
            "scoring_category": (
                "eligible_regulation_offense",
                "excluded_regulation_offense",
                "regulation_non_offense",
                "overtime",
                "unresolved",
            ),
            "unit_category": _UNIT_CATEGORIES,
            "admission": (
                "baseline_unchanged",
                "corroborated",
                "reverted_unverified",
                "reverted_contradicted",
            ),
            "timing_class": _GOLD_TIMING,
        },
    ),
    "scoring_attribution_evidence": DatasetSchema(
        dataset="scoring_attribution_evidence",
        schema_version="scoring_attribution_evidence_v1",
        required=(
            "evidence_id",
            "allocation_group_id",
            "season",
            "game_id",
            "team",
            "quarter",
            "points",
            "source_event_id",
            "possession_id",
            "conversion_for_event_id",
            "unit_category",
            "source_kind",
            "source_uri",
            "source_sha256",
            "source_locator",
            "terms_uri",
            "rights_basis",
            "verdict",
            "reason",
            "verifier_version",
            "captured_at",
        ),
        keys=("evidence_id",),
        integer_columns=("season", "game_id", "quarter", "points"),
        timestamp_columns=("captured_at",),
        nonnullable=(
            "evidence_id",
            "allocation_group_id",
            "season",
            "game_id",
            "team",
            "quarter",
            "points",
            "source_event_id",
            "unit_category",
            "source_kind",
            "source_uri",
            "source_sha256",
            "source_locator",
            "terms_uri",
            "rights_basis",
            "verdict",
            "reason",
            "verifier_version",
            "captured_at",
        ),
        allowed_values={
            "unit_category": _UNIT_CATEGORIES,
            "verdict": ("supports", "contradicts", "insufficient"),
            "source_kind": ("cfbd_drives", "official_gamebook"),
        },
    ),
}

# Provider-keyed (v2) downstream identities (contract 2026-10-09/01, Task 4). Each entry is its v1
# schema with only the identity changed; v1 entries above are never edited, so their published
# hashes and catalog entries stay valid.
_POSSESSION_V1 = _POSSESSION_SCHEMAS[POSSESSION_DATASETS["possessions"][0]]
_POSSESSION_EVENT_V1 = _POSSESSION_SCHEMAS[POSSESSION_DATASETS["scoring_events"][0]]
_POSSESSION_OBSERVATION_V1 = _POSSESSION_SCHEMAS[POSSESSION_DATASETS["observations"][0]]
_GOLD_POSSESSIONS_V1 = _GOLD_METRIC_SCHEMAS["football_possessions"]
_GOLD_LEDGER_V1 = _GOLD_METRIC_SCHEMAS["football_scoring_ledger"]
_GOLD_EVIDENCE_V1 = _GOLD_METRIC_SCHEMAS["scoring_attribution_evidence"]


def _after(columns: tuple[str, ...], anchor: str, *added: str) -> tuple[str, ...]:
    at = columns.index(anchor) + 1
    return (*columns[:at], *added, *columns[at:])


_PLAY_IDENTITY_DOWNSTREAM_SCHEMAS: dict[tuple[str, str], DatasetSchema] = {
    (
        POSSESSION_DATASETS_V2["possessions"][0],
        POSSESSION_DATASETS_V2["possessions"][1],
    ): (
        replace(
            _POSSESSION_V1,
            schema_version=POSSESSION_DATASETS_V2["possessions"][1],
            required=POSSESSION_COLUMNS_V2,
            keys=("season", "game_id", "drive_id", "offense"),
            nonnullable=_after(_POSSESSION_V1.nonnullable, "drive_number", "drive_id"),
            identifier_columns=("drive_id",),
        )
    ),
    (
        POSSESSION_DATASETS_V2["scoring_events"][0],
        POSSESSION_DATASETS_V2["scoring_events"][1],
    ): replace(
        _POSSESSION_EVENT_V1,
        schema_version=POSSESSION_DATASETS_V2["scoring_events"][1],
        required=SCORING_EVENT_COLUMNS_V2,
        nonnullable=(*_POSSESSION_EVENT_V1.nonnullable, "source_play_id", "drive_id"),
        identifier_columns=("source_play_id", "drive_id"),
    ),
    (
        POSSESSION_DATASETS_V2["observations"][0],
        POSSESSION_DATASETS_V2["observations"][1],
    ): replace(
        _POSSESSION_OBSERVATION_V1,
        schema_version=POSSESSION_DATASETS_V2["observations"][1],
    ),
    ("football_possessions", "football_possessions_v2"): replace(
        _GOLD_POSSESSIONS_V1,
        schema_version="football_possessions_v2",
        required=_after(_GOLD_POSSESSIONS_V1.required, "drive_number", "drive_id"),
        keys=("season", "game_id", "drive_id", "offense"),
        nonnullable=_after(
            _GOLD_POSSESSIONS_V1.nonnullable, "drive_number", "drive_id"
        ),
        identifier_columns=("drive_id",),
    ),
    ("football_scoring_ledger", "football_scoring_ledger_v2"): replace(
        _GOLD_LEDGER_V1,
        schema_version="football_scoring_ledger_v2",
        required=_after(
            _GOLD_LEDGER_V1.required, "source_event_id", "source_play_id", "drive_id"
        ),
        nonnullable=_after(
            _GOLD_LEDGER_V1.nonnullable, "source_event_id", "source_play_id", "drive_id"
        ),
        identifier_columns=("source_play_id", "drive_id"),
    ),
    ("scoring_attribution_evidence", "scoring_attribution_evidence_v2"): replace(
        _GOLD_EVIDENCE_V1, schema_version="scoring_attribution_evidence_v2"
    ),
}

# ---------------------------------------------------------------------------
# Stage 6B reconstruction datasets (Window 2 6B, contract 2026-10-05/01)
# ---------------------------------------------------------------------------
_RECONSTRUCTION_SCHEMAS: dict[str, DatasetSchema] = {
    "reconstruction_offsets_2026": DatasetSchema(
        dataset="reconstruction_offsets_2026",
        schema_version="reconstruction_offsets_2026_v1",
        required=(
            "season",
            "week",
            "game_id",
            "offset_home",
            "offset_away",
            "offset_margin",
            "offset_total",
            "league_mean",
            "zero_offset_bootstrap",
            "home_usable_games",
            "away_usable_games",
        ),
        keys=("season", "week", "game_id"),
        integer_columns=(
            "season",
            "week",
            "game_id",
            "home_usable_games",
            "away_usable_games",
        ),
        boolean_columns=("zero_offset_bootstrap",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "offset_home",
            "offset_away",
            "offset_margin",
            "offset_total",
            "league_mean",
            "zero_offset_bootstrap",
            "home_usable_games",
            "away_usable_games",
        ),
    ),
    "reconstruction_application_frames": DatasetSchema(
        dataset="reconstruction_application_frames",
        schema_version="reconstruction_application_frames_v1",
        required=(
            "season",
            "week",
            "game_id",
            "home_offense",
            "home_defense",
            "away_offense",
            "away_defense",
            "home_host",
            "venue_unknown",
            "offset_margin",
            "offset_total",
            "completed_game_stage",
        ),
        keys=("season", "week", "game_id"),
        integer_columns=("season", "week", "game_id", "completed_game_stage"),
        boolean_columns=("venue_unknown",),
        nonnullable=(
            "season",
            "week",
            "game_id",
            "home_offense",
            "home_defense",
            "away_offense",
            "away_defense",
            "home_host",
            "venue_unknown",
            "offset_margin",
            "offset_total",
            "completed_game_stage",
        ),
    ),
    "reconstruction_predictions": DatasetSchema(
        dataset="reconstruction_predictions",
        schema_version="reconstruction_predictions_v1",
        required=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "mean",
            "variance",
            "interval_lower_95",
            "interval_upper_95",
            "offset",
            "completed_game_stage",
            "timing_class",
            "model_ref",
            "state_ref",
            "source_ref",
        ),
        keys=("run_id", "season", "week", "game_id", "target"),
        integer_columns=("season", "week", "game_id", "completed_game_stage"),
        nonnullable=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "mean",
            "variance",
            "interval_lower_95",
            "interval_upper_95",
            "offset",
            "completed_game_stage",
            "timing_class",
            "model_ref",
            "state_ref",
            "source_ref",
        ),
        allowed_values={
            "target": ("margin", "total"),
            "timing_class": ("live", "replay", "retrospective_reconstruction"),
        },
    ),
    "reconstruction_market_selections": DatasetSchema(
        dataset="reconstruction_market_selections",
        schema_version="reconstruction_market_selections_v1",
        required=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "snapshot_id",
            "quote_id",
            "side",
            "point",
            "price",
            "edge",
            "policy_version",
        ),
        keys=("run_id", "season", "week", "game_id", "target"),
        integer_columns=("season", "week", "game_id"),
        nonnullable=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "snapshot_id",
            "quote_id",
            "side",
            "point",
            "price",
            "edge",
            "policy_version",
        ),
        allowed_values={
            "target": ("spread", "total"),
            "side": ("home", "away", "over", "under"),
        },
    ),
    "reconstruction_grades": DatasetSchema(
        dataset="reconstruction_grades",
        schema_version="reconstruction_grades_v1",
        required=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "market_snapshot_id",
            "market_quote_id",
            "side",
            "result",
            "profit_units",
            "grading_version",
            "evidence_class",
            "finals_ref",
        ),
        keys=("run_id", "season", "week", "game_id", "target"),
        integer_columns=("season", "week", "game_id"),
        nonnullable=(
            "run_id",
            "season",
            "week",
            "game_id",
            "target",
            "market_snapshot_id",
            "market_quote_id",
            "side",
            "result",
            "profit_units",
            "grading_version",
            "evidence_class",
            "finals_ref",
        ),
        allowed_values={
            "target": ("spread", "total"),
            "side": ("home", "away", "over", "under"),
            "result": ("win", "loss", "push"),
            "evidence_class": ("retrospective_reconstruction",),
        },
    ),
}


def schema_for(dataset: str, schema_version: str) -> DatasetSchema:
    """Return the executable contract for every active immutable dataset."""
    downstream = _PLAY_IDENTITY_DOWNSTREAM_SCHEMAS.get((dataset, schema_version))
    if downstream is not None:
        return downstream
    if dataset in _RECONSTRUCTION_SCHEMAS:
        schema = _RECONSTRUCTION_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, "
                f"got {schema_version}"
            )
        return schema
    if dataset in _DERIVED_SILVER_SCHEMAS:
        revision = _DERIVED_SILVER_SCHEMA_REVISIONS.get((dataset, schema_version))
        if revision is not None:
            return revision
        schema = _DERIVED_SILVER_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            known = [schema.schema_version] + sorted(
                v for d, v in _DERIVED_SILVER_SCHEMA_REVISIONS if d == dataset
            )
            raise DatasetSchemaError(
                f"{dataset} must use schema version {' or '.join(known)}, "
                f"got {schema_version}"
            )
        return schema
    if dataset in _PHASE2E_SCHEMAS:
        schema = _PHASE2E_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, "
                f"got {schema_version}"
            )
        return schema
    if dataset in _REPAIR_V2_SCHEMAS:
        schema = _REPAIR_V2_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, "
                f"got {schema_version}"
            )
        return schema
    if dataset in _PHASE3_V2_SCHEMAS:
        schema = _PHASE3_V2_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, "
                f"got {schema_version}"
            )
        return schema
    if dataset in _GOLD_METRIC_SCHEMAS:
        schema = _GOLD_METRIC_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, got {schema_version}"
            )
        return schema
    if dataset in _POSSESSION_SCHEMAS:
        schema = _POSSESSION_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, got {schema_version}"
            )
        return schema
    if dataset in _POSSESSION_RATING_SCHEMAS:
        schema = _POSSESSION_RATING_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, got {schema_version}"
            )
        return schema
    if dataset in _FORECAST_SCHEMAS:
        schema = _FORECAST_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, got {schema_version}"
            )
        return schema
    if dataset in _SHADOW_SCHEMAS:
        schema = _SHADOW_SCHEMAS[dataset]
        if schema_version != schema.schema_version:
            raise DatasetSchemaError(
                f"{dataset} must use schema version {schema.schema_version}, got {schema_version}"
            )
        return schema
    if dataset in _SILVER_REQUIRED:
        required = _SILVER_REQUIRED[dataset]
        integer = tuple(
            c
            for c in required
            if c
            in {
                "season",
                "week",
                "provider_week",
                "canonical_week",
                "game_id",
                "play_id",
                "team_id",
                "venue_id",
            }
        )
        boolean = tuple(
            c
            for c in required
            if c
            in {
                "completed",
                "exact_replay_eligible",
                "grading_eligible",
                "lean_eligible",
                "classification_unresolved",
            }
        )
        timestamps = tuple(
            c
            for c in required
            if c.endswith("_at")
            or c
            in {"kickoff_utc", "as_of", "observed_at", "captured_at", "approved_at"}
        )
        if dataset == "legacy_market_references":
            allowed = {"timestamp_status": ("missing_authentic_timestamp",)}
        elif dataset == "fbs_involved_games":
            allowed = {
                "population": ("fbs_fbs", "fbs_fcs", "unresolved"),
                "season_type": ("regular", "postseason"),
            }
        else:
            allowed = {}
        return DatasetSchema(
            dataset,
            schema_version,
            required,
            _SILVER_KEYS[dataset],
            integer,
            boolean,
            timestamps,
            _SILVER_KEYS[dataset],
            allowed,
        )
    if dataset in _GOLD_REQUIRED:
        required = _GOLD_REQUIRED[dataset]
        return DatasetSchema(
            dataset,
            schema_version,
            required,
            required,
            ("season",)
            if dataset == "v4_preseason_team_features"
            else ("season", "game_id"),
            (),
            (),
            required,
            {},
            True,
        )
    if dataset in _RATING_SCHEMAS:
        versions = _RATING_SCHEMAS[dataset]
        schema = versions.get(schema_version)
        if schema is None:
            raise DatasetSchemaError(
                f"{dataset} has no registered schema version {schema_version}; "
                f"known versions: {sorted(versions)}"
            )
        return schema
    raise DatasetSchemaError(
        f"No executable schema registered for {dataset}/{schema_version}"
    )


def validate_frame(frame: pd.DataFrame, schema: DatasetSchema) -> dict[str, Any]:
    """Validate named fields and reject non-scalar data before immutable writes."""
    missing = sorted(set(schema.required) - set(frame.columns))
    if missing:
        raise DatasetSchemaError(f"{schema.dataset} missing columns: {missing}")
    null_columns = [
        column for column in schema.nonnullable if frame[column].isna().any()
    ]
    if null_columns:
        raise DatasetSchemaError(
            f"{schema.dataset} has null required values: {null_columns}"
        )
    duplicate_count = int(frame.duplicated(list(schema.keys)).sum())
    if duplicate_count:
        raise DatasetSchemaError(
            f"{schema.dataset} has {duplicate_count} duplicate keys"
        )
    for column in schema.integer_columns:
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any() or not (values.dropna() % 1 == 0).all():
            raise DatasetSchemaError(f"{schema.dataset}.{column} must be integral")
    for column in schema.identifier_columns:
        bad = [
            value
            for value in frame[column].dropna()
            if not (isinstance(value, str) and _IDENTIFIER_TEXT.fullmatch(value))
        ]
        if bad:
            raise DatasetSchemaError(
                f"{schema.dataset}.{column} must be exact integer strings, "
                f"got {bad[0]!r}"
            )
    for column in schema.boolean_columns:
        if not pd.api.types.is_bool_dtype(frame[column]):
            values = set(frame[column].dropna().tolist())
            if not values.issubset({True, False}):
                raise DatasetSchemaError(f"{schema.dataset}.{column} must be boolean")
    for column in schema.timestamp_columns:
        if pd.to_datetime(frame[column], utc=True, errors="coerce").isna().any():
            raise DatasetSchemaError(
                f"{schema.dataset}.{column} must be timestamp-like"
            )
    for column, allowed in (schema.allowed_values or {}).items():
        if not set(frame[column].dropna().astype(str)).issubset(set(map(str, allowed))):
            raise DatasetSchemaError(
                f"{schema.dataset}.{column} has unsupported values"
            )
    for column in frame.columns:
        if frame[column].map(lambda value: isinstance(value, (dict, list, set))).any():
            raise DatasetSchemaError(
                f"{schema.dataset}.{column} contains nested values"
            )
    if schema.dynamic_features:
        metadata = set(schema.required) | {
            "week",
            "kickoff_utc",
            "start_date",
            "home_team",
            "away_team",
            "team",
            "opponent",
            "side",
            "regime",
            "team_regime",
            "as_of",
            "prediction_regime",
            "feature_as_of",
            "feature_provenance",
            "home_line_scores",
            "away_line_scores",
            "v4_feature_track",
            "v4_reference_sha",
        }
        dynamic = [column for column in frame.columns if column not in metadata]
        nonnumeric = [
            column
            for column in dynamic
            if not (
                pd.api.types.is_numeric_dtype(frame[column])
                or pd.api.types.is_bool_dtype(frame[column])
                or pd.api.types.is_datetime64_any_dtype(frame[column])
            )
        ]
        if nonnumeric:
            raise DatasetSchemaError(
                f"{schema.dataset} has non-feature dynamic columns: {nonnumeric}"
            )
    return {
        "schema_valid": True,
        "schema_sha": schema.sha256,
        "schema_version": schema.schema_version,
    }
