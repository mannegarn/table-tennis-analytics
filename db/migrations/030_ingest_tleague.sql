-- Japan Nojima T.League (Men & Women) raw ingestion schema.
-- Self-bootstrapping under ingest_tleague (ADR 0012), deriving scrape
-- eligibility from raw table existence + ingest_run_cooldowns (ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_tleague;

COMMENT ON SCHEMA ingest_tleague IS
    'Raw payloads, season targets, run history, and pending views for Japan T.League ingestion.';

CREATE TABLE IF NOT EXISTS ingest_tleague.ingest_runs (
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
    ON ingest_tleague.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_tleague.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_tleague.ingest_runs IS
    'Append-only T.League fetch attempt history for audit trails and cooldown backoff.';

CREATE TABLE IF NOT EXISTS ingest_tleague.season_targets (
    season text NOT NULL,
    season_start_year integer NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT season_targets_pkey PRIMARY KEY (season),
    CONSTRAINT season_targets_start_year_key UNIQUE (season_start_year),
    CONSTRAINT season_targets_start_year_check CHECK (
        season_start_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT season_targets_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    )
);

COMMENT ON TABLE ingest_tleague.season_targets IS
    'Discovered T.League seasons from the tleague.jp/schedule/ season dropdown.';

CREATE TABLE IF NOT EXISTS ingest_tleague.schedules_raw (
    season text NOT NULL,
    season_start_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT schedules_raw_pkey PRIMARY KEY (season),
    CONSTRAINT schedules_raw_start_year_key UNIQUE (season_start_year),
    CONSTRAINT schedules_raw_start_year_check CHECK (
        season_start_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT schedules_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT schedules_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT schedules_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT schedules_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE ingest_tleague.schedules_raw IS
    'Parsed tleague.jp/schedule/?season=YYYY JSONB payloads per T.League season.';

CREATE TABLE IF NOT EXISTS ingest_tleague.matches_raw (
    tie_id text NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    gender text NOT NULL,
    stage text NOT NULL,
    payload jsonb NOT NULL,
    raw_html text,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (tie_id),
    CONSTRAINT matches_raw_tie_id_check CHECK (tie_id ~ '^[1-9][0-9]*$'),
    CONSTRAINT matches_raw_start_year_check CHECK (
        season_start_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT matches_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT matches_raw_gender_check CHECK (gender IN ('M', 'W')),
    CONSTRAINT matches_raw_stage_check CHECK (stage IN ('RegularSeason', 'PlayOff')),
    CONSTRAINT matches_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT matches_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS matches_raw_season_gender_idx
    ON ingest_tleague.matches_raw (season, gender);

COMMENT ON TABLE ingest_tleague.matches_raw IS
    'Parsed tleague.jp/schedule/detail.php?id=TIE_ID JSONB payloads and optional raw HTML per finished tie.';

CREATE TABLE IF NOT EXISTS ingest_tleague.players_raw (
    player_id text NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT players_raw_pkey PRIMARY KEY (player_id),
    CONSTRAINT players_raw_player_id_check CHECK (player_id ~ '^[1-9][0-9]*$'),
    CONSTRAINT players_raw_start_year_check CHECK (
        season_start_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT players_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT players_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT players_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT players_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS players_raw_season_idx
    ON ingest_tleague.players_raw (season);

COMMENT ON TABLE ingest_tleague.players_raw IS
    'Parsed tleague.jp/player/detail.php JSONB profile payloads per T.League player_id.';

CREATE OR REPLACE VIEW ingest_tleague.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_tleague.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_tleague.ingest_runs AS s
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

COMMENT ON VIEW ingest_tleague.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing T.League (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_tleague.schedules_pending AS
SELECT
    t.season,
    t.season_start_year,
    CASE
        WHEN t.is_current_season THEN 'current'::text
        ELSE 'new'::text
    END AS reason,
    s.fetched_at
FROM ingest_tleague.season_targets AS t
LEFT JOIN ingest_tleague.schedules_raw AS s
    ON s.season = t.season
LEFT JOIN ingest_tleague.ingest_run_cooldowns AS c
    ON c.endpoint = 'tleague_schedule'
   AND c.entity_key = t.season
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (t.is_current_season OR s.season IS NULL)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_tleague.schedules_pending IS
    'T.League seasons eligible for schedule collection (current season or new, excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_tleague.matches_pending AS
WITH finished_ties AS (
    SELECT DISTINCT ON (btrim(m.value ->> 'tie_id'))
        btrim(m.value ->> 'tie_id') AS tie_id,
        s.season,
        s.season_start_year,
        btrim(m.value ->> 'gender') AS gender,
        btrim(m.value ->> 'stage') AS stage
    FROM ingest_tleague.schedules_raw AS s
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(s.payload -> 'ties') = 'array'
                THEN s.payload -> 'ties'
            ELSE '[]'::jsonb
        END
    ) AS m
    WHERE jsonb_typeof(m.value) = 'object'
      AND jsonb_typeof(m.value -> 'tie_id') IN ('string', 'number')
      AND btrim(m.value ->> 'tie_id') ~ '^[1-9][0-9]*$'
      AND m.value -> 'is_finished' = 'true'::jsonb
      AND jsonb_typeof(m.value -> 'gender') = 'string'
      AND btrim(m.value ->> 'gender') IN ('M', 'W')
      AND jsonb_typeof(m.value -> 'stage') = 'string'
      AND btrim(m.value ->> 'stage') IN ('RegularSeason', 'PlayOff')
    ORDER BY
        btrim(m.value ->> 'tie_id'),
        s.fetched_at DESC,
        s.season_start_year DESC,
        btrim(m.value ->> 'gender') ASC,
        btrim(m.value ->> 'stage') ASC
)
SELECT
    ft.tie_id,
    ft.season,
    ft.season_start_year,
    ft.gender,
    ft.stage,
    'new'::text AS reason
FROM finished_ties AS ft
LEFT JOIN ingest_tleague.matches_raw AS r
    ON r.tie_id = ft.tie_id
LEFT JOIN ingest_tleague.ingest_run_cooldowns AS c
    ON c.endpoint = 'tleague_match'
   AND c.entity_key = ft.tie_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE r.tie_id IS NULL
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_tleague.matches_pending IS
    'Finished T.League ties extracted from schedules_raw not yet landed or in cooldown.';

CREATE OR REPLACE VIEW ingest_tleague.players_pending AS
WITH rubber_players AS (
    SELECT
        btrim(p.value ->> 'player_id') AS player_id,
        m.season,
        m.season_start_year
    FROM ingest_tleague.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'rubbers') = 'array'
                THEN m.payload -> 'rubbers'
            ELSE '[]'::jsonb
        END
    ) AS rub
    CROSS JOIN LATERAL (
        VALUES
            (rub.value -> 'home_players'),
            (rub.value -> 'away_players')
    ) AS side_arr (players_json)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(rub.value) = 'object'
             AND jsonb_typeof(side_arr.players_json) = 'array'
                THEN side_arr.players_json
            ELSE '[]'::jsonb
        END
    ) AS p
    WHERE jsonb_typeof(p.value) = 'object'
      AND jsonb_typeof(p.value -> 'player_id') IN ('string', 'number')
      AND btrim(p.value ->> 'player_id') ~ '^[1-9][0-9]*$'
),
bench_players AS (
    SELECT
        btrim(p.value ->> 'player_id') AS player_id,
        m.season,
        m.season_start_year
    FROM ingest_tleague.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'bench_players') = 'array'
                THEN m.payload -> 'bench_players'
            ELSE '[]'::jsonb
        END
    ) AS p
    WHERE jsonb_typeof(p.value) = 'object'
      AND jsonb_typeof(p.value -> 'player_id') IN ('string', 'number')
      AND btrim(p.value ->> 'player_id') ~ '^[1-9][0-9]*$'
),
all_players AS (
    SELECT
        rp.player_id,
        rp.season,
        rp.season_start_year
    FROM rubber_players AS rp
    UNION ALL
    SELECT
        bp.player_id,
        bp.season,
        bp.season_start_year
    FROM bench_players AS bp
),
distinct_players AS (
    SELECT DISTINCT ON (ap.player_id)
        ap.player_id,
        ap.season,
        ap.season_start_year
    FROM all_players AS ap
    ORDER BY
        ap.player_id,
        ap.season_start_year DESC
)
SELECT
    dp.player_id,
    dp.season,
    dp.season_start_year,
    CASE
        WHEN r.player_id IS NULL THEN 'new'::text
        ELSE 'newer_season'::text
    END AS reason
FROM distinct_players AS dp
LEFT JOIN ingest_tleague.players_raw AS r
    ON r.player_id = dp.player_id
LEFT JOIN ingest_tleague.ingest_run_cooldowns AS c
    ON c.endpoint = 'tleague_player'
   AND c.entity_key = dp.player_id || ':' || dp.season_start_year::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.player_id IS NULL
    OR dp.season_start_year > r.season_start_year
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_tleague.players_pending IS
    'Distinct T.League player_ids from matches_raw needing initial or newer-season profile fetch.';
