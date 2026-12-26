-- India Ultimate Table Tennis (UTT via ultimatetabletennis.in REST JSON API)
-- raw ingestion schema. Self-bootstrapping under ingest_utt (ADR 0012),
-- deriving scrape eligibility strictly from raw tables + ingest_run_cooldowns
-- (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_utt;

COMMENT ON SCHEMA ingest_utt IS
    'Raw JSONB payloads, season targets, run history, and pending views for India UTT ingestion.';

CREATE TABLE IF NOT EXISTS ingest_utt.ingest_runs (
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
    ON ingest_utt.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_utt.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_utt.ingest_runs IS
    'Append-only UTT fetch attempt history for audit trails and cooldown backoff.';

-- /api/seasons exposes no start_date or end_date (tie dates live inside
-- fixtures_raw). is_active_upstream mirrors raw activeSeason, while
-- is_current_season tracks max(season_number) computed before any --seasons
-- filter.
CREATE TABLE IF NOT EXISTS ingest_utt.season_targets (
    season_number smallint NOT NULL,
    season_document_id text NOT NULL,
    season_api_id integer,
    published_at timestamptz,
    is_active_upstream boolean NOT NULL DEFAULT FALSE,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    raw_season jsonb NOT NULL,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT season_targets_pkey PRIMARY KEY (season_number),
    CONSTRAINT season_targets_document_id_key UNIQUE (season_document_id),
    CONSTRAINT season_targets_season_number_check CHECK (season_number > 0),
    CONSTRAINT season_targets_document_id_check CHECK (
        btrim(season_document_id) <> ''
    ),
    CONSTRAINT season_targets_api_id_check CHECK (
        season_api_id IS NULL OR season_api_id >= 0
    ),
    CONSTRAINT season_targets_raw_season_check CHECK (
        jsonb_typeof(raw_season) = 'object'
    )
);

COMMENT ON TABLE ingest_utt.season_targets IS
    'Discovered in-scope India UTT seasons from ultimatetabletennis.in /api/seasons.';

CREATE TABLE IF NOT EXISTS ingest_utt.fixtures_raw (
    season_number smallint NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fixtures_raw_pkey PRIMARY KEY (season_number),
    CONSTRAINT fixtures_raw_season_fk FOREIGN KEY (season_number)
        REFERENCES ingest_utt.season_targets (season_number),
    CONSTRAINT fixtures_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT fixtures_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fixtures_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_utt.fixtures_raw IS
    'Raw /api/fixtures?season={N} JSON object payloads per UTT season.';

CREATE TABLE IF NOT EXISTS ingest_utt.matches_raw (
    tie_slug text NOT NULL,
    season_number smallint NOT NULL,
    schedule_team1_score smallint,
    schedule_team2_score smallint,
    schedule_event_status text,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (tie_slug),
    CONSTRAINT matches_raw_season_fk FOREIGN KEY (season_number)
        REFERENCES ingest_utt.season_targets (season_number),
    CONSTRAINT matches_raw_tie_slug_check CHECK (btrim(tie_slug) <> ''),
    CONSTRAINT matches_raw_team1_score_check CHECK (
        schedule_team1_score IS NULL OR schedule_team1_score >= 0
    ),
    CONSTRAINT matches_raw_team2_score_check CHECK (
        schedule_team2_score IS NULL OR schedule_team2_score >= 0
    ),
    CONSTRAINT matches_raw_event_status_check CHECK (
        schedule_event_status IS NULL OR btrim(schedule_event_status) <> ''
    ),
    CONSTRAINT matches_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS matches_raw_season_idx
    ON ingest_utt.matches_raw (season_number);

COMMENT ON TABLE ingest_utt.matches_raw IS
    'Raw /api/utt/match-center?slug={slug} JSON object payloads per UTT team tie.';

CREATE OR REPLACE VIEW ingest_utt.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_utt.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_utt.ingest_runs AS s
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

COMMENT ON VIEW ingest_utt.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing UTT (endpoint, entity_key).';

-- Upstream keeps activeSeason=true on finished seasons (e.g. Season 7 months
-- after its Final). Derive max_tie_date and has_uncompleted_tie safely from
-- fixtures_raw so finished seasons settle permanently after their 7-day
-- post-event grace window + one stale_after_end catch-up fetch, while newly
-- announced or in-progress current seasons continue polling.
CREATE OR REPLACE VIEW ingest_utt.fixtures_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
fixture_entries AS (
    SELECT
        fr.season_number,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'date') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'date')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            ELSE LEFT(btrim(f.value ->> 'date'), 10)::date
        END AS tie_date,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team1Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team1Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team1Score')::smallint
        END AS team1_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team2Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team2Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team2Score')::smallint
        END AS team2_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'eventStatus') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'eventStatus') = '' THEN NULL
            ELSE btrim(f.value ->> 'eventStatus')
        END AS event_status
    FROM ingest_utt.fixtures_raw AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.payload) = 'object'
             AND jsonb_typeof(fr.payload -> 'data') = 'object'
             AND jsonb_typeof(fr.payload -> 'data' -> 'fixturesAndResults') = 'array'
                THEN fr.payload -> 'data' -> 'fixturesAndResults'
            ELSE '[]'::jsonb
        END
    ) AS f (value)
    WHERE jsonb_typeof(f.value) = 'object'
),
fixture_stats AS (
    SELECT
        fe.season_number,
        MAX(fe.tie_date) AS max_tie_date,
        COALESCE(
            BOOL_OR(
                (
                    fe.event_status IS NOT NULL
                    AND lower(fe.event_status) <> 'completed'
                )
                OR (
                    fe.event_status IS NULL
                    AND (
                        COALESCE(fe.team1_score, 0)
                        + COALESCE(fe.team2_score, 0)
                    ) = 0
                )
            ),
            FALSE
        ) AS has_uncompleted_tie
    FROM fixture_entries AS fe
    GROUP BY fe.season_number
)
SELECT
    st.season_number,
    st.season_document_id,
    st.is_active_upstream,
    st.is_current_season,
    fs.max_tie_date,
    COALESCE(fs.has_uncompleted_tie, FALSE) AS has_uncompleted_tie,
    CASE
        WHEN r.season_number IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN fs.max_tie_date IS NULL OR COALESCE(fs.has_uncompleted_tie, FALSE)
            THEN 'active_season'::text
        WHEN b.today <= fs.max_tie_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_utt.season_targets AS st
CROSS JOIN bounds AS b
LEFT JOIN ingest_utt.fixtures_raw AS r
    ON r.season_number = st.season_number
LEFT JOIN fixture_stats AS fs
    ON fs.season_number = st.season_number
LEFT JOIN ingest_utt.ingest_run_cooldowns AS c
    ON c.endpoint = 'utt_fixtures'
   AND c.entity_key = st.season_number::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.season_number IS NULL
    OR r.received_count = 0
    OR (
        st.is_current_season
        AND (
            fs.max_tie_date IS NULL
            OR COALESCE(fs.has_uncompleted_tie, FALSE)
            OR b.today <= fs.max_tie_date + 7
            OR (r.fetched_at AT TIME ZONE 'UTC')::date <= fs.max_tie_date + 7
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_utt.fixtures_pending IS
    'UTT seasons eligible for /api/fixtures collection (new, empty_retry, or active current season within play/grace window, excl. cooldowns).';

-- Unpack ties from fixtures_raw safely using sequential CASE guards so
-- malformed JSONB, calendar-invalid dates, or pushed-down predicates never
-- crash the view. Skips null/blank slugs and future unscored non-completed
-- ties; stores schedule scores and eventStatus on matches_raw so late updates
-- trigger exactly one refresh without looping.
CREATE OR REPLACE VIEW ingest_utt.matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        f.item_ordinal,
        fr.season_number,
        fr.fetched_at AS fixtures_fetched_at,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'slug') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'slug') = '' THEN NULL
            ELSE btrim(f.value ->> 'slug')
        END AS tie_slug,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'date') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'date')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            ELSE LEFT(btrim(f.value ->> 'date'), 10)::date
        END AS tie_date,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team1Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team1Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team1Score')::smallint
        END AS schedule_team1_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team2Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team2Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team2Score')::smallint
        END AS schedule_team2_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'eventStatus') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'eventStatus') = '' THEN NULL
            ELSE btrim(f.value ->> 'eventStatus')
        END AS schedule_event_status
    FROM ingest_utt.fixtures_raw AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.payload) = 'object'
             AND jsonb_typeof(fr.payload -> 'data') = 'object'
             AND jsonb_typeof(fr.payload -> 'data' -> 'fixturesAndResults') = 'array'
                THEN fr.payload -> 'data' -> 'fixturesAndResults'
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS f (value, item_ordinal)
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.tie_slug)
        rt.tie_slug,
        rt.season_number,
        rt.tie_date,
        rt.schedule_team1_score,
        rt.schedule_team2_score,
        rt.schedule_event_status,
        CASE
            WHEN rt.tie_date IS NOT NULL THEN rt.tie_date + 7
        END AS window_end
    FROM raw_ties AS rt
    WHERE rt.tie_slug IS NOT NULL
    ORDER BY
        rt.tie_slug,
        rt.season_number DESC,
        rt.fixtures_fetched_at DESC,
        (
            COALESCE(rt.schedule_team1_score, 0)
            + COALESCE(rt.schedule_team2_score, 0)
        ) DESC,
        (lower(COALESCE(rt.schedule_event_status, '')) = 'completed') DESC,
        (
            rt.schedule_team1_score IS NOT NULL
            AND rt.schedule_team2_score IS NOT NULL
        ) DESC,
        rt.tie_date DESC NULLS LAST,
        rt.item_ordinal ASC
)
SELECT
    dt.tie_slug,
    dt.season_number,
    dt.tie_date,
    dt.schedule_team1_score,
    dt.schedule_team2_score,
    dt.schedule_event_status,
    CASE
        WHEN r.tie_slug IS NULL THEN 'new'::text
        WHEN (
            (
                dt.schedule_team1_score IS NOT NULL
                AND dt.schedule_team1_score IS DISTINCT FROM r.schedule_team1_score
            )
            OR (
                dt.schedule_team2_score IS NOT NULL
                AND dt.schedule_team2_score IS DISTINCT FROM r.schedule_team2_score
            )
            OR (
                dt.schedule_event_status IS NOT NULL
                AND dt.schedule_event_status IS DISTINCT FROM r.schedule_event_status
            )
        ) THEN 'score_updated'::text
        WHEN dt.window_end IS NOT NULL AND b.today <= dt.window_end
            THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_ties AS dt
CROSS JOIN bounds AS b
LEFT JOIN ingest_utt.matches_raw AS r
    ON r.tie_slug = dt.tie_slug
LEFT JOIN ingest_utt.ingest_run_cooldowns AS c
    ON c.endpoint = 'utt_match_center'
   AND c.entity_key = dt.tie_slug
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    (
        COALESCE(dt.schedule_team1_score, 0)
        + COALESCE(dt.schedule_team2_score, 0)
    ) > 0
    OR lower(COALESCE(dt.schedule_event_status, '')) = 'completed'
    OR (dt.tie_date IS NOT NULL AND dt.tie_date <= b.today)
)
  AND (
      r.tie_slug IS NULL
      OR (
          dt.schedule_team1_score IS NOT NULL
          AND dt.schedule_team1_score IS DISTINCT FROM r.schedule_team1_score
      )
      OR (
          dt.schedule_team2_score IS NOT NULL
          AND dt.schedule_team2_score IS DISTINCT FROM r.schedule_team2_score
      )
      OR (
          dt.schedule_event_status IS NOT NULL
          AND dt.schedule_event_status IS DISTINCT FROM r.schedule_event_status
      )
      OR (
          dt.window_end IS NOT NULL
          AND (
              b.today <= dt.window_end
              OR (r.fetched_at AT TIME ZONE 'UTC')::date <= dt.window_end
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_utt.matches_pending IS
    'Played, completed, or match-day UTT ties from fixtures_raw needing initial match-center fetch, score/status refresh, grace-window refresh, or stale catch-up.';
