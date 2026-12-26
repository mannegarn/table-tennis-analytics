-- Skip whole-team walkover series ('В', 'П', 'wo', 'н/я', 'т.п.') in
-- ingest_russia.fntr_game_pages_pending. On FNTR stage=final whole-team
-- walkovers (e.g. championships 5 and 34), synthetic rubbers either crash
-- /v2/game-page/{id} with HTTP 500 (missing forfeiting players) or return
-- empty side arrays with fake 0-11 sets.

CREATE OR REPLACE VIEW ingest_russia.fntr_game_pages_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
final_rounds AS (
    SELECT
        sr.championship_id,
        sr.discipline_id,
        sr.stage_id,
        dt.discipline_kind,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date,
        rnd.value AS round_obj
    FROM ingest_russia.fntr_schedules_raw AS sr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = sr.championship_id
       AND dt.discipline_id = sr.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = sr.championship_id
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(sr.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'table') = 'object'
             AND jsonb_typeof(elem.value -> 'table' -> 'sections') = 'array'
                THEN elem.value -> 'table' -> 'sections'
            ELSE '[]'::jsonb
        END
    ) AS sec (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sec.value) = 'object'
             AND jsonb_typeof(sec.value -> 'rounds') = 'array'
                THEN sec.value -> 'rounds'
            ELSE '[]'::jsonb
        END
    ) AS rnd (value)
    WHERE sr.stage_type = 'final'
      AND jsonb_typeof(rnd.value) = 'object'
),
extracted_games AS (
    -- Singles knockout matches: skip tour_skipped, missing players, or undecided winner
    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.effective_end_date
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'games') = 'array'
                THEN fr.round_obj -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_singles', 'womens_singles')
      AND jsonb_typeof(g.value) = 'object'
      AND COALESCE(g.value -> 'tour_skipped', 'false'::jsonb) IS DISTINCT FROM 'true'::jsonb
      AND g.value -> 'player_a_id' IS NOT NULL
      AND g.value -> 'player_a_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_a_id', '')) <> ''
      AND g.value -> 'player_b_id' IS NOT NULL
      AND g.value -> 'player_b_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_b_id', '')) <> ''
      AND g.value -> 'winner_id' IS NOT NULL
      AND g.value -> 'winner_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'winner_id', '')) <> ''

    UNION ALL

    -- Team knockout rubbers: skip whole-team walkover series and unplayed 0-0 rubbers
    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.effective_end_date
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'series') = 'array'
                THEN fr.round_obj -> 'series'
            ELSE '[]'::jsonb
        END
    ) AS ser (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(ser.value) = 'object'
             AND COALESCE(ser.value -> 'tour_skipped', 'false'::jsonb)
                 IS DISTINCT FROM 'true'::jsonb
             AND translate(
                     lower(btrim(COALESCE(ser.value ->> 'score_a', ''))),
                     'ВПНЯТ',
                     'впнят'
                 ) NOT IN ('в', 'п', 'wo', 'н/я', 'т.п.')
             AND translate(
                     lower(btrim(COALESCE(ser.value ->> 'score_b', ''))),
                     'ВПНЯТ',
                     'впнят'
                 ) NOT IN ('в', 'п', 'wo', 'н/я', 'т.п.')
             AND jsonb_typeof(ser.value -> 'games') = 'array'
                THEN ser.value -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_team', 'womens_team')
      AND jsonb_typeof(g.value) = 'object'
      AND NOT (
          btrim(COALESCE(g.value ->> 'score_a', '')) IN ('', '0')
          AND btrim(COALESCE(g.value ->> 'score_b', '')) IN ('', '0')
      )
),
distinct_games AS (
    SELECT DISTINCT ON (eg.game_id)
        eg.game_id,
        eg.championship_id,
        eg.discipline_id,
        eg.stage_id,
        eg.discipline_kind,
        eg.effective_end_date
    FROM extracted_games AS eg
    WHERE eg.game_id IS NOT NULL
    ORDER BY
        eg.game_id,
        eg.effective_end_date DESC NULLS LAST,
        eg.championship_id DESC,
        eg.discipline_id DESC,
        eg.stage_id DESC
)
SELECT
    dg.game_id,
    dg.championship_id,
    dg.discipline_id,
    dg.stage_id,
    dg.discipline_kind,
    dg.effective_end_date,
    CASE
        WHEN r.game_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= dg.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_games AS dg
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_game_pages_raw AS r
    ON r.game_id = dg.game_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_game_page'
   AND c.entity_key = dg.game_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.game_id IS NULL
    OR (
        dg.effective_end_date IS NOT NULL
        AND (
            (
                b.today <= dg.effective_end_date + 7
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
            )
            OR (
                b.today > dg.effective_end_date + 7
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dg.effective_end_date + 7
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_game_pages_pending IS
    'Played stage=final FNTR singles matches and non-walkover team rubbers needing /v2/game-page/{id} fetch (never reads stage=group).';
