-- TTBL player season-profile raw table and pending view.
-- Extracts every distinct league_player_id seen in ingest_ttbl.matches_raw
-- (singles, doubles, and tie lineups/substitutes) without modifying 022.

CREATE TABLE IF NOT EXISTS ingest_ttbl.players_raw (
    league_player_id text NOT NULL,
    season text NOT NULL,
    payload jsonb NOT NULL,
    build_id text NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT players_raw_pkey PRIMARY KEY (league_player_id),
    CONSTRAINT players_raw_league_player_id_check CHECK (
        btrim(league_player_id) <> ''
    ),
    CONSTRAINT players_raw_season_check CHECK (btrim(season) <> ''),
    CONSTRAINT players_raw_build_id_check CHECK (btrim(build_id) <> ''),
    CONSTRAINT players_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT players_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS players_raw_season_idx
    ON ingest_ttbl.players_raw (season);

COMMENT ON TABLE ingest_ttbl.players_raw IS
    'Raw Next.js _next/data player profile JSON payloads per TTBL league_player_id.';

CREATE OR REPLACE VIEW ingest_ttbl.players_pending AS
WITH game_players AS (
    SELECT
        p.value ->> 'id' AS league_player_id,
        m.season
    FROM ingest_ttbl.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'games') = 'array'
                THEN m.payload -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g
    CROSS JOIN LATERAL (
        VALUES
            (g.value -> 'homePlayer'),
            (g.value -> 'awayPlayer'),
            (g.value -> 'homeDouble' -> 'leaguePlayerOne'),
            (g.value -> 'homeDouble' -> 'leaguePlayerTwo'),
            (g.value -> 'awayDouble' -> 'leaguePlayerOne'),
            (g.value -> 'awayDouble' -> 'leaguePlayerTwo')
    ) AS p (value)
    WHERE jsonb_typeof(g.value) = 'object'
      AND jsonb_typeof(p.value) = 'object'
      AND p.value ->> 'id' IS NOT NULL
      AND btrim(p.value ->> 'id') <> ''
),
lineup_players AS (
    SELECT
        p.value ->> 'id' AS league_player_id,
        m.season
    FROM ingest_ttbl.matches_raw AS m
    CROSS JOIN LATERAL (
        VALUES
            (m.payload -> 'homePlayerOne'),
            (m.payload -> 'homePlayerTwo'),
            (m.payload -> 'homePlayerThree'),
            (m.payload -> 'homeSubstitutePlayerOne'),
            (m.payload -> 'homeSubstitutePlayerTwo'),
            (m.payload -> 'homeSubstitutePlayerThree'),
            (m.payload -> 'guestPlayerOne'),
            (m.payload -> 'guestPlayerTwo'),
            (m.payload -> 'guestPlayerThree'),
            (m.payload -> 'guestSubstitutePlayerOne'),
            (m.payload -> 'guestSubstitutePlayerTwo'),
            (m.payload -> 'guestSubstitutePlayerThree'),
            (m.payload -> 'homeDouble' -> 'leaguePlayerOne'),
            (m.payload -> 'homeDouble' -> 'leaguePlayerTwo'),
            (m.payload -> 'awayDouble' -> 'leaguePlayerOne'),
            (m.payload -> 'awayDouble' -> 'leaguePlayerTwo')
    ) AS p (value)
    WHERE jsonb_typeof(p.value) = 'object'
      AND p.value ->> 'id' IS NOT NULL
      AND btrim(p.value ->> 'id') <> ''
),
all_players AS (
    SELECT
        gp.league_player_id,
        gp.season
    FROM game_players AS gp
    UNION ALL
    SELECT
        lp.league_player_id,
        lp.season
    FROM lineup_players AS lp
),
distinct_players AS (
    SELECT DISTINCT ON (ap.league_player_id)
        ap.league_player_id,
        ap.season
    FROM all_players AS ap
    ORDER BY
        ap.league_player_id,
        ap.season DESC
)
SELECT
    dp.league_player_id,
    dp.season,
    'new'::text AS reason
FROM distinct_players AS dp
LEFT JOIN ingest_ttbl.players_raw AS r
    ON r.league_player_id = dp.league_player_id
LEFT JOIN ingest_ttbl.ingest_run_cooldowns AS c
    ON c.endpoint = 'ttbl_player'
   AND c.entity_key = dp.league_player_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE r.league_player_id IS NULL
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ttbl.players_pending IS
    'Distinct TTBL league_player_ids from matches_raw not yet landed or in cooldown.';
