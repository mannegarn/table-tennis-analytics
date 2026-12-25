-- Swedish table tennis (Pingisligan Herrar & Damer via ttstat.se plus
-- Bordtennis-SM 2025+ via SBTF Stupa OTT JSON API) raw ingestion schema.
-- Self-bootstrapping under ingest_sweden (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, 0005).

CREATE SCHEMA IF NOT EXISTS ingest_sweden;

COMMENT ON SCHEMA ingest_sweden IS
    'Raw JSONB payloads, season/event targets, run history, and pending views for Swedish Pingisligan and Bordtennis-SM ingestion.';

CREATE TABLE IF NOT EXISTS ingest_sweden.ingest_runs (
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
    ON ingest_sweden.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_sweden.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_sweden.ingest_runs IS
    'Append-only Sweden fetch attempt history for audit trails and cooldown backoff.';

-- ---------------------------------------------------------------------------
-- 1. Pingisligan Herrar & Damer (ttstat.se)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_sweden.ttstat_season_targets (
    season_id integer NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    gender_scope text NOT NULL,
    phase text NOT NULL,
    event_label text NOT NULL,
    part_label text NOT NULL DEFAULT '',
    is_current_season boolean NOT NULL DEFAULT FALSE,
    expected_ties_count integer,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ttstat_season_targets_pkey PRIMARY KEY (season_id),
    CONSTRAINT ttstat_season_targets_id_check CHECK (season_id > 0),
    CONSTRAINT ttstat_season_targets_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT ttstat_season_targets_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT ttstat_season_targets_gender_check CHECK (gender_scope IN ('M', 'F')),
    CONSTRAINT ttstat_season_targets_phase_check CHECK (
        phase IN (
            'regular',
            'championship_group',
            'relegation_group',
            'playoffs',
            'relegation_playoffs'
        )
    ),
    CONSTRAINT ttstat_season_targets_event_label_check CHECK (
        btrim(event_label) <> ''
    ),
    CONSTRAINT ttstat_season_targets_expected_ties_check CHECK (
        expected_ties_count IS NULL OR expected_ties_count >= 0
    )
);

CREATE INDEX IF NOT EXISTS ttstat_season_targets_season_gender_idx
    ON ingest_sweden.ttstat_season_targets (season, gender_scope);

COMMENT ON TABLE ingest_sweden.ttstat_season_targets IS
    'Discovered Pingisligan Herrar and Damer season-phase buckets on ttstat.se (Grundserien, Masterskapsserien, Allsvenskan, Slutspel).';

CREATE TABLE IF NOT EXISTS ingest_sweden.ttstat_schedules_raw (
    season_id integer NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    gender_scope text NOT NULL,
    phase text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    finished_count integer NOT NULL,
    total_pages integer NOT NULL,
    discovered_pages integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ttstat_schedules_raw_pkey PRIMARY KEY (season_id),
    CONSTRAINT ttstat_schedules_raw_season_fk FOREIGN KEY (season_id)
        REFERENCES ingest_sweden.ttstat_season_targets (season_id),
    CONSTRAINT ttstat_schedules_raw_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT ttstat_schedules_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT ttstat_schedules_raw_gender_check CHECK (gender_scope IN ('M', 'F')),
    CONSTRAINT ttstat_schedules_raw_phase_check CHECK (
        phase IN (
            'regular',
            'championship_group',
            'relegation_group',
            'playoffs',
            'relegation_playoffs'
        )
    ),
    CONSTRAINT ttstat_schedules_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ttstat_schedules_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT ttstat_schedules_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT ttstat_schedules_raw_finished_count_check CHECK (finished_count >= 0),
    CONSTRAINT ttstat_schedules_raw_pages_check CHECK (
        total_pages >= 1 AND discovered_pages >= 0
    ),
    CONSTRAINT ttstat_schedules_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS ttstat_schedules_raw_season_gender_idx
    ON ingest_sweden.ttstat_schedules_raw (season, gender_scope);

COMMENT ON TABLE ingest_sweden.ttstat_schedules_raw IS
    'Parsed full-season Pingisligan tie inventories (all pages 1..N merged) per ttstat.se season_id.';

CREATE TABLE IF NOT EXISTS ingest_sweden.ttstat_matches_raw (
    tie_id integer NOT NULL,
    season_id integer NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    gender_scope text NOT NULL,
    phase text NOT NULL,
    schedule_home_score integer,
    schedule_away_score integer,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ttstat_matches_raw_pkey PRIMARY KEY (tie_id),
    CONSTRAINT ttstat_matches_raw_tie_id_check CHECK (tie_id > 0),
    CONSTRAINT ttstat_matches_raw_season_fk FOREIGN KEY (season_id)
        REFERENCES ingest_sweden.ttstat_season_targets (season_id),
    CONSTRAINT ttstat_matches_raw_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT ttstat_matches_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT ttstat_matches_raw_gender_check CHECK (gender_scope IN ('M', 'F')),
    CONSTRAINT ttstat_matches_raw_phase_check CHECK (
        phase IN (
            'regular',
            'championship_group',
            'relegation_group',
            'playoffs',
            'relegation_playoffs'
        )
    ),
    CONSTRAINT ttstat_matches_raw_home_score_check CHECK (
        schedule_home_score IS NULL OR schedule_home_score >= 0
    ),
    CONSTRAINT ttstat_matches_raw_away_score_check CHECK (
        schedule_away_score IS NULL OR schedule_away_score >= 0
    ),
    CONSTRAINT ttstat_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ttstat_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT ttstat_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT ttstat_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS ttstat_matches_raw_season_idx
    ON ingest_sweden.ttstat_matches_raw (season_id);

CREATE INDEX IF NOT EXISTS ttstat_matches_raw_season_gender_idx
    ON ingest_sweden.ttstat_matches_raw (season, gender_scope);

COMMENT ON TABLE ingest_sweden.ttstat_matches_raw IS
    'Parsed expanded Pingisligan tie scorecards (tie metadata + rubbers + per-game scores) from ttstat.se /team-matches/{tie_id}.';

CREATE TABLE IF NOT EXISTS ingest_sweden.ttstat_players_raw (
    player_id integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ttstat_players_raw_pkey PRIMARY KEY (player_id),
    CONSTRAINT ttstat_players_raw_id_check CHECK (player_id > 0),
    CONSTRAINT ttstat_players_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ttstat_players_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT ttstat_players_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT ttstat_players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_sweden.ttstat_players_raw IS
    'Parsed ttstat.se /players/{player_id} bio profiles (full name, gender, country, exact DOB, first club).';

-- ---------------------------------------------------------------------------
-- 2. Bordtennis-SM 2025+ (SBTF Stupa OTT JSON API)
-- ---------------------------------------------------------------------------

-- Intentionally omit an end_date >= start_date CHECK constraint; pending views
-- normalize bounds with GREATEST(start_date, end_date).
CREATE TABLE IF NOT EXISTS ingest_sweden.sbtf_event_targets (
    event_id integer NOT NULL,
    event_year integer NOT NULL,
    event_name text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    event_status integer NOT NULL DEFAULT 0,
    raw_event jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT sbtf_event_targets_pkey PRIMARY KEY (event_id),
    CONSTRAINT sbtf_event_targets_id_check CHECK (event_id > 0),
    CONSTRAINT sbtf_event_targets_year_check CHECK (event_year BETWEEN 2020 AND 2100),
    CONSTRAINT sbtf_event_targets_name_check CHECK (btrim(event_name) <> ''),
    CONSTRAINT sbtf_event_targets_status_check CHECK (event_status >= 0),
    CONSTRAINT sbtf_event_targets_raw_check CHECK (jsonb_typeof(raw_event) = 'object')
);

COMMENT ON TABLE ingest_sweden.sbtf_event_targets IS
    'Discovered senior Bordtennis-SM editions on the SBTF Stupa OTT API (Tenant: sbtf).';

CREATE TABLE IF NOT EXISTS ingest_sweden.sbtf_category_targets (
    event_category_id integer NOT NULL,
    event_id integer NOT NULL,
    category_name text NOT NULL,
    category_abbr text NOT NULL,
    gender_category text NOT NULL,
    raw_category jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT sbtf_category_targets_pkey PRIMARY KEY (event_category_id),
    CONSTRAINT sbtf_category_targets_id_check CHECK (event_category_id > 0),
    CONSTRAINT sbtf_category_targets_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_sweden.sbtf_event_targets (event_id),
    CONSTRAINT sbtf_category_targets_name_check CHECK (btrim(category_name) <> ''),
    CONSTRAINT sbtf_category_targets_abbr_check CHECK (btrim(category_abbr) <> ''),
    CONSTRAINT sbtf_category_targets_gender_check CHECK (
        gender_category IN ('men', 'women')
    ),
    CONSTRAINT sbtf_category_targets_raw_check CHECK (
        jsonb_typeof(raw_category) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS sbtf_category_targets_event_idx
    ON ingest_sweden.sbtf_category_targets (event_id);

COMMENT ON TABLE ingest_sweden.sbtf_category_targets IS
    'Discovered senior Men/Women Singles categories (HS/DS) for Bordtennis-SM on Stupa SBTF.';

CREATE TABLE IF NOT EXISTS ingest_sweden.sbtf_category_matches_raw (
    event_category_id integer NOT NULL,
    event_id integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT sbtf_category_matches_raw_pkey PRIMARY KEY (event_category_id),
    CONSTRAINT sbtf_category_matches_raw_cat_fk FOREIGN KEY (event_category_id)
        REFERENCES ingest_sweden.sbtf_category_targets (event_category_id),
    CONSTRAINT sbtf_category_matches_raw_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_sweden.sbtf_event_targets (event_id),
    CONSTRAINT sbtf_category_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT sbtf_category_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT sbtf_category_matches_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT sbtf_category_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS sbtf_category_matches_raw_event_idx
    ON ingest_sweden.sbtf_category_matches_raw (event_id);

COMMENT ON TABLE ingest_sweden.sbtf_category_matches_raw IS
    'Raw Stupa SBTF /ott/v1/matches JSON array payloads per Bordtennis-SM senior singles category.';

CREATE TABLE IF NOT EXISTS ingest_sweden.sbtf_event_participants_raw (
    event_id integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT sbtf_event_participants_raw_pkey PRIMARY KEY (event_id),
    CONSTRAINT sbtf_event_participants_raw_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_sweden.sbtf_event_targets (event_id),
    CONSTRAINT sbtf_event_participants_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT sbtf_event_participants_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT sbtf_event_participants_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT sbtf_event_participants_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_sweden.sbtf_event_participants_raw IS
    'Combined Stupa SBTF /ott/v1/get_event_participants JSONB payloads per Bordtennis-SM edition.';

-- ---------------------------------------------------------------------------
-- 3. Cooldowns & raw-only pending views
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ingest_sweden.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_sweden.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_sweden.ingest_runs AS s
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

COMMENT ON VIEW ingest_sweden.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Sweden (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_sweden.ttstat_schedules_pending AS
SELECT
    st.season_id,
    st.season,
    st.season_start_year,
    st.gender_scope,
    st.phase,
    st.event_label,
    st.part_label,
    st.is_current_season,
    st.expected_ties_count,
    CASE
        WHEN r.season_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN r.discovered_pages < r.total_pages THEN 'incomplete_pages'::text
        ELSE 'active_season'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_sweden.ttstat_season_targets AS st
LEFT JOIN ingest_sweden.ttstat_schedules_raw AS r
    ON r.season_id = st.season_id
LEFT JOIN ingest_sweden.ingest_run_cooldowns AS c
    ON c.endpoint = 'sweden_ttstat_season'
   AND c.entity_key = st.season_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.season_id IS NULL
    OR r.received_count = 0
    OR r.discovered_pages < r.total_pages
    OR st.is_current_season
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_sweden.ttstat_schedules_pending IS
    'Pingisligan season_ids needing initial schedule download, incomplete-page catch-up, or current-season refresh.';

CREATE OR REPLACE VIEW ingest_sweden.ttstat_matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        t.item_ordinal,
        CASE
            WHEN jsonb_typeof(t.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(t.value -> 'tie_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(t.value ->> 'tie_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(t.value ->> 'tie_id')) > 9 THEN NULL
            ELSE btrim(t.value ->> 'tie_id')::integer
        END AS tie_id,
        sr.season_id,
        sr.season,
        sr.season_start_year,
        sr.gender_scope,
        sr.phase,
        sr.fetched_at AS schedule_fetched_at,
        CASE
            WHEN jsonb_typeof(t.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(t.value -> 'tie_state') IS DISTINCT FROM 'string'
                THEN NULL
            ELSE btrim(t.value ->> 'tie_state')
        END AS tie_state,
        CASE
            WHEN jsonb_typeof(t.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(t.value -> 'match_date_local') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(t.value ->> 'match_date_local')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
                THEN NULL
            WHEN SUBSTRING(btrim(t.value ->> 'match_date_local') FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    btrim(t.value ->> 'match_date_local') FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(btrim(t.value ->> 'match_date_local') FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    btrim(t.value ->> 'match_date_local') FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        SUBSTRING(
                            btrim(t.value ->> 'match_date_local') FROM 1 FOR 4
                        )::int % 400 = 0
                        OR (
                            SUBSTRING(
                                btrim(t.value ->> 'match_date_local') FROM 1 FOR 4
                            )::int % 4 = 0
                            AND SUBSTRING(
                                btrim(t.value ->> 'match_date_local') FROM 1 FOR 4
                            )::int % 100 <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            ELSE btrim(t.value ->> 'match_date_local')::date
        END AS match_date,
        CASE
            WHEN jsonb_typeof(t.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(t.value -> 'home_score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(t.value ->> 'home_score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(t.value ->> 'home_score')) > 9 THEN NULL
            ELSE btrim(t.value ->> 'home_score')::integer
        END AS schedule_home_score,
        CASE
            WHEN jsonb_typeof(t.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(t.value -> 'away_score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(t.value ->> 'away_score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(t.value ->> 'away_score')) > 9 THEN NULL
            ELSE btrim(t.value ->> 'away_score')::integer
        END AS schedule_away_score
    FROM ingest_sweden.ttstat_schedules_raw AS sr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sr.payload -> 'ties') = 'array'
                THEN sr.payload -> 'ties'
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS t (value, item_ordinal)
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.tie_id)
        rt.tie_id,
        rt.season_id,
        rt.season,
        rt.season_start_year,
        rt.gender_scope,
        rt.phase,
        rt.match_date,
        rt.schedule_home_score,
        rt.schedule_away_score,
        CASE
            WHEN rt.match_date IS NOT NULL THEN rt.match_date + 7
        END AS window_end
    FROM raw_ties AS rt
    WHERE rt.tie_id IS NOT NULL
      AND rt.tie_state = 'Finished'
    ORDER BY
        rt.tie_id,
        rt.schedule_fetched_at DESC,
        rt.season_id DESC,
        rt.item_ordinal ASC
)
SELECT
    dt.tie_id,
    dt.season_id,
    dt.season,
    dt.season_start_year,
    dt.gender_scope,
    dt.phase,
    dt.match_date,
    dt.schedule_home_score,
    dt.schedule_away_score,
    CASE
        WHEN r.tie_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN (
            (
                dt.schedule_home_score IS NOT NULL
                AND dt.schedule_home_score IS DISTINCT FROM r.schedule_home_score
            )
            OR (
                dt.schedule_away_score IS NOT NULL
                AND dt.schedule_away_score IS DISTINCT FROM r.schedule_away_score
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
LEFT JOIN ingest_sweden.ttstat_matches_raw AS r
    ON r.tie_id = dt.tie_id
LEFT JOIN ingest_sweden.ingest_run_cooldowns AS c
    ON c.endpoint = 'sweden_ttstat_match'
   AND c.entity_key = dt.tie_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.tie_id IS NULL
    OR r.received_count = 0
    OR (
        dt.schedule_home_score IS NOT NULL
        AND dt.schedule_home_score IS DISTINCT FROM r.schedule_home_score
    )
    OR (
        dt.schedule_away_score IS NOT NULL
        AND dt.schedule_away_score IS DISTINCT FROM r.schedule_away_score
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

COMMENT ON VIEW ingest_sweden.ttstat_matches_pending IS
    'Finished Pingisligan ties eligible for expanded scorecard collection from ttstat.se (excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_sweden.ttstat_players_pending AS
WITH side_players AS (
    SELECT p.value AS player_obj
    FROM ingest_sweden.ttstat_matches_raw AS mr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(mr.payload -> 'rubbers') = 'array'
                THEN mr.payload -> 'rubbers'
            ELSE '[]'::jsonb
        END
    ) AS r (value)
    CROSS JOIN LATERAL (
        SELECT hp.value
        FROM jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(r.value) = 'object'
                    AND jsonb_typeof(r.value -> 'home_players') = 'array'
                    THEN r.value -> 'home_players'
                ELSE '[]'::jsonb
            END
        ) AS hp (value)
        UNION ALL
        SELECT ap.value
        FROM jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(r.value) = 'object'
                    AND jsonb_typeof(r.value -> 'away_players') = 'array'
                    THEN r.value -> 'away_players'
                ELSE '[]'::jsonb
            END
        ) AS ap (value)
    ) AS p (value)
),
distinct_players AS (
    SELECT DISTINCT
        CASE
            WHEN jsonb_typeof(sp.player_obj) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(sp.player_obj -> 'player_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(sp.player_obj ->> 'player_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(sp.player_obj ->> 'player_id')) > 9 THEN NULL
            ELSE btrim(sp.player_obj ->> 'player_id')::integer
        END AS player_id
    FROM side_players AS sp
)
SELECT
    dp.player_id,
    CASE
        WHEN pr.player_id IS NULL THEN 'new'::text
        WHEN pr.received_count = 0 THEN 'empty_retry'::text
        ELSE 'stale_refresh'::text
    END AS reason,
    pr.fetched_at,
    pr.received_count AS previous_received_count
FROM distinct_players AS dp
LEFT JOIN ingest_sweden.ttstat_players_raw AS pr
    ON pr.player_id = dp.player_id
LEFT JOIN ingest_sweden.ingest_run_cooldowns AS c
    ON c.endpoint = 'sweden_ttstat_player'
   AND c.entity_key = dp.player_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE dp.player_id IS NOT NULL
  AND (
      pr.player_id IS NULL
      OR pr.received_count = 0
      OR pr.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_sweden.ttstat_players_pending IS
    'Distinct ttstat.se player_ids appearing in landed Pingisligan ties needing initial or 90-day profile collection.';

CREATE OR REPLACE VIEW ingest_sweden.sbtf_category_matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        ct.event_category_id,
        ct.event_id,
        et.event_year,
        et.event_name,
        ct.category_name,
        ct.gender_category,
        et.start_date,
        et.end_date,
        et.event_status,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_sweden.sbtf_category_targets AS ct
    INNER JOIN ingest_sweden.sbtf_event_targets AS et
        ON et.event_id = ct.event_id
)
SELECT
    t.event_category_id,
    t.event_id,
    t.event_year,
    t.event_name,
    t.category_name,
    t.gender_category,
    t.start_date,
    t.end_date,
    t.event_status,
    CASE
        WHEN r.event_category_id IS NULL THEN 'new'::text
        WHEN t.event_status = 13 THEN 'ongoing'::text
        WHEN b.today <= t.window_end THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_sweden.sbtf_category_matches_raw AS r
    ON r.event_category_id = t.event_category_id
LEFT JOIN ingest_sweden.ingest_run_cooldowns AS c
    ON c.endpoint = 'sweden_sbtf_category_matches'
   AND c.entity_key = t.event_category_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE b.today >= t.start_date - 7
  AND (
      r.event_category_id IS NULL
      OR t.event_status = 13
      OR b.today <= t.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= t.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_sweden.sbtf_category_matches_pending IS
    'Bordtennis-SM senior singles categories eligible for Stupa SBTF match collection.';

CREATE OR REPLACE VIEW ingest_sweden.sbtf_event_participants_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        et.event_id,
        et.event_year,
        et.event_name,
        et.start_date,
        et.end_date,
        et.event_status,
        GREATEST(et.start_date, et.end_date) + 7 AS window_end
    FROM ingest_sweden.sbtf_event_targets AS et
)
SELECT
    t.event_id,
    t.event_year,
    t.event_name,
    t.start_date,
    t.end_date,
    t.event_status,
    CASE
        WHEN r.event_id IS NULL THEN 'new'::text
        WHEN t.event_status = 13 THEN 'ongoing'::text
        WHEN b.today <= t.window_end THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_sweden.sbtf_event_participants_raw AS r
    ON r.event_id = t.event_id
LEFT JOIN ingest_sweden.ingest_run_cooldowns AS c
    ON c.endpoint = 'sweden_sbtf_event_participants'
   AND c.entity_key = t.event_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE b.today >= t.start_date - 7
  AND (
      r.event_id IS NULL
      OR t.event_status = 13
      OR b.today <= t.window_end
      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= t.window_end
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_sweden.sbtf_event_participants_pending IS
    'Bordtennis-SM editions eligible for Stupa SBTF participant roster collection.';
