-- DTTB click-TT (mytischtennis.de) fallback for TTBL ties that ttbl.de serves
-- as finished but empty stubs (games = []), such as the 2023-2024 play-offs.
-- The official click-TT match report is landed next to the stub, never over it,
-- so ingest_ttbl.matches_raw stays the untouched newest ttbl.de download.
-- The pending view reads only ingest_ttbl raw tables + cooldowns (ADR 0004,
-- ADR 0005).

CREATE TABLE IF NOT EXISTS ingest_ttbl.clicktt_matches_raw (
    meeting_id text NOT NULL,
    ttbl_match_id text NOT NULL,
    competition text NOT NULL,
    season text NOT NULL,
    gameday_index integer NOT NULL,
    group_id text NOT NULL,
    group_path text NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL DEFAULT 0,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT clicktt_matches_raw_pkey PRIMARY KEY (meeting_id),
    CONSTRAINT clicktt_matches_raw_ttbl_match_id_key UNIQUE (ttbl_match_id),
    CONSTRAINT clicktt_matches_raw_meeting_id_check CHECK (btrim(meeting_id) <> ''),
    CONSTRAINT clicktt_matches_raw_ttbl_match_id_check CHECK (
        btrim(ttbl_match_id) <> ''
    ),
    CONSTRAINT clicktt_matches_raw_competition_check CHECK (
        competition IN ('bundesliga', 'pokal')
    ),
    CONSTRAINT clicktt_matches_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT clicktt_matches_raw_index_check CHECK (gameday_index >= 1),
    CONSTRAINT clicktt_matches_raw_group_id_check CHECK (btrim(group_id) <> ''),
    CONSTRAINT clicktt_matches_raw_group_path_check CHECK (btrim(group_path) <> ''),
    CONSTRAINT clicktt_matches_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT clicktt_matches_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT clicktt_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS clicktt_matches_raw_season_idx
    ON ingest_ttbl.clicktt_matches_raw (competition, season, gameday_index);

COMMENT ON TABLE ingest_ttbl.clicktt_matches_raw IS
    'Raw DTTB click-TT (mytischtennis.de) match reports for finished TTBL ties '
    'whose ttbl.de payload has no rubbers, keyed by click-TT meeting_id and '
    'linked 1:1 to ingest_ttbl.matches_raw via ttbl_match_id.';

CREATE OR REPLACE VIEW ingest_ttbl.clicktt_matches_pending AS
SELECT
    m.match_id,
    m.competition,
    m.season,
    m.gameday_index,
    m.payload -> 'homeTeam' ->> 'name' AS home_team_name,
    m.payload -> 'awayTeam' ->> 'name' AS away_team_name,
    CASE
        WHEN (m.payload ->> 'timeStamp') ~ '^-?[0-9]+$'
            THEN (m.payload ->> 'timeStamp')::bigint
    END AS start_unix_seconds,
    'missing_rubbers'::text AS reason
FROM ingest_ttbl.matches_raw AS m
LEFT JOIN ingest_ttbl.clicktt_matches_raw AS cm
    ON cm.ttbl_match_id = m.match_id
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'ttbl_clicktt_match'
        AND c.entity_key = m.match_id
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    m.match_state = 'Finished'
    AND m.received_count = 0
    AND cm.ttbl_match_id IS NULL
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.clicktt_matches_pending IS
    'Finished TTBL ties landed with zero rubbers that have no click-TT fallback '
    'report yet and are not in cooldown.';
