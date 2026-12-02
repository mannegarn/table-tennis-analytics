-- TTBL (German Table Tennis Bundesliga) raw ingestion schema and pending views.
-- Self-bootstrapping under ingest_ttbl (ADR 0012), deriving scrape eligibility
-- from raw table existence + ingest_run_cooldowns (ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_ttbl;

COMMENT ON SCHEMA ingest_ttbl IS
    'Raw payloads, target inventory, run history, and pending views for TTBL ingestion.';

CREATE TABLE IF NOT EXISTS ingest_ttbl.ingest_runs (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint text NOT NULL,
    entity_key text NOT NULL,
    status text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL DEFAULT now(),
    http_status integer,
    received_count integer,
    payload_sha256 text,
    error text,
    CONSTRAINT ingest_runs_status_check CHECK (status IN ('succeeded', 'failed')),
    CONSTRAINT ingest_runs_window_check CHECK (finished_at >= started_at),
    CONSTRAINT ingest_runs_http_status_check CHECK (
        http_status IS NULL OR http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT ingest_runs_received_count_check CHECK (
        received_count IS NULL OR received_count >= 0
    ),
    CONSTRAINT ingest_runs_sha256_check CHECK (
        payload_sha256 IS NULL OR payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS ingest_runs_entity_idx
    ON ingest_ttbl.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_ttbl.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_ttbl.ingest_runs IS
    'Append-only TTBL fetch attempt history used for audit trails and cooldown backoff.';

CREATE TABLE IF NOT EXISTS ingest_ttbl.gameday_targets (
    season text NOT NULL,
    gameday_index integer NOT NULL,
    gameday_name text,
    gameday_type text,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT gameday_targets_pkey PRIMARY KEY (season, gameday_index),
    CONSTRAINT gameday_targets_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT gameday_targets_index_check CHECK (gameday_index >= 1)
);

COMMENT ON TABLE ingest_ttbl.gameday_targets IS
    'Discovered TTBL season + gameday targets from schedule __NEXT_DATA__.';

CREATE TABLE IF NOT EXISTS ingest_ttbl.gamedays_raw (
    season text NOT NULL,
    gameday_index integer NOT NULL,
    payload jsonb NOT NULL,
    build_id text NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT gamedays_raw_pkey PRIMARY KEY (season, gameday_index),
    CONSTRAINT gamedays_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT gamedays_raw_index_check CHECK (gameday_index >= 1),
    CONSTRAINT gamedays_raw_build_id_check CHECK (btrim(build_id) <> ''),
    CONSTRAINT gamedays_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT gamedays_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT gamedays_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE ingest_ttbl.gamedays_raw IS
    'Raw Next.js _next/data JSON payloads per TTBL season and gameday index.';

CREATE TABLE IF NOT EXISTS ingest_ttbl.matches_raw (
    match_id text NOT NULL,
    season text NOT NULL,
    gameday_index integer NOT NULL,
    match_state text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (match_id),
    CONSTRAINT matches_raw_match_id_check CHECK (btrim(match_id) <> ''),
    CONSTRAINT matches_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT matches_raw_index_check CHECK (gameday_index >= 1),
    CONSTRAINT matches_raw_match_state_check CHECK (btrim(match_state) <> ''),
    CONSTRAINT matches_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT matches_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS matches_raw_season_gameday_idx
    ON ingest_ttbl.matches_raw (season, gameday_index);

COMMENT ON TABLE ingest_ttbl.matches_raw IS
    'Raw /api/internal/match payloads per TTBL tie (finished matches).';

CREATE OR REPLACE VIEW ingest_ttbl.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_ttbl.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_ttbl.ingest_runs AS s
          WHERE s.endpoint = r.endpoint
            AND s.entity_key = r.entity_key
            AND s.status = 'succeeded'
            AND (
                s.finished_at > r.finished_at
                OR (s.finished_at = r.finished_at AND s.run_id > r.run_id)
            )
      )
)
SELECT
    f.endpoint,
    f.entity_key,
    COUNT(*)::int AS failure_count,
    MAX(f.finished_at) AS last_failed_at,
    MAX(f.finished_at) + CASE
        WHEN COUNT(*) = 1 THEN interval '1 hour'
        WHEN COUNT(*) = 2 THEN interval '4 hours'
        WHEN COUNT(*) = 3 THEN interval '24 hours'
        ELSE interval '7 days'
    END AS retry_after
FROM recent_unrecovered_failures AS f
GROUP BY f.endpoint, f.entity_key;

COMMENT ON VIEW ingest_ttbl.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing TTBL (endpoint, entity_key).';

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
    g.fetched_at
FROM ingest_ttbl.gameday_targets AS t
LEFT JOIN ingest_ttbl.gamedays_raw AS g
    ON g.season = t.season
   AND g.gameday_index = t.gameday_index
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON c.endpoint = 'ttbl_gameday'
   AND c.entity_key = t.season || ':' || t.gameday_index::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (t.is_current_season OR g.season IS NULL)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.gamedays_pending IS
    'TTBL gamedays eligible for collection (current season or uncollected, excluding cooldowns).';

CREATE OR REPLACE VIEW ingest_ttbl.matches_pending AS
WITH finished_matches AS (
    SELECT DISTINCT ON (m.value ->> 'id')
        m.value ->> 'id' AS match_id,
        g.season,
        g.gameday_index,
        m.value ->> 'matchState' AS match_state
    FROM ingest_ttbl.gamedays_raw AS g
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(g.payload -> 'pageProps' -> 'matches') = 'array'
                THEN g.payload -> 'pageProps' -> 'matches'
            ELSE '[]'::jsonb
        END
    ) AS m
    WHERE jsonb_typeof(m.value) = 'object'
      AND m.value ->> 'id' IS NOT NULL
      AND btrim(m.value ->> 'id') <> ''
      AND m.value ->> 'matchState' = 'Finished'
    ORDER BY
        m.value ->> 'id',
        g.fetched_at DESC,
        g.season DESC,
        g.gameday_index DESC
)
SELECT
    fm.match_id,
    fm.season,
    fm.gameday_index,
    fm.match_state,
    'new'::text AS reason
FROM finished_matches AS fm
LEFT JOIN ingest_ttbl.matches_raw AS r
    ON r.match_id = fm.match_id
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON c.endpoint = 'ttbl_match'
   AND c.entity_key = fm.match_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE r.match_id IS NULL
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.matches_pending IS
    'Finished TTBL matches extracted from gamedays_raw not yet landed or in cooldown.';
