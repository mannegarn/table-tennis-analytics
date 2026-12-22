-- ETTU (European Table Tennis Union via ettu.tv Stupa OTT API) raw ingestion schema.
-- Self-bootstrapping under ingest_ettu (ADR 0012), deriving scrape eligibility
-- from raw table existence + event lifecycle + ingest_run_cooldowns (ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_ettu;

COMMENT ON SCHEMA ingest_ettu IS
    'Raw payloads, target inventories, run history, and pending views for ETTU ingestion.';

CREATE TABLE IF NOT EXISTS ingest_ettu.ingest_runs (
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
    ON ingest_ettu.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_ettu.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_ettu.ingest_runs IS
    'Append-only ETTU fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint: one inverted
-- upstream date typo must not abort discovery (see 003_events_unpacked.sql).
-- Pending views normalize the window end with GREATEST(start_date, end_date).
CREATE TABLE IF NOT EXISTS ingest_ettu.event_targets (
    event_id bigint NOT NULL,
    competition_family text NOT NULL,
    event_name text NOT NULL,
    event_type text,
    event_status integer NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    raw_event jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT event_targets_pkey PRIMARY KEY (event_id),
    CONSTRAINT event_targets_event_id_check CHECK (event_id > 0),
    CONSTRAINT event_targets_competition_family_check CHECK (
        competition_family IN (
            'european_individual_championships',
            'european_team_championships',
            'europe_top_16',
            'champions_league_men',
            'champions_league_women',
            'europe_cup_men',
            'europe_cup_women'
        )
    ),
    CONSTRAINT event_targets_event_name_check CHECK (btrim(event_name) <> ''),
    CONSTRAINT event_targets_event_type_check CHECK (
        event_type IS NULL OR btrim(event_type) <> ''
    ),
    CONSTRAINT event_targets_event_status_check CHECK (event_status >= 0),
    CONSTRAINT event_targets_raw_event_check CHECK (
        jsonb_typeof(raw_event) = 'object'
    )
);

COMMENT ON TABLE ingest_ettu.event_targets IS
    'Discovered in-scope senior ETTU events from ettu.tv Stupa get_events.';

CREATE TABLE IF NOT EXISTS ingest_ettu.category_targets (
    event_category_id bigint NOT NULL,
    event_id bigint NOT NULL,
    category_abbr text,
    category_name text NOT NULL,
    participant_type_id integer,
    gender_id integer,
    raw_category jsonb NOT NULL,
    stages_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT category_targets_pkey PRIMARY KEY (event_category_id),
    CONSTRAINT category_targets_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_ettu.event_targets (event_id),
    CONSTRAINT category_targets_id_check CHECK (event_category_id > 0),
    CONSTRAINT category_targets_event_id_check CHECK (event_id > 0),
    CONSTRAINT category_targets_name_check CHECK (btrim(category_name) <> ''),
    CONSTRAINT category_targets_participant_type_check CHECK (
        participant_type_id IS NULL OR participant_type_id >= 0
    ),
    CONSTRAINT category_targets_gender_check CHECK (
        gender_id IS NULL OR gender_id >= 0
    ),
    CONSTRAINT category_targets_raw_category_check CHECK (
        jsonb_typeof(raw_category) = 'object'
    ),
    CONSTRAINT category_targets_stages_json_check CHECK (
        jsonb_typeof(stages_json) = 'array'
    )
);

CREATE INDEX IF NOT EXISTS category_targets_event_idx
    ON ingest_ettu.category_targets (event_id);

COMMENT ON TABLE ingest_ettu.category_targets IS
    'Discovered ETTU event categories and stage metadata from get_events_categories and get_stages.';

CREATE TABLE IF NOT EXISTS ingest_ettu.category_matches_raw (
    event_category_id bigint NOT NULL,
    event_id bigint NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT category_matches_raw_pkey PRIMARY KEY (event_category_id),
    CONSTRAINT category_matches_raw_id_check CHECK (event_category_id > 0),
    CONSTRAINT category_matches_raw_event_id_check CHECK (event_id > 0),
    CONSTRAINT category_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT category_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT category_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT category_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS category_matches_raw_event_idx
    ON ingest_ettu.category_matches_raw (event_id);

COMMENT ON TABLE ingest_ettu.category_matches_raw IS
    'Raw Stupa /ott/v1/matches JSON array payloads (with nested sub_matches) per event_category_id.';

CREATE TABLE IF NOT EXISTS ingest_ettu.event_participants_raw (
    event_id bigint NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT event_participants_raw_pkey PRIMARY KEY (event_id),
    CONSTRAINT event_participants_raw_event_id_check CHECK (event_id > 0),
    CONSTRAINT event_participants_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT event_participants_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT event_participants_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT event_participants_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_ettu.event_participants_raw IS
    'Raw Stupa /ott/v1/get_event_participants JSON payloads per event_id for player metadata fallback.';

CREATE OR REPLACE VIEW ingest_ettu.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_ettu.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_ettu.ingest_runs AS s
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

COMMENT ON VIEW ingest_ettu.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing ETTU (endpoint, entity_key).';

-- Both pending views align their post-event grace window (window_end = effective_end + 7)
-- with their stale cutoff ((fetched_at AT TIME ZONE 'UTC')::date <= window_end) so an
-- event fetched mid-window always gets one catch-up fetch after the window closes.
CREATE OR REPLACE VIEW ingest_ettu.category_matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
event_windows AS (
    SELECT
        e.event_id,
        e.competition_family,
        e.event_name,
        e.event_status,
        e.start_date,
        e.end_date,
        GREATEST(e.start_date, e.end_date) AS effective_end_date,
        GREATEST(e.start_date, e.end_date) + 7 AS window_end
    FROM ingest_ettu.event_targets AS e
)
SELECT
    ct.event_category_id,
    ct.event_id,
    ew.competition_family,
    ew.event_name,
    ct.category_abbr,
    ct.category_name,
    ew.event_status,
    ew.start_date,
    ew.end_date,
    CASE
        WHEN r.event_category_id IS NULL THEN 'new'::text
        WHEN ew.event_status = 13 THEN 'ongoing'::text
        WHEN b.today <= ew.effective_end_date THEN 'active_window'::text
        WHEN b.today <= ew.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_ettu.category_targets AS ct
INNER JOIN event_windows AS ew
    ON ew.event_id = ct.event_id
CROSS JOIN bounds AS b
LEFT JOIN ingest_ettu.category_matches_raw AS r
    ON r.event_category_id = ct.event_category_id
LEFT JOIN ingest_ettu.ingest_run_cooldowns AS c
    ON c.endpoint = 'ettu_category_matches'
   AND c.entity_key = ct.event_category_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    ew.event_status IN (13, 15)
    OR b.today >= ew.start_date - 7
)
  AND (
      r.event_category_id IS NULL
      OR ew.event_status = 13
      OR b.today <= ew.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ettu.category_matches_pending IS
    'ETTU event categories eligible for match collection (new, ongoing, active/post-event window, or stale after window close, excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_ettu.event_participants_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
event_windows AS (
    SELECT
        e.event_id,
        e.competition_family,
        e.event_name,
        e.event_status,
        e.start_date,
        e.end_date,
        GREATEST(e.start_date, e.end_date) AS effective_end_date,
        GREATEST(e.start_date, e.end_date) + 7 AS window_end
    FROM ingest_ettu.event_targets AS e
)
SELECT
    ew.event_id,
    ew.competition_family,
    ew.event_name,
    ew.event_status,
    ew.start_date,
    ew.end_date,
    CASE
        WHEN r.event_id IS NULL THEN 'new'::text
        WHEN ew.event_status = 13 THEN 'ongoing'::text
        WHEN b.today <= ew.effective_end_date THEN 'active_window'::text
        WHEN b.today <= ew.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM event_windows AS ew
CROSS JOIN bounds AS b
LEFT JOIN ingest_ettu.event_participants_raw AS r
    ON r.event_id = ew.event_id
LEFT JOIN ingest_ettu.ingest_run_cooldowns AS c
    ON c.endpoint = 'ettu_event_participants'
   AND c.entity_key = ew.event_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    ew.event_status IN (13, 15)
    OR b.today >= ew.start_date - 7
)
  AND (
      r.event_id IS NULL
      OR ew.event_status = 13
      OR b.today <= ew.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ettu.event_participants_pending IS
    'ETTU events eligible for participant roster collection (new, ongoing, active/post-event window, or stale after window close, excl. cooldowns).';
