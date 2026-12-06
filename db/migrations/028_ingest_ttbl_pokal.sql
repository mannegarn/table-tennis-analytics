-- Add Men's German Cup (TTBL-Pokal / DTTB-Pokal Herren) support to ingest_ttbl.
-- Adds a competition discriminator ('bundesliga' | 'pokal') with default
-- 'bundesliga' so existing Bundesliga rows backfill with zero churn.

ALTER TABLE ingest_ttbl.gameday_targets
    ADD COLUMN IF NOT EXISTS competition text NOT NULL DEFAULT 'bundesliga';

ALTER TABLE ingest_ttbl.gameday_targets
    DROP CONSTRAINT IF EXISTS gameday_targets_competition_check;
ALTER TABLE ingest_ttbl.gameday_targets
    ADD CONSTRAINT gameday_targets_competition_check
    CHECK (competition IN ('bundesliga', 'pokal'));

ALTER TABLE ingest_ttbl.gameday_targets
    DROP CONSTRAINT IF EXISTS gameday_targets_pkey;
ALTER TABLE ingest_ttbl.gameday_targets
    ADD CONSTRAINT gameday_targets_pkey
    PRIMARY KEY (competition, season, gameday_index);

COMMENT ON TABLE ingest_ttbl.gameday_targets IS
    'Discovered TTBL season + gameday targets from schedule __NEXT_DATA__ '
    '(Bundesliga and Pokal).';

ALTER TABLE ingest_ttbl.gamedays_raw
    ADD COLUMN IF NOT EXISTS competition text NOT NULL DEFAULT 'bundesliga';

ALTER TABLE ingest_ttbl.gamedays_raw
    DROP CONSTRAINT IF EXISTS gamedays_raw_competition_check;
ALTER TABLE ingest_ttbl.gamedays_raw
    ADD CONSTRAINT gamedays_raw_competition_check
    CHECK (competition IN ('bundesliga', 'pokal'));

ALTER TABLE ingest_ttbl.gamedays_raw
    DROP CONSTRAINT IF EXISTS gamedays_raw_pkey;
ALTER TABLE ingest_ttbl.gamedays_raw
    ADD CONSTRAINT gamedays_raw_pkey
    PRIMARY KEY (competition, season, gameday_index);

COMMENT ON TABLE ingest_ttbl.gamedays_raw IS
    'Raw Next.js _next/data JSON payloads per TTBL competition, season, and gameday index.';

ALTER TABLE ingest_ttbl.matches_raw
    ADD COLUMN IF NOT EXISTS competition text NOT NULL DEFAULT 'bundesliga';

ALTER TABLE ingest_ttbl.matches_raw
    DROP CONSTRAINT IF EXISTS matches_raw_competition_check;
ALTER TABLE ingest_ttbl.matches_raw
    ADD CONSTRAINT matches_raw_competition_check
    CHECK (competition IN ('bundesliga', 'pokal'));

CREATE INDEX IF NOT EXISTS matches_raw_competition_season_gameday_idx
    ON ingest_ttbl.matches_raw (competition, season, gameday_index);

COMMENT ON TABLE ingest_ttbl.matches_raw IS
    'Raw /api/internal/match payloads per TTBL tie (finished Bundesliga and Pokal matches).';

CREATE OR REPLACE VIEW ingest_ttbl.gamedays_pending AS
SELECT
    t.season,
    t.gameday_index,
    t.gameday_name,
    t.gameday_type,
    CASE
        WHEN t.is_current_season THEN 'current'::text
        ELSE 'new'::text
    END AS reason,
    g.fetched_at,
    t.competition
FROM ingest_ttbl.gameday_targets AS t
LEFT JOIN ingest_ttbl.gamedays_raw AS g
    ON
        g.competition = t.competition
        AND g.season = t.season
        AND g.gameday_index = t.gameday_index
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'ttbl_gameday'
        AND c.entity_key = CASE
            WHEN t.competition = 'bundesliga'
                THEN t.season || ':' || t.gameday_index::text
            ELSE t.competition || ':' || t.season || ':' || t.gameday_index::text
        END
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    (t.is_current_season OR g.season IS NULL)
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.gamedays_pending IS
    'TTBL gamedays eligible for collection across Bundesliga and Pokal '
    '(current season or uncollected, excluding cooldowns).';

CREATE OR REPLACE VIEW ingest_ttbl.matches_pending AS
WITH finished_matches AS (
    SELECT DISTINCT ON (m.value ->> 'id')
        m.value ->> 'id' AS match_id,
        g.season,
        CASE
            WHEN
                jsonb_typeof(m.value -> 'gameday') = 'object'
                AND jsonb_typeof(m.value -> 'gameday' -> 'index') IN ('number', 'string')
                AND (m.value -> 'gameday' ->> 'index') ~ '^[1-9][0-9]{0,8}$'
                THEN (m.value -> 'gameday' ->> 'index')::integer
            ELSE g.gameday_index
        END AS gameday_index,
        m.value ->> 'matchState' AS match_state,
        g.competition
    FROM ingest_ttbl.gamedays_raw AS g
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(g.payload -> 'pageProps' -> 'matches') = 'array'
                THEN g.payload -> 'pageProps' -> 'matches'
            ELSE '[]'::jsonb
        END
    ) AS m
    WHERE
        jsonb_typeof(m.value) = 'object'
        AND m.value ->> 'id' IS NOT NULL
        AND btrim(m.value ->> 'id') <> ''
        AND m.value ->> 'matchState' = 'Finished'
    ORDER BY
        m.value ->> 'id',
        g.fetched_at DESC,
        g.season DESC,
        g.gameday_index DESC,
        g.competition ASC
)
SELECT
    fm.match_id,
    fm.season,
    fm.gameday_index,
    fm.match_state,
    'new'::text AS reason,
    fm.competition
FROM finished_matches AS fm
LEFT JOIN ingest_ttbl.matches_raw AS r
    ON r.match_id = fm.match_id
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'ttbl_match'
        AND c.entity_key = fm.match_id
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    r.match_id IS NULL
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.matches_pending IS
    'Finished TTBL Bundesliga and Pokal matches extracted from gamedays_raw '
    'not yet landed or in cooldown.';
