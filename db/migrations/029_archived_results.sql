-- 029: WTT archived results fetch tracking, partial 404 index, and pending view.
--
-- Supports collecting /websitearchivedresults/{event_id}/officialresult/officialresult.json
-- to recover 404/{} rows in ingest_wtt.match_details_raw (ADR 0005).

CREATE INDEX IF NOT EXISTS match_details_raw_event_404_idx
    ON ingest_wtt.match_details_raw (event_id)
    WHERE http_status = 404;

CREATE TABLE IF NOT EXISTS ingest_wtt.archived_results_fetches (
    event_id bigint NOT NULL,
    http_status integer NOT NULL,
    rows_total integer NOT NULL,
    match_cards_found integer NOT NULL,
    match_cards_landed integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT archived_results_fetches_pkey
        PRIMARY KEY (event_id),
    CONSTRAINT archived_results_fetches_event_id_check
        CHECK (event_id > 0),
    CONSTRAINT archived_results_fetches_status_check
        CHECK (http_status BETWEEN 100 AND 599),
    CONSTRAINT archived_results_fetches_rows_total_check
        CHECK (rows_total >= 0),
    CONSTRAINT archived_results_fetches_cards_found_check
        CHECK (match_cards_found >= 0 AND match_cards_found <= rows_total),
    CONSTRAINT archived_results_fetches_cards_landed_check
        CHECK (match_cards_landed >= 0 AND match_cards_landed <= match_cards_found),
    CONSTRAINT archived_results_fetches_sha256_check
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE ingest_wtt.archived_results_fetches IS
    'Fetch facts per event_id for WTT websitearchivedresults officialresult.json.';
COMMENT ON COLUMN ingest_wtt.archived_results_fetches.payload_sha256 IS
    'SHA-256 of the archived officialresult.json response bytes.';

CREATE OR REPLACE VIEW ingest_wtt.archived_results_pending AS
WITH missing_by_event AS (
    SELECT
        d.event_id,
        COUNT(*)::int AS missing_details_count,
        BOOL_OR(
            d.document_code ~ '^TTE[MWX](SINGLES|TEAM)-'
            AND d.document_code !~ '^TTE[MWX](SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
        ) AS has_senior_missing
    FROM ingest_wtt.match_details_raw AS d
    WHERE d.http_status = 404
    GROUP BY d.event_id
),

bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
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
    END::text AS reason,
    f.fetched_at
FROM missing_by_event AS m
INNER JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id
CROSS JOIN bounds AS b
LEFT JOIN ingest_wtt.archived_results_fetches AS f ON f.event_id = e.event_id
LEFT JOIN ingest_wtt.ingest_run_cooldowns AS c
    ON
        c.endpoint = 'wtt_archived_results'
        AND c.entity_key = e.event_id::text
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
            AND f.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
        )
        OR (
            f.http_status = 200
            AND f.rows_total > 0
            AND f.match_cards_found < f.rows_total
            AND b.today <= e.window_end + 30
            AND f.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
        )
    );

COMMENT ON VIEW ingest_wtt.archived_results_pending IS
    'Finished WTT events with 404 match details eligible for websitearchivedresults '
    'backfill or retry, excluding events in failure cooldown (ADR 0005).';
