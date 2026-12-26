-- Re-queue truncated FNTR player meetings payloads where Laravel's default
-- limit=10 returned fewer events in payload->'data' than payload->>'count'.

CREATE OR REPLACE VIEW ingest_russia.fntr_player_meetings_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
group_participants AS (
    SELECT
        pr.championship_id,
        pr.discipline_id,
        dt.discipline_kind,
        EXTRACT(
            YEAR FROM COALESCE(et.start_date, et.finish_date, et.arrival_date)
        )::integer AS event_year,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date,
        pr.payload
    FROM ingest_russia.fntr_participants_raw AS pr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = pr.championship_id
       AND dt.discipline_id = pr.discipline_id
       AND dt.is_active
       AND dt.has_group_stage
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = pr.championship_id
       AND et.is_active
    WHERE COALESCE(et.start_date, et.finish_date, et.arrival_date) IS NOT NULL
),
extracted_players AS (
    SELECT
        gp.championship_id,
        gp.event_year,
        gp.effective_end_date,
        CASE
            WHEN jsonb_typeof(elem.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(elem.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(elem.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(elem.value ->> 'id')::integer
        END AS player_id
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    WHERE gp.discipline_kind IN ('mens_singles', 'womens_singles')

    UNION ALL

    SELECT
        gp.championship_id,
        gp.event_year,
        gp.effective_end_date,
        CASE
            WHEN jsonb_typeof(comp.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(comp.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(comp.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(comp.value ->> 'id')::integer
        END AS player_id
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'competitors') = 'array'
                THEN elem.value -> 'competitors'
            ELSE '[]'::jsonb
        END
    ) AS comp (value)
    WHERE gp.discipline_kind IN ('mens_team', 'womens_team')
),
player_years AS (
    SELECT
        ep.player_id,
        ep.event_year AS year,
        MAX(ep.effective_end_date) AS max_effective_end_date,
        COUNT(DISTINCT ep.championship_id)::integer AS group_event_count
    FROM extracted_players AS ep
    WHERE ep.player_id IS NOT NULL
      AND ep.event_year BETWEEN 2018 AND 2100
    GROUP BY ep.player_id, ep.event_year
),
existing_meetings AS (
    SELECT
        mr.player_id,
        mr.year,
        mr.received_count,
        mr.fetched_at,
        CASE
            WHEN jsonb_typeof(mr.payload -> 'data') IS DISTINCT FROM 'array' THEN FALSE
            WHEN COALESCE(jsonb_typeof(mr.payload -> 'count'), '') NOT IN ('number', 'string')
                THEN FALSE
            WHEN btrim(mr.payload ->> 'count') !~ '^[0-9]{1,5}$' THEN FALSE
            ELSE btrim(mr.payload ->> 'count')::integer > jsonb_array_length(mr.payload -> 'data')
        END AS is_truncated
    FROM ingest_russia.fntr_player_meetings_raw AS mr
)
SELECT
    py.player_id,
    py.year,
    py.max_effective_end_date,
    py.group_event_count,
    CASE
        WHEN r.player_id IS NULL THEN 'new'::text
        WHEN r.is_truncated THEN 'truncated_retry'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= py.max_effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM player_years AS py
CROSS JOIN bounds AS b
LEFT JOIN existing_meetings AS r
    ON r.player_id = py.player_id
   AND r.year = py.year
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_player_meetings'
   AND c.entity_key = py.player_id::text || ':' || py.year::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.player_id IS NULL
    OR r.is_truncated
    OR (
        py.max_effective_end_date IS NOT NULL
        AND (
            (
                b.today <= py.max_effective_end_date + 7
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
            )
            OR (
                b.today > py.max_effective_end_date + 7
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= py.max_effective_end_date + 7
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_player_meetings_pending IS
    'Global (player_id, year) pairs for active FNTR group-stage disciplines needing initial fetch, truncated-page retry, or same-year refresh.';
