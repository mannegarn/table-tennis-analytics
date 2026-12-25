-- All-Japan Table Tennis Championships (JTTA / Niigata University archive at
-- japantabletennis.com/AJ/) raw ingestion schema.
-- Self-bootstrapping under ingest_jtta (ADR 0012), deriving scrape eligibility
-- strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_jtta;

COMMENT ON SCHEMA ingest_jtta IS
    'Raw parsed JSONB payloads, edition/timetable targets, run history, and pending views for JTTA All-Japan Championships ingestion.';

CREATE TABLE IF NOT EXISTS ingest_jtta.ingest_runs (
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
    ON ingest_jtta.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_jtta.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_jtta.ingest_runs IS
    'Append-only JTTA fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint so an upstream
-- date typo on one edition never aborts discovery. Pending views normalize
-- date ranges with LEAST/GREATEST.
CREATE TABLE IF NOT EXISTS ingest_jtta.edition_targets (
    fiscal_year integer NOT NULL,
    event_year integer NOT NULL,
    edition_label text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    is_current_edition boolean NOT NULL DEFAULT FALSE,
    raw_edition jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT edition_targets_pkey PRIMARY KEY (fiscal_year),
    CONSTRAINT edition_targets_event_year_key UNIQUE (event_year),
    CONSTRAINT edition_targets_fiscal_year_check CHECK (
        fiscal_year BETWEEN 2000 AND 2100
    ),
    CONSTRAINT edition_targets_event_year_check CHECK (
        event_year = fiscal_year + 1
    ),
    CONSTRAINT edition_targets_label_check CHECK (btrim(edition_label) <> ''),
    CONSTRAINT edition_targets_raw_edition_check CHECK (
        jsonb_typeof(raw_edition) = 'object'
    )
);

COMMENT ON TABLE ingest_jtta.edition_targets IS
    'Discovered in-scope All-Japan Championships editions (result{fiscal_year}/ = January of fiscal_year + 1).';

-- Intentionally omit a last_date >= first_date CHECK constraint; pending views
-- normalize date bounds with LEAST/GREATEST.
CREATE TABLE IF NOT EXISTS ingest_jtta.timetable_targets (
    fiscal_year integer NOT NULL,
    timetable_file text NOT NULL,
    day_label text NOT NULL,
    first_date date NOT NULL,
    last_date date NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT timetable_targets_pkey PRIMARY KEY (fiscal_year, timetable_file),
    CONSTRAINT timetable_targets_edition_fk FOREIGN KEY (fiscal_year)
        REFERENCES ingest_jtta.edition_targets (fiscal_year),
    CONSTRAINT timetable_targets_file_check CHECK (
        timetable_file ~ '^timetable[0-9A-Za-z_-]+\.shtml$'
    ),
    CONSTRAINT timetable_targets_day_label_check CHECK (btrim(day_label) <> '')
);

COMMENT ON TABLE ingest_jtta.timetable_targets IS
    'Linked timetable*.shtml files discovered from each All-Japan edition index page.';

CREATE TABLE IF NOT EXISTS ingest_jtta.timetables_raw (
    fiscal_year integer NOT NULL,
    timetable_file text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT timetables_raw_pkey PRIMARY KEY (fiscal_year, timetable_file),
    CONSTRAINT timetables_raw_fiscal_year_check CHECK (
        fiscal_year BETWEEN 2000 AND 2100
    ),
    CONSTRAINT timetables_raw_file_check CHECK (
        timetable_file ~ '^timetable[0-9A-Za-z_-]+\.shtml$'
    ),
    CONSTRAINT timetables_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT timetables_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT timetables_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT timetables_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_jtta.timetables_raw IS
    'Parsed timetable*.shtml schedule slots (date, JST start time, court, match code) per All-Japan edition.';

CREATE TABLE IF NOT EXISTS ingest_jtta.matches_raw (
    fiscal_year integer NOT NULL,
    category text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (fiscal_year, category),
    CONSTRAINT matches_raw_fiscal_year_check CHECK (
        fiscal_year BETWEEN 2000 AND 2100
    ),
    CONSTRAINT matches_raw_category_check CHECK (
        category IN ('MS', 'WS')
    ),
    CONSTRAINT matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_jtta.matches_raw IS
    'Parsed show.cgi senior singles match sheets (MS and WS) per All-Japan edition.';

CREATE OR REPLACE VIEW ingest_jtta.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_jtta.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_jtta.ingest_runs AS s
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

COMMENT ON VIEW ingest_jtta.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing JTTA (endpoint, entity_key).';

-- Fetch every newly discovered timetable page once so upcoming schedules are
-- visible, then pause until start - 1; poll during the tournament and its
-- 7-day post-event window, and guarantee one stale_after_end catch-up fetch
-- after the window closes before settling permanently.
CREATE OR REPLACE VIEW ingest_jtta.timetables_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
timetable_windows AS (
    SELECT
        tt.fiscal_year,
        et.event_year,
        tt.timetable_file,
        tt.day_label,
        tt.first_date,
        tt.last_date,
        LEAST(et.start_date, et.end_date, tt.first_date, tt.last_date)
            AS effective_start_date,
        GREATEST(et.start_date, et.end_date, tt.first_date, tt.last_date)
            AS effective_end_date,
        GREATEST(et.start_date, et.end_date, tt.first_date, tt.last_date) + 7
            AS window_end
    FROM ingest_jtta.timetable_targets AS tt
    INNER JOIN ingest_jtta.edition_targets AS et
        ON et.fiscal_year = tt.fiscal_year
)
SELECT
    tw.fiscal_year,
    tw.event_year,
    tw.timetable_file,
    tw.day_label,
    tw.first_date,
    tw.last_date,
    CASE
        WHEN r.fiscal_year IS NULL THEN 'new'::text
        WHEN b.today <= tw.effective_end_date THEN 'active_window'::text
        WHEN b.today <= tw.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM timetable_windows AS tw
CROSS JOIN bounds AS b
LEFT JOIN ingest_jtta.timetables_raw AS r
    ON r.fiscal_year = tw.fiscal_year
   AND r.timetable_file = tw.timetable_file
LEFT JOIN ingest_jtta.ingest_run_cooldowns AS c
    ON c.endpoint = 'jtta_timetable'
   AND c.entity_key = tw.fiscal_year::text || ':' || tw.timetable_file
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.fiscal_year IS NULL
    OR (
        b.today >= tw.effective_start_date - 1
        AND b.today <= tw.window_end
    )
    OR (
        b.today > tw.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= tw.window_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_jtta.timetables_pending IS
    'All-Japan timetable pages eligible for collection (new, active/post-event window, or stale after window close, excl. cooldowns).';

-- Fetch senior singles match sheets (MS and WS) starting 1 UTC day before the
-- tournament opens (covers the 9-hour JST UTC+9 lead on Day 1), poll through
-- the 7-day post-event window, and guarantee one stale_after_end fetch after
-- the window closes before settling permanently.
CREATE OR REPLACE VIEW ingest_jtta.matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
categories (category) AS (
    VALUES ('MS'::text), ('WS'::text)
),
edition_windows AS (
    SELECT
        et.fiscal_year,
        et.event_year,
        et.edition_label,
        et.start_date,
        et.end_date,
        LEAST(et.start_date, et.end_date) AS effective_start_date,
        GREATEST(et.start_date, et.end_date) AS effective_end_date,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end,
        cat.category
    FROM ingest_jtta.edition_targets AS et
    CROSS JOIN categories AS cat
)
SELECT
    ew.fiscal_year,
    ew.event_year,
    ew.category,
    ew.edition_label,
    ew.start_date,
    ew.end_date,
    CASE
        WHEN r.fiscal_year IS NULL THEN 'new'::text
        WHEN b.today <= ew.effective_end_date THEN 'active_window'::text
        WHEN b.today <= ew.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM edition_windows AS ew
CROSS JOIN bounds AS b
LEFT JOIN ingest_jtta.matches_raw AS r
    ON r.fiscal_year = ew.fiscal_year
   AND r.category = ew.category
LEFT JOIN ingest_jtta.ingest_run_cooldowns AS c
    ON c.endpoint = 'jtta_matches'
   AND c.entity_key = ew.fiscal_year::text || ':' || ew.category
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE b.today >= ew.effective_start_date - 1
  AND (
      r.fiscal_year IS NULL
      OR b.today <= ew.window_end
      OR (
          b.today > ew.window_end
          AND (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_jtta.matches_pending IS
    'All-Japan MS/WS match sheets eligible for collection from start_date - 1 UTC day (for JST UTC+9) through the 7-day post-event window and final stale catch-up, excl. cooldowns.';
