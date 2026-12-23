-- Polish table tennis leagues (LOTTO Superliga Men & Ekstraklasa Women via
-- pzts.pl/rozgrywki-ligowe/) raw ingestion schema.
-- Self-bootstrapping under ingest_pl_superliga (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_pl_superliga;

COMMENT ON SCHEMA ingest_pl_superliga IS
    'Raw canonical JSONB payloads, league targets, run history, and pending views for Polish Superliga/Ekstraklasa ingestion.';

CREATE TABLE IF NOT EXISTS ingest_pl_superliga.ingest_runs (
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
    ON ingest_pl_superliga.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_pl_superliga.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_pl_superliga.ingest_runs IS
    'Append-only Polish Superliga/Ekstraklasa fetch attempt history for audit trails and cooldown backoff.';

-- Keep raw target constraints minimal: season_id is nullable because the active
-- season on /rozgrywki-ligowe/ lists league IDs directly without a /sezon/ link.
CREATE TABLE IF NOT EXISTS ingest_pl_superliga.league_targets (
    league_id bigint NOT NULL,
    season_id bigint,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division text NOT NULL,
    league_name text NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT league_targets_pkey PRIMARY KEY (league_id),
    CONSTRAINT league_targets_league_id_check CHECK (league_id > 0),
    CONSTRAINT league_targets_season_id_check CHECK (
        season_id IS NULL OR season_id > 0
    ),
    CONSTRAINT league_targets_start_year_check CHECK (
        season_start_year BETWEEN 2013 AND 2100
    ),
    CONSTRAINT league_targets_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT league_targets_division_check CHECK (
        division IN ('men_superliga', 'women_ekstraklasa')
    ),
    CONSTRAINT league_targets_league_name_check CHECK (btrim(league_name) <> '')
);

CREATE INDEX IF NOT EXISTS league_targets_season_division_idx
    ON ingest_pl_superliga.league_targets (season, division);

COMMENT ON TABLE ingest_pl_superliga.league_targets IS
    'Discovered in-scope top-flight Polish leagues (men_superliga, women_ekstraklasa) from pzts.pl.';

CREATE TABLE IF NOT EXISTS ingest_pl_superliga.schedules_raw (
    league_id bigint NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT schedules_raw_pkey PRIMARY KEY (league_id),
    CONSTRAINT schedules_raw_league_id_check CHECK (league_id > 0),
    CONSTRAINT schedules_raw_start_year_check CHECK (
        season_start_year BETWEEN 2013 AND 2100
    ),
    CONSTRAINT schedules_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT schedules_raw_division_check CHECK (
        division IN ('men_superliga', 'women_ekstraklasa')
    ),
    CONSTRAINT schedules_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT schedules_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT schedules_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT schedules_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS schedules_raw_season_division_idx
    ON ingest_pl_superliga.schedules_raw (season, division);

COMMENT ON TABLE ingest_pl_superliga.schedules_raw IS
    'Parsed canonical JSONB payloads from pzts.pl/rozgrywki-ligowe/liga/?id=LEAGUE_ID (standings and tie schedules).';

CREATE TABLE IF NOT EXISTS ingest_pl_superliga.matches_raw (
    match_id bigint NOT NULL,
    league_id bigint NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division text NOT NULL,
    is_verified boolean,
    schedule_is_verified_badge boolean NOT NULL DEFAULT FALSE,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (match_id),
    CONSTRAINT matches_raw_match_id_check CHECK (match_id > 0),
    CONSTRAINT matches_raw_league_id_check CHECK (league_id > 0),
    CONSTRAINT matches_raw_start_year_check CHECK (
        season_start_year BETWEEN 2013 AND 2100
    ),
    CONSTRAINT matches_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT matches_raw_division_check CHECK (
        division IN ('men_superliga', 'women_ekstraklasa')
    ),
    CONSTRAINT matches_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS matches_raw_league_idx
    ON ingest_pl_superliga.matches_raw (league_id);

CREATE INDEX IF NOT EXISTS matches_raw_season_division_idx
    ON ingest_pl_superliga.matches_raw (season, division);

COMMENT ON TABLE ingest_pl_superliga.matches_raw IS
    'Parsed canonical JSONB payloads from pzts.pl/rozgrywki-ligowe/mecz/?id=MATCH_ID (tie metadata and rubbers).';

CREATE TABLE IF NOT EXISTS ingest_pl_superliga.teams_raw (
    team_id bigint NOT NULL,
    league_id bigint NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT teams_raw_pkey PRIMARY KEY (team_id),
    CONSTRAINT teams_raw_team_id_check CHECK (team_id > 0),
    CONSTRAINT teams_raw_league_id_check CHECK (league_id > 0),
    CONSTRAINT teams_raw_start_year_check CHECK (
        season_start_year BETWEEN 2013 AND 2100
    ),
    CONSTRAINT teams_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT teams_raw_division_check CHECK (
        division IN ('men_superliga', 'women_ekstraklasa')
    ),
    CONSTRAINT teams_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT teams_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT teams_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT teams_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS teams_raw_league_idx
    ON ingest_pl_superliga.teams_raw (league_id);

CREATE INDEX IF NOT EXISTS teams_raw_season_division_idx
    ON ingest_pl_superliga.teams_raw (season, division);

COMMENT ON TABLE ingest_pl_superliga.teams_raw IS
    'Parsed canonical JSONB payloads from pzts.pl/rozgrywki-ligowe/druzyna/?id=TEAM_ID (venue, equipment, and roster; no PII).';

CREATE TABLE IF NOT EXISTS ingest_pl_superliga.players_raw (
    player_id bigint NOT NULL,
    league_id bigint NOT NULL,
    season text NOT NULL,
    season_start_year integer NOT NULL,
    division text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT players_raw_pkey PRIMARY KEY (player_id),
    CONSTRAINT players_raw_player_id_check CHECK (player_id > 0),
    CONSTRAINT players_raw_league_id_check CHECK (league_id > 0),
    CONSTRAINT players_raw_start_year_check CHECK (
        season_start_year BETWEEN 2013 AND 2100
    ),
    CONSTRAINT players_raw_season_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT players_raw_division_check CHECK (
        division IN ('men_superliga', 'women_ekstraklasa')
    ),
    CONSTRAINT players_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT players_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT players_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS players_raw_league_idx
    ON ingest_pl_superliga.players_raw (league_id);

CREATE INDEX IF NOT EXISTS players_raw_season_division_idx
    ON ingest_pl_superliga.players_raw (season, division);

COMMENT ON TABLE ingest_pl_superliga.players_raw IS
    'Parsed canonical JSONB payloads from pzts.pl/rozgrywki-ligowe/zawodnik/?id=PLAYER_ID (birth year, country, club; no avatar URLs).';

CREATE OR REPLACE VIEW ingest_pl_superliga.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_pl_superliga.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_pl_superliga.ingest_runs AS s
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

COMMENT ON VIEW ingest_pl_superliga.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Polish Superliga/Ekstraklasa (endpoint, entity_key).';

-- Polish seasons run September to June; July 15 of (season_start_year + 1)
-- acts as the aligned season-end grace cutoff so rolled-over seasons get one
-- guaranteed catch-up fetch for May/June playoffs and then settle permanently.
CREATE OR REPLACE VIEW ingest_pl_superliga.schedules_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
league_windows AS (
    SELECT
        t.league_id,
        t.season_id,
        t.season,
        t.season_start_year,
        t.division,
        t.league_name,
        t.is_current_season,
        MAKE_DATE(t.season_start_year + 1, 7, 15) AS window_end
    FROM ingest_pl_superliga.league_targets AS t
)
SELECT
    lw.league_id,
    lw.season_id,
    lw.season,
    lw.season_start_year,
    lw.division,
    lw.league_name,
    CASE
        WHEN s.league_id IS NULL THEN 'new'::text
        WHEN lw.is_current_season THEN 'current'::text
        WHEN b.today <= lw.window_end THEN 'post_season_window'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    s.fetched_at,
    s.received_count AS previous_received_count
FROM league_windows AS lw
CROSS JOIN bounds AS b
LEFT JOIN ingest_pl_superliga.schedules_raw AS s
    ON s.league_id = lw.league_id
LEFT JOIN ingest_pl_superliga.ingest_run_cooldowns AS c
    ON c.endpoint = 'pl_superliga_schedule'
   AND c.entity_key = lw.league_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    s.league_id IS NULL
    OR lw.is_current_season
    OR b.today <= lw.window_end
    OR (s.fetched_at AT TIME ZONE 'UTC')::date <= lw.window_end
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_pl_superliga.schedules_pending IS
    'Polish top-flight leagues eligible for schedule collection (new, current, post-season window, or stale after season end, excl. cooldowns).';

-- Completed or verified ties from schedules_raw eligible for protocol fetch.
-- Sequential CASE guards keep ::bigint and ::date casts safe even if outer
-- predicates are pushed down or raw JSONB contains malformed values. Recording
-- schedule_is_verified_badge on matches_raw ensures a late green badge triggers
-- exactly one 'newly_verified' refresh even if Weryfikacja stays blank.
CREATE OR REPLACE VIEW ingest_pl_superliga.matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'match_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value ->> 'match_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value ->> 'match_id')) > 18 THEN NULL
            ELSE btrim(m.value ->> 'match_id')::bigint
        END AS match_id,
        s.league_id,
        s.season,
        s.season_start_year,
        s.division,
        s.fetched_at AS schedule_fetched_at,
        COALESCE(m.value -> 'is_completed' = 'true'::jsonb, FALSE) AS is_completed,
        COALESCE(
            m.value -> 'is_verified_badge' = 'true'::jsonb, FALSE
        ) AS is_verified_badge,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'match_date') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(m.value ->> 'match_date')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
                THEN NULL
            WHEN SUBSTRING(btrim(m.value ->> 'match_date') FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    btrim(m.value ->> 'match_date') FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(btrim(m.value ->> 'match_date') FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    btrim(m.value ->> 'match_date') FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        SUBSTRING(
                            btrim(m.value ->> 'match_date') FROM 1 FOR 4
                        )::int % 400 = 0
                        OR (
                            SUBSTRING(
                                btrim(m.value ->> 'match_date') FROM 1 FOR 4
                            )::int % 4 = 0
                            AND SUBSTRING(
                                btrim(m.value ->> 'match_date') FROM 1 FOR 4
                            )::int % 100 <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            ELSE btrim(m.value ->> 'match_date')::date
        END AS match_date
    FROM ingest_pl_superliga.schedules_raw AS s
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(s.payload -> 'matches') = 'array'
                THEN s.payload -> 'matches'
            ELSE '[]'::jsonb
        END
    ) AS m
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.match_id)
        rt.match_id,
        rt.league_id,
        rt.season,
        rt.season_start_year,
        rt.division,
        rt.is_completed,
        rt.is_verified_badge,
        rt.match_date,
        CASE
            WHEN rt.match_date IS NOT NULL THEN rt.match_date + 7
        END AS window_end
    FROM raw_ties AS rt
    WHERE rt.match_id IS NOT NULL
    ORDER BY
        rt.match_id,
        rt.season_start_year DESC,
        rt.schedule_fetched_at DESC,
        rt.league_id DESC,
        rt.is_verified_badge DESC,
        rt.is_completed DESC,
        rt.match_date DESC NULLS LAST
)
SELECT
    dt.match_id,
    dt.league_id,
    dt.season,
    dt.season_start_year,
    dt.division,
    dt.match_date,
    dt.is_verified_badge,
    CASE
        WHEN r.match_id IS NULL THEN 'new'::text
        WHEN dt.is_verified_badge AND NOT r.schedule_is_verified_badge
            THEN 'newly_verified'::text
        WHEN dt.window_end IS NOT NULL AND b.today <= dt.window_end
            THEN 'unverified_grace_window'::text
        ELSE 'stale_unverified'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_ties AS dt
CROSS JOIN bounds AS b
LEFT JOIN ingest_pl_superliga.matches_raw AS r
    ON r.match_id = dt.match_id
LEFT JOIN ingest_pl_superliga.ingest_run_cooldowns AS c
    ON c.endpoint = 'pl_superliga_match'
   AND c.entity_key = dt.match_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (dt.is_completed OR dt.is_verified_badge)
  AND (
      r.match_id IS NULL
      OR (
          r.is_verified IS DISTINCT FROM TRUE
          AND (
              (dt.is_verified_badge AND NOT r.schedule_is_verified_badge)
              OR (
                  dt.window_end IS NOT NULL
                  AND (
                      b.today <= dt.window_end
                      OR (r.fetched_at AT TIME ZONE 'UTC')::date <= dt.window_end
                  )
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_pl_superliga.matches_pending IS
    'Completed or verified Polish ties from schedules_raw needing initial fetch, unverified grace-window refresh, or late-verification catch-up.';

CREATE OR REPLACE VIEW ingest_pl_superliga.teams_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
standing_teams AS (
    SELECT
        CASE
            WHEN jsonb_typeof(st.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(st.value -> 'team_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(st.value ->> 'team_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(st.value ->> 'team_id')) > 18 THEN NULL
            ELSE btrim(st.value ->> 'team_id')::bigint
        END AS team_id,
        s.league_id,
        s.season,
        s.season_start_year,
        s.division,
        s.fetched_at AS schedule_fetched_at
    FROM ingest_pl_superliga.schedules_raw AS s
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(s.payload -> 'standings') = 'array'
                THEN s.payload -> 'standings'
            ELSE '[]'::jsonb
        END
    ) AS st
),
match_teams AS (
    SELECT
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(side.raw_json), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(side.raw_id) !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(side.raw_id)) > 18 THEN NULL
            ELSE btrim(side.raw_id)::bigint
        END AS team_id,
        s.league_id,
        s.season,
        s.season_start_year,
        s.division,
        s.fetched_at AS schedule_fetched_at
    FROM ingest_pl_superliga.schedules_raw AS s
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(s.payload -> 'matches') = 'array'
                THEN s.payload -> 'matches'
            ELSE '[]'::jsonb
        END
    ) AS m
    CROSS JOIN LATERAL (
        VALUES
            (m.value -> 'home_team_id', m.value ->> 'home_team_id'),
            (m.value -> 'away_team_id', m.value ->> 'away_team_id')
    ) AS side (raw_json, raw_id)
),
all_teams AS (
    SELECT
        st.team_id,
        st.league_id,
        st.season,
        st.season_start_year,
        st.division,
        st.schedule_fetched_at
    FROM standing_teams AS st
    WHERE st.team_id IS NOT NULL
    UNION ALL
    SELECT
        mt.team_id,
        mt.league_id,
        mt.season,
        mt.season_start_year,
        mt.division,
        mt.schedule_fetched_at
    FROM match_teams AS mt
    WHERE mt.team_id IS NOT NULL
),
distinct_teams AS (
    SELECT DISTINCT ON (at_row.team_id)
        at_row.team_id,
        at_row.league_id,
        at_row.season,
        at_row.season_start_year,
        at_row.division,
        MAKE_DATE(at_row.season_start_year + 1, 7, 15) AS window_end
    FROM all_teams AS at_row
    ORDER BY
        at_row.team_id,
        at_row.season_start_year DESC,
        at_row.schedule_fetched_at DESC,
        at_row.league_id DESC
)
SELECT
    dt.team_id,
    dt.league_id,
    dt.season,
    dt.season_start_year,
    dt.division,
    CASE
        WHEN r.team_id IS NULL THEN 'new'::text
        WHEN COALESCE(lt.is_current_season, FALSE) THEN 'current_refresh'::text
        WHEN b.today <= dt.window_end THEN 'post_season_refresh'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_teams AS dt
CROSS JOIN bounds AS b
LEFT JOIN ingest_pl_superliga.league_targets AS lt
    ON lt.league_id = dt.league_id
LEFT JOIN ingest_pl_superliga.teams_raw AS r
    ON r.team_id = dt.team_id
LEFT JOIN ingest_pl_superliga.ingest_run_cooldowns AS c
    ON c.endpoint = 'pl_superliga_team'
   AND c.entity_key = dt.team_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.team_id IS NULL
    OR (
        COALESCE(lt.is_current_season, FALSE)
        AND (r.fetched_at AT TIME ZONE 'UTC')::date < b.today
    )
    OR (
        NOT COALESCE(lt.is_current_season, FALSE)
        AND b.today <= dt.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date < b.today
    )
    OR (
        NOT COALESCE(lt.is_current_season, FALSE)
        AND b.today > dt.window_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dt.window_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_pl_superliga.teams_pending IS
    'Distinct Polish club team_ids from schedules_raw needing initial venue/equipment/roster fetch, daily active-season refresh, or post-season catch-up.';

CREATE OR REPLACE VIEW ingest_pl_superliga.players_pending AS
WITH match_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'player_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(p.value ->> 'player_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(p.value ->> 'player_id')) > 18 THEN NULL
            ELSE btrim(p.value ->> 'player_id')::bigint
        END AS player_id,
        m.league_id,
        m.season,
        m.season_start_year,
        m.division,
        m.fetched_at AS source_fetched_at,
        1 AS source_priority
    FROM ingest_pl_superliga.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'rubbers') = 'array'
                THEN m.payload -> 'rubbers'
            ELSE '[]'::jsonb
        END
    ) AS rub
    CROSS JOIN LATERAL (
        VALUES
            (rub.value -> 'home_players'),
            (rub.value -> 'away_players')
    ) AS side_arr (players_json)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(rub.value) = 'object'
             AND jsonb_typeof(side_arr.players_json) = 'array'
                THEN side_arr.players_json
            ELSE '[]'::jsonb
        END
    ) AS p
),
team_roster_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'player_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(p.value ->> 'player_id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(p.value ->> 'player_id')) > 18 THEN NULL
            ELSE btrim(p.value ->> 'player_id')::bigint
        END AS player_id,
        t.league_id,
        t.season,
        t.season_start_year,
        t.division,
        t.fetched_at AS source_fetched_at,
        2 AS source_priority
    FROM ingest_pl_superliga.teams_raw AS t
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(t.payload -> 'roster') = 'array'
                THEN t.payload -> 'roster'
            ELSE '[]'::jsonb
        END
    ) AS p
),
all_players AS (
    SELECT
        mp.player_id,
        mp.league_id,
        mp.season,
        mp.season_start_year,
        mp.division,
        mp.source_fetched_at,
        mp.source_priority
    FROM match_players AS mp
    WHERE mp.player_id IS NOT NULL
    UNION ALL
    SELECT
        tp.player_id,
        tp.league_id,
        tp.season,
        tp.season_start_year,
        tp.division,
        tp.source_fetched_at,
        tp.source_priority
    FROM team_roster_players AS tp
    WHERE tp.player_id IS NOT NULL
),
distinct_players AS (
    SELECT DISTINCT ON (ap.player_id)
        ap.player_id,
        ap.league_id,
        ap.season,
        ap.season_start_year,
        ap.division
    FROM all_players AS ap
    ORDER BY
        ap.player_id,
        ap.season_start_year DESC,
        ap.source_fetched_at DESC,
        ap.league_id DESC,
        ap.source_priority ASC,
        ap.division ASC
)
SELECT
    dp.player_id,
    dp.league_id,
    dp.season,
    dp.season_start_year,
    dp.division,
    'new'::text AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_players AS dp
LEFT JOIN ingest_pl_superliga.players_raw AS r
    ON r.player_id = dp.player_id
LEFT JOIN ingest_pl_superliga.ingest_run_cooldowns AS c
    ON c.endpoint = 'pl_superliga_player'
   AND c.entity_key = dp.player_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE r.player_id IS NULL
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_pl_superliga.players_pending IS
    'Distinct per-season Polish player_ids from matches_raw and teams_raw not yet landed in players_raw or in cooldown.';
