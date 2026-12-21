-- 033: WTT full player directory landing table and weekly pending view.
--
-- One row per ITTF/WTT player_id from paged /Players/GetPlayers responses,
-- kept separate from ingest_wtt.player_details_raw so the 90-day per-player
-- refresh queue stays scoped to players seen in matches or manual overrides.
-- Eligibility follows ADR 0005: derived in ingest_wtt.player_directory_pending
-- (due when empty, incomplete, or not yet synced since Monday 00:00 UTC).

CREATE TABLE IF NOT EXISTS ingest_wtt.player_directory_raw (
    player_id bigint PRIMARY KEY,
    payload jsonb NOT NULL,
    page_number integer NOT NULL,
    http_status integer NOT NULL,
    payload_sha256 text NOT NULL,
    source text NOT NULL DEFAULT 'wtt_player_directory',
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT player_directory_raw_player_id_check
        CHECK (player_id > 0),
    CONSTRAINT player_directory_raw_page_number_check
        CHECK (page_number > 0),
    CONSTRAINT player_directory_raw_status_check
        CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT player_directory_raw_sha256_check
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE ingest_wtt.player_directory_raw IS
    'Full WTT TTU Connect GetPlayers directory (one row per ITTF player_id), refreshed weekly.';
COMMENT ON COLUMN ingest_wtt.player_directory_raw.payload IS
    'Single player object from GetPlayers Result array, stored as JSONB.';
COMMENT ON COLUMN ingest_wtt.player_directory_raw.page_number IS
    '1-based GetPlayers page number that returned this player row.';
COMMENT ON COLUMN ingest_wtt.player_directory_raw.payload_sha256 IS
    'SHA-256 of the page response bytes that delivered this player row.';

CREATE OR REPLACE VIEW ingest_wtt.player_directory_pending AS
WITH stats AS (
    SELECT
        COUNT(*)::bigint AS existing_players,
        MAX(fetched_at) AS last_fetched_at
    FROM ingest_wtt.player_directory_raw
),
last_full AS (
    SELECT MAX(finished_at) AS last_full_sync_at
    FROM ingest_wtt.ingest_runs
    WHERE
        endpoint = 'wtt_player_directory'
        AND entity_key = 'full_sync'
        AND status = 'succeeded'
),
cooldown AS (
    SELECT retry_after
    FROM ingest_wtt.ingest_run_cooldowns
    WHERE
        endpoint = 'wtt_player_directory'
        AND entity_key = 'full_sync'
        AND retry_after > CURRENT_TIMESTAMP
)

SELECT
    'full_sync'::text AS entity_key,
    CASE
        WHEN s.existing_players = 0 THEN 'new'
        WHEN lf.last_full_sync_at IS NULL THEN 'incomplete'
        ELSE 'weekly'
    END::text AS reason,
    s.existing_players,
    lf.last_full_sync_at,
    s.last_fetched_at
FROM stats AS s
CROSS JOIN last_full AS lf
LEFT JOIN cooldown AS c
    ON TRUE
WHERE
    c.retry_after IS NULL
    AND (
        s.existing_players = 0
        OR lf.last_full_sync_at IS NULL
        OR lf.last_full_sync_at < date_trunc(
            'week', CURRENT_TIMESTAMP AT TIME ZONE 'UTC'
        ) AT TIME ZONE 'UTC'
    );

COMMENT ON VIEW ingest_wtt.player_directory_pending IS
    'Returns one row when the full WTT player directory needs a sync (empty, incomplete, '
    'or older than Monday 00:00 UTC of the current week), excluding cooldowns (ADR 0005).';
