-- Multisport Games (Olympics, Asian Games, European Games, Pan American Games,
-- Commonwealth Games, Universiade) raw ingestion schema sourced from Wikipedia
-- MediaWiki API (en.wikipedia.org and de.wikipedia.org).
-- Self-bootstrapping under ingest_multisport (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, 0005).

CREATE SCHEMA IF NOT EXISTS ingest_multisport;

COMMENT ON SCHEMA ingest_multisport IS
    'Raw MediaWiki wikitext, title resolutions, parsed JSONB payloads, targets, run history, and pending views for Multisport Games ingestion.';

CREATE TABLE IF NOT EXISTS ingest_multisport.ingest_runs (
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
    ON ingest_multisport.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_multisport.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_multisport.ingest_runs IS
    'Append-only Multisport Wikipedia fetch attempt history for audit trails and cooldown backoff.';

-- ---------------------------------------------------------------------------
-- 1. Curated Wikipedia page targets
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_multisport.event_targets (
    page_key text PRIMARY KEY,
    event_key text NOT NULL,
    event_name text NOT NULL,
    event_type text NOT NULL,
    lang text NOT NULL,
    page_title text NOT NULL,
    page_role text NOT NULL,
    city text NOT NULL,
    country text NOT NULL,
    continent_code text NOT NULL,
    timezone text NOT NULL,
    event_start_date date NOT NULL,
    event_end_date date NOT NULL,
    round_dates jsonb NOT NULL,
    is_active boolean NOT NULL DEFAULT TRUE,
    superseded_by text,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT event_targets_lang_title_key UNIQUE (lang, page_title),
    CONSTRAINT event_targets_page_key_check CHECK (btrim(page_key) <> ''),
    CONSTRAINT event_targets_event_key_check CHECK (btrim(event_key) <> ''),
    CONSTRAINT event_targets_event_name_check CHECK (btrim(event_name) <> ''),
    CONSTRAINT event_targets_event_type_check CHECK (btrim(event_type) <> ''),
    CONSTRAINT event_targets_lang_check CHECK (lang IN ('en', 'de')),
    CONSTRAINT event_targets_page_title_check CHECK (btrim(page_title) <> ''),
    CONSTRAINT event_targets_page_role_check CHECK (
        page_role IN ('ms', 'ws', 'mt', 'wt', 'both_singles')
    ),
    CONSTRAINT event_targets_city_check CHECK (btrim(city) <> ''),
    CONSTRAINT event_targets_country_check CHECK (btrim(country) <> ''),
    CONSTRAINT event_targets_continent_check CHECK (btrim(continent_code) <> ''),
    CONSTRAINT event_targets_timezone_check CHECK (btrim(timezone) <> ''),
    CONSTRAINT event_targets_date_range_check CHECK (
        event_end_date >= event_start_date
    ),
    CONSTRAINT event_targets_round_dates_check CHECK (
        jsonb_typeof(round_dates) = 'object'
    ),
    CONSTRAINT event_targets_superseded_by_check CHECK (
        superseded_by IS NULL OR btrim(superseded_by) <> ''
    )
);

COMMENT ON TABLE ingest_multisport.event_targets IS
    'Curated Wikipedia target pages for Multisport Games table tennis events.';

-- ---------------------------------------------------------------------------
-- 2. Raw Wikipedia wikitext + parsed payloads
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_multisport.pages_raw (
    page_key text PRIMARY KEY,
    event_key text NOT NULL,
    lang text NOT NULL,
    page_id bigint NOT NULL,
    revid bigint NOT NULL,
    canonical_title text NOT NULL,
    raw_wikitext text NOT NULL,
    title_resolutions jsonb NOT NULL DEFAULT '{}'::jsonb,
    parsed_payload jsonb NOT NULL,
    diagnostics jsonb NOT NULL DEFAULT '{}'::jsonb,
    parser_version text NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL DEFAULT 0,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pages_raw_lang_page_id_key UNIQUE (lang, page_id),
    CONSTRAINT pages_raw_page_key_check CHECK (btrim(page_key) <> ''),
    CONSTRAINT pages_raw_event_key_check CHECK (btrim(event_key) <> ''),
    CONSTRAINT pages_raw_lang_check CHECK (lang IN ('en', 'de')),
    CONSTRAINT pages_raw_page_id_check CHECK (page_id > 0),
    CONSTRAINT pages_raw_revid_check CHECK (revid > 0),
    CONSTRAINT pages_raw_canonical_title_check CHECK (btrim(canonical_title) <> ''),
    CONSTRAINT pages_raw_title_resolutions_check CHECK (
        jsonb_typeof(title_resolutions) = 'object'
    ),
    CONSTRAINT pages_raw_parsed_payload_check CHECK (
        jsonb_typeof(parsed_payload) = 'object'
    ),
    CONSTRAINT pages_raw_diagnostics_check CHECK (
        jsonb_typeof(diagnostics) = 'object'
    ),
    CONSTRAINT pages_raw_parser_version_check CHECK (btrim(parser_version) <> ''),
    CONSTRAINT pages_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT pages_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT pages_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS pages_raw_event_key_idx
    ON ingest_multisport.pages_raw (event_key);

COMMENT ON TABLE ingest_multisport.pages_raw IS
    'Raw MediaWiki wikitext, title resolution maps, parsed JSONB payloads, and parser diagnostics per Multisport target page.';

-- ---------------------------------------------------------------------------
-- 3. Cooldowns & raw-only pending view
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ingest_multisport.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_multisport.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_multisport.ingest_runs AS s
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

COMMENT ON VIEW ingest_multisport.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Multisport Wikipedia (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_multisport.pages_pending AS
SELECT
    t.page_key,
    t.event_key,
    t.lang,
    t.page_title,
    t.page_role,
    CASE
        WHEN r.page_key IS NULL THEN 'new'::text
        ELSE 'empty_retry'::text
    END AS reason,
    r.fetched_at
FROM ingest_multisport.event_targets AS t
LEFT JOIN ingest_multisport.pages_raw AS r
    ON r.page_key = t.page_key
LEFT JOIN ingest_multisport.ingest_run_cooldowns AS c
    ON c.endpoint = 'multisport_wiki_page'
   AND c.entity_key = t.page_key
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE t.is_active
  AND t.superseded_by IS NULL
  AND (
      r.page_key IS NULL
      OR (
          r.received_count = 0
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_multisport.pages_pending IS
    'Active non-superseded Multisport Wikipedia target pages needing initial fetch or empty retry.';
