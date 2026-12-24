-- DRAFT, NOT A MIGRATION. Track O outcome views over history.event, pending an owner
-- decision. Applies after 0031, and only in a disposable database. Do not move it to
-- contracts/migrations/ or run it against Preview or Production.
--
-- These read history.event directly: 0031's history.effective_events gives every base
-- row of a logical key the latest correction, so its views repeat a corrected key once
-- per base row and show conflicting records side by side as if each were current.

-- One row per result or grade logical key. Without a correction, records with equal
-- content merge (evidence united) and records with differing content are conflicted: no
-- value is chosen. With corrections the chain head's replacement is current.
CREATE OR REPLACE VIEW history.outcome_record AS
WITH base AS (
    SELECT event_type, logical_key,
           count(DISTINCT payload ->> 'content_digest') AS contents,
           (array_agg(payload ORDER BY manifest_seq, event_index))[1] AS first
      FROM history.event
     WHERE event_type IN ('result_recorded', 'grade_recorded')
     GROUP BY event_type, logical_key
), chain AS (
    SELECT payload ->> 'target_event_type' AS event_type, logical_key,
           count(*) AS links,
           (array_agg(payload -> 'replacement'
                      ORDER BY manifest_seq DESC, event_index DESC))[1] AS head
      FROM history.event
     WHERE event_type = 'correction'
       AND payload ->> 'target_event_type' IN ('result_recorded', 'grade_recorded')
     GROUP BY 1, 2
), evidence AS (
    SELECT event_type, logical_key, jsonb_agg(DISTINCT item) AS items
      FROM history.event
     CROSS JOIN LATERAL jsonb_array_elements(payload -> 'evidence') AS item
     WHERE event_type IN ('result_recorded', 'grade_recorded')
     GROUP BY event_type, logical_key
)
SELECT b.event_type, b.logical_key,
       b.first ->> 'season' AS season, b.first ->> 'game_id' AS game_id,
       c.head IS NULL AND b.contents > 1 AS conflicted,
       (COALESCE(c.links, 0) + 1)::INTEGER AS chain_length,
       b.first - 'values' - 'evidence' - 'content_digest' AS identity,
       CASE WHEN c.head IS NOT NULL THEN c.head -> 'values'
            WHEN b.contents = 1 THEN b.first -> 'values' END AS "values",
       CASE WHEN c.head IS NOT NULL THEN c.head -> 'evidence'
            ELSE e.items END AS evidence
  FROM base b
  JOIN evidence e USING (event_type, logical_key)
  LEFT JOIN chain c USING (event_type, logical_key);

CREATE OR REPLACE VIEW history.result_record AS
SELECT logical_key, season, game_id, identity ->> 'source_family' AS source_family,
       "values" ->> 'home_points' AS home_points,
       "values" ->> 'away_points' AS away_points,
       "values" ->> 'completion_state' AS completion_state,
       evidence, conflicted, chain_length
  FROM history.outcome_record
 WHERE event_type = 'result_recorded';

CREATE OR REPLACE VIEW history.grade_record AS
SELECT logical_key, season, game_id, identity ->> 'target' AS target,
       identity ->> 'forecast_id' AS forecast_id,
       identity ->> 'forecast_link' AS forecast_link,
       identity ->> 'unlinked_run_ref' AS unlinked_run_ref,
       identity ->> 'grading_version' AS grading_version,
       identity ->> 'market_snapshot_id' AS market_snapshot_id,
       identity ->> 'market_quote_id' AS market_quote_id,
       "values" ->> 'side' AS side, "values" ->> 'result' AS result,
       "values" ->> 'profit_units' AS profit_units,
       evidence, conflicted, chain_length
  FROM history.outcome_record
 WHERE event_type = 'grade_recorded';

-- One row per game with a result: a value only when every source family present agrees.
CREATE OR REPLACE VIEW history.game_result_current AS
WITH game AS (
    SELECT season, game_id, count(*)::INTEGER AS families,
           bool_or(conflicted) OR count(DISTINCT "values") > 1 AS conflicted,
           (array_agg("values"))[1] AS agreed
      FROM history.outcome_record
     WHERE event_type = 'result_recorded'
     GROUP BY season, game_id
)
SELECT season, game_id, families, conflicted,
       CASE WHEN NOT conflicted THEN agreed ->> 'home_points' END AS home_points,
       CASE WHEN NOT conflicted THEN agreed ->> 'away_points' END AS away_points,
       CASE WHEN NOT conflicted THEN agreed ->> 'completion_state' END
           AS completion_state
  FROM game;

CREATE OR REPLACE VIEW history.outcome_conflict AS
SELECT event_type AS kind, season, game_id, logical_key
  FROM history.outcome_record
 WHERE conflicted
UNION ALL
-- Families disagree although none is conflicted within itself.
SELECT 'cross_family_result', g.season, g.game_id, NULL
  FROM history.game_result_current g
 WHERE g.conflicted
   AND NOT EXISTS (
       SELECT 1 FROM history.outcome_record r
        WHERE r.event_type = 'result_recorded' AND r.conflicted
          AND r.season = g.season AND r.game_id = g.game_id);

-- Counts by season and season type; a game without a schedule_game event is 'UNKNOWN'.
-- `games` includes held games, which carry no results by design.
CREATE OR REPLACE VIEW history.outcome_coverage AS
WITH schedule AS (
    SELECT payload ->> 'season' AS season, payload ->> 'game_id' AS game_id,
           payload -> 'fields' ->> 'season_type' AS season_type
      FROM history.effective_events(NULL)
     WHERE event_type = 'schedule_game'
), grade AS (
    SELECT season, game_id, count(*) AS records,
           count(*) FILTER (WHERE conflicted) AS conflicted
      FROM history.outcome_record
     WHERE event_type = 'grade_recorded'
     GROUP BY season, game_id
), game AS (
    SELECT season, game_id FROM schedule
    UNION
    SELECT season, game_id FROM history.outcome_record
)
SELECT g.season, COALESCE(s.season_type, 'UNKNOWN') AS season_type,
       count(*)::INTEGER AS games,
       count(*) FILTER (WHERE NOT r.conflicted)::INTEGER AS result_present,
       count(*) FILTER (WHERE r.conflicted)::INTEGER AS result_conflicted,
       count(gr.game_id)::INTEGER AS games_with_grades,
       COALESCE(sum(gr.records), 0)::INTEGER AS grade_records,
       COALESCE(sum(gr.conflicted), 0)::INTEGER AS grade_conflicted
  FROM game g
  LEFT JOIN schedule s USING (season, game_id)
  LEFT JOIN history.game_result_current r USING (season, game_id)
  LEFT JOIN grade gr USING (season, game_id)
 GROUP BY 1, 2;

REVOKE ALL ON history.outcome_record, history.result_record, history.grade_record,
    history.game_result_current, history.outcome_conflict, history.outcome_coverage
    FROM PUBLIC, cks_web, cks_pipeline;
GRANT SELECT ON history.outcome_record, history.result_record, history.grade_record,
    history.game_result_current, history.outcome_conflict, history.outcome_coverage
    TO cks_pipeline;
