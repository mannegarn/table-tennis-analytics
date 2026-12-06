-- TTBL Damen (1. Bundesliga Damen & DTTB-Pokal Damen) raw ingestion schema.
-- Self-bootstrapping under ingest_ttbl_damen (ADR 0012), deriving scrape
-- eligibility from raw table existence + ingest_run_cooldowns (ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_ttbl_damen;

COMMENT ON SCHEMA ingest_ttbl_damen IS
    'Raw payloads, target inventory, run history, and pending views for TTBL Damen ingestion.';

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.ingest_runs (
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
    ON ingest_ttbl_damen.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_ttbl_damen.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_ttbl_damen.ingest_runs IS
    'Append-only TTBL Damen fetch attempt history for audit trails and cooldown backoff.';

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.group_targets (
    season text NOT NULL,
    group_id text NOT NULL,
    season_slug text NOT NULL,
    competition_type text NOT NULL,
    group_slug text NOT NULL,
    group_name text NOT NULL,
    group_type text NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT group_targets_pkey PRIMARY KEY (season, group_id),
    CONSTRAINT group_targets_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT group_targets_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT group_targets_season_slug_check CHECK (btrim(season_slug) <> ''),
    CONSTRAINT group_targets_competition_type_check CHECK (
        competition_type IN ('ligen', 'pokalspiele')
    ),
    CONSTRAINT group_targets_group_slug_check CHECK (btrim(group_slug) <> ''),
    CONSTRAINT group_targets_group_name_check CHECK (btrim(group_name) <> ''),
    CONSTRAINT group_targets_group_type_check CHECK (
        group_type IN ('RegularSeason', 'PlayOff', 'PokalQuali', 'PokalFinalFour')
    ),
    CONSTRAINT group_targets_comp_group_type_check CHECK (
        (
            competition_type = 'ligen'
            AND group_type IN ('RegularSeason', 'PlayOff')
        )
        OR (
            competition_type = 'pokalspiele'
            AND group_type IN ('PokalQuali', 'PokalFinalFour')
        )
    )
);

COMMENT ON TABLE ingest_ttbl_damen.group_targets IS
    'Discovered DTTB Damen league and cup group targets from dttb.click-tt.de.';

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.groups_raw (
    season text NOT NULL,
    group_id text NOT NULL,
    competition_type text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT groups_raw_pkey PRIMARY KEY (season, group_id),
    CONSTRAINT groups_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT groups_raw_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT groups_raw_competition_type_check CHECK (
        competition_type IN ('ligen', 'pokalspiele')
    ),
    CONSTRAINT groups_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT groups_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT groups_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE ingest_ttbl_damen.groups_raw IS
    'Raw mytischtennis.de group schedule payloads per season and group_id.';

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.matches_raw (
    meeting_id text NOT NULL,
    season text NOT NULL,
    group_id text NOT NULL,
    competition_type text NOT NULL,
    meeting_state text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT matches_raw_pkey PRIMARY KEY (meeting_id),
    CONSTRAINT matches_raw_meeting_id_check CHECK (btrim(meeting_id) <> ''),
    CONSTRAINT matches_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT matches_raw_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT matches_raw_competition_type_check CHECK (
        competition_type IN ('ligen', 'pokalspiele')
    ),
    CONSTRAINT matches_raw_meeting_state_check CHECK (btrim(meeting_state) <> ''),
    CONSTRAINT matches_raw_http_status_check CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT matches_raw_sha256_check CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS matches_raw_season_group_idx
    ON ingest_ttbl_damen.matches_raw (season, group_id);

COMMENT ON TABLE ingest_ttbl_damen.matches_raw IS
    'Raw mytischtennis.de spielbericht payloads per finished TTBL Damen tie.';

CREATE OR REPLACE VIEW ingest_ttbl_damen.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_ttbl_damen.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_ttbl_damen.ingest_runs AS s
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

COMMENT ON VIEW ingest_ttbl_damen.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing TTBL Damen (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_ttbl_damen.groups_pending AS
SELECT
    t.season,
    t.group_id,
    t.season_slug,
    t.competition_type,
    t.group_slug,
    t.group_name,
    t.group_type,
    CASE
        WHEN t.is_current_season THEN 'current'::text
        ELSE 'new'::text
    END AS reason,
    g.fetched_at
FROM ingest_ttbl_damen.group_targets AS t
LEFT JOIN ingest_ttbl_damen.groups_raw AS g
    ON g.season = t.season
   AND g.group_id = t.group_id
LEFT JOIN ingest_ttbl_damen.ingest_run_cooldowns AS c
    ON c.endpoint = 'ttbl_damen_group'
   AND c.entity_key = t.season || ':' || t.group_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (t.is_current_season OR g.season IS NULL)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl_damen.groups_pending IS
    'TTBL Damen groups eligible for schedule collection (current season or new, excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_ttbl_damen.matches_pending AS
WITH finished_matches AS (
    SELECT DISTINCT ON (btrim(m.value ->> 'meeting_id'))
        btrim(m.value ->> 'meeting_id') AS meeting_id,
        g.season,
        g.group_id,
        t.season_slug,
        g.competition_type,
        t.group_slug,
        t.group_type,
        COALESCE(
            NULLIF(
                btrim(
                    CASE
                        WHEN jsonb_typeof(m.value -> 'state') = 'string'
                            THEN m.value ->> 'state'
                    END
                ),
                ''
            ),
            CASE
                WHEN m.value -> 'is_meeting_complete' = 'true'::jsonb
                    THEN 'done'
            END
        ) AS meeting_state
    FROM ingest_ttbl_damen.groups_raw AS g
    INNER JOIN ingest_ttbl_damen.group_targets AS t
        ON t.season = g.season
       AND t.group_id = g.group_id
       AND t.competition_type = g.competition_type
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(g.payload -> 'data' -> 'meetings') = 'array'
                THEN g.payload -> 'data' -> 'meetings'
            ELSE '[]'::jsonb
        END
    ) AS bucket
    CROSS JOIN LATERAL jsonb_each(
        CASE
            WHEN jsonb_typeof(bucket.value) = 'object'
                THEN bucket.value
            ELSE '{}'::jsonb
        END
    ) AS entry
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(entry.value) = 'array'
                THEN entry.value
            ELSE '[]'::jsonb
        END
    ) AS m
    WHERE jsonb_typeof(m.value) = 'object'
      AND jsonb_typeof(m.value -> 'meeting_id') IN ('string', 'number')
      AND NULLIF(btrim(m.value ->> 'meeting_id'), '') IS NOT NULL
      AND (
          lower(
              btrim(
                  COALESCE(
                      CASE
                          WHEN jsonb_typeof(m.value -> 'state') = 'string'
                              THEN m.value ->> 'state'
                      END,
                      ''
                  )
              )
          ) = 'done'
          OR m.value -> 'is_meeting_complete' = 'true'::jsonb
      )
    ORDER BY
        btrim(m.value ->> 'meeting_id'),
        g.fetched_at DESC,
        g.season DESC,
        g.group_id DESC
)
SELECT
    fm.meeting_id,
    fm.season,
    fm.group_id,
    fm.season_slug,
    fm.competition_type,
    fm.group_slug,
    fm.group_type,
    fm.meeting_state,
    'new'::text AS reason
FROM finished_matches AS fm
LEFT JOIN ingest_ttbl_damen.matches_raw AS r
    ON r.meeting_id = fm.meeting_id
LEFT JOIN ingest_ttbl_damen.ingest_run_cooldowns AS c
    ON c.endpoint = 'ttbl_damen_match'
   AND c.entity_key = fm.meeting_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE r.meeting_id IS NULL
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl_damen.matches_pending IS
    'Finished TTBL Damen ties extracted from groups_raw not yet landed or in cooldown.';
