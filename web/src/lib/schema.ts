import { sql } from "drizzle-orm";
import {
  pgTable,
  bigint,
  integer,
  text,
  doublePrecision,
  boolean,
  timestamp,
  pgEnum,
  index,
  check,
  jsonb,
  primaryKey,
  numeric,
  unique,
  uniqueIndex,
} from "drizzle-orm/pg-core";

// Enums ---------------------------------------------------------------------

export const leanSide = pgEnum("lean_side", ["home", "away"]);
export const totalSide = pgEnum("total_side", ["over", "under"]);
export const betResult = pgEnum("bet_result", ["win", "loss", "push"]);

// Tables --------------------------------------------------------------------

/**
 * One row per game with model prediction + market line.
 *
 * Semantics (matches Python pipeline output):
 *   predicted_spread       -> predicted HOME margin (+home wins, -home loses)
 *   home_team_spread_line  -> market line on home team (+home dog, -home favorite)
 *   spread_lean            -> 'home' if predicted_spread > -home_team_spread_line else 'away'
 *   predicted_total        -> model predicted total points
 *   total_lean             -> 'over' if predicted_total > total_line else 'under'
 */
export const games = pgTable(
  "games",
  {
    gameId: bigint("game_id", { mode: "number" }).primaryKey(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    startDate: timestamp("start_date", { withTimezone: true }).notNull(),

    homeTeam: text("home_team").notNull(),
    awayTeam: text("away_team").notNull(),

    // Market lines (nullable)
    homeTeamSpreadLine: doublePrecision("home_team_spread_line"),
    totalLine: doublePrecision("total_line"),

    // Model predictions
    predictedSpread: doublePrecision("predicted_spread"),
    predictedTotal: doublePrecision("predicted_total"),
    predictedSpreadStdDev: doublePrecision("predicted_spread_std_dev"),
    predictedTotalStdDev: doublePrecision("predicted_total_std_dev"),

    // Derived leans + edges
    spreadLean: leanSide("spread_lean"),
    totalLean: totalSide("total_lean"),
    edgeSpread: doublePrecision("edge_spread"),
    edgeTotal: doublePrecision("edge_total"),
    highConfidence: boolean("high_confidence").notNull().default(false),

    // Provenance
    sourceConfig: text("source_config"),
    systemName: text("system_name"),
    modelId: text("model_id"),

    insertedAt: timestamp("inserted_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    index("idx_games_season_week").on(table.season, table.week),
    index("idx_games_start_date").on(table.startDate),
  ],
);

export type Game = typeof games.$inferSelect;
export type NewGame = typeof games.$inferInsert;

// ---------------------------------------------------------------------------

export const predictionRuns = pgTable(
  "prediction_runs",
  {
    runId: text("run_id").primaryKey(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    state: text("state").notNull(),
    expectedGames: integer("expected_games").notNull(),
    predictedGames: integer("predicted_games").notNull(),
    linedGames: integer("lined_games").notNull(),
    dataAsOf: timestamp("data_as_of", { withTimezone: true }).notNull(),
    sourceConfig: text("source_config"),
    systemName: text("system_name"),
    modelId: text("model_id"),
    codeSha: text("code_sha"),
    configSha: text("config_sha"),
    modelBundleSha256: text("model_bundle_sha256"),
    ratingManifestSha256: text("rating_manifest_sha256"),
    artifactUri: text("artifact_uri").notNull(),
    artifactSha256: text("artifact_sha256").notNull(),
    inputDatasetRefs: jsonb("input_dataset_refs").notNull().default([]),
    validation: jsonb("validation").notNull().default({}),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    publishedAt: timestamp("published_at", { withTimezone: true }),
    frozenAt: timestamp("frozen_at", { withTimezone: true }),
    scoredAt: timestamp("scored_at", { withTimezone: true }),
    evidenceClass: text("evidence_class").notNull().default("legacy"),
  },
  (table) => [
    index("idx_prediction_runs_week_state").on(
      table.season,
      table.week,
      table.state,
      table.createdAt,
    ),
    check(
      "prediction_runs_state_check",
      sql`${table.state} IN ('preview', 'published', 'frozen', 'scored')`,
    ),
    check(
      "chk_prediction_runs_rating_manifest_required",
      sql`${table.modelId} IS NULL OR ${table.modelId} NOT LIKE 'v5-%' OR ${table.ratingManifestSha256} IS NOT NULL`,
    ),
  ],
);

export type PredictionRun = typeof predictionRuns.$inferSelect;

export const siteWeekSelections = pgTable(
  "site_week_selections",
  {
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    selectedAt: timestamp("selected_at", { withTimezone: true }).notNull().defaultNow(),
    reason: text("reason").notNull(),
  },
  (table) => [primaryKey({ columns: [table.season, table.week] })],
);

export const siteWeekSelectionHistory = pgTable(
  "site_week_selection_history",
  {
    selectionId: bigint("selection_id", { mode: "number" }).primaryKey().generatedAlwaysAsIdentity(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    priorRunId: text("prior_run_id").references(() => predictionRuns.runId, { onDelete: "restrict" }),
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    reason: text("reason").notNull(),
    selectedAt: timestamp("selected_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("idx_site_week_selection_history_week").on(table.season, table.week, table.selectedAt)],
);

export const v5ReleasePolicy = pgTable("v5_release_policy", {
  id: integer("id").primaryKey(),
  modelId: text("model_id").notNull(),
  inferenceBundleSha256: text("inference_bundle_sha256").notNull(),
  firstLiveSeason: integer("first_live_season").notNull(),
  firstLiveWeek: integer("first_live_week").notNull(),
  decisionRef: text("decision_ref").notNull(),
  approvedAt: timestamp("approved_at", { withTimezone: true }).notNull().defaultNow(),
});

export const v5ModelBundleApprovals = pgTable(
  "v5_model_bundle_approvals",
  {
    approvalId: text("approval_id").primaryKey(),
    modelId: text("model_id").notNull(),
    inferenceBundleSha256: text("inference_bundle_sha256").notNull(),
    firstLiveSeason: integer("first_live_season").notNull(),
    firstLiveWeek: integer("first_live_week").notNull(),
    decisionRef: text("decision_ref").notNull(),
    approvedAt: timestamp("approved_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [unique("uq_v5_model_bundle_approval").on(table.modelId, table.inferenceBundleSha256)],
);

export const v5IntendedUpdateReleaseAuthorizations = pgTable(
  "v5_intended_update_release_authorizations",
  {
    authorizationId: text("authorization_id").primaryKey(),
    environment: text("environment").notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    predictionRunId: text("prediction_run_id").notNull(),
    evidenceClass: text("evidence_class").notNull(),
    modelId: text("model_id").notNull(),
    inferenceBundleSha256: text("inference_bundle_sha256").notNull(),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    forecastManifestUri: text("forecast_manifest_uri").notNull(),
    forecastManifestSha256: text("forecast_manifest_sha256").notNull(),
    servingManifestUri: text("serving_manifest_uri").notNull(),
    servingManifestSha256: text("serving_manifest_sha256").notNull(),
    verifierUri: text("verifier_uri").notNull(),
    verifierSha256: text("verifier_sha256").notNull(),
    predictionArtifactUri: text("prediction_artifact_uri").notNull(),
    predictionArtifactSha256: text("prediction_artifact_sha256").notNull(),
    decisionRef: text("decision_ref").notNull(),
    approvedAt: timestamp("approved_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [unique("uq_v5_intended_update_authorization_run").on(table.environment, table.season, table.week, table.predictionRunId)],
);

export const prospectiveWeekRecords = pgTable(
  "prospective_week_records",
  {
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    freezeReceiptUri: text("freeze_receipt_uri").notNull(),
    freezeReceiptSha256: text("freeze_receipt_sha256").notNull(),
    frozenAt: timestamp("frozen_at", { withTimezone: true }).notNull(),
    firstKickoffUtc: timestamp("first_kickoff_utc", { withTimezone: true }).notNull(),
    decisionRef: text("decision_ref").notNull(),
  },
  (table) => [
    primaryKey({ columns: [table.season, table.week] }),
    unique("prospective_week_records_run_id_key").on(table.runId),
  ],
);

export const v5ServingAuthorizations = pgTable(
  "v5_serving_authorizations",
  {
    authorizationId: text("authorization_id").primaryKey(),
    environment: text("environment").notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    predictionRunId: text("prediction_run_id").notNull(),
    modelId: text("model_id").notNull(),
    inferenceBundleSha256: text("inference_bundle_sha256").notNull(),
    forecastManifestUri: text("forecast_manifest_uri").notNull(),
    forecastManifestSha256: text("forecast_manifest_sha256").notNull(),
    readinessVerifierUri: text("readiness_verifier_uri").notNull(),
    readinessVerifierSha256: text("readiness_verifier_sha256").notNull(),
    servingConfigSha256: text("serving_config_sha256").notNull(),
    predictionArtifactUri: text("prediction_artifact_uri").notNull(),
    predictionArtifactSha256: text("prediction_artifact_sha256").notNull(),
    decisionRef: text("decision_ref").notNull(),
    approvedAt: timestamp("approved_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [unique("uq_v5_serving_authorization_run").on(table.environment, table.season, table.week, table.predictionRunId)],
);

export const v5ReplayReleaseAuthorizations = pgTable(
  "v5_replay_release_authorizations",
  {
    authorizationId: text("authorization_id").primaryKey(),
    environment: text("environment").notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    predictionRunId: text("prediction_run_id").notNull(),
    modelId: text("model_id").notNull(),
    inferenceBundleSha256: text("inference_bundle_sha256").notNull(),
    replayManifestUri: text("replay_manifest_uri").notNull(),
    replayManifestSha256: text("replay_manifest_sha256").notNull(),
    verifierUri: text("verifier_uri").notNull(),
    verifierSha256: text("verifier_sha256").notNull(),
    servingConfigSha256: text("serving_config_sha256").notNull(),
    predictionArtifactUri: text("prediction_artifact_uri").notNull(),
    predictionArtifactSha256: text("prediction_artifact_sha256").notNull(),
    decisionRef: text("decision_ref").notNull(),
    approvedAt: timestamp("approved_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [unique("uq_v5_replay_release_authorization_run").on(table.environment, table.season, table.week, table.predictionRunId)],
);

export const v5RatingSnapshots = pgTable(
  "v5_rating_snapshots",
  {
    snapshotId: text("snapshot_id").primaryKey(),
    sourceRunId: text("source_run_id").notNull(),
    sourceManifestSha256: text("source_manifest_sha256").notNull(),
    team: text("team").notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }),
    snapshotClass: text("snapshot_class").notNull(),
    cutoffUtc: timestamp("cutoff_utc", { withTimezone: true }).notNull(),
    offenseRating: doublePrecision("offense_rating").notNull(),
    offenseVariance: doublePrecision("offense_variance").notNull(),
    defenseRating: doublePrecision("defense_rating").notNull(),
    defenseVariance: doublePrecision("defense_variance").notNull(),
    overallRating: doublePrecision("overall_rating").notNull(),
    overallVariance: doublePrecision("overall_variance").notNull(),
    fallbackReason: text("fallback_reason"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    index("idx_v5_rating_snapshots_team").on(table.season, table.team, table.cutoffUtc),
    index("idx_v5_rating_snapshots_current").on(table.season, table.cutoffUtc),
  ],
);

export const predictions = pgTable(
  "predictions",
  {
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    gameId: bigint("game_id", { mode: "number" }).notNull().references(() => games.gameId, { onDelete: "restrict" }),
    homeTeamSpreadLine: doublePrecision("home_team_spread_line"),
    totalLine: doublePrecision("total_line"),
    predictedSpread: doublePrecision("predicted_spread"),
    predictedTotal: doublePrecision("predicted_total"),
    predictedSpreadStdDev: doublePrecision("predicted_spread_std_dev"),
    predictedTotalStdDev: doublePrecision("predicted_total_std_dev"),
    spreadLean: leanSide("spread_lean"),
    totalLean: totalSide("total_lean"),
    edgeSpread: doublePrecision("edge_spread"),
    edgeTotal: doublePrecision("edge_total"),
    highConfidence: boolean("high_confidence").notNull().default(false),
    highConfidenceEligible: boolean("high_confidence_eligible").notNull().default(false),
    homeCompletedGames: integer("home_completed_games").notNull().default(0),
    awayCompletedGames: integer("away_completed_games").notNull().default(0),
    regime: text("regime").notNull(),
    spreadModelVersion: text("spread_model_version"),
    totalModelVersion: text("total_model_version"),
    marketSnapshotId: text("market_snapshot_id"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.runId, table.gameId] }),
    index("idx_predictions_game_id").on(table.gameId),
  ],
);

export type Prediction = typeof predictions.$inferSelect;

export const marketQuotes = pgTable(
  "market_quotes",
  {
    quoteId: text("quote_id").primaryKey(),
    gameId: bigint("game_id", { mode: "number" }).notNull().references(() => games.gameId, { onDelete: "restrict" }),
    provider: text("provider").notNull(),
    capturedAt: timestamp("captured_at", { withTimezone: true }).notNull(),
    spread: doublePrecision("spread"),
    total: doublePrecision("total"),
    sourceCaptureId: text("source_capture_id"),
    homeSpreadPrice: doublePrecision("home_spread_price"),
    awaySpreadPrice: doublePrecision("away_spread_price"),
    overPrice: doublePrecision("over_price"),
    underPrice: doublePrecision("under_price"),
    quoteUpdatedAt: timestamp("quote_updated_at", { withTimezone: true }),
    sourceEventId: text("source_event_id"),
  },
  (table) => [index("idx_market_quotes_game_capture").on(table.gameId, table.capturedAt)],
);

export const marketSnapshots = pgTable(
  "market_snapshots",
  {
    snapshotId: text("snapshot_id").primaryKey(),
    gameId: bigint("game_id", { mode: "number" }).notNull().references(() => games.gameId, { onDelete: "restrict" }),
    capturedAt: timestamp("captured_at", { withTimezone: true }).notNull(),
    spread: doublePrecision("spread"),
    total: doublePrecision("total"),
    spreadRule: text("spread_rule"),
    totalRule: text("total_rule"),
    spreadProviderCount: integer("spread_provider_count").notNull().default(0),
    totalProviderCount: integer("total_provider_count").notNull().default(0),
    sourceQuoteIds: jsonb("source_quote_ids").notNull().default([]),
    policyVersion: text("policy_version").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("idx_market_snapshots_game_capture").on(table.gameId, table.capturedAt)],
);

export const marketSnapshotQuotes = pgTable(
  "market_snapshot_quotes",
  {
    snapshotId: text("snapshot_id").notNull().references(() => marketSnapshots.snapshotId, { onDelete: "restrict" }),
    quoteId: text("quote_id").notNull().references(() => marketQuotes.quoteId, { onDelete: "restrict" }),
    target: text("target").notNull(),
  },
  (table) => [primaryKey({ columns: [table.snapshotId, table.quoteId, table.target] })],
);

export const predictionGrades = pgTable(
  "prediction_grades",
  {
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    gameId: bigint("game_id", { mode: "number" }).notNull().references(() => games.gameId, { onDelete: "restrict" }),
    target: text("target").notNull(),
    marketSnapshotId: text("market_snapshot_id").references(() => marketSnapshots.snapshotId, { onDelete: "restrict" }),
    marketQuoteId: text("market_quote_id").references(() => marketQuotes.quoteId, { onDelete: "restrict" }),
    side: text("side").notNull(),
    result: betResult("result").notNull(),
    profitUnits: numeric("profit_units", { precision: 10, scale: 4 }).notNull(),
    gradingVersion: text("grading_version").notNull(),
    gradedAt: timestamp("graded_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [primaryKey({ columns: [table.runId, table.gameId, table.target] })],
);

// ---------------------------------------------------------------------------

export const gameResults = pgTable(
  "game_results",
  {
    gameId: bigint("game_id", { mode: "number" }).primaryKey().references(() => games.gameId, { onDelete: "cascade" }),
    homePoints: integer("home_points"),
    awayPoints: integer("away_points"),
    spreadResult: betResult("spread_result"),
    totalResult: betResult("total_result"),
    completionState: text("completion_state").notNull().default("completed"),
    sourceDatasetVersionId: text("source_dataset_version_id"),
    scoredAt: timestamp("scored_at", { withTimezone: true }).notNull().defaultNow(),
  },
);

export type GameResult = typeof gameResults.$inferSelect;

// ---------------------------------------------------------------------------

export const systemStats = pgTable("system_stats", {
  season: integer("season").primaryKey(),
  asOfWeek: integer("as_of_week").notNull(),
  spreadWins: integer("spread_wins").notNull().default(0),
  spreadLosses: integer("spread_losses").notNull().default(0),
  spreadPushes: integer("spread_pushes").notNull().default(0),
  totalWins: integer("total_wins").notNull().default(0),
  totalLosses: integer("total_losses").notNull().default(0),
  totalPushes: integer("total_pushes").notNull().default(0),
  spreadProfitUnits: numeric("spread_profit_units", { precision: 12, scale: 4 }).notNull().default("0"),
  totalProfitUnits: numeric("total_profit_units", { precision: 12, scale: 4 }).notNull().default("0"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export type SystemStats = typeof systemStats.$inferSelect;

// ---------------------------------------------------------------------------

export const historicalModelContext = pgTable("historical_model_context", {
  contextId: text("context_id").primaryKey(),
  modelId: text("model_id").notNull(),
  modelName: text("model_name").notNull(),
  comparisonSeason: integer("comparison_season").notNull(),
  periodScope: text("period_scope").$type<"season" | "week">().notNull(),
  comparisonWeek: integer("comparison_week"),
  calculationVersion: text("calculation_version").notNull(),
  timingClass: text("timing_class").notNull(),
  usage: text("usage").notNull(),
  spreadWins: integer("spread_wins").notNull(),
  spreadLosses: integer("spread_losses").notNull(),
  spreadPushes: integer("spread_pushes").notNull(),
  spreadComparedGames: integer("spread_compared_games").notNull(),
  totalWins: integer("total_wins").notNull(),
  totalLosses: integer("total_losses").notNull(),
  totalPushes: integer("total_pushes").notNull(),
  totalComparedGames: integer("total_compared_games").notNull(),
  sourceArtifactUri: text("source_artifact_uri").notNull(),
  sourceArtifactSha256: text("source_artifact_sha256").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export type HistoricalModelContext = typeof historicalModelContext.$inferSelect;

// ---------------------------------------------------------------------------

export const currentWeek = pgTable(
  "current_week",
  {
    id: integer("id").primaryKey(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    activeRunId: text("active_run_id").references(() => predictionRuns.runId, { onDelete: "restrict" }),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [check("current_week_singleton", sql`${table.id} = 1`)],
);

export type CurrentWeek = typeof currentWeek.$inferSelect;

// ---------------------------------------------------------------------------
// prediction_market_selections: append-only target-level best-quote lineage
// ---------------------------------------------------------------------------
// One immutable row per (run_id, game_id, target).  Records the exact quote
// used to derive the public line, edge, and grade.

export const predictionMarketSelections = pgTable(
  "prediction_market_selections",
  {
    runId: text("run_id").notNull().references(() => predictionRuns.runId, { onDelete: "restrict" }),
    gameId: bigint("game_id", { mode: "number" }).notNull().references(() => games.gameId, { onDelete: "restrict" }),
    target: text("target").notNull(),
    snapshotId: text("snapshot_id").notNull().references(() => marketSnapshots.snapshotId, { onDelete: "restrict" }),
    quoteId: text("quote_id").notNull().references(() => marketQuotes.quoteId, { onDelete: "restrict" }),
    side: text("side").notNull(),
    point: doublePrecision("point").notNull(),
    price: doublePrecision("price").notNull(),
    edge: doublePrecision("edge").notNull(),
    policyVersion: text("policy_version").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.runId, table.gameId, table.target] }),
    index("idx_pms_run_id").on(table.runId),
    index("idx_pms_game_id").on(table.gameId),
  ],
);

export type PredictionMarketSelection = typeof predictionMarketSelections.$inferSelect;

export const gameVenues = pgTable(
  "game_venues",
  {
    gameId: bigint("game_id", { mode: "number" }).primaryKey().references(() => games.gameId, { onDelete: "restrict" }),
    venueId: bigint("venue_id", { mode: "number" }),
    venueName: text("venue_name"),
    city: text("city"),
    state: text("state"),
    countryCode: text("country_code"),
    timezone: text("timezone"),
    neutralSite: boolean("neutral_site"),
    source: text("source").notNull().default("cfbd"),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [index("idx_game_venues_venue_id").on(table.venueId)],
);

export type GameVenue = typeof gameVenues.$inferSelect;

export const teamSeasonStats = pgTable(
  "team_season_stats",
  {
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    value: doublePrecision("value"),
    n: integer("n").notNull().default(0),
    games: integer("games").notNull().default(0),
    rank: integer("rank"),
    cohortSize: integer("cohort_size"),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.season, table.asOfWeek, table.team, table.role, table.metric] }),
    index("idx_team_season_stats_week").on(table.season, table.asOfWeek),
    check("team_season_stats_role_check", sql`${table.role} IN ('offense', 'defense')`),
  ],
);

export type TeamSeasonStat = typeof teamSeasonStats.$inferSelect;

export const matchupDataPublications = pgTable(
  "matchup_data_publications",
  {
    publicationId: text("publication_id").primaryKey(),
    season: integer("season").notNull(),
    lineage: text("lineage").notNull(),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    ratingManifestUri: text("rating_manifest_uri").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    measurementManifestUri: text("measurement_manifest_uri").notNull(),
    observationsRecordsSha: text("observations_records_sha").notNull(),
    asOfWeeks: integer("as_of_weeks").array().notNull(),
    ratingScale: jsonb("rating_scale").notNull().default({}),
    rowCounts: jsonb("row_counts").notNull().default({}),
    payloadSha256: text("payload_sha256").notNull(),
    codeSha: text("code_sha"),
    environment: text("environment").notNull(),
    publishedAt: timestamp("published_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    unique("matchup_data_publications_unique").on(
      table.season,
      table.lineage,
      table.ratingManifestSha256,
      table.payloadSha256,
    ),
    check("matchup_data_publications_lineage_check", sql`${table.lineage} IN ('intended_update', 'historical_replay')`),
    check("matchup_data_publications_environment_check", sql`${table.environment} IN ('preview', 'production')`),
  ],
);

export const teamGameMeasurements = pgTable(
  "team_game_measurements",
  {
    season: integer("season").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    unitRole: text("unit_role").notNull(),
    measurementId: text("measurement_id").notNull(),
    week: integer("week").notNull(),
    seasonType: text("season_type"),
    kickoffUtc: timestamp("kickoff_utc", { withTimezone: true }),
    opponent: text("opponent").notNull(),
    side: text("side"),
    numerator: doublePrecision("numerator"),
    denominator: doublePrecision("denominator"),
    rawValue: doublePrecision("raw_value"),
    usableExposure: doublePrecision("usable_exposure"),
    exposureUnit: text("exposure_unit"),
    coverageStatus: text("coverage_status").notNull(),
    missingReason: text("missing_reason"),
    qualityFlags: text("quality_flags"),
    timingClass: text("timing_class"),
    ratingUsable: boolean("rating_usable").notNull().default(false),
    opponentFbs: boolean("opponent_fbs"),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.season, table.gameId, table.team, table.unitRole, table.measurementId] }),
    index("idx_team_game_measurements_game").on(table.season, table.gameId, table.team),
    index("idx_team_game_measurements_team_week").on(table.season, table.team, table.week),
    check("team_game_measurements_unit_role_check", sql`${table.unitRole} IN ('offense', 'defense')`),
    check(
      "team_game_measurements_measurement_check",
      sql`${table.measurementId} IN ('eligible_possessions', 'offensive_possession_points', 'ppp', 'eligible_epa', 'epa_per_possession', 'eligible_scrimmage_plays', 'plays_per_possession', 'non_offense_points')`,
    ),
    check("team_game_measurements_side_check", sql`${table.side} IN ('home', 'away')`),
    check("team_game_measurements_coverage_check", sql`${table.coverageStatus} IN ('observed', 'missing')`),
  ],
);

export const teamPossessionStats = pgTable(
  "team_possession_stats",
  {
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    value: doublePrecision("value"),
    numerator: doublePrecision("numerator"),
    denominator: doublePrecision("denominator"),
    n: doublePrecision("n").notNull().default(0),
    games: integer("games").notNull().default(0),
    gamesExcluded: integer("games_excluded").notNull().default(0),
    excluded: jsonb("excluded").notNull().default([]),
    rank: integer("rank"),
    cohortSize: integer("cohort_size"),
    asOfCutoff: timestamp("as_of_cutoff", { withTimezone: true }),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.season, table.asOfWeek, table.team, table.role, table.metric] }),
    index("idx_team_possession_stats_week").on(table.season, table.asOfWeek, table.team),
    check("team_possession_stats_role_check", sql`${table.role} IN ('offense', 'defense')`),
    check(
      "team_possession_stats_metric_check",
      sql`${table.metric} IN ('ppp', 'epa_per_possession', 'epa_per_play', 'plays_per_possession', 'possessions_per_game', 'non_offense_points_per_game')`,
    ),
  ],
);

export const teamPossessionAdjusted = pgTable(
  "team_possession_adjusted",
  {
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    measurementId: text("measurement_id").notNull(),
    rawValue: doublePrecision("raw_value"),
    adjustedValue: doublePrecision("adjusted_value"),
    opponentAdjustment: doublePrecision("opponent_adjustment"),
    adjustedRank: integer("adjusted_rank"),
    cohortSize: integer("cohort_size"),
    primaryExposure: doublePrecision("primary_exposure"),
    games: integer("games").notNull().default(0),
    adjustmentMethod: text("adjustment_method").notNull(),
    asOfCutoff: timestamp("as_of_cutoff", { withTimezone: true }),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    primaryKey({ columns: [table.season, table.asOfWeek, table.team, table.role, table.measurementId] }),
    index("idx_team_possession_adjusted_week").on(table.season, table.asOfWeek, table.team),
    check("team_possession_adjusted_role_check", sql`${table.role} IN ('offense', 'defense')`),
    check("team_possession_adjusted_measurement_check", sql`${table.measurementId} IN ('ppp', 'epa_per_possession')`),
  ],
);

export const teamRatingComponents = pgTable(
  "team_rating_components",
  {
    componentId: text("component_id").primaryKey(),
    v5SnapshotId: text("v5_snapshot_id").references(() => v5RatingSnapshots.snapshotId, { onDelete: "restrict" }),
    lineage: text("lineage").notNull(),
    candidateId: text("candidate_id").notNull(),
    sourceManifestSha256: text("source_manifest_sha256").notNull(),
    snapshotClass: text("snapshot_class").notNull(),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    gameId: bigint("game_id", { mode: "number" }),
    cutoffUtc: timestamp("cutoff_utc", { withTimezone: true }).notNull(),
    ratingTeam: text("rating_team").notNull(),
    team: text("team").notNull(),
    unitRole: text("unit_role").notNull(),
    ratingMean: doublePrecision("rating_mean").notNull(),
    ratingVariance: doublePrecision("rating_variance").notNull(),
    priorMean: doublePrecision("prior_mean"),
    priorVariance: doublePrecision("prior_variance"),
    priorWeight: doublePrecision("prior_weight"),
    priorContribution: doublePrecision("prior_contribution"),
    evidenceWeight: doublePrecision("evidence_weight"),
    processVariance: doublePrecision("process_variance"),
    k: doublePrecision("k"),
    usableExposure: doublePrecision("usable_exposure"),
    completedGames: integer("completed_games"),
    evidence: jsonb("evidence").notNull().default([]),
    excludedObservations: jsonb("excluded_observations").notNull().default([]),
    priorDetail: jsonb("prior_detail").notNull().default({}),
    fallbackReason: text("fallback_reason"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [
    index("idx_team_rating_components_snapshot").on(table.v5SnapshotId),
    index("idx_team_rating_components_week").on(table.season, table.asOfWeek, table.team),
    check("team_rating_components_lineage_check", sql`${table.lineage} IN ('intended_update', 'historical_replay')`),
    check("team_rating_components_class_check", sql`${table.snapshotClass} IN ('preseason', 'pregame', 'current')`),
    check("team_rating_components_role_check", sql`${table.unitRole} IN ('offense', 'defense')`),
  ],
);

// Immutable release projections; active seasonReleases row is the sole pointer.
export const seasonReleasePolicies = pgTable("season_release_policies", {
  environment: text("environment").notNull(), season: integer("season").notNull(),
  modelManifestSha256: text("model_manifest_sha256").notNull(),
  workflowVersion: text("workflow_version").notNull(),
  gradingPolicySha256: text("grading_policy_sha256").notNull(),
  enabled: boolean("enabled").notNull().default(false),
  decisionRef: text("decision_ref").notNull(),
  installedAt: timestamp("installed_at", { withTimezone: true }).notNull().defaultNow(),
}, (table) => [primaryKey({ columns: [table.environment, table.season] })]);
export const seasonReleases = pgTable("season_releases", {
  releaseId: text("release_id").primaryKey(), environment: text("environment").notNull(),
  season: integer("season").notNull(), modelManifestSha256: text("model_manifest_sha256").notNull(),
  revisionManifestSha256: text("revision_manifest_sha256").notNull(),
  workflowVersion: text("workflow_version").notNull(), gradingPolicySha256: text("grading_policy_sha256").notNull(),
  codeSha: text("code_sha").notNull(), configSha: text("config_sha").notNull(),
  runManifestUri: text("run_manifest_uri").notNull(), runManifestSha256: text("run_manifest_sha256").notNull(),
  verificationUri: text("verification_uri").notNull(), verificationSha256: text("verification_sha256").notNull(),
  activeWeek: integer("active_week").notNull(), status: text("status").notNull().default("staged"),
  projectionChecks: jsonb("projection_checks").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  activatedAt: timestamp("activated_at", { withTimezone: true }),
}, (table) => [uniqueIndex("season_releases_one_active").on(table.environment, table.season).where(sql`${table.status} = 'active'`)]);
export const seasonReleaseHistory = pgTable("season_release_history", {
  activationId: bigint("activation_id", { mode: "number" }).primaryKey().generatedAlwaysAsIdentity(),
  environment: text("environment").notNull(), season: integer("season").notNull(),
  priorReleaseId: text("prior_release_id").references(() => seasonReleases.releaseId),
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
  action: text("action").notNull(), decisionRef: text("decision_ref").notNull(),
  readbackSha256: text("readback_sha256").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});
export const seasonReleaseGames = pgTable("season_release_games", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    startDate: timestamp("start_date", { withTimezone: true }).notNull(),

    homeTeam: text("home_team").notNull(),
    awayTeam: text("away_team").notNull(),

    // Market lines (nullable)
    homeTeamSpreadLine: doublePrecision("home_team_spread_line"),
    totalLine: doublePrecision("total_line"),

    // Model predictions
    predictedSpread: doublePrecision("predicted_spread"),
    predictedTotal: doublePrecision("predicted_total"),
    predictedSpreadStdDev: doublePrecision("predicted_spread_std_dev"),
    predictedTotalStdDev: doublePrecision("predicted_total_std_dev"),

    // Derived leans + edges
    spreadLean: leanSide("spread_lean"),
    totalLean: totalSide("total_lean"),
    edgeSpread: doublePrecision("edge_spread"),
    edgeTotal: doublePrecision("edge_total"),
    highConfidence: boolean("high_confidence").notNull().default(false),

    // Provenance
    sourceConfig: text("source_config"),
    systemName: text("system_name"),
    modelId: text("model_id"),

    insertedAt: timestamp("inserted_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.gameId] })]);

export const seasonReleaseGameVenues = pgTable("season_release_game_venues", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    venueId: bigint("venue_id", { mode: "number" }),
    venueName: text("venue_name"),
    city: text("city"),
    state: text("state"),
    countryCode: text("country_code"),
    timezone: text("timezone"),
    neutralSite: boolean("neutral_site"),
    source: text("source").notNull().default("cfbd"),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.gameId] })]);

export const seasonReleaseGameResults = pgTable("season_release_game_results", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    homePoints: integer("home_points"),
    awayPoints: integer("away_points"),
    spreadResult: betResult("spread_result"),
    totalResult: betResult("total_result"),
    completionState: text("completion_state").notNull().default("completed"),
    sourceDatasetVersionId: text("source_dataset_version_id"),
    scoredAt: timestamp("scored_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.gameId] })]);

export const seasonReleasePredictions = pgTable("season_release_predictions", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    runId: text("run_id").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    homeTeamSpreadLine: doublePrecision("home_team_spread_line"),
    totalLine: doublePrecision("total_line"),
    predictedSpread: doublePrecision("predicted_spread"),
    predictedTotal: doublePrecision("predicted_total"),
    predictedSpreadStdDev: doublePrecision("predicted_spread_std_dev"),
    predictedTotalStdDev: doublePrecision("predicted_total_std_dev"),
    spreadLean: leanSide("spread_lean"),
    totalLean: totalSide("total_lean"),
    edgeSpread: doublePrecision("edge_spread"),
    edgeTotal: doublePrecision("edge_total"),
    highConfidence: boolean("high_confidence").notNull().default(false),
    highConfidenceEligible: boolean("high_confidence_eligible").notNull().default(false),
    homeCompletedGames: integer("home_completed_games").notNull().default(0),
    awayCompletedGames: integer("away_completed_games").notNull().default(0),
    regime: text("regime").notNull(),
    spreadModelVersion: text("spread_model_version"),
    totalModelVersion: text("total_model_version"),
    marketSnapshotId: text("market_snapshot_id"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.runId, table.gameId] })]);

export const seasonReleasePredictionGrades = pgTable("season_release_prediction_grades", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    runId: text("run_id").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    target: text("target").notNull(),
    marketSnapshotId: text("market_snapshot_id"),
    marketQuoteId: text("market_quote_id"),
    side: text("side").notNull(),
    result: betResult("result").notNull(),
    profitUnits: numeric("profit_units", { precision: 10, scale: 4 }).notNull(),
    gradingVersion: text("grading_version").notNull(),
    gradedAt: timestamp("graded_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.runId, table.gameId, table.target] })]);

export const seasonReleaseMarketQuotes = pgTable("season_release_market_quotes", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    quoteId: text("quote_id").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    provider: text("provider").notNull(),
    capturedAt: timestamp("captured_at", { withTimezone: true }).notNull(),
    spread: doublePrecision("spread"),
    total: doublePrecision("total"),
    sourceCaptureId: text("source_capture_id"),
    homeSpreadPrice: doublePrecision("home_spread_price"),
    awaySpreadPrice: doublePrecision("away_spread_price"),
    overPrice: doublePrecision("over_price"),
    underPrice: doublePrecision("under_price"),
    quoteUpdatedAt: timestamp("quote_updated_at", { withTimezone: true }),
    sourceEventId: text("source_event_id"),

}, (table) => [primaryKey({ columns: [table.releaseId, table.quoteId] })]);

export const seasonReleaseMarketSnapshots = pgTable("season_release_market_snapshots", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    snapshotId: text("snapshot_id").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    capturedAt: timestamp("captured_at", { withTimezone: true }).notNull(),
    spread: doublePrecision("spread"),
    total: doublePrecision("total"),
    spreadRule: text("spread_rule"),
    totalRule: text("total_rule"),
    spreadProviderCount: integer("spread_provider_count").notNull().default(0),
    totalProviderCount: integer("total_provider_count").notNull().default(0),
    sourceQuoteIds: jsonb("source_quote_ids").notNull().default([]),
    policyVersion: text("policy_version").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.snapshotId] })]);

export const seasonReleaseMarketSnapshotQuotes = pgTable("season_release_market_snapshot_quotes", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    snapshotId: text("snapshot_id").notNull(),
    quoteId: text("quote_id").notNull(),
    target: text("target").notNull(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.snapshotId, table.quoteId, table.target] })]);

export const seasonReleasePredictionMarketSelections = pgTable("season_release_prediction_market_selections", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    runId: text("run_id").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    target: text("target").notNull(),
    snapshotId: text("snapshot_id").notNull(),
    quoteId: text("quote_id").notNull(),
    side: text("side").notNull(),
    point: doublePrecision("point").notNull(),
    price: doublePrecision("price").notNull(),
    edge: doublePrecision("edge").notNull(),
    policyVersion: text("policy_version").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.runId, table.gameId, table.target] })]);

export const seasonReleaseSystemStats = pgTable("season_release_system_stats", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
  season: integer("season").notNull(),
  asOfWeek: integer("as_of_week").notNull(),
  spreadWins: integer("spread_wins").notNull().default(0),
  spreadLosses: integer("spread_losses").notNull().default(0),
  spreadPushes: integer("spread_pushes").notNull().default(0),
  totalWins: integer("total_wins").notNull().default(0),
  totalLosses: integer("total_losses").notNull().default(0),
  totalPushes: integer("total_pushes").notNull().default(0),
  spreadProfitUnits: numeric("spread_profit_units", { precision: 12, scale: 4 }).notNull().default("0"),
  totalProfitUnits: numeric("total_profit_units", { precision: 12, scale: 4 }).notNull().default("0"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season] })]);

export const seasonReleaseV5RatingSnapshots = pgTable("season_release_v5_rating_snapshots", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    snapshotId: text("snapshot_id").notNull(),
    sourceRunId: text("source_run_id").notNull(),
    sourceManifestSha256: text("source_manifest_sha256").notNull(),
    team: text("team").notNull(),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }),
    snapshotClass: text("snapshot_class").notNull(),
    cutoffUtc: timestamp("cutoff_utc", { withTimezone: true }).notNull(),
    offenseRating: doublePrecision("offense_rating").notNull(),
    offenseVariance: doublePrecision("offense_variance").notNull(),
    defenseRating: doublePrecision("defense_rating").notNull(),
    defenseVariance: doublePrecision("defense_variance").notNull(),
    overallRating: doublePrecision("overall_rating").notNull(),
    overallVariance: doublePrecision("overall_variance").notNull(),
    fallbackReason: text("fallback_reason"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.snapshotId] })]);

export const seasonReleaseTeamSeasonStats = pgTable("season_release_team_season_stats", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    value: doublePrecision("value"),
    n: integer("n").notNull().default(0),
    games: integer("games").notNull().default(0),
    rank: integer("rank"),
    cohortSize: integer("cohort_size"),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.asOfWeek, table.team, table.role, table.metric] })]);

export const seasonReleaseMatchupDataPublications = pgTable("season_release_matchup_data_publications", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    publicationId: text("publication_id").notNull(),
    season: integer("season").notNull(),
    lineage: text("lineage").notNull(),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    ratingManifestUri: text("rating_manifest_uri").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    measurementManifestUri: text("measurement_manifest_uri").notNull(),
    observationsRecordsSha: text("observations_records_sha").notNull(),
    asOfWeeks: integer("as_of_weeks").array().notNull(),
    ratingScale: jsonb("rating_scale").notNull().default({}),
    rowCounts: jsonb("row_counts").notNull().default({}),
    payloadSha256: text("payload_sha256").notNull(),
    codeSha: text("code_sha"),
    environment: text("environment").notNull(),
    publishedAt: timestamp("published_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.publicationId] })]);

export const seasonReleaseTeamGameMeasurements = pgTable("season_release_team_game_measurements", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    unitRole: text("unit_role").notNull(),
    measurementId: text("measurement_id").notNull(),
    week: integer("week").notNull(),
    seasonType: text("season_type"),
    kickoffUtc: timestamp("kickoff_utc", { withTimezone: true }),
    opponent: text("opponent").notNull(),
    side: text("side"),
    numerator: doublePrecision("numerator"),
    denominator: doublePrecision("denominator"),
    rawValue: doublePrecision("raw_value"),
    usableExposure: doublePrecision("usable_exposure"),
    exposureUnit: text("exposure_unit"),
    coverageStatus: text("coverage_status").notNull(),
    missingReason: text("missing_reason"),
    qualityFlags: text("quality_flags"),
    timingClass: text("timing_class"),
    ratingUsable: boolean("rating_usable").notNull().default(false),
    opponentFbs: boolean("opponent_fbs"),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.gameId, table.team, table.unitRole, table.measurementId] })]);

export const seasonReleaseTeamPossessionStats = pgTable("season_release_team_possession_stats", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    value: doublePrecision("value"),
    numerator: doublePrecision("numerator"),
    denominator: doublePrecision("denominator"),
    n: doublePrecision("n").notNull().default(0),
    games: integer("games").notNull().default(0),
    gamesExcluded: integer("games_excluded").notNull().default(0),
    excluded: jsonb("excluded").notNull().default([]),
    rank: integer("rank"),
    cohortSize: integer("cohort_size"),
    asOfCutoff: timestamp("as_of_cutoff", { withTimezone: true }),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    sourceVersions: jsonb("source_versions").notNull().default({}),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.asOfWeek, table.team, table.role, table.metric] })]);

export const seasonReleaseTeamPossessionAdjusted = pgTable("season_release_team_possession_adjusted", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    measurementId: text("measurement_id").notNull(),
    rawValue: doublePrecision("raw_value"),
    adjustedValue: doublePrecision("adjusted_value"),
    opponentAdjustment: doublePrecision("opponent_adjustment"),
    adjustedRank: integer("adjusted_rank"),
    cohortSize: integer("cohort_size"),
    primaryExposure: doublePrecision("primary_exposure"),
    games: integer("games").notNull().default(0),
    adjustmentMethod: text("adjustment_method").notNull(),
    asOfCutoff: timestamp("as_of_cutoff", { withTimezone: true }),
    ratingManifestSha256: text("rating_manifest_sha256").notNull(),
    measurementManifestSha256: text("measurement_manifest_sha256").notNull(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.asOfWeek, table.team, table.role, table.measurementId] })]);

export const seasonReleaseTeamRatingComponents = pgTable("season_release_team_rating_components", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    componentId: text("component_id").notNull(),
    v5SnapshotId: text("v5_snapshot_id"),
    lineage: text("lineage").notNull(),
    candidateId: text("candidate_id").notNull(),
    sourceManifestSha256: text("source_manifest_sha256").notNull(),
    snapshotClass: text("snapshot_class").notNull(),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    gameId: bigint("game_id", { mode: "number" }),
    cutoffUtc: timestamp("cutoff_utc", { withTimezone: true }).notNull(),
    ratingTeam: text("rating_team").notNull(),
    team: text("team").notNull(),
    unitRole: text("unit_role").notNull(),
    ratingMean: doublePrecision("rating_mean").notNull(),
    ratingVariance: doublePrecision("rating_variance").notNull(),
    priorMean: doublePrecision("prior_mean"),
    priorVariance: doublePrecision("prior_variance"),
    priorWeight: doublePrecision("prior_weight"),
    priorContribution: doublePrecision("prior_contribution"),
    evidenceWeight: doublePrecision("evidence_weight"),
    processVariance: doublePrecision("process_variance"),
    k: doublePrecision("k"),
    usableExposure: doublePrecision("usable_exposure"),
    completedGames: integer("completed_games"),
    evidence: jsonb("evidence").notNull().default([]),
    excludedObservations: jsonb("excluded_observations").notNull().default([]),
    priorDetail: jsonb("prior_detail").notNull().default({}),
    fallbackReason: text("fallback_reason"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.componentId] })]);

export const seasonReleaseSiteWeekSelections = pgTable("season_release_site_week_selections", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    runId: text("run_id").notNull(),
    selectedAt: timestamp("selected_at", { withTimezone: true }).notNull().defaultNow(),
    reason: text("reason").notNull(),

}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.week] })]);

export const teamSeasonRoster = pgTable("team_season_roster", {
    season: integer("season").notNull(),
    team: text("team").notNull(),
    conference: text("conference"),
}, (table) => [primaryKey({ columns: [table.season, table.team] })]);

export const seasonReleaseTeamSeasonRoster = pgTable("season_release_team_season_roster", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    team: text("team").notNull(),
    conference: text("conference"),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.team] })]);

export const teamGameStats = pgTable("team_game_stats", {
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    opponent: text("opponent").notNull(),
    site: text("site").notNull(),
    pointsFor: integer("points_for").notNull(),
    pointsAgainst: integer("points_against").notNull(),
    offPlays: integer("off_plays").notNull(),
    offSuccessN: integer("off_success_n").notNull(),
    offSuccessSum: doublePrecision("off_success_sum").notNull(),
    offEpaN: integer("off_epa_n"),
    offEpaSum: doublePrecision("off_epa_sum"),
    defPlays: integer("def_plays").notNull(),
    defSuccessN: integer("def_success_n").notNull(),
    defSuccessSum: doublePrecision("def_success_sum").notNull(),
    defEpaN: integer("def_epa_n"),
    defEpaSum: doublePrecision("def_epa_sum"),
    offSuccessOtN: integer("off_success_ot_n"),
    offSuccessOtSum: doublePrecision("off_success_ot_sum"),
}, (table) => [primaryKey({ columns: [table.season, table.gameId, table.team] })]);

export const seasonReleaseTeamGameStats = pgTable("season_release_team_game_stats", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    opponent: text("opponent").notNull(),
    site: text("site").notNull(),
    pointsFor: integer("points_for").notNull(),
    pointsAgainst: integer("points_against").notNull(),
    offPlays: integer("off_plays").notNull(),
    offSuccessN: integer("off_success_n").notNull(),
    offSuccessSum: doublePrecision("off_success_sum").notNull(),
    offEpaN: integer("off_epa_n"),
    offEpaSum: doublePrecision("off_epa_sum"),
    defPlays: integer("def_plays").notNull(),
    defSuccessN: integer("def_success_n").notNull(),
    defSuccessSum: doublePrecision("def_success_sum").notNull(),
    defEpaN: integer("def_epa_n"),
    defEpaSum: doublePrecision("def_epa_sum"),
    offSuccessOtN: integer("off_success_ot_n"),
    offSuccessOtSum: doublePrecision("off_success_ot_sum"),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.gameId, table.team] })]);

export const teamAdjustedEpa = pgTable("team_adjusted_epa", {
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    rawEpaPerPlay: doublePrecision("raw_epa_per_play").notNull(),
    venueCorrection: doublePrecision("venue_correction").notNull(),
    neutralEpaPerPlay: doublePrecision("neutral_epa_per_play").notNull(),
    opponentAdjustment: doublePrecision("opponent_adjustment").notNull(),
    adjustedEpaPerPlay: doublePrecision("adjusted_epa_per_play").notNull(),
    venueCoefficient: doublePrecision("venue_coefficient").notNull(),
    venueIdentified: boolean("venue_identified").notNull(),
    epaN: integer("epa_n").notNull(),
    games: integer("games").notNull(),
    adjustedRank: integer("adjusted_rank").notNull(),
    cohortSize: integer("cohort_size").notNull(),
    adjustmentMethod: text("adjustment_method").notNull(),
}, (table) => [primaryKey({ columns: [table.season, table.asOfWeek, table.team, table.role] })]);

export const seasonReleaseTeamAdjustedEpa = pgTable("season_release_team_adjusted_epa", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    rawEpaPerPlay: doublePrecision("raw_epa_per_play").notNull(),
    venueCorrection: doublePrecision("venue_correction").notNull(),
    neutralEpaPerPlay: doublePrecision("neutral_epa_per_play").notNull(),
    opponentAdjustment: doublePrecision("opponent_adjustment").notNull(),
    adjustedEpaPerPlay: doublePrecision("adjusted_epa_per_play").notNull(),
    venueCoefficient: doublePrecision("venue_coefficient").notNull(),
    venueIdentified: boolean("venue_identified").notNull(),
    epaN: integer("epa_n").notNull(),
    games: integer("games").notNull(),
    adjustedRank: integer("adjusted_rank").notNull(),
    cohortSize: integer("cohort_size").notNull(),
    adjustmentMethod: text("adjustment_method").notNull(),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.asOfWeek, table.team, table.role] })]);

export const teamGameYardage = pgTable("team_game_yardage", {
    season: integer("season").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    offYardsN: integer("off_yards_n").notNull(),
    offExplosiveN: integer("off_explosive_n").notNull(),
    offSuccessYardsN: integer("off_success_yards_n").notNull(),
    offSuccessYardsSum: doublePrecision("off_success_yards_sum").notNull(),
    defYardsN: integer("def_yards_n").notNull(),
    defExplosiveN: integer("def_explosive_n").notNull(),
    defSuccessYardsN: integer("def_success_yards_n").notNull(),
    defSuccessYardsSum: doublePrecision("def_success_yards_sum").notNull(),
}, (table) => [primaryKey({ columns: [table.season, table.gameId, table.team] })]);

export const seasonReleaseTeamGameYardage = pgTable("season_release_team_game_yardage", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    offYardsN: integer("off_yards_n").notNull(),
    offExplosiveN: integer("off_explosive_n").notNull(),
    offSuccessYardsN: integer("off_success_yards_n").notNull(),
    offSuccessYardsSum: doublePrecision("off_success_yards_sum").notNull(),
    defYardsN: integer("def_yards_n").notNull(),
    defExplosiveN: integer("def_explosive_n").notNull(),
    defSuccessYardsN: integer("def_success_yards_n").notNull(),
    defSuccessYardsSum: doublePrecision("def_success_yards_sum").notNull(),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.gameId, table.team] })]);

export const teamGameEpa = pgTable("team_game_epa", {
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    opponent: text("opponent").notNull(),
    site: text("site").notNull(),
    offRetainedPlays: integer("off_retained_plays").notNull(),
    offEpaSum: doublePrecision("off_epa_sum").notNull(),
    offPassRetainedPlays: integer("off_pass_retained_plays").notNull(),
    offPassEpaSum: doublePrecision("off_pass_epa_sum").notNull(),
    offRushRetainedPlays: integer("off_rush_retained_plays").notNull(),
    offRushEpaSum: doublePrecision("off_rush_epa_sum").notNull(),
    offEarlyRetainedPlays: integer("off_early_retained_plays").notNull(),
    offEarlyEpaSum: doublePrecision("off_early_epa_sum").notNull(),
    offEligiblePlays: integer("off_eligible_plays").notNull(),
    offValuedPlays: integer("off_valued_plays").notNull(),
    offCompletePossessions: integer("off_complete_possessions").notNull(),
    offIncompletePossessions: integer("off_incomplete_possessions").notNull(),
    offZeroEligiblePossessions: integer("off_zero_eligible_possessions").notNull(),
    defRetainedPlays: integer("def_retained_plays").notNull(),
    defEpaSum: doublePrecision("def_epa_sum").notNull(),
    defPassRetainedPlays: integer("def_pass_retained_plays").notNull(),
    defPassEpaSum: doublePrecision("def_pass_epa_sum").notNull(),
    defRushRetainedPlays: integer("def_rush_retained_plays").notNull(),
    defRushEpaSum: doublePrecision("def_rush_epa_sum").notNull(),
    defEarlyRetainedPlays: integer("def_early_retained_plays").notNull(),
    defEarlyEpaSum: doublePrecision("def_early_epa_sum").notNull(),
    defEligiblePlays: integer("def_eligible_plays").notNull(),
    defValuedPlays: integer("def_valued_plays").notNull(),
    defCompletePossessions: integer("def_complete_possessions").notNull(),
    defIncompletePossessions: integer("def_incomplete_possessions").notNull(),
    defZeroEligiblePossessions: integer("def_zero_eligible_possessions").notNull(),
}, (table) => [primaryKey({ columns: [table.season, table.gameId, table.team] })]);

export const seasonReleaseTeamGameEpa = pgTable("season_release_team_game_epa", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    week: integer("week").notNull(),
    gameId: bigint("game_id", { mode: "number" }).notNull(),
    team: text("team").notNull(),
    opponent: text("opponent").notNull(),
    site: text("site").notNull(),
    offRetainedPlays: integer("off_retained_plays").notNull(),
    offEpaSum: doublePrecision("off_epa_sum").notNull(),
    offPassRetainedPlays: integer("off_pass_retained_plays").notNull(),
    offPassEpaSum: doublePrecision("off_pass_epa_sum").notNull(),
    offRushRetainedPlays: integer("off_rush_retained_plays").notNull(),
    offRushEpaSum: doublePrecision("off_rush_epa_sum").notNull(),
    offEarlyRetainedPlays: integer("off_early_retained_plays").notNull(),
    offEarlyEpaSum: doublePrecision("off_early_epa_sum").notNull(),
    offEligiblePlays: integer("off_eligible_plays").notNull(),
    offValuedPlays: integer("off_valued_plays").notNull(),
    offCompletePossessions: integer("off_complete_possessions").notNull(),
    offIncompletePossessions: integer("off_incomplete_possessions").notNull(),
    offZeroEligiblePossessions: integer("off_zero_eligible_possessions").notNull(),
    defRetainedPlays: integer("def_retained_plays").notNull(),
    defEpaSum: doublePrecision("def_epa_sum").notNull(),
    defPassRetainedPlays: integer("def_pass_retained_plays").notNull(),
    defPassEpaSum: doublePrecision("def_pass_epa_sum").notNull(),
    defRushRetainedPlays: integer("def_rush_retained_plays").notNull(),
    defRushEpaSum: doublePrecision("def_rush_epa_sum").notNull(),
    defEarlyRetainedPlays: integer("def_early_retained_plays").notNull(),
    defEarlyEpaSum: doublePrecision("def_early_epa_sum").notNull(),
    defEligiblePlays: integer("def_eligible_plays").notNull(),
    defValuedPlays: integer("def_valued_plays").notNull(),
    defCompletePossessions: integer("def_complete_possessions").notNull(),
    defIncompletePossessions: integer("def_incomplete_possessions").notNull(),
    defZeroEligiblePossessions: integer("def_zero_eligible_possessions").notNull(),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.gameId, table.team] })]);

export const teamEpaSnapshots = pgTable("team_epa_snapshots", {
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    numerator: doublePrecision("numerator").notNull(),
    denominator: integer("denominator").notNull(),
    raw: doublePrecision("raw"),
    venueCorrection: doublePrecision("venue_correction"),
    neutral: doublePrecision("neutral"),
    opponentAdjustment: doublePrecision("opponent_adjustment"),
    adjusted: doublePrecision("adjusted"),
    adjustedRank: integer("adjusted_rank"),
    cohortSize: integer("cohort_size"),
    venueCoefficient: doublePrecision("venue_coefficient"),
    venueIdentified: boolean("venue_identified"),
    adjustmentMethod: text("adjustment_method"),
    games: integer("games").notNull(),
    eligiblePlays: integer("eligible_plays").notNull(),
    retainedPlays: integer("retained_plays").notNull(),
    completePossessions: integer("complete_possessions").notNull(),
    incompletePossessions: integer("incomplete_possessions").notNull(),
    zeroEligiblePossessions: integer("zero_eligible_possessions").notNull(),
}, (table) => [primaryKey({ columns: [table.season, table.asOfWeek, table.team, table.role, table.metric] })]);

export const seasonReleaseTeamEpaSnapshots = pgTable("season_release_team_epa_snapshots", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    season: integer("season").notNull(),
    asOfWeek: integer("as_of_week").notNull(),
    team: text("team").notNull(),
    role: text("role").notNull(),
    metric: text("metric").notNull(),
    numerator: doublePrecision("numerator").notNull(),
    denominator: integer("denominator").notNull(),
    raw: doublePrecision("raw"),
    venueCorrection: doublePrecision("venue_correction"),
    neutral: doublePrecision("neutral"),
    opponentAdjustment: doublePrecision("opponent_adjustment"),
    adjusted: doublePrecision("adjusted"),
    adjustedRank: integer("adjusted_rank"),
    cohortSize: integer("cohort_size"),
    venueCoefficient: doublePrecision("venue_coefficient"),
    venueIdentified: boolean("venue_identified"),
    adjustmentMethod: text("adjustment_method"),
    games: integer("games").notNull(),
    eligiblePlays: integer("eligible_plays").notNull(),
    retainedPlays: integer("retained_plays").notNull(),
    completePossessions: integer("complete_possessions").notNull(),
    incompletePossessions: integer("incomplete_possessions").notNull(),
    zeroEligiblePossessions: integer("zero_eligible_possessions").notNull(),
}, (table) => [primaryKey({ columns: [table.releaseId, table.season, table.asOfWeek, table.team, table.role, table.metric] })]);

export const seasonReleaseTeamResume = pgTable("season_release_team_resume", {
  releaseId: text("release_id").notNull().references(() => seasonReleases.releaseId),
    periodId: text("period_id").notNull(),
    cutoffUtc: timestamp("cutoff_utc", { withTimezone: true }).notNull(),
    postWeek: integer("post_week"),
    team: text("team").notNull(),
    overallRank: integer("overall_rank").notNull(),
    completedGames: integer("completed_games").notNull(),
    scheduledGames: integer("scheduled_games").notNull(),
    wins: integer("wins").notNull(),
    losses: integer("losses").notNull(),
    eliteReferenceSize: integer("elite_reference_size").notNull(),
    eliteReferenceKind: text("elite_reference_kind").notNull(),
    averageReferenceSize: integer("average_reference_size").notNull(),
    sosPlayedElite: doublePrecision("sos_played_elite"),
    sosRemainingElite: doublePrecision("sos_remaining_elite"),
    sosFullElite: doublePrecision("sos_full_elite"),
    sosPlayedAverage: doublePrecision("sos_played_average"),
    sosRemainingAverage: doublePrecision("sos_remaining_average"),
    sosFullAverage: doublePrecision("sos_full_average"),
    sorP: doublePrecision("sor_p"),
    sor: doublePrecision("sor"),
    sorRank: integer("sor_rank"),
    waa: doublePrecision("waa"),
}, (table) => [primaryKey({ columns: [table.releaseId, table.periodId, table.team] })]);
