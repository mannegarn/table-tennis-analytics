-- Major League Table Tennis (MLTT via web.mltt.com REST JSON API) raw ingestion schema.
-- Self-bootstrapping under ingest_mltt (ADR 0012), deriving scrape eligibility
-- strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_mltt;

COMMENT ON SCHEMA ingest_mltt IS
    'Raw JSONB payloads, season/schedule targets, run history, and pending views for MLTT ingestion.';

CREATE TABLE IF NOT EXISTS ingest_mltt.ingest_runs (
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
    ON ingest_mltt.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_mltt.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_mltt.ingest_runs IS
    'Append-only MLTT fetch attempt history for audit trails and cooldown backoff.';

-- Intentionally omit an end_date >= start_date CHECK constraint: upstream MLTT
-- Season 4 carries an inverted endDate typo ("2026-09-01" .. "2026-04-30").
-- Pending views normalize window ends with GREATEST(start_date, end_date).
CREATE TABLE IF NOT EXISTS ingest_mltt.season_targets (
    season_id text NOT NULL,
    season_number integer NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    season_name text NOT NULL,
    start_date date,
    end_date date,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    raw_season jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT season_targets_pkey PRIMARY KEY (season_id),
    CONSTRAINT season_targets_season_number_key UNIQUE (season_number),
    CONSTRAINT season_targets_id_check CHECK (
        season_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT season_targets_season_number_check CHECK (season_number > 0),
    CONSTRAINT season_targets_start_year_check CHECK (
        season_start_year BETWEEN 2023 AND 2100
    ),
    CONSTRAINT season_targets_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT season_targets_name_check CHECK (btrim(season_name) <> ''),
    CONSTRAINT season_targets_raw_season_check CHECK (
        jsonb_typeof(raw_season) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS season_targets_season_idx
    ON ingest_mltt.season_targets (season);

COMMENT ON TABLE ingest_mltt.season_targets IS
    'Discovered in-scope MLTT seasons from web.mltt.com /api/seasons.';

-- Intentionally omit an end_date >= start_date CHECK constraint so a single
-- inverted upstream weekend date never aborts discovery.
CREATE TABLE IF NOT EXISTS ingest_mltt.schedule_targets (
    schedule_id text NOT NULL,
    season_id text NOT NULL,
    venue text,
    city text,
    state text,
    start_date date NOT NULL,
    end_date date NOT NULL,
    raw_schedule jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT schedule_targets_pkey PRIMARY KEY (schedule_id),
    CONSTRAINT schedule_targets_season_fk FOREIGN KEY (season_id)
        REFERENCES ingest_mltt.season_targets (season_id),
    CONSTRAINT schedule_targets_id_check CHECK (
        schedule_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT schedule_targets_season_id_check CHECK (
        season_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT schedule_targets_venue_check CHECK (
        venue IS NULL OR btrim(venue) <> ''
    ),
    CONSTRAINT schedule_targets_city_check CHECK (
        city IS NULL OR btrim(city) <> ''
    ),
    CONSTRAINT schedule_targets_state_check CHECK (
        state IS NULL OR btrim(state) <> ''
    ),
    CONSTRAINT schedule_targets_raw_schedule_check CHECK (
        jsonb_typeof(raw_schedule) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS schedule_targets_season_idx
    ON ingest_mltt.schedule_targets (season_id);

COMMENT ON TABLE ingest_mltt.schedule_targets IS
    'Discovered MLTT weekend schedules from web.mltt.com /api/schedules.';

CREATE TABLE IF NOT EXISTS ingest_mltt.schedule_matches_raw (
    schedule_id text NOT NULL,
    season_id text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT schedule_matches_raw_pkey PRIMARY KEY (schedule_id),
    CONSTRAINT schedule_matches_raw_id_check CHECK (
        schedule_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT schedule_matches_raw_season_id_check CHECK (
        season_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT schedule_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT schedule_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT schedule_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT schedule_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS schedule_matches_raw_season_idx
    ON ingest_mltt.schedule_matches_raw (season_id);

COMMENT ON TABLE ingest_mltt.schedule_matches_raw IS
    'Raw /api/schedules/{schedule_id}/matches JSON array payloads per MLTT weekend schedule.';

CREATE TABLE IF NOT EXISTS ingest_mltt.matches_raw (
    match_id text NOT NULL,
    schedule_id text NOT NULL,
    season_id text NOT NULL,
    team1_id text NOT NULL,
    team2_id text NOT NULL,
    schedule_team1_points integer,
    schedule_team2_points integer,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (match_id),
    CONSTRAINT matches_raw_id_check CHECK (
        match_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT matches_raw_schedule_id_check CHECK (
        schedule_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT matches_raw_season_id_check CHECK (
        season_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT matches_raw_team1_id_check CHECK (
        team1_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT matches_raw_team2_id_check CHECK (
        team2_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ),
    CONSTRAINT matches_raw_distinct_teams_check CHECK (team1_id <> team2_id),
    CONSTRAINT matches_raw_team1_points_check CHECK (
        schedule_team1_points IS NULL OR schedule_team1_points >= 0
    ),
    CONSTRAINT matches_raw_team2_points_check CHECK (
        schedule_team2_points IS NULL OR schedule_team2_points >= 0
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

CREATE INDEX IF NOT EXISTS matches_raw_schedule_idx
    ON ingest_mltt.matches_raw (schedule_id);

CREATE INDEX IF NOT EXISTS matches_raw_season_idx
    ON ingest_mltt.matches_raw (season_id);

COMMENT ON TABLE ingest_mltt.matches_raw IS
    'Raw /api/results JSON object payloads (teamA/teamB rubbers, rosters, Golden Game) per MLTT tie.';

CREATE OR REPLACE VIEW ingest_mltt.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_mltt.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_mltt.ingest_runs AS s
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

COMMENT ON VIEW ingest_mltt.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing MLTT (endpoint, entity_key).';

-- Fetch every newly discovered weekend schedule once so upcoming fixtures are
-- visible, then pause until start_date - 1; poll during the weekend and its
-- 7-day post-event window, and guarantee one stale_after_end catch-up fetch
-- after the window closes before settling permanently.
CREATE OR REPLACE VIEW ingest_mltt.schedules_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
schedule_windows AS (
    SELECT
        st.schedule_id,
        st.season_id,
        sn.season_number,
        sn.season,
        sn.season_start_year,
        st.venue,
        st.city,
        st.state,
        st.start_date,
        st.end_date,
        GREATEST(st.start_date, st.end_date) AS effective_end_date,
        GREATEST(st.start_date, st.end_date) + 7 AS window_end
    FROM ingest_mltt.schedule_targets AS st
    INNER JOIN ingest_mltt.season_targets AS sn
        ON sn.season_id = st.season_id
)
SELECT
    sw.schedule_id,
    sw.season_id,
    sw.season_number,
    sw.season,
    sw.season_start_year,
    sw.venue,
    sw.city,
    sw.state,
    sw.start_date,
    sw.end_date,
    CASE
        WHEN r.schedule_id IS NULL THEN 'new'::text
        WHEN b.today <= sw.effective_end_date THEN 'active_window'::text
        WHEN b.today <= sw.window_end THEN 'post_event_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM schedule_windows AS sw
CROSS JOIN bounds AS b
LEFT JOIN ingest_mltt.schedule_matches_raw AS r
    ON r.schedule_id = sw.schedule_id
LEFT JOIN ingest_mltt.ingest_run_cooldowns AS c
    ON c.endpoint = 'mltt_schedule_matches'
   AND c.entity_key = sw.schedule_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.schedule_id IS NULL
    OR (
        b.today >= sw.start_date - 1
        AND b.today <= sw.window_end
    )
    OR (
        b.today > sw.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= sw.window_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_mltt.schedules_pending IS
    'MLTT weekend schedules eligible for match-list collection (new, active/post-event window, or stale after window close, excl. cooldowns).';

-- Unpack ties from schedule_matches_raw safely using sequential CASE guards so
-- malformed JSONB, calendar-invalid dates, or pushed-down predicates never
-- crash the view. Future zero-point ties stay out until played or match day;
-- storing schedule_team1_points / schedule_team2_points on matches_raw allows
-- late upstream score updates to trigger exactly one refresh without looping.
CREATE OR REPLACE VIEW ingest_mltt.matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        m.item_ordinal,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'id') IS DISTINCT FROM 'string' THEN NULL
            WHEN lower(btrim(m.value ->> 'id'))
                !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN NULL
            ELSE lower(btrim(m.value ->> 'id'))
        END AS match_id,
        sm.schedule_id,
        sm.season_id,
        sm.fetched_at AS schedule_fetched_at,
        CASE
            WHEN st.schedule_id IS NOT NULL
                THEN GREATEST(st.start_date, st.end_date)
        END AS schedule_effective_end_date,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team1Id') = 'string'
                AND lower(btrim(m.value ->> 'team1Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value ->> 'team1Id'))
            WHEN jsonb_typeof(m.value -> 'team1') = 'object'
                AND jsonb_typeof(m.value -> 'team1' -> 'id') = 'string'
                AND lower(btrim(m.value -> 'team1' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value -> 'team1' ->> 'id'))
        END AS team1_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team2Id') = 'string'
                AND lower(btrim(m.value ->> 'team2Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value ->> 'team2Id'))
            WHEN jsonb_typeof(m.value -> 'team2') = 'object'
                AND jsonb_typeof(m.value -> 'team2' -> 'id') = 'string'
                AND lower(btrim(m.value -> 'team2' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value -> 'team2' ->> 'id'))
        END AS team2_id,
        COALESCE(
            CASE
                WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
                WHEN jsonb_typeof(m.value -> 'date') IS DISTINCT FROM 'string'
                    THEN NULL
                WHEN btrim(m.value ->> 'date')
                    !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[T ])'
                    THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'date'), 10) FROM 6 FOR 2)
                    IN ('04', '06', '09', '11')
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'date'), 10) FROM 9 FOR 2
                    )::int > 30 THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'date'), 10) FROM 6 FOR 2) = '02'
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'date'), 10) FROM 9 FOR 2
                    )::int > CASE
                        WHEN (
                            SUBSTRING(
                                LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                            )::int % 400 = 0
                            OR (
                                SUBSTRING(
                                    LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int % 4 = 0
                                AND SUBSTRING(
                                    LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int % 100 <> 0
                            )
                        ) THEN 29
                        ELSE 28
                    END THEN NULL
                ELSE LEFT(btrim(m.value ->> 'date'), 10)::date
            END,
            CASE
                WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
                WHEN jsonb_typeof(m.value -> 'startDateTime') IS DISTINCT FROM 'string'
                    THEN NULL
                WHEN btrim(m.value ->> 'startDateTime')
                    !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[T ])'
                    THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 6 FOR 2)
                    IN ('04', '06', '09', '11')
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 9 FOR 2
                    )::int > 30 THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 6 FOR 2)
                    = '02'
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 9 FOR 2
                    )::int > CASE
                        WHEN (
                            SUBSTRING(
                                LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 1 FOR 4
                            )::int % 400 = 0
                            OR (
                                SUBSTRING(
                                    LEFT(btrim(m.value ->> 'startDateTime'), 10)
                                    FROM 1 FOR 4
                                )::int % 4 = 0
                                AND SUBSTRING(
                                    LEFT(btrim(m.value ->> 'startDateTime'), 10)
                                    FROM 1 FOR 4
                                )::int % 100 <> 0
                            )
                        ) THEN 29
                        ELSE 28
                    END THEN NULL
                ELSE LEFT(btrim(m.value ->> 'startDateTime'), 10)::date
            END
        ) AS match_date,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team1') IS DISTINCT FROM 'object'
                THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'team1' -> 'points'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'team1' ->> 'points') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'team1' ->> 'points')) > 9 THEN NULL
            ELSE btrim(m.value -> 'team1' ->> 'points')::integer
        END AS schedule_team1_points,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team2') IS DISTINCT FROM 'object'
                THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'team2' -> 'points'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'team2' ->> 'points') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'team2' ->> 'points')) > 9 THEN NULL
            ELSE btrim(m.value -> 'team2' ->> 'points')::integer
        END AS schedule_team2_points
    FROM ingest_mltt.schedule_matches_raw AS sm
    LEFT JOIN ingest_mltt.schedule_targets AS st
        ON st.schedule_id = sm.schedule_id
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sm.payload) = 'array' THEN sm.payload
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS m (value, item_ordinal)
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.match_id)
        rt.match_id,
        rt.schedule_id,
        rt.season_id,
        rt.team1_id,
        rt.team2_id,
        rt.match_date,
        rt.schedule_team1_points,
        rt.schedule_team2_points,
        COALESCE(rt.match_date, rt.schedule_effective_end_date) AS effective_date,
        CASE
            WHEN COALESCE(rt.match_date, rt.schedule_effective_end_date) IS NOT NULL
                THEN COALESCE(rt.match_date, rt.schedule_effective_end_date) + 7
        END AS window_end
    FROM raw_ties AS rt
    WHERE rt.match_id IS NOT NULL
      AND rt.team1_id IS NOT NULL
      AND rt.team2_id IS NOT NULL
      AND rt.team1_id <> rt.team2_id
    ORDER BY
        rt.match_id,
        rt.schedule_fetched_at DESC,
        rt.schedule_effective_end_date DESC NULLS LAST,
        rt.schedule_id DESC,
        (
            COALESCE(rt.schedule_team1_points, 0)
            + COALESCE(rt.schedule_team2_points, 0)
        ) DESC,
        (
            rt.schedule_team1_points IS NOT NULL
            AND rt.schedule_team2_points IS NOT NULL
        ) DESC,
        rt.match_date DESC NULLS LAST,
        rt.item_ordinal ASC
)
SELECT
    dt.match_id,
    dt.schedule_id,
    dt.season_id,
    dt.team1_id,
    dt.team2_id,
    dt.match_date,
    dt.schedule_team1_points,
    dt.schedule_team2_points,
    CASE
        WHEN r.match_id IS NULL THEN 'new'::text
        WHEN (
            (
                dt.schedule_team1_points IS NOT NULL
                AND dt.schedule_team1_points IS DISTINCT FROM r.schedule_team1_points
            )
            OR (
                dt.schedule_team2_points IS NOT NULL
                AND dt.schedule_team2_points IS DISTINCT FROM r.schedule_team2_points
            )
            OR dt.team1_id IS DISTINCT FROM r.team1_id
            OR dt.team2_id IS DISTINCT FROM r.team2_id
        ) THEN 'score_updated'::text
        WHEN dt.window_end IS NOT NULL AND b.today <= dt.window_end
            THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_ties AS dt
CROSS JOIN bounds AS b
LEFT JOIN ingest_mltt.matches_raw AS r
    ON r.match_id = dt.match_id
LEFT JOIN ingest_mltt.ingest_run_cooldowns AS c
    ON c.endpoint = 'mltt_match_result'
   AND c.entity_key = dt.match_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    (
        COALESCE(dt.schedule_team1_points, 0)
        + COALESCE(dt.schedule_team2_points, 0)
    ) > 0
    OR (dt.effective_date IS NOT NULL AND dt.effective_date <= b.today)
)
  AND (
      r.match_id IS NULL
      OR (
          dt.schedule_team1_points IS NOT NULL
          AND dt.schedule_team1_points IS DISTINCT FROM r.schedule_team1_points
      )
      OR (
          dt.schedule_team2_points IS NOT NULL
          AND dt.schedule_team2_points IS DISTINCT FROM r.schedule_team2_points
      )
      OR dt.team1_id IS DISTINCT FROM r.team1_id
      OR dt.team2_id IS DISTINCT FROM r.team2_id
      OR (
          dt.window_end IS NOT NULL
          AND (
              b.today <= dt.window_end
              OR (r.fetched_at AT TIME ZONE 'UTC')::date <= dt.window_end
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_mltt.matches_pending IS
    'Played or match-day MLTT ties from schedule_matches_raw needing initial result fetch, score-update refresh, grace-window refresh, or stale catch-up.';
