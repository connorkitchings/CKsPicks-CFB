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
