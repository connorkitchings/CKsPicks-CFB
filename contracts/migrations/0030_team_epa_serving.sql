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
