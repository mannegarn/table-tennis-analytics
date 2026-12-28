-- German National Championships (Nationale Deutsche Meisterschaften, DTTB MKTT
-- archive at www.tischtennis.de/fileadmin/mktt/) raw ingestion schema.
-- Self-bootstrapping under ingest_germany_dm (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_germany_dm;

COMMENT ON SCHEMA ingest_germany_dm IS
    'Raw parsed JSONB payloads, edition/draw targets, run history, and pending views for German National Championships (MKTT) ingestion.';

CREATE TABLE IF NOT EXISTS ingest_germany_dm.ingest_runs (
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
    ON ingest_germany_dm.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_germany_dm.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_germany_dm.ingest_runs IS
    'Append-only Germany DM fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint so an upstream
-- date typo on one edition never aborts discovery. Pending views normalize
-- date ranges with LEAST/GREATEST.
CREATE TABLE IF NOT EXISTS ingest_germany_dm.edition_targets (
    event_year integer NOT NULL,
    mktt_id text NOT NULL,
    subdir text NOT NULL,
    edition_number integer,
    edition_label text NOT NULL,
    city text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    last_updated_at timestamptz,
    is_current_edition boolean NOT NULL DEFAULT FALSE,
    raw_edition jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT edition_targets_pkey PRIMARY KEY (event_year),
    CONSTRAINT edition_targets_mktt_id_key UNIQUE (mktt_id),
    CONSTRAINT edition_targets_event_year_check CHECK (
        event_year BETWEEN 2000 AND 2100
    ),
    CONSTRAINT edition_targets_mktt_id_check CHECK (
        mktt_id ~ '^[0-9A-Za-z_-]{4,32}$'
    ),
    CONSTRAINT edition_targets_subdir_check CHECK (
        subdir ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$'
        AND subdir NOT LIKE '%..%'
    ),
    CONSTRAINT edition_targets_edition_number_check CHECK (
        edition_number IS NULL OR edition_number > 0
    ),
    CONSTRAINT edition_targets_label_check CHECK (btrim(edition_label) <> ''),
    CONSTRAINT edition_targets_city_check CHECK (btrim(city) <> ''),
    CONSTRAINT edition_targets_raw_edition_check CHECK (
        jsonb_typeof(raw_edition) = 'object'
    )
);

COMMENT ON TABLE ingest_germany_dm.edition_targets IS
    'Discovered in-scope German National Championships editions from tischtennis.de/fileadmin/mktt/.';

CREATE TABLE IF NOT EXISTS ingest_germany_dm.draw_targets (
    event_year integer NOT NULL,
    draw_file text NOT NULL,
    category text NOT NULL,
    stage text NOT NULL,
    group_label text,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT draw_targets_pkey PRIMARY KEY (event_year, draw_file),
    CONSTRAINT draw_targets_edition_fk FOREIGN KEY (event_year)
        REFERENCES ingest_germany_dm.edition_targets (event_year),
    CONSTRAINT draw_targets_file_check CHECK (
        draw_file ~ '^(ko_type_[12]_[0-9]+_[0-9]+|group_[0-9A-Za-z_-]+)\.html$'
    ),
    CONSTRAINT draw_targets_category_check CHECK (category IN ('MS', 'WS')),
    CONSTRAINT draw_targets_stage_check CHECK (stage IN ('group', 'ko')),
    CONSTRAINT draw_targets_group_label_check CHECK (
        (stage = 'group' AND group_label IS NOT NULL AND btrim(group_label) <> '')
        OR (stage = 'ko' AND group_label IS NULL)
    )
);

COMMENT ON TABLE ingest_germany_dm.draw_targets IS
    'Discovered senior singles KO bracket and group detail HTML files per edition.';

CREATE TABLE IF NOT EXISTS ingest_germany_dm.starters_raw (
    event_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT starters_raw_pkey PRIMARY KEY (event_year),
    CONSTRAINT starters_raw_edition_fk FOREIGN KEY (event_year)
        REFERENCES ingest_germany_dm.edition_targets (event_year),
    CONSTRAINT starters_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT starters_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT starters_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT starters_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_germany_dm.starters_raw IS
    'Parsed starters.html senior singles entrant lists (starter number, name, club, QTTR) per edition.';

CREATE TABLE IF NOT EXISTS ingest_germany_dm.schedules_raw (
    event_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT schedules_raw_pkey PRIMARY KEY (event_year),
    CONSTRAINT schedules_raw_edition_fk FOREIGN KEY (event_year)
        REFERENCES ingest_germany_dm.edition_targets (event_year),
    CONSTRAINT schedules_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT schedules_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT schedules_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT schedules_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_germany_dm.schedules_raw IS
    'Parsed zeitplan.html senior singles schedule slots (date, Berlin time, round, table) per edition.';

CREATE TABLE IF NOT EXISTS ingest_germany_dm.draws_raw (
    event_year integer NOT NULL,
    draw_file text NOT NULL,
    category text NOT NULL,
    stage text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT draws_raw_pkey PRIMARY KEY (event_year, draw_file),
    CONSTRAINT draws_raw_target_fk FOREIGN KEY (event_year, draw_file)
        REFERENCES ingest_germany_dm.draw_targets (event_year, draw_file),
    CONSTRAINT draws_raw_category_check CHECK (category IN ('MS', 'WS')),
    CONSTRAINT draws_raw_stage_check CHECK (stage IN ('group', 'ko')),
    CONSTRAINT draws_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT draws_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT draws_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT draws_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_germany_dm.draws_raw IS
    'Parsed senior singles KO bracket and group detail match payloads per edition.';

CREATE OR REPLACE VIEW ingest_germany_dm.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_germany_dm.ingest_runs AS r
    WHERE
        r.status = 'failed'
        AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
        AND NOT EXISTS (
            SELECT 1
            FROM ingest_germany_dm.ingest_runs AS s
            WHERE
                s.endpoint = r.endpoint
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

COMMENT ON VIEW ingest_germany_dm.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Germany DM (endpoint, entity_key).';

-- Fetch starters.html once when discovered, throttle empty retries to 24 hours
-- before window close, poll during [start_date - 1, end_date + 7], and do one
-- final stale_after_end catch-up after the window closes before settling.
CREATE OR REPLACE VIEW ingest_germany_dm.starters_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
edition_windows AS (
    SELECT
        et.event_year,
        et.subdir,
        et.edition_label,
        et.start_date,
        et.end_date,
        et.is_current_edition,
        LEAST(et.start_date, et.end_date) AS effective_start_date,
        GREATEST(et.start_date, et.end_date) AS effective_end_date,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_germany_dm.edition_targets AS et
)
SELECT
    ew.event_year,
    ew.subdir,
    ew.edition_label,
    ew.start_date,
    ew.end_date,
    ew.effective_end_date,
    CASE
        WHEN r.event_year IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= ew.effective_end_date THEN 'active_window'::text
        WHEN b.today <= ew.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM edition_windows AS ew
CROSS JOIN bounds AS b
LEFT JOIN ingest_germany_dm.starters_raw AS r
    ON r.event_year = ew.event_year
LEFT JOIN ingest_germany_dm.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'germany_dm_starters'
        AND c.entity_key = ew.event_year::text
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    (
        r.event_year IS NULL
        OR (
            r.received_count = 0
            AND ew.is_current_edition
            AND b.today <= ew.window_end
            AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
        )
        OR (
            r.received_count > 0
            AND b.today >= ew.effective_start_date - 1
            AND b.today <= ew.window_end
        )
        OR (
            b.today > ew.window_end
            AND (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
        )
    )
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_germany_dm.starters_pending IS
    'Germany DM starters.html pages eligible for collection (new, throttled empty retry, active/post-event window, or stale catch-up, excl. cooldowns).';

-- Fetch zeitplan.html once when discovered, throttle empty retries to 24 hours
-- before window close, poll during [start_date - 1, end_date + 7], and do one
-- final stale_after_end catch-up after the window closes before settling.
CREATE OR REPLACE VIEW ingest_germany_dm.schedules_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
edition_windows AS (
    SELECT
        et.event_year,
        et.subdir,
        et.edition_label,
        et.start_date,
        et.end_date,
        et.is_current_edition,
        LEAST(et.start_date, et.end_date) AS effective_start_date,
        GREATEST(et.start_date, et.end_date) AS effective_end_date,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_germany_dm.edition_targets AS et
)
SELECT
    ew.event_year,
    ew.subdir,
    ew.edition_label,
    ew.start_date,
    ew.end_date,
    ew.effective_end_date,
    CASE
        WHEN r.event_year IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= ew.effective_end_date THEN 'active_window'::text
        WHEN b.today <= ew.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM edition_windows AS ew
CROSS JOIN bounds AS b
LEFT JOIN ingest_germany_dm.schedules_raw AS r
    ON r.event_year = ew.event_year
LEFT JOIN ingest_germany_dm.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'germany_dm_schedule'
        AND c.entity_key = ew.event_year::text
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    (
        r.event_year IS NULL
        OR (
            r.received_count = 0
            AND ew.is_current_edition
            AND b.today <= ew.window_end
            AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
        )
        OR (
            r.received_count > 0
            AND b.today >= ew.effective_start_date - 1
            AND b.today <= ew.window_end
        )
        OR (
            b.today > ew.window_end
            AND (r.fetched_at AT TIME ZONE 'UTC')::date <= ew.window_end
        )
    )
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_germany_dm.schedules_pending IS
    'Germany DM zeitplan.html pages eligible for collection (new, throttled empty retry, active/post-event window, or stale catch-up, excl. cooldowns).';

-- Fetch senior singles KO and group draw pages starting 1 UTC day before the
-- tournament opens (covering Europe/Berlin UTC+2 lead), throttle 0-match
-- retries to avoid hot loops, poll through end_date + 7, and guarantee one
-- stale_after_end fetch after the window closes before settling permanently.
CREATE OR REPLACE VIEW ingest_germany_dm.draws_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
draw_windows AS (
    SELECT
        dt.event_year,
        et.subdir,
        dt.draw_file,
        dt.category,
        dt.stage,
        dt.group_label,
        et.start_date,
        et.end_date,
        et.is_current_edition,
        LEAST(et.start_date, et.end_date) AS effective_start_date,
        GREATEST(et.start_date, et.end_date) AS effective_end_date,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_germany_dm.draw_targets AS dt
    INNER JOIN ingest_germany_dm.edition_targets AS et
        ON et.event_year = dt.event_year
)
SELECT
    dw.event_year,
    dw.subdir,
    dw.draw_file,
    dw.category,
    dw.stage,
    dw.group_label,
    dw.start_date,
    dw.end_date,
    dw.effective_end_date,
    CASE
        WHEN r.event_year IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= dw.effective_end_date THEN 'active_window'::text
        WHEN b.today <= dw.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM draw_windows AS dw
CROSS JOIN bounds AS b
LEFT JOIN ingest_germany_dm.draws_raw AS r
    ON
        r.event_year = dw.event_year
        AND r.draw_file = dw.draw_file
LEFT JOIN ingest_germany_dm.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'germany_dm_draw'
        AND c.entity_key = dw.event_year::text || ':' || dw.draw_file
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    b.today >= dw.effective_start_date - 1
    AND (
        r.event_year IS NULL
        OR (
            r.received_count = 0
            AND dw.is_current_edition
            AND b.today <= dw.window_end
            AND r.fetched_at < CURRENT_TIMESTAMP - interval '1 hour'
        )
        OR (
            r.received_count > 0
            AND b.today <= dw.window_end
        )
        OR (
            b.today > dw.window_end
            AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dw.window_end
        )
    )
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_germany_dm.draws_pending IS
    'Germany DM senior singles KO and group HTML files eligible for collection from start_date - 1 UTC day through end_date + 7 and final stale catch-up, excl. cooldowns.';
