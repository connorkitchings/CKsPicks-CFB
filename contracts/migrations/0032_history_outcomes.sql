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
