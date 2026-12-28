-- 057: Keep both alias and canonical ITTF IDs queued for WTT and ITTF profile
-- scraping (extends ADR 0004, ADR 0005, ADR 0020).
--
-- When two ITTF IDs belong to the same person in corrections.wtt_player_alias,
-- each ID can hold different profile fields on the WTT/ITTF APIs (for example
-- one ID has a photo and the other has hand/grip/style). Unioning both IDs into
-- the pending views ensures collectors fetch and refresh both profiles.

CREATE OR REPLACE VIEW ingest_wtt.player_details_pending AS
WITH seen_players AS (
    SELECT DISTINCT p.player_id
    FROM ingest_wtt.match_details_players_unpacked AS p
    UNION
    SELECT DISTINCT
        CASE
            WHEN pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
                THEN pi.target_ittf_id::bigint
        END AS player_id
    FROM corrections.player_identity AS pi
    WHERE
        pi.status = 'active'
        AND pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
    UNION
    SELECT DISTINCT wa.alias_ittf_id AS player_id
    FROM corrections.wtt_player_alias AS wa
    WHERE wa.status = 'active'
    UNION
    SELECT DISTINCT wa.canonical_ittf_id AS player_id
    FROM corrections.wtt_player_alias AS wa
    WHERE wa.status = 'active'
)

SELECT
    sp.player_id,
    CASE
        WHEN r.player_id IS NULL THEN 'new'
        ELSE 'stale'
    END::text AS reason,
    r.fetched_at
FROM seen_players AS sp
LEFT JOIN ingest_wtt.player_details_raw AS r
    ON r.player_id = sp.player_id
LEFT JOIN ingest_wtt.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'wtt_player_details'
        AND c.entity_key = sp.player_id::text
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    (
        r.player_id IS NULL
        OR r.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
    )
    AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_wtt.player_details_pending IS
    'Players seen in match_details_players_unpacked, referenced by active '
    'numeric corrections.player_identity.target_ittf_id, or referenced by '
    'active corrections.wtt_player_alias (both alias and canonical IDs) that '
    'are unseen (new) or older than 90 days (stale), excluding cooldowns '
    '(ADR 0004, ADR 0005).';

CREATE OR REPLACE VIEW ingest_ittf.ittf_player_profiles_pending AS
WITH seen_players AS (
    SELECT DISTINCT p.player_id
    FROM ingest_wtt.match_details_players_unpacked AS p
    UNION
    SELECT DISTINCT
        CASE
            WHEN pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
                THEN pi.target_ittf_id::bigint
        END AS player_id
    FROM corrections.player_identity AS pi
    WHERE
        pi.status = 'active'
        AND pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
    UNION
    SELECT DISTINCT wa.alias_ittf_id AS player_id
    FROM corrections.wtt_player_alias AS wa
    WHERE wa.status = 'active'
    UNION
    SELECT DISTINCT wa.canonical_ittf_id AS player_id
    FROM corrections.wtt_player_alias AS wa
    WHERE wa.status = 'active'
)

SELECT
    sp.player_id,
    'new'::text AS reason,
    r.fetched_at
FROM seen_players AS sp
LEFT JOIN ingest_ittf.ittf_player_profiles AS r
    ON r.player_id = sp.player_id
WHERE r.player_id IS NULL;

COMMENT ON VIEW ingest_ittf.ittf_player_profiles_pending IS
    'Distinct players seen in match_details_players_unpacked, active numeric '
    'corrections.player_identity.target_ittf_id, or active '
    'corrections.wtt_player_alias (both alias and canonical IDs) with no row '
    'yet in ittf_player_profiles.';
