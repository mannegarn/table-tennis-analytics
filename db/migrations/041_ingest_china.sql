-- Chinese domestic table tennis (National Games, All-China Championships,
-- CTTSL) raw ingestion schema.
-- Self-bootstrapping under ingest_china (ADR 0012), deriving scrape eligibility
-- strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_china;

COMMENT ON SCHEMA ingest_china IS
    'Raw parsed JSONB payloads, event targets, run history, and pending views for Chinese domestic table tennis ingestion.';

CREATE TABLE IF NOT EXISTS ingest_china.ingest_runs (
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
    ON ingest_china.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_china.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_china.ingest_runs IS
    'Append-only China domestic fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint; pending views
-- normalize date bounds with GREATEST(start_date, end_date).
CREATE TABLE IF NOT EXISTS ingest_china.event_targets (
    event_key text NOT NULL,
    upstream_source text NOT NULL,
    competition_type text NOT NULL,
    season integer NOT NULL,
    event_name text NOT NULL,
    gender_scope text NOT NULL,
    source_identifier text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    country text NOT NULL DEFAULT 'CHN',
    city text,
    is_first_to_8_games boolean NOT NULL DEFAULT FALSE,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    is_active boolean NOT NULL DEFAULT TRUE,
    stage_dates jsonb NOT NULL DEFAULT '{}'::jsonb,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT event_targets_pkey PRIMARY KEY (event_key),
    CONSTRAINT event_targets_key_check CHECK (event_key ~ '^[a-z0-9_]+$'),
    CONSTRAINT event_targets_upstream_check CHECK (
        upstream_source IN (
            'zh_wikipedia',
            'tabletennis_media',
            'ctta_scorecard',
            'chinese_archive'
        )
    ),
    CONSTRAINT event_targets_competition_type_check CHECK (
        competition_type IN (
            'national_games',
            'national_championships',
            'cttsl'
        )
    ),
    CONSTRAINT event_targets_season_check CHECK (season BETWEEN 2020 AND 2100),
    CONSTRAINT event_targets_name_check CHECK (btrim(event_name) <> ''),
    CONSTRAINT event_targets_gender_scope_check CHECK (
        gender_scope IN ('M', 'F', 'BOTH')
    ),
    CONSTRAINT event_targets_source_identifier_check CHECK (
        btrim(source_identifier) <> ''
    ),
    CONSTRAINT event_targets_country_check CHECK (country ~ '^[A-Z]{3}$'),
    CONSTRAINT event_targets_city_check CHECK (city IS NULL OR btrim(city) <> ''),
    CONSTRAINT event_targets_stage_dates_check CHECK (
        jsonb_typeof(stage_dates) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS event_targets_season_idx
    ON ingest_china.event_targets (season, competition_type);

COMMENT ON TABLE ingest_china.event_targets IS
    'Curated registry of in-scope Chinese domestic tournaments (National Games, All-China Championships, CTTSL) with verified stage date anchors.';

CREATE TABLE IF NOT EXISTS ingest_china.events_raw (
    event_key text NOT NULL,
    upstream_source text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT events_raw_pkey PRIMARY KEY (event_key),
    CONSTRAINT events_raw_event_fk FOREIGN KEY (event_key)
        REFERENCES ingest_china.event_targets (event_key),
    CONSTRAINT events_raw_upstream_check CHECK (
        upstream_source IN (
            'zh_wikipedia',
            'tabletennis_media',
            'ctta_scorecard',
            'chinese_archive'
        )
    ),
    CONSTRAINT events_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT events_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT events_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT events_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_china.events_raw IS
    'Normalized parsed JSONB payloads (ties, matches, games, players, linked slugs) per Chinese domestic tournament.';

CREATE TABLE IF NOT EXISTS ingest_china.players_raw (
    player_slug text NOT NULL,
    upstream_source text NOT NULL DEFAULT 'tabletennis_media',
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT players_raw_pkey PRIMARY KEY (player_slug),
    CONSTRAINT players_raw_slug_check CHECK (
        player_slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'
    ),
    CONSTRAINT players_raw_upstream_check CHECK (
        upstream_source IN ('tabletennis_media')
    ),
    CONSTRAINT players_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT players_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT players_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_china.players_raw IS
    'Parsed player bio JSONB payloads (DOB, height, IOC country, hand/grip, Simplified Chinese name) from tabletennis.media player profiles.';

CREATE OR REPLACE VIEW ingest_china.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_china.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_china.ingest_runs AS s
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

COMMENT ON VIEW ingest_china.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing China domestic (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_china.events_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
event_windows AS (
    SELECT
        et.event_key,
        et.upstream_source,
        et.competition_type,
        et.season,
        et.event_name,
        et.gender_scope,
        et.source_identifier,
        et.start_date,
        et.end_date,
        et.is_first_to_8_games,
        et.is_current_season,
        CASE et.upstream_source
            WHEN 'zh_wikipedia' THEN 'china_zhwiki_page'::text
            WHEN 'tabletennis_media' THEN 'china_ttmedia_event'::text
            ELSE 'china_' || et.upstream_source
        END AS endpoint_name,
        LEAST(et.start_date, et.end_date) - 1 AS window_start,
        GREATEST(et.start_date, et.end_date) AS effective_end_date,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_china.event_targets AS et
    WHERE et.is_active
)
SELECT
    ew.event_key,
    ew.upstream_source,
    ew.competition_type,
    ew.season,
    ew.event_name,
    ew.gender_scope,
    ew.source_identifier,
    ew.start_date,
    ew.end_date,
    ew.is_first_to_8_games,
    CASE
        WHEN r.event_key IS NULL THEN 'new'::text
        WHEN
            ew.is_current_season
            AND b.today >= ew.window_start
            AND b.today <= ew.window_end
            THEN 'active_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM event_windows AS ew
CROSS JOIN bounds AS b
LEFT JOIN ingest_china.events_raw AS r
    ON r.event_key = ew.event_key
LEFT JOIN ingest_china.ingest_run_cooldowns AS c
    ON c.endpoint = ew.endpoint_name
   AND c.entity_key = ew.event_key
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.event_key IS NULL
    OR (
        ew.is_current_season
        AND b.today >= ew.window_start
        AND b.today <= ew.window_end
    )
    OR (
        b.today > ew.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_china.events_pending IS
    'Active Chinese domestic event targets eligible for initial fetch, active-season refresh, or post-window catch-up (excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_china.players_pending AS
WITH linked_slugs AS (
    SELECT DISTINCT lower(btrim(s.value #>> '{}')) AS player_slug
    FROM ingest_china.events_raw AS e
    INNER JOIN ingest_china.event_targets AS et
        ON et.event_key = e.event_key
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(e.payload -> 'linked_player_slugs') = 'array'
                THEN e.payload -> 'linked_player_slugs'
            ELSE '[]'::jsonb
        END
    ) AS s (value)
    WHERE et.is_active
      AND e.upstream_source = 'tabletennis_media'
      AND jsonb_typeof(s.value) = 'string'
      AND lower(btrim(s.value #>> '{}')) ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'
)
SELECT
    ls.player_slug,
    CASE
        WHEN pr.player_slug IS NULL THEN 'new'::text
        ELSE 'stale'::text
    END AS reason,
    pr.fetched_at,
    pr.received_count AS previous_received_count
FROM linked_slugs AS ls
LEFT JOIN ingest_china.players_raw AS pr
    ON pr.player_slug = ls.player_slug
LEFT JOIN ingest_china.ingest_run_cooldowns AS c
    ON c.endpoint = 'china_ttmedia_player'
   AND c.entity_key = ls.player_slug
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    pr.player_slug IS NULL
    OR pr.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_china.players_pending IS
    'Linked tabletennis.media player profile slugs from events_raw needing initial fetch or 90-day refresh (excl. cooldowns).';
