-- British Clubs League Premier Division (UK via british.ttleagues.com REST JSON API)
-- raw ingestion schema.
-- Self-bootstrapping under ingest_uk (ADR 0012), deriving scrape eligibility
-- strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_uk;

COMMENT ON SCHEMA ingest_uk IS
    'Raw JSONB payloads, division targets, run history, and pending views for UK British Clubs League ingestion.';

CREATE TABLE IF NOT EXISTS ingest_uk.ingest_runs (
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
    ON ingest_uk.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_uk.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_uk.ingest_runs IS
    'Append-only UK TTLeagues fetch attempt history for audit trails and cooldown backoff.';

CREATE TABLE IF NOT EXISTS ingest_uk.division_targets (
    division_id integer NOT NULL,
    competition_id integer NOT NULL,
    competition_group text NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    competition_name text NOT NULL,
    division_name text NOT NULL,
    division_stage text NOT NULL,
    is_archived boolean NOT NULL DEFAULT FALSE,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    raw_competition jsonb NOT NULL,
    raw_division jsonb NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT division_targets_pkey PRIMARY KEY (division_id),
    CONSTRAINT division_targets_division_id_check CHECK (division_id > 0),
    CONSTRAINT division_targets_competition_id_check CHECK (competition_id > 0),
    CONSTRAINT division_targets_group_check CHECK (
        competition_group IN ('senior_premier', 'women_premier')
    ),
    CONSTRAINT division_targets_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT division_targets_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT division_targets_comp_name_check CHECK (btrim(competition_name) <> ''),
    CONSTRAINT division_targets_div_name_check CHECK (btrim(division_name) <> ''),
    CONSTRAINT division_targets_stage_check CHECK (
        division_stage IN ('regular', 'top_half', 'bottom_half')
    ),
    CONSTRAINT division_targets_raw_competition_check CHECK (
        jsonb_typeof(raw_competition) = 'object'
    ),
    CONSTRAINT division_targets_raw_division_check CHECK (
        jsonb_typeof(raw_division) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS division_targets_season_group_idx
    ON ingest_uk.division_targets (season, competition_group);

COMMENT ON TABLE ingest_uk.division_targets IS
    'Discovered British Clubs League Premier Division buckets (regular, top half, bottom half) for Senior and Women.';

CREATE TABLE IF NOT EXISTS ingest_uk.division_matches_raw (
    division_id integer NOT NULL,
    competition_id integer NOT NULL,
    competition_group text NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    results_count integer NOT NULL,
    upcoming_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT division_matches_raw_pkey PRIMARY KEY (division_id),
    CONSTRAINT division_matches_raw_division_id_check CHECK (division_id > 0),
    CONSTRAINT division_matches_raw_competition_id_check CHECK (competition_id > 0),
    CONSTRAINT division_matches_raw_group_check CHECK (
        competition_group IN ('senior_premier', 'women_premier')
    ),
    CONSTRAINT division_matches_raw_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT division_matches_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT division_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT division_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT division_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT division_matches_raw_results_count_check CHECK (results_count >= 0),
    CONSTRAINT division_matches_raw_upcoming_count_check CHECK (upcoming_count >= 0),
    CONSTRAINT division_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS division_matches_raw_season_group_idx
    ON ingest_uk.division_matches_raw (season, competition_group);

COMMENT ON TABLE ingest_uk.division_matches_raw IS
    'Combined raw /divisions/{id}/matches/results and /upcoming JSONB payloads per British League Premier division.';

CREATE TABLE IF NOT EXISTS ingest_uk.matches_raw (
    match_id integer NOT NULL,
    division_id integer NOT NULL,
    competition_id integer NOT NULL,
    competition_group text NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division_home_score integer,
    division_away_score integer,
    division_updated_at text,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (match_id),
    CONSTRAINT matches_raw_match_id_check CHECK (match_id > 0),
    CONSTRAINT matches_raw_division_id_check CHECK (division_id > 0),
    CONSTRAINT matches_raw_competition_id_check CHECK (competition_id > 0),
    CONSTRAINT matches_raw_group_check CHECK (
        competition_group IN ('senior_premier', 'women_premier')
    ),
    CONSTRAINT matches_raw_start_year_check CHECK (
        season_start_year BETWEEN 2020 AND 2100
    ),
    CONSTRAINT matches_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT matches_raw_home_score_check CHECK (
        division_home_score IS NULL OR division_home_score >= 0
    ),
    CONSTRAINT matches_raw_away_score_check CHECK (
        division_away_score IS NULL OR division_away_score >= 0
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

CREATE INDEX IF NOT EXISTS matches_raw_division_idx
    ON ingest_uk.matches_raw (division_id);

CREATE INDEX IF NOT EXISTS matches_raw_season_group_idx
    ON ingest_uk.matches_raw (season, competition_group);

COMMENT ON TABLE ingest_uk.matches_raw IS
    'Raw /matches/{id}/card JSONB payloads (tie metadata, sets/rubbers, game scores, players) per British League Premier tie.';

CREATE OR REPLACE VIEW ingest_uk.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_uk.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_uk.ingest_runs AS s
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

COMMENT ON VIEW ingest_uk.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing UK TTLeagues (endpoint, entity_key).';

-- Fetch every newly discovered division once; keep polling active / current
-- seasons or any division that still reports upcoming fixtures; archived past
-- divisions with zero upcoming fixtures settle permanently once landed.
CREATE OR REPLACE VIEW ingest_uk.divisions_pending AS
SELECT
    dt.division_id,
    dt.competition_id,
    dt.competition_group,
    dt.season,
    dt.season_start_year,
    dt.competition_name,
    dt.division_name,
    dt.division_stage,
    dt.is_archived,
    dt.is_current_season,
    CASE
        WHEN r.division_id IS NULL THEN 'new'::text
        WHEN dt.is_current_season OR NOT dt.is_archived THEN 'active_season'::text
        ELSE 'has_upcoming'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_uk.division_targets AS dt
LEFT JOIN ingest_uk.division_matches_raw AS r
    ON r.division_id = dt.division_id
LEFT JOIN ingest_uk.ingest_run_cooldowns AS c
    ON c.endpoint = 'uk_division_matches'
   AND c.entity_key = dt.division_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.division_id IS NULL
    OR dt.is_current_season
    OR NOT dt.is_archived
    OR r.upcoming_count > 0
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_uk.divisions_pending IS
    'UK Premier divisions eligible for results/upcoming fixture collection (new, active/current season, or still having upcoming ties, excl. cooldowns).';

-- Unpack real finished ties from division_matches_raw safely using sequential
-- CASE guards so malformed JSONB, calendar-invalid dates, or withdrawn-team
-- byes (where home.teamId or away.teamId is null and /card returns HTTP 500)
-- never crash or poison the queue.
CREATE OR REPLACE VIEW ingest_uk.matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        m.item_ordinal,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(m.value ->> 'id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value ->> 'id')) > 9 THEN NULL
            ELSE btrim(m.value ->> 'id')::integer
        END AS match_id,
        dm.division_id,
        dm.competition_id,
        dm.competition_group,
        dm.season,
        dm.season_start_year,
        dm.fetched_at AS division_fetched_at,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'home') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'home' -> 'teamId'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'home' ->> 'teamId') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value -> 'home' ->> 'teamId')) > 9 THEN NULL
            ELSE btrim(m.value -> 'home' ->> 'teamId')::integer
        END AS home_team_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'away') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'away' -> 'teamId'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'away' ->> 'teamId') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value -> 'away' ->> 'teamId')) > 9 THEN NULL
            ELSE btrim(m.value -> 'away' ->> 'teamId')::integer
        END AS away_team_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'date') IS DISTINCT FROM 'string' THEN NULL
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
        END AS match_date,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'home') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'home' -> 'score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'home' ->> 'score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'home' ->> 'score')) > 9 THEN NULL
            ELSE btrim(m.value -> 'home' ->> 'score')::integer
        END AS division_home_score,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'away') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'away' -> 'score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'away' ->> 'score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'away' ->> 'score')) > 9 THEN NULL
            ELSE btrim(m.value -> 'away' ->> 'score')::integer
        END AS division_away_score,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'updated') IS DISTINCT FROM 'string' THEN NULL
            ELSE NULLIF(btrim(m.value ->> 'updated'), '')
        END AS division_updated_at
    FROM ingest_uk.division_matches_raw AS dm
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(dm.payload -> 'results') = 'object'
                AND jsonb_typeof(dm.payload -> 'results' -> 'matches') = 'array'
                THEN dm.payload -> 'results' -> 'matches'
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS m (value, item_ordinal)
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.match_id)
        rt.match_id,
        rt.division_id,
        rt.competition_id,
        rt.competition_group,
        rt.season,
        rt.season_start_year,
        rt.match_date,
        rt.division_home_score,
        rt.division_away_score,
        rt.division_updated_at,
        CASE
            WHEN rt.match_date IS NOT NULL THEN rt.match_date + 7
        END AS window_end
    FROM raw_ties AS rt
    WHERE rt.match_id IS NOT NULL
      AND rt.home_team_id IS NOT NULL
      AND rt.away_team_id IS NOT NULL
    ORDER BY
        rt.match_id,
        rt.division_fetched_at DESC,
        rt.division_id DESC,
        rt.item_ordinal ASC
)
SELECT
    dt.match_id,
    dt.division_id,
    dt.competition_id,
    dt.competition_group,
    dt.season,
    dt.season_start_year,
    dt.match_date,
    dt.division_home_score,
    dt.division_away_score,
    dt.division_updated_at,
    CASE
        WHEN r.match_id IS NULL THEN 'new'::text
        WHEN (
            (
                dt.division_home_score IS NOT NULL
                AND dt.division_home_score IS DISTINCT FROM r.division_home_score
            )
            OR (
                dt.division_away_score IS NOT NULL
                AND dt.division_away_score IS DISTINCT FROM r.division_away_score
            )
            OR (
                dt.division_updated_at IS NOT NULL
                AND dt.division_updated_at IS DISTINCT FROM r.division_updated_at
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
LEFT JOIN ingest_uk.matches_raw AS r
    ON r.match_id = dt.match_id
LEFT JOIN ingest_uk.ingest_run_cooldowns AS c
    ON c.endpoint = 'uk_match_card'
   AND c.entity_key = dt.match_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.match_id IS NULL
    OR (
        dt.division_home_score IS NOT NULL
        AND dt.division_home_score IS DISTINCT FROM r.division_home_score
    )
    OR (
        dt.division_away_score IS NOT NULL
        AND dt.division_away_score IS DISTINCT FROM r.division_away_score
    )
    OR (
        dt.division_updated_at IS NOT NULL
        AND dt.division_updated_at IS DISTINCT FROM r.division_updated_at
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

COMMENT ON VIEW ingest_uk.matches_pending IS
    'Real finished UK Premier ties (excluding withdrawn-team byes) needing initial card fetch, score/timestamp refresh, grace-window refresh, or stale catch-up.';
