-- ITTF-hosted tournament results (results.ittf.com Bornan static JSON, plus
-- optional Bornan v2 multi-sport adapters) raw ingestion schema.
-- Self-bootstrapping under ingest_results_ittf (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_results_ittf;

COMMENT ON SCHEMA ingest_results_ittf IS
    'Raw Bornan JSON payloads, event targets, run history, and pending views for ITTF-hosted tournament results ingestion.';

CREATE TABLE IF NOT EXISTS ingest_results_ittf.ingest_runs (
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
    ON ingest_results_ittf.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_results_ittf.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_results_ittf.ingest_runs IS
    'Append-only results.ittf.com fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint: an inverted
-- upstream date typo must not abort discovery (see 003_events_unpacked.sql).
-- Pending views normalize the window end with GREATEST(start_date, end_date).
CREATE TABLE IF NOT EXISTS ingest_results_ittf.event_targets (
    champ_code text NOT NULL,
    upstream_source text NOT NULL DEFAULT 'results_ittf',
    wtt_event_id bigint,
    event_year integer NOT NULL,
    event_name text NOT NULL,
    competition_family text NOT NULL,
    location text,
    logo_country_code text,
    start_date date NOT NULL,
    end_date date NOT NULL,
    champ_dates jsonb NOT NULL DEFAULT '[]'::jsonb,
    event_keys jsonb NOT NULL DEFAULT '[]'::jsonb,
    is_active boolean NOT NULL DEFAULT TRUE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT event_targets_pkey PRIMARY KEY (champ_code),
    CONSTRAINT event_targets_champ_code_check CHECK (
        champ_code ~ '^[A-Za-z0-9_-]+$'
    ),
    CONSTRAINT event_targets_upstream_check CHECK (
        upstream_source IN ('results_ittf', 'bornan_v2')
    ),
    CONSTRAINT event_targets_wtt_event_id_check CHECK (
        wtt_event_id IS NULL OR wtt_event_id > 0
    ),
    CONSTRAINT event_targets_event_year_check CHECK (
        event_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT event_targets_event_name_check CHECK (btrim(event_name) <> ''),
    CONSTRAINT event_targets_competition_family_check CHECK (
        competition_family IN (
            'continental_championships',
            'continental_cup',
            'regional_championships',
            'olympic_qualification',
            'wttc_qualification',
            'multi_sport_games',
            'international_open'
        )
    ),
    CONSTRAINT event_targets_location_check CHECK (
        location IS NULL OR btrim(location) <> ''
    ),
    CONSTRAINT event_targets_logo_country_code_check CHECK (
        logo_country_code IS NULL OR logo_country_code ~ '^[A-Z]{3}$'
    ),
    CONSTRAINT event_targets_champ_dates_check CHECK (
        jsonb_typeof(champ_dates) = 'array'
    ),
    CONSTRAINT event_targets_event_keys_check CHECK (
        jsonb_typeof(event_keys) = 'array'
    )
);

CREATE INDEX IF NOT EXISTS event_targets_year_idx
    ON ingest_results_ittf.event_targets (event_year, competition_family);

COMMENT ON TABLE ingest_results_ittf.event_targets IS
    'Discovered in-scope senior able-bodied ITTF-hosted events from results.ittf.com (champs_d{year}.json + champ.json).';

CREATE TABLE IF NOT EXISTS ingest_results_ittf.champs_raw (
    champ_code text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT champs_raw_pkey PRIMARY KEY (champ_code),
    CONSTRAINT champs_raw_event_fk FOREIGN KEY (champ_code)
        REFERENCES ingest_results_ittf.event_targets (champ_code),
    CONSTRAINT champs_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT champs_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT champs_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT champs_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_results_ittf.champs_raw IS
    'Raw Bornan {champ_code}/champ.json metadata payloads (dates, events, phases).';

CREATE TABLE IF NOT EXISTS ingest_results_ittf.day_matches_raw (
    champ_code text NOT NULL,
    match_date date NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT day_matches_raw_pkey PRIMARY KEY (champ_code, match_date),
    CONSTRAINT day_matches_raw_event_fk FOREIGN KEY (champ_code)
        REFERENCES ingest_results_ittf.event_targets (champ_code),
    CONSTRAINT day_matches_raw_payload_check CHECK (jsonb_typeof(payload) = 'array'),
    CONSTRAINT day_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT day_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT day_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS day_matches_raw_champ_idx
    ON ingest_results_ittf.day_matches_raw (champ_code);

COMMENT ON TABLE ingest_results_ittf.day_matches_raw IS
    'Raw Bornan {champ_code}/match/d{YYYY-MM-DD}.json arrays (matches, nested SubMatches team rubbers, game Splits, and serve/receive Stats).';

CREATE OR REPLACE VIEW ingest_results_ittf.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_results_ittf.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_results_ittf.ingest_runs AS s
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

COMMENT ON VIEW ingest_results_ittf.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing results_ittf (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_results_ittf.champs_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        et.champ_code,
        et.upstream_source,
        et.event_year,
        et.event_name,
        et.start_date,
        et.end_date,
        GREATEST(et.start_date, et.end_date) + 3 AS window_end
    FROM ingest_results_ittf.event_targets AS et
    WHERE et.is_active
      AND et.upstream_source = 'results_ittf'
)
SELECT
    t.champ_code,
    t.event_year,
    t.event_name,
    t.start_date,
    t.end_date,
    CASE
        WHEN r.champ_code IS NULL THEN 'new'::text
        WHEN b.today <= t.window_end THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_results_ittf.champs_raw AS r
    ON r.champ_code = t.champ_code
LEFT JOIN ingest_results_ittf.ingest_run_cooldowns AS c
    ON c.endpoint = 'results_ittf_champ'
   AND c.entity_key = t.champ_code
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
      r.champ_code IS NULL
      OR b.today <= t.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= t.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_results_ittf.champs_pending IS
    'Active results_ittf events needing initial or post-window champ.json collection.';

CREATE OR REPLACE VIEW ingest_results_ittf.day_matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
target_days AS (
    SELECT DISTINCT
        et.champ_code,
        et.event_year,
        et.event_name,
        et.start_date,
        et.end_date,
        GREATEST(et.start_date, et.end_date) + 3 AS window_end,
        btrim(d.value)::date AS match_date
    FROM ingest_results_ittf.event_targets AS et
    CROSS JOIN LATERAL jsonb_array_elements_text(et.champ_dates) AS d (value)
    WHERE et.is_active
      AND et.upstream_source = 'results_ittf'
      AND btrim(d.value) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
)
SELECT
    td.champ_code,
    td.match_date,
    td.event_year,
    td.event_name,
    td.start_date,
    td.end_date,
    CASE
        WHEN r.champ_code IS NULL THEN 'new'::text
        WHEN b.today <= td.window_end THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM target_days AS td
CROSS JOIN bounds AS b
LEFT JOIN ingest_results_ittf.day_matches_raw AS r
    ON r.champ_code = td.champ_code
   AND r.match_date = td.match_date
LEFT JOIN ingest_results_ittf.ingest_run_cooldowns AS c
    ON c.endpoint = 'results_ittf_day_matches'
   AND c.entity_key = td.champ_code || ':' || to_char(td.match_date, 'YYYY-MM-DD')
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE td.match_date <= b.today + 1
  AND (
      r.champ_code IS NULL
      OR b.today <= td.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= td.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_results_ittf.day_matches_pending IS
    'Event-day pairs eligible for results.ittf.com match/d{YYYY-MM-DD}.json collection.';
