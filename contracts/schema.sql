-- 0001_init.sql — CKsPicks-CFB predictions schema
-- Target: Neon Postgres (serverless)
--
-- Conventions:
--   - predicted_spread = predicted HOME margin (signed; +home wins, -home loses)
--   - home_team_spread_line = market line on home team (signed; +home dog, -home favorite)
--   - spread_lean derived: 'home' if predicted_spread > -home_team_spread_line else 'away'
--   - predicted_total / total_line are positive point totals
--   - total_lean derived: 'over' if predicted_total > total_line else 'under'

-- Enum types for clarity
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'lean_side') THEN
        CREATE TYPE lean_side AS ENUM ('home', 'away');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'total_side') THEN
        CREATE TYPE total_side AS ENUM ('over', 'under');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'bet_result') THEN
        CREATE TYPE bet_result AS ENUM ('win', 'loss', 'push');
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version       TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    checksum      TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- games: one row per game with model prediction + market line
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS games (
    game_id              BIGINT PRIMARY KEY,
    season               INTEGER NOT NULL,
    week                 INTEGER NOT NULL,
    start_date           TIMESTAMPTZ NOT NULL,
    home_team            TEXT NOT NULL,
    away_team            TEXT NOT NULL,

    -- Market lines (nullable: FCS games or unavailable lines)
    home_team_spread_line DOUBLE PRECISION,
    total_line            DOUBLE PRECISION,

    -- Model predictions
    predicted_spread       DOUBLE PRECISION,  -- predicted home margin
    predicted_total        DOUBLE PRECISION,
    predicted_spread_std_dev DOUBLE PRECISION,
    predicted_total_std_dev  DOUBLE PRECISION,

    -- Derived leans + edge metrics
    spread_lean            lean_side,         -- 'home' or 'away'
    total_lean             total_side,        -- 'over' or 'under'
    edge_spread            DOUBLE PRECISION,  -- |predicted_spread + home_team_spread_line|
    edge_total             DOUBLE PRECISION,  -- |predicted_total - total_line|
    high_confidence        BOOLEAN NOT NULL DEFAULT FALSE,

    -- Provenance
    source_config          TEXT,              -- e.g., 'conf/weekly_bets/v2_champion.yaml'
    system_name            TEXT,              -- e.g., 'Trench Warfare V2'
    model_id               TEXT,              -- e.g., 'TW-V2-2025'
    inserted_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_games_season_week ON games (season, week);
CREATE INDEX IF NOT EXISTS idx_games_start_date  ON games (start_date);
CREATE INDEX IF NOT EXISTS idx_games_spread_lean ON games (spread_lean) WHERE spread_lean IS NOT NULL;

-- updated_at trigger
CREATE OR REPLACE FUNCTION trg_games_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS games_set_updated_at ON games;
CREATE TRIGGER games_set_updated_at
    BEFORE UPDATE ON games
    FOR EACH ROW
    EXECUTE FUNCTION trg_games_set_updated_at();

-- ---------------------------------------------------------------------------
-- prediction_runs: immutable publication attempts for one season/week
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS prediction_runs (
    run_id                 TEXT PRIMARY KEY,
    season                 INTEGER NOT NULL,
    week                   INTEGER NOT NULL,
    state                  TEXT NOT NULL CHECK (state IN ('preview', 'published', 'frozen', 'scored')),
    expected_games         INTEGER NOT NULL CHECK (expected_games >= 0),
    predicted_games        INTEGER NOT NULL CHECK (predicted_games >= 0),
    lined_games            INTEGER NOT NULL CHECK (lined_games >= 0),
    data_as_of             TIMESTAMPTZ NOT NULL,
    source_config          TEXT,
    system_name            TEXT,
    model_id               TEXT,
    code_sha               TEXT,
    config_sha             TEXT,
    model_bundle_sha256    TEXT,
    rating_manifest_sha256 TEXT CHECK (rating_manifest_sha256 IS NULL OR length(rating_manifest_sha256) = 64),
    artifact_uri           TEXT NOT NULL,
    artifact_sha256        TEXT NOT NULL,
    input_dataset_refs     JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(input_dataset_refs) = 'array'),
    validation             JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(validation) = 'object'),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at           TIMESTAMPTZ,
    frozen_at              TIMESTAMPTZ,
    scored_at              TIMESTAMPTZ,
    evidence_class         TEXT NOT NULL DEFAULT 'legacy'
                           CHECK (evidence_class IN ('legacy', 'pending', 'replay', 'live', 'missed')),
    UNIQUE (season, week, run_id),
    CHECK (predicted_games <= expected_games),
    CHECK (lined_games <= expected_games),
    CONSTRAINT chk_prediction_runs_rating_manifest_required
        CHECK (model_id IS NULL OR model_id NOT LIKE 'v5-%' OR rating_manifest_sha256 IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_prediction_runs_week_state
    ON prediction_runs (season, week, state, created_at DESC);

-- ---------------------------------------------------------------------------
-- predictions: per-game output for an immutable prediction run
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS predictions (
    run_id                    TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    game_id                   BIGINT NOT NULL REFERENCES games(game_id) ON DELETE RESTRICT,
    home_team_spread_line     DOUBLE PRECISION,
    total_line                DOUBLE PRECISION,
    predicted_spread          DOUBLE PRECISION,
    predicted_total           DOUBLE PRECISION,
    predicted_spread_std_dev  DOUBLE PRECISION,
    predicted_total_std_dev   DOUBLE PRECISION,
    spread_lean               lean_side,
    total_lean                total_side,
    edge_spread               DOUBLE PRECISION,
    edge_total                DOUBLE PRECISION,
    high_confidence           BOOLEAN NOT NULL DEFAULT FALSE,
    high_confidence_eligible  BOOLEAN NOT NULL DEFAULT FALSE,
    home_completed_games      INTEGER NOT NULL DEFAULT 0 CHECK (home_completed_games >= 0),
    away_completed_games      INTEGER NOT NULL DEFAULT 0 CHECK (away_completed_games >= 0),
    regime                    TEXT NOT NULL CHECK (regime IN ('preseason', 'one_game', 'two_games', 'three_games', 'game_1', 'game_2', 'game_3', 'game_4', 'established')),
    spread_model_version      TEXT,
    total_model_version       TEXT,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (run_id, game_id)
);

CREATE INDEX IF NOT EXISTS idx_predictions_game_id ON predictions (game_id);
CREATE INDEX IF NOT EXISTS idx_predictions_run_confidence
    ON predictions (run_id, high_confidence) WHERE high_confidence = TRUE;

-- ---------------------------------------------------------------------------
-- game_results: scores + bet outcomes (populated after games finish)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS game_results (
    game_id        BIGINT PRIMARY KEY REFERENCES games(game_id) ON DELETE CASCADE,
    home_points    INTEGER,
    away_points    INTEGER,
    spread_result  bet_result,
    total_result   bet_result,
    scored_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- system_stats: YTD aggregate record per season
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS system_stats (
    season         INTEGER PRIMARY KEY,
    as_of_week     INTEGER NOT NULL,
    spread_wins    INTEGER NOT NULL DEFAULT 0,
    spread_losses  INTEGER NOT NULL DEFAULT 0,
    spread_pushes  INTEGER NOT NULL DEFAULT 0,
    total_wins     INTEGER NOT NULL DEFAULT 0,
    total_losses   INTEGER NOT NULL DEFAULT 0,
    total_pushes   INTEGER NOT NULL DEFAULT 0,
    spread_profit_units NUMERIC(12, 4) NOT NULL DEFAULT 0,
    total_profit_units  NUMERIC(12, 4) NOT NULL DEFAULT 0,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Diagnostic-only, reconstructed historical comparison context. This table is
-- deliberately isolated from prediction_runs, prediction_grades, and system_stats.
CREATE TABLE IF NOT EXISTS historical_model_context (
    context_id             TEXT PRIMARY KEY,
    model_id               TEXT NOT NULL,
    model_name             TEXT NOT NULL,
    comparison_season      INTEGER NOT NULL,
    period_scope           TEXT NOT NULL CHECK (period_scope IN ('season', 'week')),
    comparison_week        INTEGER,
    calculation_version    TEXT NOT NULL,
    timing_class           TEXT NOT NULL CHECK (timing_class = 'historically_reconstructed'),
    usage                  TEXT NOT NULL CHECK (usage = 'post_phase5_diagnostic_only'),
    spread_wins            INTEGER NOT NULL CHECK (spread_wins >= 0),
    spread_losses          INTEGER NOT NULL CHECK (spread_losses >= 0),
    spread_pushes          INTEGER NOT NULL CHECK (spread_pushes >= 0),
    spread_compared_games  INTEGER NOT NULL CHECK (spread_compared_games >= 0),
    total_wins             INTEGER NOT NULL CHECK (total_wins >= 0),
    total_losses           INTEGER NOT NULL CHECK (total_losses >= 0),
    total_pushes           INTEGER NOT NULL CHECK (total_pushes >= 0),
    total_compared_games   INTEGER NOT NULL CHECK (total_compared_games >= 0),
    source_artifact_uri    TEXT NOT NULL,
    source_artifact_sha256 TEXT NOT NULL CHECK (length(source_artifact_sha256) = 64),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((period_scope = 'season' AND comparison_week IS NULL) OR
           (period_scope = 'week' AND comparison_week >= 0)),
    CHECK (spread_wins + spread_losses + spread_pushes = spread_compared_games),
    CHECK (total_wins + total_losses + total_pushes = total_compared_games)
);

CREATE UNIQUE INDEX IF NOT EXISTS historical_model_context_season_unique
    ON historical_model_context (model_id, comparison_season, calculation_version)
    WHERE period_scope = 'season';
CREATE UNIQUE INDEX IF NOT EXISTS historical_model_context_week_unique
    ON historical_model_context (model_id, comparison_season, calculation_version, comparison_week)
    WHERE period_scope = 'week';

-- ---------------------------------------------------------------------------
-- current_week: singleton row (id=1) marking the active week
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS current_week (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    season      INTEGER NOT NULL,
    week        INTEGER NOT NULL,
    active_run_id TEXT REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO current_week (id, season, week)
VALUES (1, 0, 0)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS site_week_selections (
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    run_id TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    selected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason TEXT NOT NULL,
    PRIMARY KEY (season, week)
);

CREATE TABLE IF NOT EXISTS site_week_selection_history (
    selection_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    prior_run_id TEXT REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    run_id TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    reason TEXT NOT NULL,
    selected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_site_week_selection_history_week
    ON site_week_selection_history (season, week, selected_at DESC);

CREATE TABLE IF NOT EXISTS v5_release_policy (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    model_id TEXT NOT NULL,
    inference_bundle_sha256 TEXT NOT NULL CHECK (length(inference_bundle_sha256) = 64),
    first_live_season INTEGER NOT NULL,
    first_live_week INTEGER NOT NULL,
    decision_ref TEXT NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS v5_model_bundle_approvals (
    approval_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    inference_bundle_sha256 TEXT NOT NULL CHECK (length(inference_bundle_sha256) = 64),
    first_live_season INTEGER NOT NULL,
    first_live_week INTEGER NOT NULL,
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_v5_model_bundle_approval UNIQUE (model_id, inference_bundle_sha256)
);

INSERT INTO v5_model_bundle_approvals (
    approval_id, model_id, inference_bundle_sha256,
    first_live_season, first_live_week, decision_ref, approved_at
)
SELECT 'legacy-v5-' || inference_bundle_sha256, model_id, inference_bundle_sha256,
       first_live_season, first_live_week, decision_ref, approved_at
FROM v5_release_policy WHERE id = 1
ON CONFLICT (approval_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS v5_intended_update_release_authorizations (
    authorization_id TEXT PRIMARY KEY,
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    prediction_run_id TEXT NOT NULL,
    evidence_class TEXT NOT NULL CHECK (evidence_class IN ('replay', 'pending', 'live')),
    model_id TEXT NOT NULL,
    inference_bundle_sha256 TEXT NOT NULL CHECK (length(inference_bundle_sha256) = 64),
    rating_manifest_sha256 TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    forecast_manifest_uri TEXT NOT NULL,
    forecast_manifest_sha256 TEXT NOT NULL CHECK (length(forecast_manifest_sha256) = 64),
    serving_manifest_uri TEXT NOT NULL,
    serving_manifest_sha256 TEXT NOT NULL CHECK (length(serving_manifest_sha256) = 64),
    verifier_uri TEXT NOT NULL,
    verifier_sha256 TEXT NOT NULL CHECK (length(verifier_sha256) = 64),
    prediction_artifact_uri TEXT NOT NULL,
    prediction_artifact_sha256 TEXT NOT NULL CHECK (length(prediction_artifact_sha256) = 64),
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_v5_intended_update_authorization_run
        UNIQUE (environment, season, week, prediction_run_id)
);

CREATE TABLE IF NOT EXISTS v5_serving_authorizations (
    authorization_id TEXT PRIMARY KEY,
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    prediction_run_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    inference_bundle_sha256 TEXT NOT NULL CHECK (length(inference_bundle_sha256) = 64),
    forecast_manifest_uri TEXT NOT NULL,
    forecast_manifest_sha256 TEXT NOT NULL CHECK (length(forecast_manifest_sha256) = 64),
    readiness_verifier_uri TEXT NOT NULL,
    readiness_verifier_sha256 TEXT NOT NULL CHECK (length(readiness_verifier_sha256) = 64),
    serving_config_sha256 TEXT NOT NULL CHECK (length(serving_config_sha256) = 64),
    prediction_artifact_uri TEXT NOT NULL,
    prediction_artifact_sha256 TEXT NOT NULL CHECK (length(prediction_artifact_sha256) = 64),
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_v5_serving_authorization_run
        UNIQUE (environment, season, week, prediction_run_id)
);

CREATE TABLE IF NOT EXISTS v5_replay_release_authorizations (
    authorization_id TEXT PRIMARY KEY,
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    prediction_run_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    inference_bundle_sha256 TEXT NOT NULL CHECK (length(inference_bundle_sha256) = 64),
    replay_manifest_uri TEXT NOT NULL,
    replay_manifest_sha256 TEXT NOT NULL CHECK (length(replay_manifest_sha256) = 64),
    verifier_uri TEXT NOT NULL,
    verifier_sha256 TEXT NOT NULL CHECK (length(verifier_sha256) = 64),
    serving_config_sha256 TEXT NOT NULL CHECK (length(serving_config_sha256) = 64),
    prediction_artifact_uri TEXT NOT NULL,
    prediction_artifact_sha256 TEXT NOT NULL CHECK (length(prediction_artifact_sha256) = 64),
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_v5_replay_release_authorization_run
        UNIQUE (environment, season, week, prediction_run_id)
);

CREATE TABLE IF NOT EXISTS v5_rating_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    source_run_id TEXT NOT NULL,
    source_manifest_sha256 TEXT NOT NULL CHECK (length(source_manifest_sha256) = 64),
    team TEXT NOT NULL,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    game_id BIGINT,
    snapshot_class TEXT NOT NULL CHECK (snapshot_class IN ('pregame', 'current')),
    cutoff_utc TIMESTAMPTZ NOT NULL,
    offense_rating DOUBLE PRECISION NOT NULL,
    offense_variance DOUBLE PRECISION NOT NULL,
    defense_rating DOUBLE PRECISION NOT NULL,
    defense_variance DOUBLE PRECISION NOT NULL,
    overall_rating DOUBLE PRECISION NOT NULL,
    overall_variance DOUBLE PRECISION NOT NULL,
    fallback_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_v5_rating_snapshots_team
    ON v5_rating_snapshots (season, team, cutoff_utc DESC);
CREATE INDEX IF NOT EXISTS idx_v5_rating_snapshots_current
    ON v5_rating_snapshots (season, cutoff_utc DESC)
    WHERE snapshot_class = 'current';

-- ---------------------------------------------------------------------------
-- Canonical market observations and run-specific grades
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS market_quotes (
    quote_id       TEXT PRIMARY KEY,
    game_id        BIGINT NOT NULL REFERENCES games(game_id) ON DELETE RESTRICT,
    provider       TEXT NOT NULL,
    captured_at    TIMESTAMPTZ NOT NULL,
    spread         DOUBLE PRECISION,
    total          DOUBLE PRECISION,
    source_capture_id TEXT,
    home_spread_price DOUBLE PRECISION,
    away_spread_price DOUBLE PRECISION,
    over_price     DOUBLE PRECISION,
    under_price    DOUBLE PRECISION,
    quote_updated_at TIMESTAMPTZ,
    source_event_id TEXT,
    CHECK (spread IS NOT NULL OR total IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_market_quotes_game_capture
    ON market_quotes (game_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS market_snapshots (
    snapshot_id          TEXT PRIMARY KEY,
    game_id              BIGINT NOT NULL REFERENCES games(game_id) ON DELETE RESTRICT,
    captured_at          TIMESTAMPTZ NOT NULL,
    spread               DOUBLE PRECISION,
    total                DOUBLE PRECISION,
    spread_rule          TEXT,
    total_rule           TEXT,
    spread_provider_count INTEGER NOT NULL DEFAULT 0 CHECK (spread_provider_count >= 0),
    total_provider_count  INTEGER NOT NULL DEFAULT 0 CHECK (total_provider_count >= 0),
    source_quote_ids      JSONB NOT NULL DEFAULT '[]'::jsonb,
    policy_version       TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (game_id, captured_at, policy_version)
);

CREATE INDEX IF NOT EXISTS idx_market_snapshots_game_capture
    ON market_snapshots (game_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS market_snapshot_quotes (
    snapshot_id TEXT NOT NULL REFERENCES market_snapshots(snapshot_id) ON DELETE RESTRICT,
    quote_id    TEXT NOT NULL REFERENCES market_quotes(quote_id) ON DELETE RESTRICT,
    target      TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    PRIMARY KEY (snapshot_id, quote_id, target)
);

CREATE INDEX IF NOT EXISTS idx_market_snapshot_quotes_quote
    ON market_snapshot_quotes (quote_id);

ALTER TABLE predictions
    ADD COLUMN IF NOT EXISTS market_snapshot_id TEXT
        REFERENCES market_snapshots(snapshot_id) ON DELETE RESTRICT;

CREATE TABLE IF NOT EXISTS prediction_grades (
    run_id             TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    game_id            BIGINT NOT NULL REFERENCES games(game_id) ON DELETE RESTRICT,
    target             TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    market_snapshot_id TEXT REFERENCES market_snapshots(snapshot_id) ON DELETE RESTRICT,
    market_quote_id    TEXT REFERENCES market_quotes(quote_id) ON DELETE RESTRICT,
    side               TEXT NOT NULL CHECK (side IN ('home', 'away', 'over', 'under')),
    result             bet_result NOT NULL,
    profit_units       NUMERIC(10, 4) NOT NULL,
    grading_version    TEXT NOT NULL,
    graded_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (run_id, game_id, target)
);

CREATE INDEX IF NOT EXISTS idx_prediction_grades_game ON prediction_grades (game_id);
CREATE INDEX IF NOT EXISTS idx_prediction_grades_run_result
    ON prediction_grades (run_id, target, result);

-- ---------------------------------------------------------------------------
-- prediction_market_selections: append-only target-level best-quote lineage
-- ---------------------------------------------------------------------------
-- One immutable row per (run_id, game_id, target).  Records the exact quote
-- used to derive the public line, edge, and grade.  The selected quote must
-- belong to the same game (enforced by trigger below).
CREATE TABLE IF NOT EXISTS prediction_market_selections (
    run_id          TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    game_id         BIGINT NOT NULL REFERENCES games(game_id) ON DELETE RESTRICT,
    target          TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    snapshot_id     TEXT NOT NULL REFERENCES market_snapshots(snapshot_id) ON DELETE RESTRICT,
    quote_id        TEXT NOT NULL REFERENCES market_quotes(quote_id) ON DELETE RESTRICT,
    side            TEXT NOT NULL CHECK (side IN ('home', 'away', 'over', 'under')),
    point           DOUBLE PRECISION NOT NULL,
    price           DOUBLE PRECISION NOT NULL,
    edge            DOUBLE PRECISION NOT NULL CHECK (edge >= 0),
    policy_version  TEXT NOT NULL CHECK (length(trim(policy_version)) > 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (run_id, game_id, target)
);

CREATE OR REPLACE FUNCTION trg_pms_quote_game_match()
RETURNS TRIGGER AS $$
DECLARE
    quote_game_id BIGINT;
BEGIN
    SELECT mq.game_id INTO quote_game_id
    FROM market_quotes mq
    WHERE mq.quote_id = NEW.quote_id;

    IF quote_game_id IS DISTINCT FROM NEW.game_id THEN
        RAISE EXCEPTION
            'prediction_market_selections: quote_id % belongs to game_id % but selection is for game_id %',
            NEW.quote_id, quote_game_id, NEW.game_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS pms_quote_game_match ON prediction_market_selections;
CREATE TRIGGER pms_quote_game_match
    BEFORE INSERT ON prediction_market_selections
    FOR EACH ROW
    EXECUTE FUNCTION trg_pms_quote_game_match();

CREATE INDEX IF NOT EXISTS idx_pms_run_id
    ON prediction_market_selections (run_id);

CREATE INDEX IF NOT EXISTS idx_pms_game_id
    ON prediction_market_selections (game_id);


-- ---------------------------------------------------------------------------
-- game_venues: venue, city and state per game (migration 0019)
-- ---------------------------------------------------------------------------
-- Independent of prediction runs (games is overwritten by publish runs).  A
-- missing row means the location is unknown.  Populated by
-- scripts/pipeline/publish_game_venues.py.
CREATE TABLE IF NOT EXISTS game_venues (
    game_id        BIGINT PRIMARY KEY REFERENCES games(game_id) ON DELETE RESTRICT,
    venue_id       BIGINT,
    venue_name     TEXT,
    city           TEXT,
    state          TEXT,
    country_code   TEXT,
    timezone       TEXT,
    neutral_site   BOOLEAN,
    source         TEXT NOT NULL DEFAULT 'cfbd',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_game_venues_venue_id
    ON game_venues (venue_id);

-- ---------------------------------------------------------------------------
-- team_season_stats: pre-game team stats and national ranks (migration 0020)
-- ---------------------------------------------------------------------------
-- Long format; as_of_week N = games completed before week N's slate.  Populated by
-- scripts/pipeline/publish_team_stats.py.
CREATE TABLE IF NOT EXISTS team_season_stats (
    season       INTEGER NOT NULL,
    as_of_week   INTEGER NOT NULL,
    team         TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric       TEXT NOT NULL,
    value        DOUBLE PRECISION,
    n            INTEGER NOT NULL DEFAULT 0,
    games        INTEGER NOT NULL DEFAULT 0,
    rank         INTEGER,
    cohort_size  INTEGER,
    -- Silver dataset version ids (byplay, drives, games, game_outcomes, teams)
    -- that produced the row, so a snapshot is traceable to its exact inputs.
    source_versions JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (season, as_of_week, team, role, metric)
);

CREATE INDEX IF NOT EXISTS idx_team_season_stats_week
    ON team_season_stats (season, as_of_week);

-- ---------------------------------------------------------------------------
-- Matchup data layer v2 (migration 0021): V5 measurements, adjusted values,
-- per-game log and rating decomposition.  Populated by
-- scripts/pipeline/publish_matchup_data.py.  team_rating_components references
-- v5_rating_snapshots, which is therefore defined earlier in this file.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS matchup_data_publications (
    publication_id              TEXT PRIMARY KEY,
    season                      INTEGER NOT NULL,
    lineage                     TEXT NOT NULL CHECK (lineage IN ('intended_update', 'historical_replay')),
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    rating_manifest_uri         TEXT NOT NULL,
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    measurement_manifest_uri    TEXT NOT NULL,
    observations_records_sha    TEXT NOT NULL,
    as_of_weeks                 INTEGER[] NOT NULL,
    rating_scale                JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(rating_scale) = 'object'),
    row_counts                  JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(row_counts) = 'object'),
    payload_sha256              TEXT NOT NULL CHECK (length(payload_sha256) = 64),
    code_sha                    TEXT,
    environment                 TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    published_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (season, lineage, rating_manifest_sha256, payload_sha256)
);

CREATE TABLE IF NOT EXISTS team_game_measurements (
    season                      INTEGER NOT NULL,
    game_id                     BIGINT NOT NULL,
    team                        TEXT NOT NULL,
    unit_role                   TEXT NOT NULL CHECK (unit_role IN ('offense', 'defense')),
    measurement_id              TEXT NOT NULL CHECK (measurement_id IN (
        'eligible_possessions', 'offensive_possession_points', 'ppp', 'eligible_epa',
        'epa_per_possession', 'eligible_scrimmage_plays', 'plays_per_possession',
        'non_offense_points')),
    week                        INTEGER NOT NULL,
    season_type                 TEXT,
    kickoff_utc                 TIMESTAMPTZ,
    opponent                    TEXT NOT NULL,
    side                        TEXT CHECK (side IN ('home', 'away')),
    numerator                   DOUBLE PRECISION,
    denominator                 DOUBLE PRECISION,
    raw_value                   DOUBLE PRECISION,
    usable_exposure             DOUBLE PRECISION,
    exposure_unit               TEXT,
    coverage_status             TEXT NOT NULL CHECK (coverage_status IN ('observed', 'missing')),
    missing_reason              TEXT,
    quality_flags               TEXT,
    timing_class                TEXT,
    rating_usable               BOOLEAN NOT NULL DEFAULT FALSE,
    opponent_fbs                BOOLEAN,
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    source_versions             JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (season, game_id, team, unit_role, measurement_id)
);
CREATE INDEX IF NOT EXISTS idx_team_game_measurements_game
    ON team_game_measurements (season, game_id, team);
CREATE INDEX IF NOT EXISTS idx_team_game_measurements_team_week
    ON team_game_measurements (season, team, week);

CREATE TABLE IF NOT EXISTS team_possession_stats (
    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    team                        TEXT NOT NULL,
    role                        TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric                      TEXT NOT NULL CHECK (metric IN (
        'ppp', 'epa_per_possession', 'epa_per_play', 'plays_per_possession',
        'possessions_per_game', 'non_offense_points_per_game')),
    value                       DOUBLE PRECISION,
    numerator                   DOUBLE PRECISION,
    denominator                 DOUBLE PRECISION,
    n                           DOUBLE PRECISION NOT NULL DEFAULT 0,
    games                       INTEGER NOT NULL DEFAULT 0,
    games_excluded              INTEGER NOT NULL DEFAULT 0,
    excluded                    JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(excluded) = 'array'),
    rank                        INTEGER,
    cohort_size                 INTEGER,
    as_of_cutoff                TIMESTAMPTZ,
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    source_versions             JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (season, as_of_week, team, role, metric)
);
CREATE INDEX IF NOT EXISTS idx_team_possession_stats_week
    ON team_possession_stats (season, as_of_week, team);

CREATE TABLE IF NOT EXISTS team_possession_adjusted (
    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    team                        TEXT NOT NULL,
    role                        TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    measurement_id              TEXT NOT NULL CHECK (measurement_id IN ('ppp', 'epa_per_possession')),
    raw_value                   DOUBLE PRECISION,
    adjusted_value              DOUBLE PRECISION,
    opponent_adjustment         DOUBLE PRECISION,
    adjusted_rank               INTEGER,
    cohort_size                 INTEGER,
    primary_exposure            DOUBLE PRECISION,
    games                       INTEGER NOT NULL DEFAULT 0,
    adjustment_method           TEXT NOT NULL,
    as_of_cutoff                TIMESTAMPTZ,
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (season, as_of_week, team, role, measurement_id)
);
CREATE INDEX IF NOT EXISTS idx_team_possession_adjusted_week
    ON team_possession_adjusted (season, as_of_week, team);

CREATE TABLE IF NOT EXISTS team_rating_components (
    component_id                TEXT PRIMARY KEY,
    v5_snapshot_id              TEXT REFERENCES v5_rating_snapshots(snapshot_id) ON DELETE RESTRICT,
    lineage                     TEXT NOT NULL CHECK (lineage IN ('intended_update', 'historical_replay')),
    candidate_id                TEXT NOT NULL,
    source_manifest_sha256      TEXT NOT NULL CHECK (length(source_manifest_sha256) = 64),
    snapshot_class              TEXT NOT NULL CHECK (snapshot_class IN ('preseason', 'pregame', 'current')),
    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    game_id                     BIGINT,
    cutoff_utc                  TIMESTAMPTZ NOT NULL,
    rating_team                 TEXT NOT NULL,
    team                        TEXT NOT NULL,
    unit_role                   TEXT NOT NULL CHECK (unit_role IN ('offense', 'defense')),
    rating_mean                 DOUBLE PRECISION NOT NULL,
    rating_variance             DOUBLE PRECISION NOT NULL,
    prior_mean                  DOUBLE PRECISION,
    prior_variance              DOUBLE PRECISION,
    prior_weight                DOUBLE PRECISION,
    prior_contribution          DOUBLE PRECISION,
    evidence_weight             DOUBLE PRECISION,
    process_variance            DOUBLE PRECISION,
    k                           DOUBLE PRECISION,
    usable_exposure             DOUBLE PRECISION,
    completed_games             INTEGER,
    evidence                    JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(evidence) = 'array'),
    excluded_observations       JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(excluded_observations) = 'array'),
    prior_detail                JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(prior_detail) = 'object'),
    fallback_reason             TEXT,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_team_rating_components_snapshot
    ON team_rating_components (v5_snapshot_id);
CREATE INDEX IF NOT EXISTS idx_team_rating_components_week
    ON team_rating_components (season, as_of_week, team);


-- Objective outcomes remain independent of any line or prediction run.  The
-- legacy result columns are retained only until the post-Week-1 compatibility
-- migration is complete.
ALTER TABLE game_results
    ADD COLUMN IF NOT EXISTS completion_state TEXT NOT NULL DEFAULT 'completed',
    ADD COLUMN IF NOT EXISTS source_dataset_version_id TEXT;

-- ---------------------------------------------------------------------------
-- Immutable lake catalog and resumable workflow control plane
-- ---------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS catalog;
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS catalog.ingestion_runs (
    ingestion_run_id TEXT PRIMARY KEY,
    provider         TEXT NOT NULL,
    entity           TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('running', 'succeeded', 'failed')),
    request           JSONB NOT NULL CHECK (jsonb_typeof(request) = 'object'),
    started_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at       TIMESTAMPTZ,
    error_category    TEXT,
    error_detail      TEXT
);

CREATE TABLE IF NOT EXISTS catalog.source_captures (
    capture_id          TEXT PRIMARY KEY,
    ingestion_run_id    TEXT REFERENCES catalog.ingestion_runs(ingestion_run_id) ON DELETE RESTRICT,
    provider            TEXT NOT NULL,
    entity              TEXT NOT NULL,
    captured_at         TIMESTAMPTZ NOT NULL,
    effective_at        TIMESTAMPTZ,
    request             JSONB NOT NULL CHECK (jsonb_typeof(request) = 'object'),
    content_sha         TEXT NOT NULL CHECK (length(content_sha) = 64),
    object_sha          TEXT NOT NULL CHECK (length(object_sha) = 64),
    uri                 TEXT NOT NULL,
    row_count           BIGINT NOT NULL CHECK (row_count >= 0),
    provider_api_version TEXT,
    response_metadata   JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(response_metadata) = 'object'),
    state               TEXT NOT NULL DEFAULT 'registered'
        CHECK (state IN ('staged', 'registered', 'quarantined', 'failed')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_source_captures_as_of
    ON catalog.source_captures (provider, entity, captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_captures_content
    ON catalog.source_captures (content_sha);

CREATE TABLE IF NOT EXISTS catalog.source_request_attempts (
    ingestion_run_id TEXT NOT NULL REFERENCES catalog.ingestion_runs(ingestion_run_id) ON DELETE RESTRICT,
    request_sha TEXT NOT NULL CHECK (length(request_sha) = 64),
    attempt INTEGER NOT NULL CHECK (attempt > 0),
    state TEXT NOT NULL CHECK (state IN ('running', 'succeeded', 'failed')),
    capture_id TEXT REFERENCES catalog.source_captures(capture_id) ON DELETE RESTRICT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    error_category TEXT,
    error_detail TEXT,
    PRIMARY KEY (ingestion_run_id, request_sha, attempt)
);
CREATE INDEX IF NOT EXISTS idx_source_request_attempts_run_state
    ON catalog.source_request_attempts (ingestion_run_id, state);

CREATE TABLE IF NOT EXISTS catalog.schema_versions (
    dataset        TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    schema_json    JSONB NOT NULL CHECK (jsonb_typeof(schema_json) = 'object'),
    schema_sha     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (dataset, schema_version)
);

CREATE TABLE IF NOT EXISTS catalog.dataset_versions (
    version_id       TEXT PRIMARY KEY,
    dataset          TEXT NOT NULL,
    tier             TEXT NOT NULL CHECK (tier IN ('bronze', 'silver', 'gold')),
    schema_version   TEXT NOT NULL,
    content_sha      TEXT NOT NULL CHECK (length(content_sha) = 64),
    uri              TEXT NOT NULL,
    manifest_uri     TEXT NOT NULL,
    row_count        BIGINT NOT NULL CHECK (row_count >= 0),
    partitions       JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(partitions) = 'object'),
    as_of            TIMESTAMPTZ NOT NULL,
    code_sha         TEXT,
    config_sha       TEXT,
    identity_version TEXT NOT NULL DEFAULT 'v1'
        CHECK (identity_version IN ('v1', 'dataset_identity_v2')),
    schema_sha       TEXT,
    state            TEXT NOT NULL CHECK (state IN ('staged', 'validated', 'failed', 'quarantined')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (dataset, version_id)
);

CREATE INDEX IF NOT EXISTS idx_dataset_versions_as_of
    ON catalog.dataset_versions (dataset, as_of DESC);
CREATE INDEX IF NOT EXISTS idx_dataset_versions_schema
    ON catalog.dataset_versions (dataset, schema_version, schema_sha);

CREATE TABLE IF NOT EXISTS catalog.dataset_dependencies (
    child_version_id  TEXT NOT NULL REFERENCES catalog.dataset_versions(version_id) ON DELETE RESTRICT,
    parent_version_id TEXT NOT NULL REFERENCES catalog.dataset_versions(version_id) ON DELETE RESTRICT,
    ordinal           INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (child_version_id, parent_version_id),
    UNIQUE (child_version_id, ordinal)
);

CREATE INDEX IF NOT EXISTS idx_dataset_dependencies_parent
    ON catalog.dataset_dependencies (parent_version_id);

CREATE TABLE IF NOT EXISTS catalog.dataset_capture_dependencies (
    child_version_id TEXT NOT NULL REFERENCES catalog.dataset_versions(version_id) ON DELETE RESTRICT,
    capture_id       TEXT NOT NULL REFERENCES catalog.source_captures(capture_id) ON DELETE RESTRICT,
    ordinal          INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (child_version_id, capture_id),
    UNIQUE (child_version_id, ordinal)
);

CREATE INDEX IF NOT EXISTS idx_dataset_capture_dependencies_capture
    ON catalog.dataset_capture_dependencies (capture_id);

CREATE TABLE IF NOT EXISTS catalog.quality_results (
    quality_result_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id        TEXT NOT NULL REFERENCES catalog.dataset_versions(version_id) ON DELETE RESTRICT,
    check_name        TEXT NOT NULL,
    passed            BOOLEAN NOT NULL,
    details           JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object'),
    checked_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (version_id, check_name)
);

CREATE INDEX IF NOT EXISTS idx_quality_results_version
    ON catalog.quality_results (version_id);

CREATE TABLE IF NOT EXISTS catalog.source_reconciliations (
    reconciliation_id TEXT PRIMARY KEY,
    season             INTEGER NOT NULL,
    game_id            BIGINT NOT NULL,
    classification     TEXT NOT NULL CHECK (
        classification IN (
            'exact_match', 'tolerated_difference', 'known_correction',
            'incomplete_source', 'blocking_conflict'
        )
    ),
    blocking           BOOLEAN NOT NULL,
    source_dataset_versions JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(source_dataset_versions) = 'array'),
    details            JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(details) = 'object'),
    reconciled_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (season, game_id, reconciliation_id)
);

CREATE INDEX IF NOT EXISTS idx_source_reconciliations_scope
    ON catalog.source_reconciliations (season, game_id, blocking);

CREATE TABLE IF NOT EXISTS ops.pipeline_runs (
    pipeline_run_id TEXT PRIMARY KEY,
    command         TEXT NOT NULL,
    environment     TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season          INTEGER NOT NULL,
    week            INTEGER,
    state           TEXT NOT NULL CHECK (state IN ('running', 'succeeded', 'failed')),
    input_refs      JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(input_refs) = 'array'),
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    error_category  TEXT,
    error_detail    TEXT,
    definition_json JSONB,
    definition_sha  TEXT,
    lease_owner     TEXT,
    lease_epoch     BIGINT NOT NULL DEFAULT 0,
    lease_expires_at TIMESTAMPTZ,
    heartbeat_at    TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_scope
    ON ops.pipeline_runs (environment, season, week, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_lease
    ON ops.pipeline_runs (environment, season, week, lease_expires_at);

CREATE TABLE IF NOT EXISTS ops.pipeline_steps (
    pipeline_run_id TEXT NOT NULL REFERENCES ops.pipeline_runs(pipeline_run_id) ON DELETE RESTRICT,
    step_name       TEXT NOT NULL,
    ordinal         INTEGER NOT NULL CHECK (ordinal >= 0),
    state           TEXT NOT NULL CHECK (state IN ('pending', 'running', 'succeeded', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    input_refs      JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(input_refs) = 'array'),
    output_refs     JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(output_refs) = 'array'),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ,
    error_category  TEXT,
    error_detail    TEXT,
    definition_sha  TEXT,
    lease_epoch     BIGINT,
    PRIMARY KEY (pipeline_run_id, step_name),
    UNIQUE (pipeline_run_id, ordinal)
);

CREATE TABLE IF NOT EXISTS ops.activation_history (
    activation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    environment   TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season        INTEGER NOT NULL,
    week          INTEGER NOT NULL,
    run_id        TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    action        TEXT NOT NULL CHECK (action IN ('publish', 'freeze', 'score', 'deactivate')),
    activated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata      JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    UNIQUE (run_id, action)
);

CREATE INDEX IF NOT EXISTS idx_activation_history_scope
    ON ops.activation_history (environment, season, week, activated_at DESC);

CREATE TABLE IF NOT EXISTS ops.waivers (
    waiver_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id       TEXT NOT NULL REFERENCES prediction_runs(run_id) ON DELETE RESTRICT,
    waiver_type  TEXT NOT NULL,
    reason       TEXT NOT NULL CHECK (length(reason) > 0),
    recorded_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_waivers_run ON ops.waivers (run_id);

CREATE TABLE IF NOT EXISTS ops.reconciliation_status (
    object_uri       TEXT PRIMARY KEY,
    object_sha256    TEXT NOT NULL CHECK (length(object_sha256) = 64),
    status           TEXT NOT NULL CHECK (status IN ('registered', 'orphaned', 'quarantined')),
    pipeline_run_id  TEXT REFERENCES ops.pipeline_runs(pipeline_run_id) ON DELETE RESTRICT,
    discovered_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reconciled_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS public.prospective_week_records (
    season INTEGER NOT NULL CHECK (season = 2026),
    week INTEGER NOT NULL CHECK (week >= 5),
    run_id TEXT NOT NULL UNIQUE REFERENCES public.prediction_runs(run_id) ON DELETE RESTRICT,
    freeze_receipt_uri TEXT NOT NULL CHECK (length(trim(freeze_receipt_uri)) > 0),
    freeze_receipt_sha256 TEXT NOT NULL CHECK (freeze_receipt_sha256 ~ '^[0-9a-f]{64}$'),
    frozen_at TIMESTAMPTZ NOT NULL,
    first_kickoff_utc TIMESTAMPTZ NOT NULL,
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    PRIMARY KEY (season, week),
    CHECK (frozen_at < first_kickoff_utc)
);
CREATE OR REPLACE FUNCTION public.validate_prospective_week_record()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE run_row public.prediction_runs%ROWTYPE; schedule_kickoff TIMESTAMPTZ; freeze_recorded BOOLEAN;
BEGIN
    SELECT * INTO run_row FROM public.prediction_runs WHERE run_id = NEW.run_id;
    IF NOT FOUND OR run_row.season <> NEW.season OR run_row.week <> NEW.week
       OR run_row.model_id NOT LIKE 'v5-%' OR run_row.state NOT IN ('frozen', 'scored')
       OR run_row.evidence_class <> 'live' OR run_row.frozen_at IS DISTINCT FROM NEW.frozen_at THEN
        RAISE EXCEPTION 'prospective record must reference an authentic same-slate frozen V5 run';
    END IF;
    SELECT MIN(g.start_date) INTO schedule_kickoff
      FROM public.predictions p JOIN public.games g ON g.game_id = p.game_id WHERE p.run_id = NEW.run_id;
    IF schedule_kickoff IS NULL OR NEW.first_kickoff_utc IS DISTINCT FROM schedule_kickoff
       OR NEW.frozen_at >= schedule_kickoff THEN
        RAISE EXCEPTION 'prospective record cutoff does not match the current earliest slate kickoff';
    END IF;
    SELECT EXISTS (SELECT 1 FROM ops.activation_history ah WHERE ah.run_id = NEW.run_id
        AND ah.action = 'freeze' AND ah.season = NEW.season AND ah.week = NEW.week) INTO freeze_recorded;
    IF NOT freeze_recorded THEN RAISE EXCEPTION 'prospective record lacks retained freeze activation evidence'; END IF;
    IF TG_OP = 'UPDATE' AND (NEW.season <> OLD.season OR NEW.week <> OLD.week
        OR NEW.first_kickoff_utc <> OLD.first_kickoff_utc
        OR clock_timestamp() >= LEAST(OLD.first_kickoff_utc, schedule_kickoff)
        OR NEW.run_id = OLD.run_id) THEN
        RAISE EXCEPTION 'prospective replacement is only allowed for the same slate before its earliest kickoff';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER prospective_week_records_validate BEFORE INSERT OR UPDATE ON public.prospective_week_records
    FOR EACH ROW EXECUTE FUNCTION public.validate_prospective_week_record();
CREATE OR REPLACE FUNCTION public.reject_prospective_week_record_delete()
RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'prospective records are append-only'; END; $$;
CREATE TRIGGER prospective_week_records_no_delete BEFORE DELETE ON public.prospective_week_records
    FOR EACH ROW EXECUTE FUNCTION public.reject_prospective_week_record_delete();

CREATE TABLE IF NOT EXISTS ops.v5_release_revocations (
    record_type TEXT NOT NULL CHECK (record_type IN ('bundle_approval', 'intended_update_authorization')),
    record_id TEXT NOT NULL CHECK (length(trim(record_id)) > 0),
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (record_type, record_id)
);
CREATE OR REPLACE FUNCTION ops.validate_v5_release_revocation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, ops AS $$
DECLARE exists_record BOOLEAN;
BEGIN
    IF NEW.record_type = 'bundle_approval' THEN
        SELECT EXISTS (SELECT 1 FROM public.v5_model_bundle_approvals WHERE approval_id = NEW.record_id) INTO exists_record;
    ELSE
        SELECT EXISTS (SELECT 1 FROM public.v5_intended_update_release_authorizations WHERE authorization_id = NEW.record_id) INTO exists_record;
    END IF;
    IF NOT exists_record THEN RAISE EXCEPTION 'revocation references no matching V5 authorization record'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER v5_release_revocations_validate BEFORE INSERT ON ops.v5_release_revocations
    FOR EACH ROW EXECUTE FUNCTION ops.validate_v5_release_revocation();
CREATE OR REPLACE FUNCTION ops.reject_v5_release_revocation_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'V5 release revocations are append-only'; END; $$;
CREATE TRIGGER v5_release_revocations_no_mutation BEFORE UPDATE OR DELETE ON ops.v5_release_revocations
    FOR EACH ROW EXECUTE FUNCTION ops.reject_v5_release_revocation_mutation();

-- Roles are NOLOGIN group roles; deployment-specific login roles inherit one.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cks_web') THEN
        CREATE ROLE cks_web NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cks_pipeline') THEN
        CREATE ROLE cks_pipeline NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cks_migrator') THEN
        CREATE ROLE cks_migrator NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cks_release_authorizer') THEN
        CREATE ROLE cks_release_authorizer NOLOGIN;
    ELSIF (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'cks_release_authorizer') THEN
        RAISE EXCEPTION 'cks_release_authorizer must remain a NOLOGIN group role';
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO cks_web;
GRANT SELECT ON games, game_results, prediction_runs, predictions,
    prediction_grades, market_snapshots, market_quotes, system_stats, historical_model_context,
    current_week, site_week_selections, v5_rating_snapshots,
    prediction_market_selections, game_venues, team_season_stats,
    matchup_data_publications, team_game_measurements, team_possession_stats,
    team_possession_adjusted, team_rating_components TO cks_web;
GRANT USAGE ON SCHEMA public, catalog, ops TO cks_pipeline;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public, catalog, ops TO cks_pipeline;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public, catalog, ops TO cks_pipeline;
GRANT ALL PRIVILEGES ON SCHEMA public, catalog, ops TO cks_migrator;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public, catalog, ops TO cks_migrator;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public, catalog, ops TO cks_migrator;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO cks_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA public, catalog, ops
    GRANT SELECT, INSERT, UPDATE ON TABLES TO cks_pipeline;
-- Approval is owned by the migration/administrative role, never by the
-- operational publisher, even though that role writes other public tables.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON v5_release_policy FROM cks_pipeline;
GRANT SELECT ON v5_release_policy TO cks_pipeline;
REVOKE ALL ON v5_model_bundle_approvals FROM PUBLIC;
REVOKE ALL ON v5_model_bundle_approvals FROM cks_pipeline;
REVOKE ALL ON v5_model_bundle_approvals FROM cks_web;
GRANT SELECT ON v5_model_bundle_approvals TO cks_pipeline;
REVOKE ALL ON v5_intended_update_release_authorizations FROM PUBLIC;
REVOKE ALL ON v5_intended_update_release_authorizations FROM cks_pipeline;
REVOKE ALL ON v5_intended_update_release_authorizations FROM cks_web;
GRANT SELECT ON v5_intended_update_release_authorizations TO cks_pipeline;
REVOKE ALL ON v5_serving_authorizations FROM PUBLIC;
REVOKE ALL ON v5_serving_authorizations FROM cks_pipeline;
REVOKE ALL ON v5_serving_authorizations FROM cks_web;
GRANT SELECT ON v5_serving_authorizations TO cks_pipeline;
REVOKE ALL ON v5_replay_release_authorizations FROM PUBLIC;
REVOKE ALL ON v5_replay_release_authorizations FROM cks_pipeline;
REVOKE ALL ON v5_replay_release_authorizations FROM cks_web;
GRANT SELECT ON v5_replay_release_authorizations TO cks_pipeline;
REVOKE ALL ON public.prospective_week_records FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT, INSERT, UPDATE ON public.prospective_week_records TO cks_pipeline;
GRANT SELECT ON public.prospective_week_records TO cks_web;
REVOKE ALL ON ops.v5_release_revocations FROM PUBLIC, cks_pipeline, cks_web, cks_release_authorizer;
GRANT USAGE ON SCHEMA ops TO cks_release_authorizer;
GRANT SELECT, INSERT ON ops.v5_release_revocations TO cks_release_authorizer;
GRANT SELECT ON ops.v5_release_revocations TO cks_pipeline;

-- ---------------------------------------------------------------------------
-- Views for convenience
-- ---------------------------------------------------------------------------

-- Games with results joined (for historical browse)
CREATE OR REPLACE VIEW games_with_results AS
SELECT
    g.*,
    gr.home_points,
    gr.away_points,
    gr.spread_result,
    gr.total_result
FROM games g
LEFT JOIN game_results gr ON g.game_id = gr.game_id;

-- Season record view (compute from system_stats)
CREATE OR REPLACE VIEW season_record AS
SELECT
    season,
    as_of_week,
    spread_wins,
    spread_losses,
    spread_pushes,
    total_wins,
    total_losses,
    total_pushes,
    CASE
        WHEN (spread_wins + spread_losses) > 0
        THEN ROUND(100.0 * spread_wins / (spread_wins + spread_losses), 1)
        ELSE NULL
    END AS spread_win_pct,
    CASE
        WHEN (total_wins + total_losses) > 0
        THEN ROUND(100.0 * total_wins / (total_wins + total_losses), 1)
        ELSE NULL
    END AS total_win_pct,
    CASE
        WHEN (spread_wins + spread_losses) > 0
        THEN ROUND(100.0 * spread_profit_units / (spread_wins + spread_losses), 1)
        ELSE NULL
    END AS spread_roi,  -- assumes -110 vigorish: ROI = win_pct*(1) - loss_pct*(1.1)
    CASE
        WHEN (total_wins + total_losses) > 0
        THEN ROUND(100.0 * total_profit_units / (total_wins + total_losses), 1)
        ELSE NULL
    END AS total_roi,
    updated_at
FROM system_stats;

-- Canonical serving view follows the same explicit selection as the site.
CREATE OR REPLACE VIEW active_game_predictions AS
WITH selected_runs AS (
    SELECT
        pr.run_id,
        pr.season,
        pr.week,
        pr.state,
        pr.created_at
    FROM site_week_selections sws
    JOIN prediction_runs pr ON pr.run_id = sws.run_id
      AND pr.season = sws.season AND pr.week = sws.week
)
SELECT
    g.game_id,
    g.season,
    g.week,
    g.start_date,
    g.home_team,
    g.away_team,
    p.run_id,
    p.home_team_spread_line,
    p.total_line,
    p.predicted_spread,
    p.predicted_total,
    p.predicted_spread_std_dev,
    p.predicted_total_std_dev,
    p.spread_lean,
    p.total_lean,
    p.edge_spread,
    p.edge_total,
    p.high_confidence,
    p.high_confidence_eligible,
    p.home_completed_games,
    p.away_completed_games,
    p.regime,
    p.spread_model_version,
    p.total_model_version,
    p.market_snapshot_id,
    p.created_at AS prediction_created_at,
    sr.state AS run_state,
    sr.created_at AS run_created_at
FROM selected_runs sr
JOIN predictions p ON p.run_id = sr.run_id
JOIN games g ON g.game_id = p.game_id;

-- Additive season releases. No legacy selection or serving table is changed.
CREATE TABLE IF NOT EXISTS season_release_policies (
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    model_manifest_sha256 TEXT NOT NULL CHECK (model_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    workflow_version TEXT NOT NULL,
    grading_policy_sha256 TEXT NOT NULL CHECK (grading_policy_sha256 ~ '^[0-9a-f]{64}$'),
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    decision_ref TEXT NOT NULL CHECK (length(trim(decision_ref)) > 0),
    installed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (environment, season)
);
CREATE TABLE IF NOT EXISTS season_releases (
    release_id TEXT PRIMARY KEY,
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    model_manifest_sha256 TEXT NOT NULL CHECK (model_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    revision_manifest_sha256 TEXT NOT NULL CHECK (revision_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    workflow_version TEXT NOT NULL,
    grading_policy_sha256 TEXT NOT NULL CHECK (grading_policy_sha256 ~ '^[0-9a-f]{64}$'),
    code_sha TEXT NOT NULL,
    config_sha TEXT NOT NULL,
    run_manifest_uri TEXT NOT NULL,
    run_manifest_sha256 TEXT NOT NULL CHECK (run_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    verification_uri TEXT NOT NULL,
    verification_sha256 TEXT NOT NULL CHECK (verification_sha256 ~ '^[0-9a-f]{64}$'),
    active_week INTEGER NOT NULL CHECK (active_week >= 0),
    status TEXT NOT NULL DEFAULT 'staged' CHECK (status IN ('staged','active','superseded','rolled_back')),
    projection_checks JSONB NOT NULL CHECK (jsonb_typeof(projection_checks) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    activated_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS season_releases_one_active
    ON season_releases (environment, season) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS season_release_history (
    activation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    environment TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    season INTEGER NOT NULL,
    prior_release_id TEXT REFERENCES season_releases(release_id) ON DELETE RESTRICT,
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,
    action TEXT NOT NULL CHECK (action IN ('activate', 'rollback')),
    decision_ref TEXT NOT NULL,
    readback_sha256 TEXT NOT NULL CHECK (readback_sha256 ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS season_release_games (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    game_id              BIGINT NOT NULL,
    season               INTEGER NOT NULL,
    week                 INTEGER NOT NULL,
    start_date           TIMESTAMPTZ NOT NULL,
    home_team            TEXT NOT NULL,
    away_team            TEXT NOT NULL,

    -- Market lines (nullable: FCS games or unavailable lines)
    home_team_spread_line DOUBLE PRECISION,
    total_line            DOUBLE PRECISION,

    -- Model predictions
    predicted_spread       DOUBLE PRECISION,  -- predicted home margin
    predicted_total        DOUBLE PRECISION,
    predicted_spread_std_dev DOUBLE PRECISION,
    predicted_total_std_dev  DOUBLE PRECISION,

    -- Derived leans + edge metrics
    spread_lean            lean_side,         -- 'home' or 'away'
    total_lean             total_side,        -- 'over' or 'under'
    edge_spread            DOUBLE PRECISION,  -- |predicted_spread + home_team_spread_line|
    edge_total             DOUBLE PRECISION,  -- |predicted_total - total_line|
    high_confidence        BOOLEAN NOT NULL DEFAULT FALSE,

    -- Provenance
    source_config          TEXT,              -- e.g., 'conf/weekly_bets/v2_champion.yaml'
    system_name            TEXT,              -- e.g., 'Trench Warfare V2'
    model_id               TEXT,              -- e.g., 'TW-V2-2025'
    inserted_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, game_id)
);

CREATE TABLE IF NOT EXISTS season_release_game_venues (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    game_id        BIGINT NOT NULL,
    venue_id       BIGINT,
    venue_name     TEXT,
    city           TEXT,
    state          TEXT,
    country_code   TEXT,
    timezone       TEXT,
    neutral_site   BOOLEAN,
    source         TEXT NOT NULL DEFAULT 'cfbd',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, game_id)
);

CREATE TABLE IF NOT EXISTS season_release_game_results (
    completion_state TEXT NOT NULL DEFAULT 'completed',
    source_dataset_version_id TEXT,
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    game_id        BIGINT NOT NULL,
    home_points    INTEGER,
    away_points    INTEGER,
    spread_result  bet_result,
    total_result   bet_result,
    scored_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, game_id)
);

CREATE TABLE IF NOT EXISTS season_release_predictions (
    market_snapshot_id TEXT,
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    run_id                    TEXT NOT NULL,
    game_id                   BIGINT NOT NULL,
    home_team_spread_line     DOUBLE PRECISION,
    total_line                DOUBLE PRECISION,
    predicted_spread          DOUBLE PRECISION,
    predicted_total           DOUBLE PRECISION,
    predicted_spread_std_dev  DOUBLE PRECISION,
    predicted_total_std_dev   DOUBLE PRECISION,
    spread_lean               lean_side,
    total_lean                total_side,
    edge_spread               DOUBLE PRECISION,
    edge_total                DOUBLE PRECISION,
    high_confidence           BOOLEAN NOT NULL DEFAULT FALSE,
    high_confidence_eligible  BOOLEAN NOT NULL DEFAULT FALSE,
    home_completed_games      INTEGER NOT NULL DEFAULT 0 CHECK (home_completed_games >= 0),
    away_completed_games      INTEGER NOT NULL DEFAULT 0 CHECK (away_completed_games >= 0),
    regime                    TEXT NOT NULL CHECK (regime IN ('preseason', 'one_game', 'two_games', 'three_games', 'game_1', 'game_2', 'game_3', 'game_4', 'established')),
    spread_model_version      TEXT,
    total_model_version       TEXT,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, run_id, game_id)
);

CREATE TABLE IF NOT EXISTS season_release_prediction_grades (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    run_id             TEXT NOT NULL,
    game_id            BIGINT NOT NULL,
    target             TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    market_snapshot_id TEXT,
    market_quote_id    TEXT,
    side               TEXT NOT NULL CHECK (side IN ('home', 'away', 'over', 'under')),
    result             bet_result NOT NULL,
    profit_units       NUMERIC(10, 4) NOT NULL,
    grading_version    TEXT NOT NULL,
    graded_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, run_id, game_id, target)
);

CREATE TABLE IF NOT EXISTS season_release_market_quotes (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    quote_id       TEXT NOT NULL,
    game_id        BIGINT NOT NULL,
    provider       TEXT NOT NULL,
    captured_at    TIMESTAMPTZ NOT NULL,
    spread         DOUBLE PRECISION,
    total          DOUBLE PRECISION,
    source_capture_id TEXT,
    home_spread_price DOUBLE PRECISION,
    away_spread_price DOUBLE PRECISION,
    over_price     DOUBLE PRECISION,
    under_price    DOUBLE PRECISION,
    quote_updated_at TIMESTAMPTZ,
    source_event_id TEXT,
    CHECK (spread IS NOT NULL OR total IS NOT NULL),
    PRIMARY KEY (release_id, quote_id)
);

CREATE TABLE IF NOT EXISTS season_release_market_snapshots (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    snapshot_id          TEXT NOT NULL,
    game_id              BIGINT NOT NULL,
    captured_at          TIMESTAMPTZ NOT NULL,
    spread               DOUBLE PRECISION,
    total                DOUBLE PRECISION,
    spread_rule          TEXT,
    total_rule           TEXT,
    spread_provider_count INTEGER NOT NULL DEFAULT 0 CHECK (spread_provider_count >= 0),
    total_provider_count  INTEGER NOT NULL DEFAULT 0 CHECK (total_provider_count >= 0),
    source_quote_ids      JSONB NOT NULL DEFAULT '[]'::jsonb,
    policy_version       TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, snapshot_id)
);

CREATE TABLE IF NOT EXISTS season_release_market_snapshot_quotes (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    snapshot_id TEXT NOT NULL,
    quote_id    TEXT NOT NULL,
    target      TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    PRIMARY KEY (release_id, snapshot_id, quote_id, target)
);

CREATE TABLE IF NOT EXISTS season_release_prediction_market_selections (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    run_id          TEXT NOT NULL,
    game_id         BIGINT NOT NULL,
    target          TEXT NOT NULL CHECK (target IN ('spread', 'total')),
    snapshot_id     TEXT NOT NULL,
    quote_id        TEXT NOT NULL,
    side            TEXT NOT NULL CHECK (side IN ('home', 'away', 'over', 'under')),
    point           DOUBLE PRECISION NOT NULL,
    price           DOUBLE PRECISION NOT NULL,
    edge            DOUBLE PRECISION NOT NULL CHECK (edge >= 0),
    policy_version  TEXT NOT NULL CHECK (length(trim(policy_version)) > 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, run_id, game_id, target)
);

CREATE TABLE IF NOT EXISTS season_release_system_stats (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season         INTEGER NOT NULL,
    as_of_week     INTEGER NOT NULL,
    spread_wins    INTEGER NOT NULL DEFAULT 0,
    spread_losses  INTEGER NOT NULL DEFAULT 0,
    spread_pushes  INTEGER NOT NULL DEFAULT 0,
    total_wins     INTEGER NOT NULL DEFAULT 0,
    total_losses   INTEGER NOT NULL DEFAULT 0,
    total_pushes   INTEGER NOT NULL DEFAULT 0,
    spread_profit_units NUMERIC(12, 4) NOT NULL DEFAULT 0,
    total_profit_units  NUMERIC(12, 4) NOT NULL DEFAULT 0,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, season)
);

CREATE TABLE IF NOT EXISTS season_release_v5_rating_snapshots (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    snapshot_id TEXT NOT NULL,
    source_run_id TEXT NOT NULL,
    source_manifest_sha256 TEXT NOT NULL CHECK (length(source_manifest_sha256) = 64),
    team TEXT NOT NULL,
    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    game_id BIGINT,
    snapshot_class TEXT NOT NULL CHECK (snapshot_class IN ('pregame', 'current')),
    cutoff_utc TIMESTAMPTZ NOT NULL,
    offense_rating DOUBLE PRECISION NOT NULL,
    offense_variance DOUBLE PRECISION NOT NULL,
    defense_rating DOUBLE PRECISION NOT NULL,
    defense_variance DOUBLE PRECISION NOT NULL,
    overall_rating DOUBLE PRECISION NOT NULL,
    overall_variance DOUBLE PRECISION NOT NULL,
    fallback_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, snapshot_id)
);

CREATE TABLE IF NOT EXISTS season_release_team_season_stats (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season       INTEGER NOT NULL,
    as_of_week   INTEGER NOT NULL,
    team         TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric       TEXT NOT NULL,
    value        DOUBLE PRECISION,
    n            INTEGER NOT NULL DEFAULT 0,
    games        INTEGER NOT NULL DEFAULT 0,
    rank         INTEGER,
    cohort_size  INTEGER,
    -- Silver dataset version ids (byplay, drives, games, game_outcomes, teams)
    -- that produced the row, so a snapshot is traceable to its exact inputs.
    source_versions JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, season, as_of_week, team, role, metric)
);

CREATE TABLE IF NOT EXISTS season_release_matchup_data_publications (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    publication_id              TEXT NOT NULL,
    season                      INTEGER NOT NULL,
    lineage                     TEXT NOT NULL CHECK (lineage IN ('intended_update', 'historical_replay')),
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    rating_manifest_uri         TEXT NOT NULL,
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    measurement_manifest_uri    TEXT NOT NULL,
    observations_records_sha    TEXT NOT NULL,
    as_of_weeks                 INTEGER[] NOT NULL,
    rating_scale                JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(rating_scale) = 'object'),
    row_counts                  JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(row_counts) = 'object'),
    payload_sha256              TEXT NOT NULL CHECK (length(payload_sha256) = 64),
    code_sha                    TEXT,
    environment                 TEXT NOT NULL CHECK (environment IN ('preview', 'production')),
    published_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, publication_id)
);

CREATE TABLE IF NOT EXISTS season_release_team_game_measurements (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                      INTEGER NOT NULL,
    game_id                     BIGINT NOT NULL,
    team                        TEXT NOT NULL,
    unit_role                   TEXT NOT NULL CHECK (unit_role IN ('offense', 'defense')),
    measurement_id              TEXT NOT NULL CHECK (measurement_id IN (
        'eligible_possessions', 'offensive_possession_points', 'ppp', 'eligible_epa',
        'epa_per_possession', 'eligible_scrimmage_plays', 'plays_per_possession',
        'non_offense_points')),
    week                        INTEGER NOT NULL,
    season_type                 TEXT,
    kickoff_utc                 TIMESTAMPTZ,
    opponent                    TEXT NOT NULL,
    side                        TEXT CHECK (side IN ('home', 'away')),
    numerator                   DOUBLE PRECISION,
    denominator                 DOUBLE PRECISION,
    raw_value                   DOUBLE PRECISION,
    usable_exposure             DOUBLE PRECISION,
    exposure_unit               TEXT,
    coverage_status             TEXT NOT NULL CHECK (coverage_status IN ('observed', 'missing')),
    missing_reason              TEXT,
    quality_flags               TEXT,
    timing_class                TEXT,
    rating_usable               BOOLEAN NOT NULL DEFAULT FALSE,
    opponent_fbs                BOOLEAN,
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    source_versions             JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, season, game_id, team, unit_role, measurement_id)
);

CREATE TABLE IF NOT EXISTS season_release_team_possession_stats (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    team                        TEXT NOT NULL,
    role                        TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric                      TEXT NOT NULL CHECK (metric IN (
        'ppp', 'epa_per_possession', 'epa_per_play', 'plays_per_possession',
        'possessions_per_game', 'non_offense_points_per_game')),
    value                       DOUBLE PRECISION,
    numerator                   DOUBLE PRECISION,
    denominator                 DOUBLE PRECISION,
    n                           DOUBLE PRECISION NOT NULL DEFAULT 0,
    games                       INTEGER NOT NULL DEFAULT 0,
    games_excluded              INTEGER NOT NULL DEFAULT 0,
    excluded                    JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(excluded) = 'array'),
    rank                        INTEGER,
    cohort_size                 INTEGER,
    as_of_cutoff                TIMESTAMPTZ,
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    source_versions             JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_versions) = 'object'),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, season, as_of_week, team, role, metric)
);

CREATE TABLE IF NOT EXISTS season_release_team_possession_adjusted (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    team                        TEXT NOT NULL,
    role                        TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    measurement_id              TEXT NOT NULL CHECK (measurement_id IN ('ppp', 'epa_per_possession')),
    raw_value                   DOUBLE PRECISION,
    adjusted_value              DOUBLE PRECISION,
    opponent_adjustment         DOUBLE PRECISION,
    adjusted_rank               INTEGER,
    cohort_size                 INTEGER,
    primary_exposure            DOUBLE PRECISION,
    games                       INTEGER NOT NULL DEFAULT 0,
    adjustment_method           TEXT NOT NULL,
    as_of_cutoff                TIMESTAMPTZ,
    rating_manifest_sha256      TEXT NOT NULL CHECK (length(rating_manifest_sha256) = 64),
    measurement_manifest_sha256 TEXT NOT NULL CHECK (length(measurement_manifest_sha256) = 64),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, season, as_of_week, team, role, measurement_id)
);

CREATE TABLE IF NOT EXISTS season_release_team_rating_components (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    component_id                TEXT NOT NULL,
    v5_snapshot_id              TEXT,
    lineage                     TEXT NOT NULL CHECK (lineage IN ('intended_update', 'historical_replay')),
    candidate_id                TEXT NOT NULL,
    source_manifest_sha256      TEXT NOT NULL CHECK (length(source_manifest_sha256) = 64),
    snapshot_class              TEXT NOT NULL CHECK (snapshot_class IN ('preseason', 'pregame', 'current')),
    season                      INTEGER NOT NULL,
    as_of_week                  INTEGER NOT NULL,
    game_id                     BIGINT,
    cutoff_utc                  TIMESTAMPTZ NOT NULL,
    rating_team                 TEXT NOT NULL,
    team                        TEXT NOT NULL,
    unit_role                   TEXT NOT NULL CHECK (unit_role IN ('offense', 'defense')),
    rating_mean                 DOUBLE PRECISION NOT NULL,
    rating_variance             DOUBLE PRECISION NOT NULL,
    prior_mean                  DOUBLE PRECISION,
    prior_variance              DOUBLE PRECISION,
    prior_weight                DOUBLE PRECISION,
    prior_contribution          DOUBLE PRECISION,
    evidence_weight             DOUBLE PRECISION,
    process_variance            DOUBLE PRECISION,
    k                           DOUBLE PRECISION,
    usable_exposure             DOUBLE PRECISION,
    completed_games             INTEGER,
    evidence                    JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(evidence) = 'array'),
    excluded_observations       JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(excluded_observations) = 'array'),
    prior_detail                JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(prior_detail) = 'object'),
    fallback_reason             TEXT,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, component_id)
);

CREATE TABLE IF NOT EXISTS season_release_site_week_selections (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season INTEGER NOT NULL,
    week INTEGER NOT NULL,
    run_id TEXT NOT NULL,
    selected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason TEXT NOT NULL,
    PRIMARY KEY (release_id, season, week)
);

-- SECURITY DEFINER: the staged-release row lock (FOR KEY SHARE) needs UPDATE
-- privilege on season_releases, which the pipeline deliberately does not hold.
CREATE OR REPLACE FUNCTION reject_season_projection_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'season release projections are immutable'; END IF;
    PERFORM 1 FROM season_releases WHERE release_id = NEW.release_id AND status = 'staged' FOR KEY SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'projection insert requires a staged release'; END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS immutable_projection ON season_release_games;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_games
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_game_venues;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_game_venues
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_game_results;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_game_results
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_predictions;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_predictions
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_prediction_grades;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_prediction_grades
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_market_quotes;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_market_quotes
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_market_snapshots;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_market_snapshots
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_market_snapshot_quotes;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_market_snapshot_quotes
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_prediction_market_selections;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_prediction_market_selections
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_system_stats;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_system_stats
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_v5_rating_snapshots;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_v5_rating_snapshots
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_season_stats;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_season_stats
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_matchup_data_publications;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_matchup_data_publications
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_game_measurements;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_game_measurements
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_possession_stats;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_possession_stats
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_possession_adjusted;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_possession_adjusted
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_rating_components;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_rating_components
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_site_week_selections;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_site_week_selections
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();

REVOKE ALL ON season_release_policies FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_release_policies TO cks_pipeline;
-- Explicit revokes first: the schema's ALTER DEFAULT PRIVILEGES would otherwise
-- leave cks_pipeline SELECT/INSERT/UPDATE and cks_web SELECT on every new table.
REVOKE ALL ON season_releases, season_release_history FROM PUBLIC, cks_pipeline, cks_web;
REVOKE ALL ON SEQUENCE season_release_history_activation_id_seq FROM PUBLIC, cks_pipeline, cks_web;
REVOKE ALL ON season_release_games, season_release_game_venues, season_release_game_results,
    season_release_predictions, season_release_prediction_grades, season_release_market_quotes,
    season_release_market_snapshots, season_release_market_snapshot_quotes,
    season_release_prediction_market_selections, season_release_system_stats,
    season_release_v5_rating_snapshots, season_release_team_season_stats,
    season_release_matchup_data_publications, season_release_team_game_measurements,
    season_release_team_possession_stats, season_release_team_possession_adjusted,
    season_release_team_rating_components, season_release_site_week_selections
    FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_releases TO cks_web;
-- The pipeline stages releases; it activates only through activate_season_release().
GRANT SELECT, INSERT ON season_releases TO cks_pipeline;
GRANT SELECT ON season_release_history TO cks_pipeline;
GRANT SELECT ON season_release_games TO cks_web;
GRANT SELECT, INSERT ON season_release_games TO cks_pipeline;
GRANT SELECT ON season_release_game_venues TO cks_web;
GRANT SELECT, INSERT ON season_release_game_venues TO cks_pipeline;
GRANT SELECT ON season_release_game_results TO cks_web;
GRANT SELECT, INSERT ON season_release_game_results TO cks_pipeline;
GRANT SELECT ON season_release_predictions TO cks_web;
GRANT SELECT, INSERT ON season_release_predictions TO cks_pipeline;
GRANT SELECT ON season_release_prediction_grades TO cks_web;
GRANT SELECT, INSERT ON season_release_prediction_grades TO cks_pipeline;
GRANT SELECT ON season_release_market_quotes TO cks_web;
GRANT SELECT, INSERT ON season_release_market_quotes TO cks_pipeline;
GRANT SELECT ON season_release_market_snapshots TO cks_web;
GRANT SELECT, INSERT ON season_release_market_snapshots TO cks_pipeline;
GRANT SELECT ON season_release_market_snapshot_quotes TO cks_web;
GRANT SELECT, INSERT ON season_release_market_snapshot_quotes TO cks_pipeline;
GRANT SELECT ON season_release_prediction_market_selections TO cks_web;
GRANT SELECT, INSERT ON season_release_prediction_market_selections TO cks_pipeline;
GRANT SELECT ON season_release_system_stats TO cks_web;
GRANT SELECT, INSERT ON season_release_system_stats TO cks_pipeline;
GRANT SELECT ON season_release_v5_rating_snapshots TO cks_web;
GRANT SELECT, INSERT ON season_release_v5_rating_snapshots TO cks_pipeline;
GRANT SELECT ON season_release_team_season_stats TO cks_web;
GRANT SELECT, INSERT ON season_release_team_season_stats TO cks_pipeline;
GRANT SELECT ON season_release_matchup_data_publications TO cks_web;
GRANT SELECT, INSERT ON season_release_matchup_data_publications TO cks_pipeline;
GRANT SELECT ON season_release_team_game_measurements TO cks_web;
GRANT SELECT, INSERT ON season_release_team_game_measurements TO cks_pipeline;
GRANT SELECT ON season_release_team_possession_stats TO cks_web;
GRANT SELECT, INSERT ON season_release_team_possession_stats TO cks_pipeline;
GRANT SELECT ON season_release_team_possession_adjusted TO cks_web;
GRANT SELECT, INSERT ON season_release_team_possession_adjusted TO cks_pipeline;
GRANT SELECT ON season_release_team_rating_components TO cks_web;
GRANT SELECT, INSERT ON season_release_team_rating_components TO cks_pipeline;
GRANT SELECT ON season_release_site_week_selections TO cks_web;
GRANT SELECT, INSERT ON season_release_site_week_selections TO cks_pipeline;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'season_release_predictions_run_fk' AND conrelid = 'season_release_predictions'::regclass) THEN
  ALTER TABLE season_release_predictions ADD CONSTRAINT season_release_predictions_run_fk FOREIGN KEY (run_id) REFERENCES prediction_runs(run_id) ON DELETE RESTRICT;
 END IF;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'season_release_prediction_grades_run_fk' AND conrelid = 'season_release_prediction_grades'::regclass) THEN
  ALTER TABLE season_release_prediction_grades ADD CONSTRAINT season_release_prediction_grades_run_fk FOREIGN KEY (run_id) REFERENCES prediction_runs(run_id) ON DELETE RESTRICT;
 END IF;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'season_release_prediction_market_selections_run_fk' AND conrelid = 'season_release_prediction_market_selections'::regclass) THEN
  ALTER TABLE season_release_prediction_market_selections ADD CONSTRAINT season_release_prediction_market_selections_run_fk FOREIGN KEY (run_id) REFERENCES prediction_runs(run_id) ON DELETE RESTRICT;
 END IF;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'season_release_site_week_selections_run_fk' AND conrelid = 'season_release_site_week_selections'::regclass) THEN
  ALTER TABLE season_release_site_week_selections ADD CONSTRAINT season_release_site_week_selections_run_fk FOREIGN KEY (run_id) REFERENCES prediction_runs(run_id) ON DELETE RESTRICT;
 END IF;
END $$;

-- Pipeline sessions are identified by session_user, which stays the login role
-- inside activate_season_release() (where current_user is the definer).
CREATE OR REPLACE FUNCTION validate_season_release_transition()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    policy season_release_policies%ROWTYPE;
    pipeline_login TEXT;
BEGIN
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'season releases are retained'; END IF;
    pipeline_login := CASE WHEN NEW.environment = 'preview' THEN 'cks_preview_pipeline' ELSE 'cks_prod_pipeline' END;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'staged' THEN RAISE EXCEPTION 'release must be staged first'; END IF;
        IF (session_user LIKE '%_pipeline' OR current_user LIKE '%_pipeline')
           AND (session_user <> pipeline_login OR current_user <> session_user) THEN
            RAISE EXCEPTION 'wrong release environment role';
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'status' - 'activated_at') IS DISTINCT FROM
       (to_jsonb(OLD) - 'status' - 'activated_at') THEN
        RAISE EXCEPTION 'release manifest and verification are immutable';
    END IF;
    IF session_user LIKE '%_pipeline' OR current_user LIKE '%_pipeline' THEN
        IF session_user <> pipeline_login THEN RAISE EXCEPTION 'wrong release environment role'; END IF;
        IF NOT ((OLD.status = 'staged' AND NEW.status = 'active')
             OR (OLD.status = 'active' AND NEW.status = 'superseded')) THEN
            RAISE EXCEPTION 'pipeline may not roll back releases';
        END IF;
        IF NEW.status = 'active' THEN
            SELECT * INTO policy FROM season_release_policies
              WHERE environment = NEW.environment AND season = NEW.season;
            IF NOT FOUND OR NOT policy.enabled
               OR policy.model_manifest_sha256 <> NEW.model_manifest_sha256
               OR policy.workflow_version <> NEW.workflow_version
               OR policy.grading_policy_sha256 <> NEW.grading_policy_sha256 THEN
                RAISE EXCEPTION 'owner policy does not authorize this release';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS season_release_transition ON season_releases;
CREATE TRIGGER season_release_transition BEFORE INSERT OR UPDATE OR DELETE ON season_releases
    FOR EACH ROW EXECUTE FUNCTION validate_season_release_transition();
CREATE OR REPLACE FUNCTION reject_season_release_history_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'season release history is append-only'; END;
$$;
DROP TRIGGER IF EXISTS season_release_history_immutable ON season_release_history;
CREATE TRIGGER season_release_history_immutable BEFORE UPDATE OR DELETE ON season_release_history
    FOR EACH ROW EXECUTE FUNCTION reject_season_release_history_mutation();

-- The only pipeline activation path. Runs as the owner so the pipeline needs no
-- UPDATE on season_releases, no INSERT on history and no policy row lock grant;
-- session_user is still the caller's login and must match the environment.
CREATE OR REPLACE FUNCTION activate_season_release(
    p_release_id TEXT, p_expected_previous_release_id TEXT, p_readback_sha256 TEXT)
RETURNS TEXT LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    candidate public.season_releases%ROWTYPE;
    policy public.season_release_policies%ROWTYPE;
    previous TEXT;
BEGIN
    SELECT * INTO candidate FROM public.season_releases WHERE release_id = p_release_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'release does not exist'; END IF;
    IF session_user <> (CASE WHEN candidate.environment = 'preview' THEN 'cks_preview_pipeline' ELSE 'cks_prod_pipeline' END) THEN
        RAISE EXCEPTION 'wrong release environment role';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'season-release:' || candidate.environment || ':' || candidate.season, 0));
    SELECT * INTO policy FROM public.season_release_policies
      WHERE environment = candidate.environment AND season = candidate.season FOR SHARE;
    IF NOT FOUND OR NOT policy.enabled
       OR policy.model_manifest_sha256 <> candidate.model_manifest_sha256
       OR policy.workflow_version <> candidate.workflow_version
       OR policy.grading_policy_sha256 <> candidate.grading_policy_sha256 THEN
        RAISE EXCEPTION 'owner policy does not authorize this release';
    END IF;
    SELECT * INTO candidate FROM public.season_releases WHERE release_id = p_release_id FOR UPDATE;
    IF candidate.status <> 'staged' THEN RAISE EXCEPTION 'candidate has invalid activation status'; END IF;
    SELECT release_id INTO previous FROM public.season_releases
      WHERE environment = candidate.environment AND season = candidate.season AND status = 'active' FOR UPDATE;
    IF previous IS DISTINCT FROM p_expected_previous_release_id THEN
        RAISE EXCEPTION 'active release changed since review';
    END IF;
    IF previous IS NOT NULL THEN
        UPDATE public.season_releases SET status = 'superseded' WHERE release_id = previous;
    END IF;
    UPDATE public.season_releases SET status = 'active', activated_at = pg_catalog.now()
      WHERE release_id = p_release_id;
    INSERT INTO public.season_release_history
        (environment, season, prior_release_id, release_id, action, decision_ref, readback_sha256)
      VALUES (candidate.environment, candidate.season, previous, p_release_id, 'activate',
              policy.decision_ref, p_readback_sha256);
    RETURN previous;
END;
$$;
REVOKE ALL ON FUNCTION activate_season_release(TEXT, TEXT, TEXT) FROM PUBLIC, cks_pipeline, cks_web;
GRANT EXECUTE ON FUNCTION activate_season_release(TEXT, TEXT, TEXT) TO cks_pipeline;
REVOKE ALL ON FUNCTION reject_season_projection_mutation() FROM PUBLIC, cks_pipeline, cks_web;

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'season_release_selection_slate_fk' AND conrelid = 'season_release_site_week_selections'::regclass) THEN
  ALTER TABLE season_release_site_week_selections ADD CONSTRAINT season_release_selection_slate_fk
    FOREIGN KEY (season, week, run_id) REFERENCES prediction_runs(season, week, run_id) ON DELETE RESTRICT;
 END IF;
END $$;

-- Release-scoped links the legacy serving tables enforce, as composite keys on
-- (release_id, ...). Deferred so a release inserts in any order; staging runs
-- SET CONSTRAINTS ALL IMMEDIATE before readback. MATCH SIMPLE skips NULL links.
DO $$
DECLARE
    link TEXT[];
BEGIN
    FOREACH link SLICE 1 IN ARRAY ARRAY[
        ['season_release_market_quotes', 'season_release_market_quotes_game_key',
         'UNIQUE (release_id, quote_id, game_id)'],
        ['season_release_game_venues', 'season_release_game_venues_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_game_results', 'season_release_game_results_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_predictions', 'season_release_predictions_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_predictions', 'season_release_predictions_snapshot_fk',
         'FOREIGN KEY (release_id, market_snapshot_id) REFERENCES season_release_market_snapshots (release_id, snapshot_id)'],
        ['season_release_prediction_grades', 'season_release_prediction_grades_prediction_fk',
         'FOREIGN KEY (release_id, run_id, game_id) REFERENCES season_release_predictions (release_id, run_id, game_id)'],
        ['season_release_prediction_grades', 'season_release_prediction_grades_snapshot_fk',
         'FOREIGN KEY (release_id, market_snapshot_id) REFERENCES season_release_market_snapshots (release_id, snapshot_id)'],
        ['season_release_prediction_grades', 'season_release_prediction_grades_quote_fk',
         'FOREIGN KEY (release_id, market_quote_id) REFERENCES season_release_market_quotes (release_id, quote_id)'],
        ['season_release_market_quotes', 'season_release_market_quotes_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_market_snapshots', 'season_release_market_snapshots_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_market_snapshot_quotes', 'season_release_market_snapshot_quotes_snapshot_fk',
         'FOREIGN KEY (release_id, snapshot_id) REFERENCES season_release_market_snapshots (release_id, snapshot_id)'],
        ['season_release_market_snapshot_quotes', 'season_release_market_snapshot_quotes_quote_fk',
         'FOREIGN KEY (release_id, quote_id) REFERENCES season_release_market_quotes (release_id, quote_id)'],
        ['season_release_prediction_market_selections', 'season_release_selections_game_fk',
         'FOREIGN KEY (release_id, game_id) REFERENCES season_release_games (release_id, game_id)'],
        ['season_release_prediction_market_selections', 'season_release_selections_prediction_fk',
         'FOREIGN KEY (release_id, run_id, game_id) REFERENCES season_release_predictions (release_id, run_id, game_id)'],
        ['season_release_prediction_market_selections', 'season_release_selections_snapshot_fk',
         'FOREIGN KEY (release_id, snapshot_id) REFERENCES season_release_market_snapshots (release_id, snapshot_id)'],
        ['season_release_prediction_market_selections', 'season_release_selections_quote_game_fk',
         'FOREIGN KEY (release_id, quote_id, game_id) REFERENCES season_release_market_quotes (release_id, quote_id, game_id)'],
        ['season_release_team_rating_components', 'season_release_team_rating_components_snapshot_fk',
         'FOREIGN KEY (release_id, v5_snapshot_id) REFERENCES season_release_v5_rating_snapshots (release_id, snapshot_id)']
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conname = link[2] AND conrelid = link[1]::regclass) THEN
            EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I %s%s', link[1], link[2], link[3],
                CASE WHEN link[3] LIKE 'FOREIGN KEY%'
                     THEN ' MATCH SIMPLE DEFERRABLE INITIALLY DEFERRED' ELSE '' END);
        END IF;
    END LOOP;
END $$;
-- Weekly team-chart projections (charts_v1). Additive: no existing table, grant or
-- release changes. Live copies mirror the release tables without release_id.
CREATE TABLE IF NOT EXISTS team_season_roster (
    season     INTEGER NOT NULL,
    team       TEXT NOT NULL,
    conference TEXT,
    PRIMARY KEY (season, team)
);

CREATE TABLE IF NOT EXISTS team_game_stats (
    season          INTEGER NOT NULL,
    week            INTEGER NOT NULL,
    game_id         BIGINT NOT NULL,
    team            TEXT NOT NULL,
    opponent        TEXT NOT NULL,
    site            TEXT NOT NULL CHECK (site IN ('home', 'away', 'neutral')),
    points_for      INTEGER NOT NULL,
    points_against  INTEGER NOT NULL,
    off_plays       INTEGER NOT NULL,
    off_success_n   INTEGER NOT NULL,
    off_success_sum DOUBLE PRECISION NOT NULL,
    off_epa_n       INTEGER NOT NULL,
    off_epa_sum     DOUBLE PRECISION NOT NULL,
    def_plays       INTEGER NOT NULL,
    def_success_n   INTEGER NOT NULL,
    def_success_sum DOUBLE PRECISION NOT NULL,
    def_epa_n       INTEGER NOT NULL,
    def_epa_sum     DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (season, game_id, team)
);

CREATE TABLE IF NOT EXISTS team_adjusted_epa (
    season                INTEGER NOT NULL,
    as_of_week            INTEGER NOT NULL,
    team                  TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    raw_epa_per_play      DOUBLE PRECISION NOT NULL,
    venue_correction      DOUBLE PRECISION NOT NULL,
    neutral_epa_per_play  DOUBLE PRECISION NOT NULL,
    opponent_adjustment   DOUBLE PRECISION NOT NULL,
    adjusted_epa_per_play DOUBLE PRECISION NOT NULL,
    venue_coefficient     DOUBLE PRECISION NOT NULL,
    venue_identified      BOOLEAN NOT NULL,
    epa_n                 INTEGER NOT NULL,
    games                 INTEGER NOT NULL,
    adjusted_rank         INTEGER NOT NULL,
    cohort_size           INTEGER NOT NULL,
    adjustment_method     TEXT NOT NULL,
    PRIMARY KEY (season, as_of_week, team, role)
);

CREATE TABLE IF NOT EXISTS season_release_team_season_roster (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season     INTEGER NOT NULL,
    team       TEXT NOT NULL,
    conference TEXT,
    PRIMARY KEY (release_id, season, team)
);

CREATE TABLE IF NOT EXISTS season_release_team_game_stats (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season          INTEGER NOT NULL,
    week            INTEGER NOT NULL,
    game_id         BIGINT NOT NULL,
    team            TEXT NOT NULL,
    opponent        TEXT NOT NULL,
    site            TEXT NOT NULL CHECK (site IN ('home', 'away', 'neutral')),
    points_for      INTEGER NOT NULL,
    points_against  INTEGER NOT NULL,
    off_plays       INTEGER NOT NULL,
    off_success_n   INTEGER NOT NULL,
    off_success_sum DOUBLE PRECISION NOT NULL,
    off_epa_n       INTEGER NOT NULL,
    off_epa_sum     DOUBLE PRECISION NOT NULL,
    def_plays       INTEGER NOT NULL,
    def_success_n   INTEGER NOT NULL,
    def_success_sum DOUBLE PRECISION NOT NULL,
    def_epa_n       INTEGER NOT NULL,
    def_epa_sum     DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (release_id, season, game_id, team)
);

CREATE TABLE IF NOT EXISTS season_release_team_adjusted_epa (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                INTEGER NOT NULL,
    as_of_week            INTEGER NOT NULL,
    team                  TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    raw_epa_per_play      DOUBLE PRECISION NOT NULL,
    venue_correction      DOUBLE PRECISION NOT NULL,
    neutral_epa_per_play  DOUBLE PRECISION NOT NULL,
    opponent_adjustment   DOUBLE PRECISION NOT NULL,
    adjusted_epa_per_play DOUBLE PRECISION NOT NULL,
    venue_coefficient     DOUBLE PRECISION NOT NULL,
    venue_identified      BOOLEAN NOT NULL,
    epa_n                 INTEGER NOT NULL,
    games                 INTEGER NOT NULL,
    adjusted_rank         INTEGER NOT NULL,
    cohort_size           INTEGER NOT NULL,
    adjustment_method     TEXT NOT NULL,
    PRIMARY KEY (release_id, season, as_of_week, team, role)
);

DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_season_roster;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_season_roster
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_game_stats;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_game_stats
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_adjusted_epa;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_adjusted_epa
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();

-- Explicit revokes first, as in 0025: default privileges would otherwise leave
-- cks_pipeline SELECT/INSERT/UPDATE and cks_web SELECT on every new table. The live
-- copies are never read or written by the application (chart queries use release
-- CTEs that shadow them), so only the owner keeps access to them.
REVOKE ALL ON team_season_roster, team_game_stats, team_adjusted_epa
    FROM PUBLIC, cks_pipeline, cks_web;
REVOKE ALL ON season_release_team_season_roster,
    season_release_team_game_stats,
    season_release_team_adjusted_epa
    FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_release_team_season_roster TO cks_web;
GRANT SELECT, INSERT ON season_release_team_season_roster TO cks_pipeline;
GRANT SELECT ON season_release_team_game_stats TO cks_web;
GRANT SELECT, INSERT ON season_release_team_game_stats TO cks_pipeline;
GRANT SELECT ON season_release_team_adjusted_epa TO cks_web;
GRANT SELECT, INSERT ON season_release_team_adjusted_epa TO cks_pipeline;
-- Team-game yardage projection (charts_v2). Additive: no existing table, grant or
-- release changes, so retained charts_v1 releases read back unchanged. The live
-- copy mirrors the release table without release_id.
CREATE TABLE IF NOT EXISTS team_game_yardage (
    season                INTEGER NOT NULL,
    game_id               BIGINT NOT NULL,
    team                  TEXT NOT NULL,
    off_yards_n           INTEGER NOT NULL,
    off_explosive_n       INTEGER NOT NULL,
    off_success_yards_n   INTEGER NOT NULL,
    off_success_yards_sum DOUBLE PRECISION NOT NULL,
    def_yards_n           INTEGER NOT NULL,
    def_explosive_n       INTEGER NOT NULL,
    def_success_yards_n   INTEGER NOT NULL,
    def_success_yards_sum DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (season, game_id, team)
);

CREATE TABLE IF NOT EXISTS season_release_team_game_yardage (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                INTEGER NOT NULL,
    game_id               BIGINT NOT NULL,
    team                  TEXT NOT NULL,
    off_yards_n           INTEGER NOT NULL,
    off_explosive_n       INTEGER NOT NULL,
    off_success_yards_n   INTEGER NOT NULL,
    off_success_yards_sum DOUBLE PRECISION NOT NULL,
    def_yards_n           INTEGER NOT NULL,
    def_explosive_n       INTEGER NOT NULL,
    def_success_yards_n   INTEGER NOT NULL,
    def_success_yards_sum DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (release_id, season, game_id, team)
);

DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_game_yardage;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_game_yardage
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();

-- Explicit revokes first, as in 0025 and 0026: default privileges would otherwise
-- leave cks_pipeline SELECT/INSERT/UPDATE and cks_web SELECT on every new table.
-- The live copy is never read or written by the application, so only the owner
-- keeps access to it.
REVOKE ALL ON team_game_yardage FROM PUBLIC, cks_pipeline, cks_web;
REVOKE ALL ON season_release_team_game_yardage FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_release_team_game_yardage TO cks_web;
GRANT SELECT, INSERT ON season_release_team_game_yardage TO cks_pipeline;
-- Team résumé projection (SOS, SOR, WAA) per rating period. Additive: no existing
-- table, grant or release changes, so retained releases read back unchanged and
-- simply carry no rows here. Keyed by the period id the served v5 rating snapshots
-- use: 'preseason' or '<rating source sha256>@<cutoff ISO-8601, milliseconds, Z>'.
CREATE TABLE IF NOT EXISTS season_release_team_resume (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    period_id              TEXT NOT NULL,
    cutoff_utc             TIMESTAMPTZ NOT NULL,
    post_week              INTEGER,
    team                   TEXT NOT NULL,
    overall_rank           INTEGER NOT NULL CHECK (overall_rank >= 1),
    completed_games        INTEGER NOT NULL CHECK (completed_games >= 0),
    scheduled_games        INTEGER NOT NULL CHECK (scheduled_games >= completed_games),
    wins                   INTEGER NOT NULL CHECK (wins >= 0),
    losses                 INTEGER NOT NULL CHECK (losses >= 0),
    elite_reference_size   INTEGER NOT NULL CHECK (elite_reference_size >= 1),
    elite_reference_kind   TEXT NOT NULL CHECK (elite_reference_kind IN ('top25_excluding_self', 'top25')),
    average_reference_size INTEGER NOT NULL CHECK (average_reference_size >= 1),
    sos_played_elite       DOUBLE PRECISION CHECK (sos_played_elite BETWEEN 0 AND 100),
    sos_remaining_elite    DOUBLE PRECISION CHECK (sos_remaining_elite BETWEEN 0 AND 100),
    sos_full_elite         DOUBLE PRECISION CHECK (sos_full_elite BETWEEN 0 AND 100),
    sos_played_average     DOUBLE PRECISION CHECK (sos_played_average BETWEEN 0 AND 100),
    sos_remaining_average  DOUBLE PRECISION CHECK (sos_remaining_average BETWEEN 0 AND 100),
    sos_full_average       DOUBLE PRECISION CHECK (sos_full_average BETWEEN 0 AND 100),
    sor_p                  DOUBLE PRECISION CHECK (sor_p BETWEEN 0 AND 1),
    sor                    DOUBLE PRECISION CHECK (sor BETWEEN 0 AND 100),
    sor_rank               INTEGER CHECK (sor_rank >= 1),
    waa                    DOUBLE PRECISION,
    PRIMARY KEY (release_id, period_id, team),
    CHECK ((period_id = 'preseason') = (post_week IS NULL)),
    CHECK (wins + losses = completed_games),
    CHECK ((sor_p IS NULL) = (sor IS NULL)),
    CHECK (sor_rank IS NULL OR sor IS NOT NULL),
    CHECK (sor IS NULL OR completed_games >= 3),
    CHECK (waa IS NULL OR sor IS NOT NULL)
);

DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_resume;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_resume
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();

-- Explicit revokes first, as in 0025 through 0027: default privileges would otherwise
-- leave cks_pipeline SELECT/INSERT/UPDATE and cks_web SELECT on every new table.
REVOKE ALL ON season_release_team_resume FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_release_team_resume TO cks_web;
GRANT SELECT, INSERT ON season_release_team_resume TO cks_pipeline;
-- Net success rate includes overtime: offensive success counts over scrimmage plays
-- with the regulation-only rule relaxed (garbage time is still dropped). Additive and nullable:
-- retained releases carry no values (NULL), existing columns and payload hashes of
-- retained releases do not change, and the immutable-projection trigger is not
-- fired by ADD COLUMN. Only the Net success rate chart reads these columns.
ALTER TABLE team_game_stats
    ADD COLUMN IF NOT EXISTS off_success_ot_n   INTEGER,
    ADD COLUMN IF NOT EXISTS off_success_ot_sum DOUBLE PRECISION;
ALTER TABLE season_release_team_game_stats
    ADD COLUMN IF NOT EXISTS off_success_ot_n   INTEGER,
    ADD COLUMN IF NOT EXISTS off_success_ot_sum DOUBLE PRECISION;
-- cfbfastR EPA serving projection (resume_v2). Additive: new live and release table
-- pairs, plus NOT NULL dropped on the PPA EPA columns of team_game_stats so a
-- resume_v2 release can write them NULL. No CHECK changes: the EPA metric ids live
-- only in the new tables. Retained releases keep their stored values and read back
-- unchanged. Live copies mirror the release tables without release_id.
CREATE TABLE IF NOT EXISTS team_game_epa (
    season     INTEGER NOT NULL,
    week       INTEGER NOT NULL,
    game_id    BIGINT NOT NULL,
    team       TEXT NOT NULL,
    opponent   TEXT NOT NULL,
    site       TEXT NOT NULL CHECK (site IN ('home', 'away', 'neutral')),
    off_retained_plays                    INTEGER NOT NULL,
    off_epa_sum                           DOUBLE PRECISION NOT NULL,
    off_pass_retained_plays               INTEGER NOT NULL,
    off_pass_epa_sum                      DOUBLE PRECISION NOT NULL,
    off_rush_retained_plays               INTEGER NOT NULL,
    off_rush_epa_sum                      DOUBLE PRECISION NOT NULL,
    off_early_retained_plays              INTEGER NOT NULL,
    off_early_epa_sum                     DOUBLE PRECISION NOT NULL,
    off_eligible_plays                    INTEGER NOT NULL,
    off_valued_plays                      INTEGER NOT NULL,
    off_complete_possessions              INTEGER NOT NULL,
    off_incomplete_possessions            INTEGER NOT NULL,
    off_zero_eligible_possessions         INTEGER NOT NULL,
    def_retained_plays                    INTEGER NOT NULL,
    def_epa_sum                           DOUBLE PRECISION NOT NULL,
    def_pass_retained_plays               INTEGER NOT NULL,
    def_pass_epa_sum                      DOUBLE PRECISION NOT NULL,
    def_rush_retained_plays               INTEGER NOT NULL,
    def_rush_epa_sum                      DOUBLE PRECISION NOT NULL,
    def_early_retained_plays              INTEGER NOT NULL,
    def_early_epa_sum                     DOUBLE PRECISION NOT NULL,
    def_eligible_plays                    INTEGER NOT NULL,
    def_valued_plays                      INTEGER NOT NULL,
    def_complete_possessions              INTEGER NOT NULL,
    def_incomplete_possessions            INTEGER NOT NULL,
    def_zero_eligible_possessions         INTEGER NOT NULL,
    PRIMARY KEY (season, game_id, team)
);

CREATE TABLE IF NOT EXISTS team_epa_snapshots (
    season                    INTEGER NOT NULL,
    as_of_week                INTEGER NOT NULL,
    team                      TEXT NOT NULL,
    role                      TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric                    TEXT NOT NULL CHECK (metric IN ('epa_per_play', 'epa_per_possession', 'epa_pass', 'epa_rush', 'early_down_epa')),
    numerator                 DOUBLE PRECISION NOT NULL,
    denominator               INTEGER NOT NULL,
    raw                       DOUBLE PRECISION,
    venue_correction          DOUBLE PRECISION,
    neutral                   DOUBLE PRECISION,
    opponent_adjustment       DOUBLE PRECISION,
    adjusted                  DOUBLE PRECISION,
    adjusted_rank             INTEGER,
    cohort_size               INTEGER,
    venue_coefficient         DOUBLE PRECISION,
    venue_identified          BOOLEAN,
    adjustment_method         TEXT,
    games                     INTEGER NOT NULL,
    eligible_plays            INTEGER NOT NULL,
    retained_plays            INTEGER NOT NULL,
    complete_possessions      INTEGER NOT NULL,
    incomplete_possessions    INTEGER NOT NULL,
    zero_eligible_possessions INTEGER NOT NULL,
    PRIMARY KEY (season, as_of_week, team, role, metric)
);

CREATE TABLE IF NOT EXISTS season_release_team_game_epa (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season     INTEGER NOT NULL,
    week       INTEGER NOT NULL,
    game_id    BIGINT NOT NULL,
    team       TEXT NOT NULL,
    opponent   TEXT NOT NULL,
    site       TEXT NOT NULL CHECK (site IN ('home', 'away', 'neutral')),
    off_retained_plays                    INTEGER NOT NULL,
    off_epa_sum                           DOUBLE PRECISION NOT NULL,
    off_pass_retained_plays               INTEGER NOT NULL,
    off_pass_epa_sum                      DOUBLE PRECISION NOT NULL,
    off_rush_retained_plays               INTEGER NOT NULL,
    off_rush_epa_sum                      DOUBLE PRECISION NOT NULL,
    off_early_retained_plays              INTEGER NOT NULL,
    off_early_epa_sum                     DOUBLE PRECISION NOT NULL,
    off_eligible_plays                    INTEGER NOT NULL,
    off_valued_plays                      INTEGER NOT NULL,
    off_complete_possessions              INTEGER NOT NULL,
    off_incomplete_possessions            INTEGER NOT NULL,
    off_zero_eligible_possessions         INTEGER NOT NULL,
    def_retained_plays                    INTEGER NOT NULL,
    def_epa_sum                           DOUBLE PRECISION NOT NULL,
    def_pass_retained_plays               INTEGER NOT NULL,
    def_pass_epa_sum                      DOUBLE PRECISION NOT NULL,
    def_rush_retained_plays               INTEGER NOT NULL,
    def_rush_epa_sum                      DOUBLE PRECISION NOT NULL,
    def_early_retained_plays              INTEGER NOT NULL,
    def_early_epa_sum                     DOUBLE PRECISION NOT NULL,
    def_eligible_plays                    INTEGER NOT NULL,
    def_valued_plays                      INTEGER NOT NULL,
    def_complete_possessions              INTEGER NOT NULL,
    def_incomplete_possessions            INTEGER NOT NULL,
    def_zero_eligible_possessions         INTEGER NOT NULL,
    PRIMARY KEY (release_id, season, game_id, team)
);

CREATE TABLE IF NOT EXISTS season_release_team_epa_snapshots (
    release_id TEXT NOT NULL REFERENCES season_releases(release_id) ON DELETE RESTRICT,

    season                    INTEGER NOT NULL,
    as_of_week                INTEGER NOT NULL,
    team                      TEXT NOT NULL,
    role                      TEXT NOT NULL CHECK (role IN ('offense', 'defense')),
    metric                    TEXT NOT NULL CHECK (metric IN ('epa_per_play', 'epa_per_possession', 'epa_pass', 'epa_rush', 'early_down_epa')),
    numerator                 DOUBLE PRECISION NOT NULL,
    denominator               INTEGER NOT NULL,
    raw                       DOUBLE PRECISION,
    venue_correction          DOUBLE PRECISION,
    neutral                   DOUBLE PRECISION,
    opponent_adjustment       DOUBLE PRECISION,
    adjusted                  DOUBLE PRECISION,
    adjusted_rank             INTEGER,
    cohort_size               INTEGER,
    venue_coefficient         DOUBLE PRECISION,
    venue_identified          BOOLEAN,
    adjustment_method         TEXT,
    games                     INTEGER NOT NULL,
    eligible_plays            INTEGER NOT NULL,
    retained_plays            INTEGER NOT NULL,
    complete_possessions      INTEGER NOT NULL,
    incomplete_possessions    INTEGER NOT NULL,
    zero_eligible_possessions INTEGER NOT NULL,
    PRIMARY KEY (release_id, season, as_of_week, team, role, metric)
);

DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_game_epa;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_game_epa
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();
DROP TRIGGER IF EXISTS immutable_projection ON season_release_team_epa_snapshots;
CREATE TRIGGER immutable_projection BEFORE INSERT OR UPDATE OR DELETE ON season_release_team_epa_snapshots
    FOR EACH ROW EXECUTE FUNCTION reject_season_projection_mutation();

-- Explicit revokes first, as in 0025 through 0027: default privileges would otherwise
-- leave cks_pipeline SELECT/INSERT/UPDATE and cks_web SELECT on every new table. The
-- live copies are never read or written by the application, so only the owner keeps
-- access to them.
REVOKE ALL ON team_game_epa, team_epa_snapshots FROM PUBLIC, cks_pipeline, cks_web;
REVOKE ALL ON season_release_team_game_epa, season_release_team_epa_snapshots
    FROM PUBLIC, cks_pipeline, cks_web;
GRANT SELECT ON season_release_team_game_epa TO cks_web;
GRANT SELECT, INSERT ON season_release_team_game_epa TO cks_pipeline;
GRANT SELECT ON season_release_team_epa_snapshots TO cks_web;
GRANT SELECT, INSERT ON season_release_team_epa_snapshots TO cks_pipeline;

-- A resume_v2 release writes the PPA EPA columns of team_game_stats NULL. Dropping
-- NOT NULL does not fire the immutable-projection trigger or alter stored rows.
ALTER TABLE team_game_stats
    ALTER COLUMN off_epa_n DROP NOT NULL,
    ALTER COLUMN off_epa_sum DROP NOT NULL,
    ALTER COLUMN def_epa_n DROP NOT NULL,
    ALTER COLUMN def_epa_sum DROP NOT NULL;
ALTER TABLE season_release_team_game_stats
    ALTER COLUMN off_epa_n DROP NOT NULL,
    ALTER COLUMN off_epa_sum DROP NOT NULL,
    ALTER COLUMN def_epa_n DROP NOT NULL,
    ALTER COLUMN def_epa_sum DROP NOT NULL;
-- Step 1.5 game-history projection (`history` schema). The authoritative record is the
-- append-only R2 ledger; these tables are a rebuildable projection of it, loaded one
-- committed manifest per transaction. Everything here is append-only: triggers reject
-- UPDATE, DELETE and TRUNCATE for every role including the owner, and cks_pipeline holds
-- SELECT and INSERT only. cks_web gets nothing (website scope is a later gate).
-- Outcome-bearing event types (result_recorded, grade_recorded) belong to Track O. Their
-- views below are placeholders over event types that no Track L writer emits, so they
-- return no rows today. No outcome column exists on any Track L table.
CREATE SCHEMA IF NOT EXISTS history;

CREATE TABLE IF NOT EXISTS history.manifest_head (
    seq           BIGINT PRIMARY KEY CHECK (seq >= 1),
    manifest_sha256 TEXT NOT NULL UNIQUE CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    prev_sha256   TEXT CHECK (prev_sha256 ~ '^[0-9a-f]{64}$'),
    event_count   INTEGER NOT NULL CHECK (event_count >= 1)
);

CREATE TABLE IF NOT EXISTS history.event (
    event_id        TEXT PRIMARY KEY CHECK (event_id ~ '^[0-9a-f]{64}$'),
    event_type      TEXT NOT NULL,
    event_version   INTEGER NOT NULL,
    logical_key     TEXT NOT NULL,
    payload         JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    manifest_seq    BIGINT NOT NULL REFERENCES history.manifest_head (seq),
    event_index     INTEGER NOT NULL CHECK (event_index >= 0),
    manifest_sha256 TEXT NOT NULL REFERENCES history.manifest_head (manifest_sha256),
    UNIQUE (manifest_seq, event_index)
);
CREATE INDEX IF NOT EXISTS idx_history_event_type_key
    ON history.event (event_type, logical_key);

CREATE OR REPLACE FUNCTION history.reject_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'history.% is append-only (% refused)', TG_TABLE_NAME, TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS no_mutation ON history.event;
CREATE TRIGGER no_mutation BEFORE UPDATE OR DELETE ON history.event
    FOR EACH ROW EXECUTE FUNCTION history.reject_mutation();
DROP TRIGGER IF EXISTS no_truncate ON history.event;
CREATE TRIGGER no_truncate BEFORE TRUNCATE ON history.event
    FOR EACH STATEMENT EXECUTE FUNCTION history.reject_mutation();
DROP TRIGGER IF EXISTS no_mutation ON history.manifest_head;
CREATE TRIGGER no_mutation BEFORE UPDATE OR DELETE ON history.manifest_head
    FOR EACH ROW EXECUTE FUNCTION history.reject_mutation();
DROP TRIGGER IF EXISTS no_truncate ON history.manifest_head;
CREATE TRIGGER no_truncate BEFORE TRUNCATE ON history.manifest_head
    FOR EACH STATEMENT EXECUTE FUNCTION history.reject_mutation();

-- A manifest must extend the recorded head: the first has no predecessor, every later one
-- names the previous manifest's hash and a higher sequence (gaps are abandoned sequences).
CREATE OR REPLACE FUNCTION history.check_manifest_chain()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE head_seq BIGINT; head_sha TEXT;
BEGIN
    SELECT seq, manifest_sha256 INTO head_seq, head_sha
      FROM history.manifest_head ORDER BY seq DESC LIMIT 1;
    IF head_seq IS NULL THEN
        IF NEW.prev_sha256 IS NOT NULL THEN
            RAISE EXCEPTION 'genesis manifest must have no predecessor';
        END IF;
    ELSIF NEW.seq <= head_seq OR NEW.prev_sha256 IS DISTINCT FROM head_sha THEN
        RAISE EXCEPTION 'manifest % does not extend the recorded head %', NEW.seq, head_seq;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS manifest_chain ON history.manifest_head;
CREATE TRIGGER manifest_chain BEFORE INSERT ON history.manifest_head
    FOR EACH ROW EXECUTE FUNCTION history.check_manifest_chain();

-- Events may only be added to the newest manifest, and a manifest must be complete when
-- its transaction commits (deferred), so a partial manifest can never be visible.
CREATE OR REPLACE FUNCTION history.check_event_manifest()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE head_seq BIGINT; head_sha TEXT; head_count INTEGER;
BEGIN
    SELECT seq, manifest_sha256, event_count INTO head_seq, head_sha, head_count
      FROM history.manifest_head ORDER BY seq DESC LIMIT 1;
    IF head_seq IS DISTINCT FROM NEW.manifest_seq
       OR head_sha IS DISTINCT FROM NEW.manifest_sha256
       OR NEW.event_index >= head_count THEN
        RAISE EXCEPTION 'event does not belong to the newest manifest';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS event_manifest ON history.event;
CREATE TRIGGER event_manifest BEFORE INSERT ON history.event
    FOR EACH ROW EXECUTE FUNCTION history.check_event_manifest();

CREATE OR REPLACE FUNCTION history.check_manifest_complete()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT count(*) FROM history.event WHERE manifest_seq = NEW.seq) <> NEW.event_count THEN
        RAISE EXCEPTION 'manifest % is incomplete: event count differs', NEW.seq;
    END IF;
    RETURN NULL;
END;
$$;
DROP TRIGGER IF EXISTS manifest_complete ON history.manifest_head;
CREATE CONSTRAINT TRIGGER manifest_complete AFTER INSERT ON history.manifest_head
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION history.check_manifest_complete();

-- ---------------------------------------------------------------------------
-- Query layer. Every function takes an optional manifest-sequence as-of (NULL means
-- the whole loaded ledger); each view is its function at NULL. Nothing here merges
-- forecasts, models or methods into a generic "latest" row.
-- ---------------------------------------------------------------------------

-- Non-correction events with the replacement of their latest correction applied. A
-- correction chain is linear (enforced by the ledger), so the last correction by ledger
-- position is the chain head.
CREATE OR REPLACE FUNCTION history.effective_events(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, event_type TEXT, logical_key TEXT, payload JSONB,
    manifest_seq BIGINT, event_index INTEGER, correction_count INTEGER
) LANGUAGE sql STABLE AS $$
    SELECT e.event_id, e.event_type, e.logical_key,
           COALESCE(c.head -> 'replacement', e.payload),
           e.manifest_seq, e.event_index, COALESCE(c.n, 0)
      FROM history.event e
      LEFT JOIN LATERAL (
          SELECT (array_agg(k.payload ORDER BY k.manifest_seq DESC, k.event_index DESC))[1] AS head,
                 count(*)::INTEGER AS n
            FROM history.event k
           WHERE k.event_type = 'correction'
             AND k.logical_key = e.logical_key
             AND k.payload ->> 'target_event_type' = e.event_type
             AND (as_of IS NULL OR k.manifest_seq <= as_of)
      ) c ON TRUE
     WHERE e.event_type <> 'correction'
       AND (as_of IS NULL OR e.manifest_seq <= as_of)
$$;

CREATE OR REPLACE FUNCTION history.forecast_attestation_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, forecast_id TEXT, axis TEXT, status TEXT, locator TEXT,
    digest TEXT, details JSONB, corrected BOOLEAN, manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    SELECT event_id, payload ->> 'forecast_id', payload ->> 'axis', payload ->> 'status',
           payload ->> 'locator', payload ->> 'digest', payload -> 'details',
           correction_count > 0, manifest_seq
      FROM history.effective_events(as_of)
     WHERE event_type = 'source_attestation'
$$;

-- One row per forecast_id. The two evidence axes stay separate columns holding every
-- distinct status seen (never upgraded or merged). `conflicted` marks forecast keys with
-- divergent content; a conflicted or reconstructed forecast is not displayable, and
-- neither is one without publication evidence.
CREATE OR REPLACE FUNCTION history.forecast_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    forecast_id TEXT, forecast_key TEXT, event_id TEXT, season TEXT, season_type TEXT,
    game_id TEXT, target TEXT, model_id TEXT, model_version TEXT, run_ref TEXT,
    cutoff TEXT, evidence_class TEXT, publication_statuses TEXT[],
    reproducibility_statuses TEXT[], conflicted BOOLEAN, displayable BOOLEAN,
    "values" JSONB, manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    WITH ee AS MATERIALIZED (SELECT * FROM history.effective_events(as_of)),
    fc AS (
        SELECT * FROM ee WHERE event_type = 'forecast_recorded'
    ),
    att AS (
        SELECT payload ->> 'forecast_id' AS forecast_id,
               payload ->> 'axis' AS axis, payload ->> 'status' AS status
          FROM ee WHERE event_type = 'source_attestation'
    ),
    sched AS (
        SELECT payload ->> 'season' AS season, payload ->> 'game_id' AS game_id,
               payload -> 'fields' ->> 'season_type' AS season_type
          FROM ee WHERE event_type = 'schedule_game'
    ),
    keys AS (
        SELECT payload ->> 'forecast_key' AS forecast_key, count(*) AS n
          FROM fc GROUP BY 1
    )
    SELECT f.payload ->> 'forecast_id', f.payload ->> 'forecast_key', f.event_id,
           f.payload ->> 'season', s.season_type, f.payload ->> 'game_id',
           f.payload ->> 'target', f.payload ->> 'model_id', f.payload ->> 'model_version',
           f.payload ->> 'run_ref', f.payload -> 'values' ->> 'frozen_at',
           f.payload -> 'values' ->> 'evidence_class',
           COALESCE(pub.statuses, ARRAY[]::TEXT[]), COALESCE(rep.statuses, ARRAY[]::TEXT[]),
           k.n > 1,
           k.n = 1
             AND f.payload -> 'values' ->> 'evidence_class' IS DISTINCT FROM 'RECONSTRUCTED'
             AND 'RECONSTRUCTED' <> ALL (COALESCE(pub.statuses, ARRAY[]::TEXT[]))
             AND pub.statuses IS NOT NULL,
           f.payload -> 'values', f.manifest_seq
      FROM fc f
      JOIN keys k ON k.forecast_key = f.payload ->> 'forecast_key'
      LEFT JOIN sched s ON s.season = f.payload ->> 'season' AND s.game_id = f.payload ->> 'game_id'
      LEFT JOIN LATERAL (
          SELECT array_agg(DISTINCT a.status ORDER BY a.status) AS statuses FROM att a
           WHERE a.forecast_id = f.payload ->> 'forecast_id' AND a.axis = 'publication'
      ) pub ON TRUE
      LEFT JOIN LATERAL (
          SELECT array_agg(DISTINCT a.status ORDER BY a.status) AS statuses FROM att a
           WHERE a.forecast_id = f.payload ->> 'forecast_id' AND a.axis = 'reproducibility'
      ) rep ON TRUE
$$;

CREATE OR REPLACE FUNCTION history.market_snapshot_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, provider TEXT, quote_id TEXT, game_id TEXT, captured_at TEXT,
    fetched_at TEXT, line_tag TEXT, lines JSONB, corrected BOOLEAN, manifest_seq BIGINT,
    event_index INTEGER
) LANGUAGE sql STABLE AS $$
    SELECT event_id, payload ->> 'provider', payload ->> 'quote_id', payload ->> 'game_id',
           payload ->> 'captured_at', payload ->> 'fetched_at', payload ->> 'line_tag',
           payload -> 'lines', correction_count > 0, manifest_seq, event_index
      FROM history.effective_events(as_of)
     WHERE event_type = 'market_snapshot_recorded'
$$;

-- Source timestamps are text in the ledger; unparseable ones never match a cutoff.
CREATE OR REPLACE FUNCTION history.try_timestamptz(value TEXT)
RETURNS TIMESTAMPTZ LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    RETURN value::TIMESTAMPTZ;
EXCEPTION WHEN others THEN
    RETURN NULL;
END;
$$;

-- The one named policy: the latest capture at or before the cutoff among snapshots of
-- the game that quote `target` (a key of the snapshot's `lines`). Ties break by ledger
-- position. Any other policy name is refused.
CREATE OR REPLACE FUNCTION history.market_at(
    game TEXT, target TEXT, policy TEXT, cutoff TIMESTAMPTZ, as_of BIGINT DEFAULT NULL
) RETURNS TABLE (
    event_id TEXT, provider TEXT, quote_id TEXT, game_id TEXT, captured_at TEXT,
    fetched_at TEXT, line_tag TEXT, lines JSONB, corrected BOOLEAN, manifest_seq BIGINT,
    event_index INTEGER
) LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF policy IS DISTINCT FROM 'latest_capture_at_or_before_cutoff' THEN
        RAISE EXCEPTION 'unknown market policy: %', policy;
    END IF;
    RETURN QUERY
    SELECT m.event_id, m.provider, m.quote_id, m.game_id, m.captured_at, m.fetched_at,
           m.line_tag, m.lines, m.corrected, m.manifest_seq, m.event_index
      FROM history.market_snapshot_as_of(as_of) m
     WHERE m.game_id = game
       AND m.lines ->> target IS NOT NULL
       AND history.try_timestamptz(m.captured_at) <= cutoff
     ORDER BY history.try_timestamptz(m.captured_at) DESC, m.manifest_seq DESC,
              m.event_index DESC
     LIMIT 1;
END;
$$;

-- Track O placeholders: no Track L writer emits result_recorded or grade_recorded, so
-- these return no rows. Track O revises them in its own migration.
CREATE OR REPLACE FUNCTION history.result_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, logical_key TEXT, payload JSONB, chain_length INTEGER,
    manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    SELECT event_id, logical_key, payload, correction_count + 1, manifest_seq
      FROM history.effective_events(as_of) WHERE event_type = 'result_recorded'
$$;

CREATE OR REPLACE FUNCTION history.grade_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, logical_key TEXT, forecast_id TEXT, result_event_id TEXT,
    method TEXT, benchmark_ref TEXT, payload JSONB, manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    SELECT event_id, logical_key, payload ->> 'forecast_id', payload ->> 'result_event_id',
           payload ->> 'method', payload ->> 'benchmark_ref', payload, manifest_seq
      FROM history.effective_events(as_of) WHERE event_type = 'grade_recorded'
$$;

CREATE OR REPLACE FUNCTION history.grades_for(method TEXT, as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_id TEXT, logical_key TEXT, forecast_id TEXT, result_event_id TEXT,
    method TEXT, benchmark_ref TEXT, payload JSONB, manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    SELECT * FROM history.grade_as_of(as_of) g WHERE g.method = grades_for.method
$$;

-- Long-form coverage, one row per (season, season_type, axis, status). Axes are never
-- combined: `schedule` counts games, `forecast` counts recorded forecasts, and the
-- `publication` and `reproducibility` rows count forecasts by attestation status
-- ('NONE' when a forecast has no attestation on that axis). Regular season and
-- postseason are separate rows; a game with no known season type reports 'UNKNOWN'.
CREATE OR REPLACE FUNCTION history.coverage_matrix_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    season TEXT, season_type TEXT, axis TEXT, status TEXT, forecasts BIGINT, games BIGINT
) LANGUAGE sql STABLE AS $$
    WITH f AS MATERIALIZED (
        SELECT forecast_id, game_id, season, COALESCE(season_type, 'UNKNOWN') AS season_type,
               publication_statuses, reproducibility_statuses
          FROM history.forecast_as_of(as_of)
    )
    SELECT s.payload ->> 'season', COALESCE(s.payload -> 'fields' ->> 'season_type', 'UNKNOWN'),
           'schedule', 'scheduled', 0::BIGINT,
           count(DISTINCT s.payload ->> 'game_id')
      FROM history.effective_events(as_of) s WHERE s.event_type = 'schedule_game'
     GROUP BY 1, 2
    UNION ALL
    SELECT season, season_type, 'forecast', 'recorded', count(*), count(DISTINCT game_id)
      FROM f GROUP BY 1, 2
    UNION ALL
    SELECT f.season, f.season_type, 'publication', st.status,
           count(*), count(DISTINCT f.game_id)
      FROM f CROSS JOIN LATERAL unnest(
               CASE WHEN cardinality(f.publication_statuses) = 0 THEN ARRAY['NONE']
                    ELSE f.publication_statuses END) AS st(status)
     GROUP BY 1, 2, 4
    UNION ALL
    SELECT f.season, f.season_type, 'reproducibility', st.status,
           count(*), count(DISTINCT f.game_id)
      FROM f CROSS JOIN LATERAL unnest(
               CASE WHEN cardinality(f.reproducibility_statuses) = 0 THEN ARRAY['NONE']
                    ELSE f.reproducibility_statuses END) AS st(status)
     GROUP BY 1, 2, 4
$$;

CREATE OR REPLACE VIEW history.forecast AS SELECT * FROM history.forecast_as_of(NULL);
CREATE OR REPLACE VIEW history.forecast_attestation AS
    SELECT * FROM history.forecast_attestation_as_of(NULL);
CREATE OR REPLACE VIEW history.market_snapshot AS
    SELECT * FROM history.market_snapshot_as_of(NULL);
CREATE OR REPLACE VIEW history.result AS SELECT * FROM history.result_as_of(NULL);
CREATE OR REPLACE VIEW history.grade AS SELECT * FROM history.grade_as_of(NULL);
CREATE OR REPLACE VIEW history.coverage_matrix AS
    SELECT * FROM history.coverage_matrix_as_of(NULL);

-- Privileges. Explicit revokes first (as in 0025 to 0030). The pipeline role reads and
-- appends; nothing can update or delete. cks_web receives nothing in this migration.
REVOKE ALL ON SCHEMA history FROM PUBLIC, cks_web, cks_pipeline;
REVOKE ALL ON ALL TABLES IN SCHEMA history FROM PUBLIC, cks_web, cks_pipeline;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA history FROM PUBLIC, cks_web, cks_pipeline;
GRANT USAGE ON SCHEMA history TO cks_pipeline;
GRANT SELECT, INSERT ON history.event, history.manifest_head TO cks_pipeline;
GRANT SELECT ON history.forecast, history.forecast_attestation, history.market_snapshot,
    history.result, history.grade, history.coverage_matrix TO cks_pipeline;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA history TO cks_pipeline;
-- BEGIN restricted migration 0032
-- Step 1.5 outcome query layer over history.event. RESTRICTED: the ordinary migration
-- runner holds it; it runs only inside a verified disposable bootstrap or through
-- `migrate_db.py --restricted 0032 --target ...`. Views and functions only, no data change
-- and no web access.
--
-- It replaces 0031's placeholder result/grade objects. No later migration may reuse a
-- 0031 or 0032 object name with different columns (bootstraps run 0031 again).
--
-- Record semantics, per (event_type, logical_key):
--   * Without a correction, originals with equal content merge (evidence united, payload
--     of the first by ledger position); differing content is conflicted and has no values.
--   * With corrections, the whole effective payload is the chain head's replacement. A
--     chain starts at the first original, is linear and resolves the whole key. Malformed
--     chains (unreachable through the writer) are conflicted.

DROP VIEW IF EXISTS history.result, history.grade;
DROP FUNCTION IF EXISTS history.grades_for(TEXT, BIGINT);
DROP FUNCTION IF EXISTS history.grade_as_of(BIGINT);
DROP FUNCTION IF EXISTS history.result_as_of(BIGINT);

-- This migration's own objects (grade_selection depends on the grade_audit row type).
DROP FUNCTION IF EXISTS history.grade_selection(TEXT, TEXT[], TEXT, TEXT[], JSONB, BIGINT);
DROP VIEW IF EXISTS history.outcome_conflict, history.grade_audit, history.game_result,
    history.result_record;
DROP FUNCTION IF EXISTS history.outcome_conflict_as_of(BIGINT);
DROP FUNCTION IF EXISTS history.grade_audit_as_of(BIGINT);
DROP FUNCTION IF EXISTS history.game_result_as_of(BIGINT);
DROP FUNCTION IF EXISTS history.result_record_as_of(BIGINT);
DROP FUNCTION IF EXISTS history.outcome_record_as_of(BIGINT);

-- The planner estimates a handful of rows out of the aggregated record sets and would pick
-- nested loops (re-running a whole record set per row), so the functions that join them
-- turn nested loops off.

-- Internal. One row per (event_type, logical_key) that has an original. `evidence` is what
-- the effective record carries; `record_evidence` unites every original and correction.
CREATE FUNCTION history.outcome_record_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    event_type TEXT, logical_key TEXT, payload JSONB, conflicted BOOLEAN,
    corrected BOOLEAN, chain_length INTEGER, evidence JSONB, record_evidence JSONB,
    manifest_seq BIGINT
) LANGUAGE sql STABLE SET enable_nestloop = off AS $$
    WITH original AS MATERIALIZED (
        SELECT e.event_id, e.event_type, e.logical_key, e.payload, e.manifest_seq,
               ARRAY[e.manifest_seq, e.event_index::BIGINT] AS position
          FROM history.event e
         WHERE e.event_type IN ('result_recorded', 'grade_recorded')
           AND (as_of IS NULL OR e.manifest_seq <= as_of)
    ),
    correction AS MATERIALIZED (
        SELECT e.event_id, e.payload ->> 'target_event_type' AS event_type, e.logical_key,
               e.payload, e.manifest_seq,
               ARRAY[e.manifest_seq, e.event_index::BIGINT] AS position
          FROM history.event e
         WHERE e.event_type = 'correction'
           AND e.payload ->> 'target_event_type' IN ('result_recorded', 'grade_recorded')
           AND (as_of IS NULL OR e.manifest_seq <= as_of)
    ),
    base AS MATERIALIZED (
        SELECT o.event_type, o.logical_key,
               count(DISTINCT o.payload ->> 'content_digest') AS contents,
               (array_agg(o.event_id ORDER BY o.position))[1] AS first_id,
               (array_agg(o.payload ORDER BY o.position))[1] AS first_payload,
               (array_agg(o.manifest_seq ORDER BY o.position))[1] AS first_seq,
               min(o.position) AS first_position,
               max(o.position) AS last_position
          FROM original o
         GROUP BY o.event_type, o.logical_key
    ),
    chain AS MATERIALIZED (
        SELECT c.event_type, c.logical_key,
               count(*) AS links,
               count(DISTINCT c.payload ->> 'supersedes') < count(*) AS repeated,
               -- IS TRUE: a correction of an orphan key has no base row (NULL).
               bool_and((c.payload ->> 'supersedes' = b.first_id
                         AND b.first_position < c.position) IS TRUE
                        OR p.event_id IS NOT NULL) AS targets_ok,
               count(*) FILTER (WHERE c.payload ->> 'supersedes' = b.first_id) AS first_links,
               min(c.position) AS first_position,
               (array_agg(c.payload -> 'replacement' ORDER BY c.position DESC))[1] AS head,
               (array_agg(c.manifest_seq ORDER BY c.position DESC))[1] AS head_seq
          FROM correction c
          LEFT JOIN base b USING (event_type, logical_key)
          LEFT JOIN correction p
            ON p.event_id = c.payload ->> 'supersedes'
           AND p.event_type = c.event_type
           AND p.logical_key = c.logical_key
           AND p.position < c.position
         GROUP BY c.event_type, c.logical_key
    ),
    cited AS (
        SELECT s.event_type, s.logical_key,
               jsonb_agg(DISTINCT item.value) FILTER (WHERE s.is_original) AS originals,
               jsonb_agg(DISTINCT item.value) AS everything
          FROM (
              SELECT event_type, logical_key, TRUE AS is_original,
                     payload -> 'evidence' AS items
                FROM original
              UNION ALL
              SELECT event_type, logical_key, FALSE, payload -> 'replacement' -> 'evidence'
                FROM correction
          ) s
         CROSS JOIN LATERAL jsonb_array_elements(s.items) AS item
         GROUP BY s.event_type, s.logical_key
    ),
    judged AS (
        SELECT b.*, c.links, c.head, c.head_seq,
               CASE WHEN c.links IS NULL THEN b.contents > 1
                    ELSE b.contents > 1 OR c.repeated OR NOT c.targets_ok
                         OR c.first_links <> 1 OR b.last_position > c.first_position
               END AS conflicted
          FROM base b
          LEFT JOIN chain c USING (event_type, logical_key)
    )
    SELECT j.event_type, j.logical_key,
           CASE WHEN j.conflicted THEN j.first_payload - 'values'
                ELSE COALESCE(j.head, j.first_payload) END,
           j.conflicted,
           j.links IS NOT NULL,
           (COALESCE(j.links, 0) + 1)::INTEGER,
           CASE WHEN j.head IS NOT NULL AND NOT j.conflicted THEN j.head -> 'evidence'
                ELSE cited.originals END,
           cited.everything,
           CASE WHEN j.head IS NOT NULL AND NOT j.conflicted THEN j.head_seq
                ELSE j.first_seq END
      FROM judged j
      JOIN cited USING (event_type, logical_key)
$$;

-- One row per (season, game_id, source_family). Not additive across families.
CREATE FUNCTION history.result_record_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    logical_key TEXT, season TEXT, game_id TEXT, source_family TEXT, home_points TEXT,
    away_points TEXT, completion_state TEXT, evidence JSONB, conflicted BOOLEAN,
    corrected BOOLEAN, chain_length INTEGER, manifest_seq BIGINT
) LANGUAGE sql STABLE AS $$
    SELECT r.logical_key, r.payload ->> 'season', r.payload ->> 'game_id',
           r.payload ->> 'source_family', r.payload -> 'values' ->> 'home_points',
           r.payload -> 'values' ->> 'away_points',
           r.payload -> 'values' ->> 'completion_state', r.evidence, r.conflicted,
           r.corrected, r.chain_length, r.manifest_seq
      FROM history.outcome_record_as_of(as_of) r
     WHERE r.event_type = 'result_recorded'
$$;

-- One row per (season, game_id). Values only when every family record is unconflicted and
-- all three value fields are exactly equal as source text. No source wins.
CREATE FUNCTION history.game_result_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    season TEXT, game_id TEXT, families INTEGER, conflicted BOOLEAN, corrected BOOLEAN,
    home_points TEXT, away_points TEXT, completion_state TEXT
) LANGUAGE sql STABLE AS $$
    WITH game AS (
        SELECT r.season, r.game_id, count(*)::INTEGER AS families,
               bool_or(r.conflicted)
                   OR count(DISTINCT ARRAY[r.home_points, r.away_points,
                                           r.completion_state]) > 1 AS conflicted,
               bool_or(r.corrected) AS corrected,
               min(r.home_points) AS home_points,
               min(r.away_points) AS away_points,
               min(r.completion_state) AS completion_state
          FROM history.result_record_as_of(as_of) r
         GROUP BY r.season, r.game_id
    )
    SELECT g.season, g.game_id, g.families, g.conflicted, g.corrected,
           CASE WHEN NOT g.conflicted THEN g.home_points END,
           CASE WHEN NOT g.conflicted THEN g.away_points END,
           CASE WHEN NOT g.conflicted THEN g.completion_state END
      FROM game g
$$;

-- One row per grade key; SEVERAL per game-target. Audit only, never aggregate it.
-- Recorded values stay under a result conflict or correction and are NULL under a grade
-- conflict.
CREATE FUNCTION history.grade_audit_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (
    logical_key TEXT, season TEXT, game_id TEXT, target TEXT, forecast_id TEXT,
    forecast_link TEXT, unlinked_run_ref TEXT, grading_version TEXT,
    market_snapshot_id TEXT, market_quote_id TEXT, side TEXT, result TEXT,
    profit_units TEXT, evidence JSONB, result_status TEXT, result_conflict BOOLEAN,
    result_corrected BOOLEAN, grade_conflict BOOLEAN, corrected BOOLEAN,
    chain_length INTEGER, manifest_seq BIGINT
) LANGUAGE sql STABLE SET enable_nestloop = off AS $$
    WITH game AS MATERIALIZED (
        SELECT * FROM history.game_result_as_of(as_of)
    ),
    grade AS MATERIALIZED (
        SELECT * FROM history.outcome_record_as_of(as_of) o
         WHERE o.event_type = 'grade_recorded'
    )
    SELECT r.logical_key, r.payload ->> 'season', r.payload ->> 'game_id',
           r.payload ->> 'target', r.payload ->> 'forecast_id',
           r.payload ->> 'forecast_link', r.payload ->> 'unlinked_run_ref',
           r.payload ->> 'grading_version', r.payload ->> 'market_snapshot_id',
           r.payload ->> 'market_quote_id', r.payload -> 'values' ->> 'side',
           r.payload -> 'values' ->> 'result', r.payload -> 'values' ->> 'profit_units',
           r.evidence,
           CASE WHEN g.game_id IS NULL THEN 'absent'
                WHEN g.conflicted THEN 'conflicted'
                ELSE 'agreed' END,
           COALESCE(g.conflicted, FALSE), COALESCE(g.corrected, FALSE), r.conflicted,
           r.corrected, r.chain_length, r.manifest_seq
      FROM grade r
      LEFT JOIN game g
        ON g.season = r.payload ->> 'season' AND g.game_id = r.payload ->> 'game_id'
$$;

CREATE FUNCTION history.outcome_conflict_as_of(as_of BIGINT DEFAULT NULL)
RETURNS TABLE (kind TEXT, season TEXT, game_id TEXT, logical_key TEXT)
LANGUAGE sql STABLE SET enable_nestloop = off AS $$
    WITH record AS MATERIALIZED (
        SELECT * FROM history.outcome_record_as_of(as_of)
    )
    SELECT r.event_type, r.payload ->> 'season', r.payload ->> 'game_id', r.logical_key
      FROM record r
     WHERE r.conflicted
    UNION ALL
    -- Families disagree although none is conflicted within itself.
    SELECT 'cross_family_result', g.season, g.game_id, NULL
      FROM history.game_result_as_of(as_of) g
     WHERE g.conflicted
       AND NOT EXISTS (
           SELECT 1 FROM record r
            WHERE r.event_type = 'result_recorded' AND r.conflicted
              AND r.payload ->> 'season' = g.season
              AND r.payload ->> 'game_id' = g.game_id)
    UNION ALL
    SELECT DISTINCT 'orphan_correction', c.payload -> 'replacement' ->> 'season',
           c.payload -> 'replacement' ->> 'game_id', c.logical_key
      FROM history.event c
     WHERE c.event_type = 'correction'
       AND c.payload ->> 'target_event_type' IN ('result_recorded', 'grade_recorded')
       AND (as_of IS NULL OR c.manifest_seq <= as_of)
       AND NOT EXISTS (
           SELECT 1 FROM record r
            WHERE r.event_type = c.payload ->> 'target_event_type'
              AND r.logical_key = c.logical_key)
$$;

CREATE VIEW history.result_record AS SELECT * FROM history.result_record_as_of(NULL);
CREATE VIEW history.game_result AS SELECT * FROM history.game_result_as_of(NULL);
CREATE VIEW history.grade_audit AS SELECT * FROM history.grade_audit_as_of(NULL);
CREATE VIEW history.outcome_conflict AS
    SELECT * FROM history.outcome_conflict_as_of(NULL);

-- The only supported aggregate entry point: at most one grade per (game_id, target) from
-- an explicit selection, or an error. A selection need not cover every game; completeness
-- is the caller's check against a pinned denominator. There is no default release, no
-- "latest" and no preferred version.
--   source_family  'release' (selector_ids are release_id) or 'legacy' (run_id)
--   picks          array of whole grade keys {game_id, target, forecast_id or
--                  unlinked_run_ref, grading_version, market_snapshot_id, market_quote_id},
--                  each narrowing its game-target to that row
CREATE FUNCTION history.grade_selection(
    season TEXT, grading_versions TEXT[], source_family TEXT, selector_ids TEXT[],
    picks JSONB DEFAULT NULL, as_of BIGINT DEFAULT NULL
) RETURNS SETOF history.grade_audit
LANGUAGE plpgsql STABLE SET enable_nestloop = off AS $$
DECLARE
    selected history.grade_audit[];
    found_ids TEXT[];
    found_versions TEXT[];
    bad BIGINT;
BEGIN
    IF COALESCE(grade_selection.season, '') = ''
       OR COALESCE(cardinality(grade_selection.grading_versions), 0) = 0
       OR array_position(grade_selection.grading_versions, NULL) IS NOT NULL
       OR COALESCE(grade_selection.source_family, '') = ''
       OR COALESCE(cardinality(grade_selection.selector_ids), 0) = 0
       OR array_position(grade_selection.selector_ids, NULL) IS NOT NULL THEN
        RAISE EXCEPTION 'grade_selection: season, grading_versions, source_family and selector_ids are required';
    END IF;
    IF grade_selection.source_family NOT IN ('release', 'legacy') THEN
        RAISE EXCEPTION 'grade_selection: source_family must be release or legacy';
    END IF;

    -- Evidence of every record under the key: a correction cannot drop a game.
    WITH chosen AS MATERIALIZED (
        SELECT ROW(a.*)::history.grade_audit AS item, a.logical_key, a.grading_version,
               cited.id
          FROM history.grade_audit_as_of(grade_selection.as_of) a
          JOIN history.outcome_record_as_of(grade_selection.as_of) r
            ON r.event_type = 'grade_recorded' AND r.logical_key = a.logical_key
         CROSS JOIN LATERAL (
             SELECT DISTINCT e.value ->> CASE grade_selection.source_family
                        WHEN 'release' THEN 'release_id' ELSE 'run_id' END AS id
               FROM jsonb_array_elements(r.record_evidence) AS e
              WHERE e.value ->> 'source_family' = grade_selection.source_family
         ) cited
         WHERE a.season = grade_selection.season
           AND a.grading_version = ANY (grade_selection.grading_versions)
           AND cited.id = ANY (grade_selection.selector_ids)
    )
    SELECT ARRAY(SELECT DISTINCT c.id FROM chosen c),
           ARRAY(SELECT DISTINCT c.grading_version FROM chosen c),
           ARRAY(SELECT DISTINCT ON (c.logical_key) c.item FROM chosen c
                  ORDER BY c.logical_key)
      INTO found_ids, found_versions, selected;

    SELECT count(*) INTO bad FROM unnest(grade_selection.selector_ids) AS wanted(id)
     WHERE wanted.id <> ALL (found_ids);
    IF bad > 0 THEN
        RAISE EXCEPTION 'grade_selection: % selector ids match no grade in the selection', bad;
    END IF;
    SELECT count(*) INTO bad FROM unnest(grade_selection.grading_versions) AS wanted(version)
     WHERE wanted.version <> ALL (found_versions);
    IF bad > 0 THEN
        RAISE EXCEPTION 'grade_selection: % grading versions match no grade in the selection', bad;
    END IF;

    IF grade_selection.picks IS NOT NULL THEN
        IF jsonb_typeof(grade_selection.picks) <> 'array' THEN
            RAISE EXCEPTION 'grade_selection: picks must be an array';
        END IF;
        SELECT count(*) INTO bad
          FROM jsonb_array_elements(grade_selection.picks) AS p
         WHERE NOT COALESCE(
                   jsonb_typeof(p.value) = 'object'
                   AND p.value ?& ARRAY['game_id', 'target', 'grading_version',
                                        'market_snapshot_id', 'market_quote_id']
                   AND p.value - ARRAY['game_id', 'target', 'forecast_id',
                                       'unlinked_run_ref', 'grading_version',
                                       'market_snapshot_id', 'market_quote_id'] = '{}'::JSONB
                   AND p.value ->> 'game_id' IS NOT NULL
                   AND p.value ->> 'target' IS NOT NULL
                   AND p.value ->> 'grading_version' IS NOT NULL
                   AND ((p.value ->> 'forecast_id') IS NULL)
                       <> ((p.value ->> 'unlinked_run_ref') IS NULL),
                   FALSE);
        IF bad > 0 THEN
            RAISE EXCEPTION 'grade_selection: % picks do not name a whole grade key', bad;
        END IF;
        SELECT count(*) INTO bad FROM (
            SELECT 1 FROM jsonb_array_elements(grade_selection.picks) AS p
             GROUP BY p.value ->> 'game_id', p.value ->> 'target'
            HAVING count(*) > 1) d;
        IF bad > 0 THEN
            RAISE EXCEPTION 'grade_selection: % game-targets have more than one pick', bad;
        END IF;
        SELECT count(*) INTO bad
          FROM jsonb_array_elements(grade_selection.picks) AS p
         WHERE NOT EXISTS (
             SELECT 1 FROM unnest(selected) AS s
              WHERE s.game_id = p.value ->> 'game_id'
                AND s.target = p.value ->> 'target'
                AND s.grading_version = p.value ->> 'grading_version'
                AND s.forecast_id IS NOT DISTINCT FROM p.value ->> 'forecast_id'
                AND s.unlinked_run_ref IS NOT DISTINCT FROM p.value ->> 'unlinked_run_ref'
                AND s.market_snapshot_id IS NOT DISTINCT FROM p.value ->> 'market_snapshot_id'
                AND s.market_quote_id IS NOT DISTINCT FROM p.value ->> 'market_quote_id');
        IF bad > 0 THEN
            RAISE EXCEPTION 'grade_selection: % picks match no selected grade', bad;
        END IF;
        selected := ARRAY(
            SELECT ROW(s.*)::history.grade_audit
              FROM unnest(selected) AS s
              LEFT JOIN jsonb_array_elements(grade_selection.picks) AS p
                ON s.game_id = p.value ->> 'game_id' AND s.target = p.value ->> 'target'
             WHERE p.value IS NULL
                OR (s.grading_version = p.value ->> 'grading_version'
                    AND s.forecast_id IS NOT DISTINCT FROM p.value ->> 'forecast_id'
                    AND s.unlinked_run_ref IS NOT DISTINCT FROM p.value ->> 'unlinked_run_ref'
                    AND s.market_snapshot_id IS NOT DISTINCT FROM p.value ->> 'market_snapshot_id'
                    AND s.market_quote_id IS NOT DISTINCT FROM p.value ->> 'market_quote_id'));
    END IF;

    -- Uniqueness BEFORE eligibility: excluding one candidate never promotes another.
    SELECT count(*) INTO bad FROM (
        SELECT 1 FROM unnest(selected) AS s GROUP BY s.game_id, s.target
        HAVING count(*) > 1) d;
    IF bad > 0 THEN
        RAISE EXCEPTION 'grade_selection: % game-targets have more than one selected grade', bad;
    END IF;

    RETURN QUERY
    SELECT s.* FROM unnest(selected) AS s
     WHERE s.result_status = 'agreed' AND NOT s.result_conflict
       AND NOT s.result_corrected AND NOT s.grade_conflict
     ORDER BY s.game_id, s.target;
END;
$$;

-- Privileges: explicit revokes first (functions default to PUBLIC EXECUTE).
REVOKE ALL ON history.result_record, history.game_result, history.grade_audit,
    history.outcome_conflict FROM PUBLIC, cks_web, cks_pipeline;
REVOKE ALL ON FUNCTION
    history.outcome_record_as_of(BIGINT), history.result_record_as_of(BIGINT),
    history.game_result_as_of(BIGINT), history.grade_audit_as_of(BIGINT),
    history.outcome_conflict_as_of(BIGINT),
    history.grade_selection(TEXT, TEXT[], TEXT, TEXT[], JSONB, BIGINT)
    FROM PUBLIC, cks_web, cks_pipeline;
GRANT SELECT ON history.result_record, history.game_result, history.grade_audit,
    history.outcome_conflict TO cks_pipeline;
GRANT EXECUTE ON FUNCTION
    history.outcome_record_as_of(BIGINT), history.result_record_as_of(BIGINT),
    history.game_result_as_of(BIGINT), history.grade_audit_as_of(BIGINT),
    history.outcome_conflict_as_of(BIGINT),
    history.grade_selection(TEXT, TEXT[], TEXT, TEXT[], JSONB, BIGINT)
    TO cks_pipeline;
-- END restricted migration 0032
