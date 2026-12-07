-- 031: WTT polling efficiency, archive NULL/non-OFFICIAL recovery, and bounded
-- post-event retry for unfinished matchcentre rows (ADR 0004, ADR 0005).
--
-- 1. Partial index on non-'OFFICIAL' / 404 / empty match_details_raw rows so
--    archived_results_pending and health checks avoid scanning 200k+ JSONB blobs.
-- 2. archived_results_pending derives missing/recoverable matches from
--    match_entries_unpacked vs match_details_raw (picking up NULL unlanded rows,
--    404/{} rows, and non-'OFFICIAL' wtt_matchcentre rows).
-- 3. match_details_pending stops re-sweeping already-'OFFICIAL' non-TEAM matches
--    during live/stale windows and adds a bounded 14-day post-event 'unfinished'
--    retry (24h cadence) for non-'OFFICIAL' wtt_matchcentre rows.
-- 4. match_commentary_pending skips re-fetches once match_details_raw is
--    'OFFICIAL' and commentary.fetched_at >= details.fetched_at.

CREATE INDEX IF NOT EXISTS match_details_raw_non_official_idx
    ON ingest_wtt.match_details_raw (event_id, document_code)
    WHERE
        http_status = 404
        OR payload = '{}'::JSONB
        OR COALESCE(payload ->> 'resultStatus', '') <> 'OFFICIAL';

CREATE OR REPLACE VIEW ingest_wtt.archived_results_pending AS
WITH missing_matches AS (
    SELECT
        me.event_id,
        me.document_code
    FROM ingest_wtt.match_entries_unpacked AS me
    WHERE NOT EXISTS (
        SELECT 1
        FROM ingest_wtt.match_details_raw AS d
        WHERE
            d.event_id = me.event_id
            AND d.document_code = me.document_code
    )
    UNION ALL
    SELECT
        d.event_id,
        d.document_code
    FROM ingest_wtt.match_details_raw AS d
    INNER JOIN ingest_wtt.match_entries_unpacked AS me
        ON
            me.event_id = d.event_id
            AND me.document_code = d.document_code
    WHERE
        (
            d.http_status = 404
            OR d.payload = '{}'::JSONB
            OR COALESCE(d.payload ->> 'resultStatus', '') <> 'OFFICIAL'
        )
        AND (
            d.http_status = 404
            OR d.payload = '{}'::JSONB
            OR d.source = 'wtt_matchcentre'
        )
),

missing_by_event AS (
    SELECT
        mm.event_id,
        COUNT(*)::INT AS missing_details_count,
        BOOL_OR(
            mm.document_code ~ '^TTE[MWX](SINGLES|TEAM)-'
            AND mm.document_code !~ '^TTE[MWX](SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
        ) AS has_senior_missing
    FROM missing_matches AS mm
    GROUP BY mm.event_id
),

bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::DATE AS today
)

SELECT
    e.event_id,
    e.event_name,
    e.start_date,
    e.end_date,
    m.missing_details_count,
    m.has_senior_missing,
    CASE
        WHEN f.event_id IS NULL THEN 'new'
        WHEN
            f.http_status = 404
            OR (f.http_status = 200 AND f.rows_total = 0)
            THEN 'awaiting_archive'
        ELSE 'partial_refresh'
    END::TEXT AS reason,
    f.fetched_at
FROM missing_by_event AS m
INNER JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id
CROSS JOIN bounds AS b
LEFT JOIN ingest_wtt.archived_results_fetches AS f ON f.event_id = e.event_id
LEFT JOIN ingest_wtt.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'wtt_archived_results'
        AND c.entity_key = e.event_id::TEXT
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    e.window_end < b.today
    AND c.entity_key IS NULL
    AND (
        f.event_id IS NULL
        OR (
            (
                f.http_status = 404
                OR (f.http_status = 200 AND f.rows_total = 0)
            )
            AND b.today <= e.window_end + 60
            AND f.fetched_at < CURRENT_TIMESTAMP - INTERVAL '7 days'
        )
        OR (
            f.http_status = 200
            AND f.rows_total > 0
            AND f.match_cards_found < f.rows_total
            AND b.today <= e.window_end + 30
            AND f.fetched_at < CURRENT_TIMESTAMP - INTERVAL '7 days'
        )
    );

COMMENT ON VIEW ingest_wtt.archived_results_pending IS
    'Finished WTT events with unlanded (NULL), 404/{}, or non-OFFICIAL '
    'wtt_matchcentre details eligible for websitearchivedresults recovery, '
    'excluding events in failure cooldown (ADR 0005).';

CREATE OR REPLACE VIEW ingest_wtt.match_details_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::DATE AS today
)

SELECT
    m.event_id,
    m.document_code,
    e.start_date,
    e.end_date,
    CASE
        WHEN e.window_end >= b.today THEN 'live'
        WHEN r.event_id IS NULL THEN 'new'
        WHEN (r.fetched_at AT TIME ZONE 'UTC')::DATE <= e.window_end THEN 'stale'
        ELSE 'unfinished'
    END::TEXT AS reason,
    r.fetched_at
FROM ingest_wtt.match_entries_unpacked AS m
INNER JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id
CROSS JOIN bounds AS b
LEFT JOIN ingest_wtt.match_details_raw AS r
    ON
        r.event_id = m.event_id
        AND r.document_code = m.document_code
LEFT JOIN ingest_wtt.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'wtt_matchcentre'
        AND c.entity_key = m.event_id::TEXT || ':' || m.document_code
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    e.start_date <= b.today
    AND c.entity_key IS NULL
    AND (
        r.event_id IS NULL
        OR (
            (
                e.window_end >= b.today
                OR (r.fetched_at AT TIME ZONE 'UTC')::DATE <= e.window_end
            )
            AND (
                r.http_status = 404
                OR r.payload = '{}'::JSONB
                OR COALESCE(r.payload ->> 'resultStatus', '') <> 'OFFICIAL'
                OR m.document_code ~ '^TTE[MWX]TEAM-'
            )
        )
        OR (
            e.window_end < b.today
            AND b.today <= e.window_end + 14
            AND r.source = 'wtt_matchcentre'
            AND r.http_status = 200
            AND r.payload <> '{}'::JSONB
            AND COALESCE(r.payload ->> 'resultStatus', '') <> 'OFFICIAL'
            AND r.fetched_at < CURRENT_TIMESTAMP - INTERVAL '24 hours'
        )
    );

COMMENT ON VIEW ingest_wtt.match_details_pending IS
    'Matches worth requesting details for now: unlanded, non-OFFICIAL or TEAM '
    'matches during/before window close, plus a bounded 14-day post-event retry '
    '(24h cadence) for non-OFFICIAL wtt_matchcentre rows, excluding cooldowns '
    '(ADR 0005).';

CREATE OR REPLACE VIEW ingest_wtt.match_commentary_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::DATE AS today
)

SELECT
    m.event_id,
    m.document_code,
    e.start_date,
    e.end_date,
    CASE
        WHEN e.window_end >= b.today THEN 'live'
        WHEN r.event_id IS NULL THEN 'new'
        ELSE 'stale'
    END::TEXT AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_wtt.match_entries_unpacked AS m
INNER JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id
CROSS JOIN bounds AS b
LEFT JOIN ingest_wtt.match_commentary_raw AS r
    ON
        r.event_id = m.event_id
        AND r.document_code = m.document_code
LEFT JOIN ingest_wtt.match_details_raw AS d
    ON
        d.event_id = m.event_id
        AND d.document_code = m.document_code
LEFT JOIN ingest_wtt.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'wtt_match_commentary'
        AND c.entity_key = m.event_id::TEXT || ':' || m.document_code
        AND c.retry_after > CURRENT_TIMESTAMP
WHERE
    e.start_date <= b.today
    AND c.entity_key IS NULL
    AND (
        r.event_id IS NULL
        OR (
            (
                e.window_end >= b.today
                OR (r.fetched_at AT TIME ZONE 'UTC')::DATE <= e.window_end
            )
            AND NOT (
                d.event_id IS NOT NULL
                AND d.http_status = 200
                AND COALESCE(d.payload ->> 'resultStatus', '') = 'OFFICIAL'
                AND r.fetched_at >= d.fetched_at
            )
        )
    );

COMMENT ON VIEW ingest_wtt.match_commentary_pending IS
    'Matches worth requesting commentary for now, skipping re-fetches once '
    'match_details_raw is OFFICIAL and commentary.fetched_at >= details.fetched_at, '
    'excluding matches in failure cooldown (ADR 0005).';
