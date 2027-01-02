-- DTTB click-TT (dttb.click-tt.de) schedule and match-report ingestion tables
-- and pending views under ingest_ttbl_damen. Preserves legacy mytischtennis.de
-- groups_raw, matches_raw, groups_pending, and matches_pending untouched.
-- Pending views read only ingest_ttbl_damen raw tables + cooldowns (ADR 0004,
-- ADR 0005).

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.clicktt_groups_raw (
    season text NOT NULL,
    group_id text NOT NULL,
    competition_type text NOT NULL,
    championship text NOT NULL,
    payload jsonb NOT NULL,
    raw_html text NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT clicktt_groups_raw_pkey PRIMARY KEY (season, group_id),
    CONSTRAINT clicktt_groups_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT clicktt_groups_raw_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT clicktt_groups_raw_competition_type_check CHECK (
        competition_type IN ('ligen', 'pokalspiele')
    ),
    CONSTRAINT clicktt_groups_raw_championship_check CHECK (
        btrim(championship) <> ''
    ),
    CONSTRAINT clicktt_groups_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT clicktt_groups_raw_raw_html_check CHECK (btrim(raw_html) <> ''),
    CONSTRAINT clicktt_groups_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT clicktt_groups_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT clicktt_groups_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_ttbl_damen.clicktt_groups_raw IS
    'Parsed dttb.click-tt.de groupPage?displayTyp=gesamt JSONB payloads and '
    'raw HTML per season and group_id.';

CREATE TABLE IF NOT EXISTS ingest_ttbl_damen.clicktt_matches_raw (
    meeting_id text NOT NULL,
    season text NOT NULL,
    group_id text NOT NULL,
    competition_type text NOT NULL,
    championship text NOT NULL,
    meeting_state text NOT NULL,
    payload jsonb NOT NULL,
    raw_html text NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT clicktt_matches_raw_pkey PRIMARY KEY (meeting_id),
    CONSTRAINT clicktt_matches_raw_meeting_id_check CHECK (
        btrim(meeting_id) <> ''
    ),
    CONSTRAINT clicktt_matches_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT clicktt_matches_raw_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT clicktt_matches_raw_competition_type_check CHECK (
        competition_type IN ('ligen', 'pokalspiele')
    ),
    CONSTRAINT clicktt_matches_raw_championship_check CHECK (
        btrim(championship) <> ''
    ),
    CONSTRAINT clicktt_matches_raw_meeting_state_check CHECK (
        btrim(meeting_state) <> ''
    ),
    CONSTRAINT clicktt_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT clicktt_matches_raw_raw_html_check CHECK (btrim(raw_html) <> ''),
    CONSTRAINT clicktt_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT clicktt_matches_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT clicktt_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS clicktt_matches_raw_season_group_idx
    ON ingest_ttbl_damen.clicktt_matches_raw (season, group_id);

COMMENT ON TABLE ingest_ttbl_damen.clicktt_matches_raw IS
    'Parsed dttb.click-tt.de groupMeetingReport JSONB payloads and raw HTML '
    'per finished TTBL Damen tie.';

CREATE OR REPLACE VIEW ingest_ttbl_damen.clicktt_groups_pending AS
WITH current_start_years AS (
    SELECT
        gt.competition_type,
        MAX(
            CASE
                WHEN gt.season ~ '^[0-9]{4}-[0-9]{4}$'
                    THEN split_part(gt.season, '-', 1)::integer
            END
        ) AS current_start_year
    FROM ingest_ttbl_damen.group_targets AS gt
    WHERE gt.is_current_season
    GROUP BY gt.competition_type
)

SELECT
    t.season,
    t.group_id,
    t.competition_type,
    CASE
        WHEN t.competition_type = 'ligen'
            THEN
                'DTTB '
                || right(split_part(t.season, '-', 1), 2)
                || '/'
                || right(split_part(t.season, '-', 2), 2)
        WHEN t.competition_type = 'pokalspiele'
            THEN
                'DTTB Pokal '
                || right(split_part(t.season, '-', 1), 2)
                || '/'
                || right(split_part(t.season, '-', 2), 2)
    END AS championship,
    t.group_name,
    t.group_type,
    CASE
        WHEN t.is_current_season THEN 'current'::text
        WHEN g.season IS NULL THEN 'new'::text
        ELSE 'bridge_backfill'::text
    END AS reason,
    cg.fetched_at
FROM ingest_ttbl_damen.group_targets AS t
LEFT JOIN current_start_years AS cy
    ON cy.competition_type = t.competition_type
LEFT JOIN ingest_ttbl_damen.groups_raw AS g
    ON
        g.season = t.season
        AND g.group_id = t.group_id
LEFT JOIN ingest_ttbl_damen.clicktt_groups_raw AS cg
    ON
        cg.season = t.season
        AND cg.group_id = t.group_id
LEFT JOIN ingest_ttbl_damen.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'ttbl_damen_clicktt_group'
        AND c.entity_key = t.season || ':' || t.group_id
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    t.season ~ '^[0-9]{4}-[0-9]{4}$'
    AND (
        t.is_current_season
        OR (cg.season IS NULL AND g.season IS NULL)
        OR (
            cg.season IS NULL
            AND cy.current_start_year IS NOT NULL
            AND CASE
                WHEN t.season ~ '^[0-9]{4}-[0-9]{4}$'
                    THEN split_part(t.season, '-', 1)::integer
            END = cy.current_start_year - 1
        )
    )
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl_damen.clicktt_groups_pending IS
    'TTBL Damen groups eligible for dttb.click-tt.de schedule collection '
    '(current season, unlanded new seasons, or one-time prior-season bridge '
    'backfill, excl. cooldowns).';

CREATE OR REPLACE VIEW ingest_ttbl_damen.clicktt_matches_pending AS
WITH finished_matches AS (
    SELECT DISTINCT ON (btrim(m.value ->> 'meeting_id'))
        btrim(m.value ->> 'meeting_id') AS meeting_id,
        cg.season,
        cg.group_id,
        cg.competition_type,
        cg.championship,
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
    FROM ingest_ttbl_damen.clicktt_groups_raw AS cg
    INNER JOIN ingest_ttbl_damen.group_targets AS t
        ON
            t.season = cg.season
            AND t.group_id = cg.group_id
            AND t.competition_type = cg.competition_type
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(cg.payload -> 'meetings') = 'array'
                THEN cg.payload -> 'meetings'
            ELSE '[]'::jsonb
        END
    ) AS m (value)
    WHERE
        jsonb_typeof(m.value) = 'object'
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
        btrim(m.value ->> 'meeting_id') ASC,
        cg.fetched_at DESC,
        cg.season DESC,
        cg.group_id DESC
)

SELECT
    fm.meeting_id,
    fm.season,
    fm.group_id,
    fm.competition_type,
    fm.championship,
    fm.group_type,
    fm.meeting_state,
    CASE
        WHEN mr.meeting_id IS NOT NULL THEN 'overlap'::text
        ELSE 'new'::text
    END AS reason
FROM finished_matches AS fm
LEFT JOIN ingest_ttbl_damen.clicktt_matches_raw AS cm
    ON cm.meeting_id = fm.meeting_id
LEFT JOIN ingest_ttbl_damen.matches_raw AS mr
    ON mr.meeting_id = fm.meeting_id
LEFT JOIN ingest_ttbl_damen.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'ttbl_damen_clicktt_match'
        AND c.entity_key = fm.meeting_id
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    cm.meeting_id IS NULL
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl_damen.clicktt_matches_pending IS
    'Finished TTBL Damen ties from clicktt_groups_raw not yet landed in '
    'clicktt_matches_raw or in cooldown (reason = overlap when already in '
    'legacy matches_raw, else new).';
