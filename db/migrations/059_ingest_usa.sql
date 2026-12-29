-- USA National Championships and US Open (www.omnipong.com) raw ingestion
-- schema. Self-bootstrapping under ingest_usa (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004,
-- ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_usa;

COMMENT ON SCHEMA ingest_usa IS
    'Raw parsed JSONB payloads, tournament/draw targets, run history, and pending views for USA National Championships and US Open (Omnipong) ingestion.';

CREATE TABLE IF NOT EXISTS ingest_usa.ingest_runs (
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
    ON ingest_usa.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_usa.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_usa.ingest_runs IS
    'Append-only USA Omnipong fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint so an upstream
-- date typo on one tournament never aborts discovery. Pending views normalize
-- date ranges with LEAST/GREATEST.
CREATE TABLE IF NOT EXISTS ingest_usa.tournament_targets (
    tournament_id integer NOT NULL,
    event_family text NOT NULL,
    event_year integer NOT NULL,
    tournament_name text NOT NULL,
    city text,
    state text,
    start_date date NOT NULL,
    end_date date NOT NULL,
    ball_info text,
    has_results_link boolean NOT NULL DEFAULT FALSE,
    is_current_edition boolean NOT NULL DEFAULT FALSE,
    raw_listing jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tournament_targets_pkey PRIMARY KEY (tournament_id),
    CONSTRAINT tournament_targets_id_check CHECK (tournament_id > 0),
    CONSTRAINT tournament_targets_family_check CHECK (
        event_family IN ('us_nationals', 'us_open')
    ),
    CONSTRAINT tournament_targets_year_check CHECK (
        event_year BETWEEN 2011 AND 2100
    ),
    CONSTRAINT tournament_targets_name_check CHECK (btrim(tournament_name) <> ''),
    CONSTRAINT tournament_targets_raw_listing_check CHECK (
        jsonb_typeof(raw_listing) = 'object'
    )
);

COMMENT ON TABLE ingest_usa.tournament_targets IS
    'Discovered US National Championships and US Open editions from Omnipong T-tourney.asp.';

CREATE TABLE IF NOT EXISTS ingest_usa.draw_targets (
    tournament_id integer NOT NULL,
    ev integer NOT NULL,
    st integer NOT NULL,
    category text NOT NULL,
    dv integer NOT NULL DEFAULT 0,
    event_label text NOT NULL,
    stage_label text NOT NULL,
    stage_order smallint NOT NULL DEFAULT 1,
    discovered_from text NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT draw_targets_pkey PRIMARY KEY (tournament_id, ev, st),
    CONSTRAINT draw_targets_tournament_fk FOREIGN KEY (tournament_id)
        REFERENCES ingest_usa.tournament_targets (tournament_id),
    CONSTRAINT draw_targets_ev_check CHECK (ev > 0),
    CONSTRAINT draw_targets_st_check CHECK (st > 0),
    CONSTRAINT draw_targets_dv_check CHECK (dv >= 0),
    CONSTRAINT draw_targets_category_check CHECK (category IN ('MS', 'WS')),
    CONSTRAINT draw_targets_event_label_check CHECK (btrim(event_label) <> ''),
    CONSTRAINT draw_targets_stage_label_check CHECK (btrim(stage_label) <> ''),
    CONSTRAINT draw_targets_stage_order_check CHECK (stage_order >= 1),
    CONSTRAINT draw_targets_discovered_from_check CHECK (
        discovered_from IN ('summary', 'draw')
    )
);

COMMENT ON TABLE ingest_usa.draw_targets IS
    'Senior singles (MS/WS) draw pages discovered from t=103 summaries and t=112 stage buttons.';

CREATE TABLE IF NOT EXISTS ingest_usa.summaries_raw (
    tournament_id integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT summaries_raw_pkey PRIMARY KEY (tournament_id),
    CONSTRAINT summaries_raw_id_check CHECK (tournament_id > 0),
    CONSTRAINT summaries_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT summaries_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT summaries_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT summaries_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_usa.summaries_raw IS
    'Parsed Omnipong t=103 event summary and medalist payloads per tournament.';

CREATE TABLE IF NOT EXISTS ingest_usa.rosters_raw (
    tournament_id integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT rosters_raw_pkey PRIMARY KEY (tournament_id),
    CONSTRAINT rosters_raw_id_check CHECK (tournament_id > 0),
    CONSTRAINT rosters_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT rosters_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT rosters_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT rosters_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_usa.rosters_raw IS
    'Parsed Omnipong t=100 players-by-name roster payloads (state/club/rating/p= ID) per tournament.';

CREATE TABLE IF NOT EXISTS ingest_usa.draws_raw (
    tournament_id integer NOT NULL,
    ev integer NOT NULL,
    st integer NOT NULL,
    category text NOT NULL,
    stage_type text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    finished_matches_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT draws_raw_pkey PRIMARY KEY (tournament_id, ev, st),
    CONSTRAINT draws_raw_id_check CHECK (tournament_id > 0),
    CONSTRAINT draws_raw_ev_check CHECK (ev > 0),
    CONSTRAINT draws_raw_st_check CHECK (st > 0),
    CONSTRAINT draws_raw_category_check CHECK (category IN ('MS', 'WS')),
    CONSTRAINT draws_raw_stage_type_check CHECK (
        stage_type IN ('rr', 'ko', 'empty')
    ),
    CONSTRAINT draws_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT draws_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT draws_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT draws_raw_finished_count_check CHECK (finished_matches_count >= 0),
    CONSTRAINT draws_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_usa.draws_raw IS
    'Parsed Omnipong t=112 senior singles Stage 1 RR and Stage 2 KO draw payloads.';

CREATE OR REPLACE VIEW ingest_usa.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_usa.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_usa.ingest_runs AS s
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

COMMENT ON VIEW ingest_usa.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing USA Omnipong (endpoint, entity_key).';

-- Fetch t=103 summaries once a tournament enters its start - 2 day window (or
-- already shows a Results link), poll throttled every 6 hours during the live
-- and 7-day post-event window, and guarantee one stale_after_end fetch after
-- the window closes before settling permanently.
CREATE OR REPLACE VIEW ingest_usa.summaries_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
windows AS (
    SELECT
        t.tournament_id,
        t.event_family,
        t.event_year,
        t.tournament_name,
        t.start_date,
        t.end_date,
        t.has_results_link,
        LEAST(t.start_date, t.end_date) AS effective_start_date,
        GREATEST(t.start_date, t.end_date) AS effective_end_date,
        GREATEST(t.start_date, t.end_date) + 7 AS window_end
    FROM ingest_usa.tournament_targets AS t
)
SELECT
    w.tournament_id,
    w.event_family,
    w.event_year,
    w.tournament_name,
    w.start_date,
    w.end_date,
    CASE
        WHEN r.tournament_id IS NULL THEN 'new'::text
        WHEN b.today <= w.effective_end_date THEN 'active_window'::text
        WHEN b.today <= w.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM windows AS w
CROSS JOIN bounds AS b
LEFT JOIN ingest_usa.summaries_raw AS r
    ON r.tournament_id = w.tournament_id
LEFT JOIN ingest_usa.ingest_run_cooldowns AS c
    ON c.endpoint = 'usa_summary'
   AND c.entity_key = w.tournament_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    b.today >= w.effective_start_date - 2
    OR w.has_results_link
)
  AND (
      r.tournament_id IS NULL
      OR (
          b.today <= w.window_end
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '6 hours'
      )
      OR (
          b.today > w.window_end
          AND (r.fetched_at AT TIME ZONE 'UTC')::date <= w.window_end
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_usa.summaries_pending IS
    'Omnipong t=103 summary pages eligible for collection (throttled in active/post-event window plus one stale_after_end catch-up, excl. cooldowns).';

-- Fetch t=100 player rosters starting 14 days before event start (or whenever
-- results already exist), refresh at most once per 24 hours during the live
-- and 7-day post-event window, and settle permanently after one post-window
-- stale_after_end fetch.
CREATE OR REPLACE VIEW ingest_usa.rosters_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
windows AS (
    SELECT
        t.tournament_id,
        t.event_family,
        t.event_year,
        t.tournament_name,
        t.start_date,
        t.end_date,
        t.has_results_link,
        LEAST(t.start_date, t.end_date) AS effective_start_date,
        GREATEST(t.start_date, t.end_date) AS effective_end_date,
        GREATEST(t.start_date, t.end_date) + 7 AS window_end
    FROM ingest_usa.tournament_targets AS t
)
SELECT
    w.tournament_id,
    w.event_family,
    w.event_year,
    w.tournament_name,
    w.start_date,
    w.end_date,
    CASE
        WHEN r.tournament_id IS NULL THEN 'new'::text
        WHEN b.today <= w.effective_end_date THEN 'active_window'::text
        WHEN b.today <= w.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM windows AS w
CROSS JOIN bounds AS b
LEFT JOIN ingest_usa.rosters_raw AS r
    ON r.tournament_id = w.tournament_id
LEFT JOIN ingest_usa.ingest_run_cooldowns AS c
    ON c.endpoint = 'usa_roster'
   AND c.entity_key = w.tournament_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    b.today >= w.effective_start_date - 14
    OR w.has_results_link
)
  AND (
      r.tournament_id IS NULL
      OR (
          b.today >= w.effective_start_date - 2
          AND b.today <= w.window_end
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
      )
      OR (
          b.today > w.window_end
          AND (r.fetched_at AT TIME ZONE 'UTC')::date <= w.window_end
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_usa.rosters_pending IS
    'Omnipong t=100 player rosters eligible for collection (initial, 24h-throttled active/post-event refresh, and final stale_after_end catch-up, excl. cooldowns).';

-- Fetch discovered senior singles t=112 draws (Stage 1 RR and Stage 2 KO).
-- Empty or unscored active-window draws throttle retries to 6 hours so an
-- unstarted Stage 2 bracket never hot-loops.
CREATE OR REPLACE VIEW ingest_usa.draws_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
windows AS (
    SELECT
        dt.tournament_id,
        dt.ev,
        dt.st,
        dt.dv,
        dt.category,
        dt.event_label,
        dt.stage_label,
        dt.stage_order,
        t.event_family,
        t.event_year,
        t.start_date,
        t.end_date,
        LEAST(t.start_date, t.end_date) AS effective_start_date,
        GREATEST(t.start_date, t.end_date) AS effective_end_date,
        GREATEST(t.start_date, t.end_date) + 7 AS window_end
    FROM ingest_usa.draw_targets AS dt
    INNER JOIN ingest_usa.tournament_targets AS t
        ON t.tournament_id = dt.tournament_id
)
SELECT
    w.tournament_id,
    w.ev,
    w.st,
    w.dv,
    w.category,
    w.event_label,
    w.stage_label,
    w.stage_order,
    w.event_family,
    w.event_year,
    w.start_date,
    w.end_date,
    CASE
        WHEN r.tournament_id IS NULL THEN 'new'::text
        WHEN b.today <= w.effective_end_date THEN 'active_window'::text
        WHEN b.today <= w.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count,
    r.finished_matches_count AS previous_finished_matches_count
FROM windows AS w
CROSS JOIN bounds AS b
LEFT JOIN ingest_usa.draws_raw AS r
    ON r.tournament_id = w.tournament_id
   AND r.ev = w.ev
   AND r.st = w.st
LEFT JOIN ingest_usa.ingest_run_cooldowns AS c
    ON c.endpoint = 'usa_draw'
   AND c.entity_key = w.tournament_id::text || ':' || w.ev::text || ':' || w.st::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.tournament_id IS NULL
    OR (
        b.today >= w.effective_start_date - 1
        AND b.today <= w.window_end
        AND (
            r.finished_matches_count > 0
            OR r.fetched_at < CURRENT_TIMESTAMP - interval '6 hours'
        )
    )
    OR (
        b.today > w.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= w.window_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_usa.draws_pending IS
    'Omnipong t=112 senior singles draws eligible for collection (new, active/post-event window with 6h throttle on unscored stubs, and final stale_after_end catch-up, excl. cooldowns).';
