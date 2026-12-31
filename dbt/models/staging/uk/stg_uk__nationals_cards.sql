{{ config(
    materialized='table',
    pre_hook=[
        "set local jit = off",
        "set local enable_memoize = off",
    ],
    post_hook="analyze {{ this }}",
) }}

-- Single-pass unpacked English Senior National Championships match cards
-- (1 row per (event_id, document_code) in ingest_uk.nationals_match_cards_raw).
-- Unpacks the JSONB payload once via jsonb_to_record so downstream staging
-- models (stg_uk__rubbers, stg_uk__games, stg_uk__players) never re-detoast.
-- Preserves all disciplines (senior singles, U21, Para, doubles) for audit
-- while flagging is_senior_singles so senior able-bodied singles only flow
-- into stg_uk__rubbers, stg_uk__players, and marts_uk.
--
-- Key source quirks handled here:
--   1. Upstream API typo: competitiors / competitiorId / competitiorName /
--      competitiorOrg.
--   2. Leading-zero numeric IDs (e.g. '0200336' on 2024 Ella Pashley) are
--      normalized via ltrim(..., '0') so cross-year and British League
--      tte_membership_no links never split.
--   3. matchDateTime.startDateUTC uses 'MM/DD/YYYY HH24:MI:SS' in UTC (both
--      startDateUTC and startDateLocal carry the UTC value), so local time is
--      derived via AT TIME ZONE 'Europe/London'.
--   4. competitiorOrg holds English county codes (MDX, NTT, LIN), not IOC
--      country codes; preserved as county_code_raw without populating country.
--   5. Always uses resultsGameScores (never comp_1_scores / comp_2_scores).
with unpacked as (
    select
        mc.event_id,
        mc.document_code,
        mc.event_year,
        'nationals-' || mc.event_year::text as source_event_id,
        mc.official_result_id,
        mc.sub_event_type as list_sub_event_type,
        p."subEventName" as sub_event_name_raw,
        p."subEventDescription" as sub_event_description_raw,
        p."venueName" as venue_name_raw,
        p."tableName" as table_name_raw,
        p."tableNumber" as table_number_raw,
        p."matchDateTime" as match_date_time,
        p."matchConfig" as match_config,
        p."resultStatus" as result_status_raw,
        p."overallScores" as overall_scores_raw,
        p."resultsGameScores" as results_game_scores_raw,
        p.competitiors -> 0 as comp_1,
        p.competitiors -> 1 as comp_2,
        mc.fetched_at
    from {{ source('uk', 'nationals_match_cards_raw') }} as mc
    cross join
        lateral jsonb_to_record(mc.payload)
            as p (
                "subEventName" text,
                "subEventDescription" text,
                "venueName" text,
                "tableName" text,
                "tableNumber" text,
                "matchDateTime" jsonb,
                "matchConfig" jsonb,
                "resultStatus" text,
                "overallScores" text,
                "resultsGameScores" text,
                competitiors jsonb
            )
    where
        mc.payload <> '{}'::jsonb
        and jsonb_typeof(mc.payload) = 'object'
),

parsed as (
    select
        u.event_id,
        u.document_code,
        u.event_year,
        u.source_event_id,
        u.official_result_id,
        'tte:' || u.event_id::text || ':' || u.document_code as rubber_id,
        case
            when u.document_code ~ '^TTE[MW]SINGLES' then 'singles'::text
            when u.document_code ~ '^TTEXDOUBLES' then 'mixed_doubles'::text
            when u.document_code ~ '^TTE[MW]DOUBLES' then 'doubles'::text
        end as discipline,
        case substring(u.document_code from 4 for 1)
            when 'M' then 'men'::text
            when 'W' then 'women'::text
            when 'X' then 'mixed'::text
        end as gender_category,
        coalesce(
            'U' || (
                regexp_match(
                    u.document_code,
                    '^TTE[MWX](?:SINGLES|DOUBLES)-+U([0-9]{2})'
                )
            )[1],
            'senior'::text
        ) as age_category,
        case
            when substring(u.document_code from 16 for 7) ~ '^[MWX][SD][0-9]'
                then btrim(substring(u.document_code from 16 for 7), '-')
        end as para_class,
        (u.document_code ~ '^TTE[MW]SINGLES-----------') as is_senior_singles,
        substring(u.document_code from 23 for 4) as round_token_pos23,
        substring(u.document_code from 27 for 4) as match_num_pos27,
        nullif(btrim(u.list_sub_event_type), '') as list_sub_event_type,
        nullif(btrim(u.sub_event_name_raw), '') as sub_event_name,
        nullif(btrim(u.sub_event_description_raw), '') as sub_event_description,
        nullif(btrim(u.venue_name_raw), '') as venue_name,
        nullif(btrim(u.table_name_raw), '') as table_name,
        nullif(btrim(u.table_number_raw), '') as table_number,
        nullif(btrim(u.match_date_time ->> 'duration'), '') as duration,
        {{ parse_wtt_timestamp_utc("nullif(btrim(u.match_date_time ->> 'startDateUTC'), '')") }}
            as start_date_utc,
        {{ jsonb_cast_int('u.match_config', 'bestOfXGames', 'bestOf', sql_type='smallint') }}
            as best_of,
        {{ jsonb_cast_int('u.match_config', 'maxPointsPerGame', sql_type='smallint') }}
            as max_points_per_game,
        {{ jsonb_cast_int('u.match_config', 'advantagePerGame', sql_type='smallint') }}
            as advantage_per_game,
        {{ jsonb_cast_int('u.match_config', 'suddenDeathPoint', sql_type='smallint') }}
            as sudden_death_point,
        nullif(btrim(u.result_status_raw), '') as result_status,
        nullif(btrim(u.overall_scores_raw), '') as overall_scores,
        regexp_match(
            nullif(btrim(u.overall_scores_raw), ''),
            '^([0-9]+)-([0-9]+)(?: ([A-Z]+))?$'
        ) as overall_score_parts,
        nullif(btrim(u.results_game_scores_raw), '') as results_game_scores,
        case
            when
                btrim(coalesce(u.comp_1 ->> 'competitiorId', '')) ~ '^[0-9]+$'
                and nullif(ltrim(btrim(u.comp_1 ->> 'competitiorId'), '0'), '') is not null
                then ltrim(btrim(u.comp_1 ->> 'competitiorId'), '0')
        end as comp_1_tte_id_text,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(u.comp_1 ->> 'competitiorName', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as comp_1_name_raw,
        nullif(btrim(u.comp_1 ->> 'competitiorOrg'), '') as comp_1_county_code,
        {{ jsonb_cast_int('u.comp_1', 'compTimeout', sql_type='integer') }} as comp_1_timeout,
        {{ jsonb_cast_int('u.comp_1', 'compCardY', sql_type='integer') }} as comp_1_card_y,
        {{ jsonb_cast_int('u.comp_1', 'compCardYR1', sql_type='integer') }} as comp_1_card_yr1,
        {{ jsonb_cast_int('u.comp_1', 'compCardYR2', sql_type='integer') }} as comp_1_card_yr2,
        case
            when
                btrim(coalesce(u.comp_2 ->> 'competitiorId', '')) ~ '^[0-9]+$'
                and nullif(ltrim(btrim(u.comp_2 ->> 'competitiorId'), '0'), '') is not null
                then ltrim(btrim(u.comp_2 ->> 'competitiorId'), '0')
        end as comp_2_tte_id_text,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(u.comp_2 ->> 'competitiorName', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as comp_2_name_raw,
        nullif(btrim(u.comp_2 ->> 'competitiorOrg'), '') as comp_2_county_code,
        {{ jsonb_cast_int('u.comp_2', 'compTimeout', sql_type='integer') }} as comp_2_timeout,
        {{ jsonb_cast_int('u.comp_2', 'compCardY', sql_type='integer') }} as comp_2_card_y,
        {{ jsonb_cast_int('u.comp_2', 'compCardYR1', sql_type='integer') }} as comp_2_card_yr1,
        {{ jsonb_cast_int('u.comp_2', 'compCardYR2', sql_type='integer') }} as comp_2_card_yr2,
        u.fetched_at
    from unpacked as u
)

select
    p.event_id,
    p.document_code,
    p.event_year,
    p.source_event_id,
    p.official_result_id,
    p.rubber_id,
    p.discipline,
    p.gender_category,
    p.age_category,
    (p.age_category <> 'senior') as is_youth,
    p.para_class,
    (p.para_class is not null) as is_para,
    p.is_senior_singles,
    case
        when p.round_token_pos23 ~ '^GP[0-9]{2}$' then 'GP##'::text
        when
            p.round_token_pos23 = 'FNL-'
            and p.match_num_pos27 = '0002'
            then 'FNL2'::text
        else p.round_token_pos23
    end as raw_round_token,
    case
        when p.round_token_pos23 ~ '^GP[0-9]{2}$'
            then substring(p.round_token_pos23 from 3 for 2)::smallint
    end as group_number,
    case
        when p.match_num_pos27 ~ '^[0-9]{4}$'
            then p.match_num_pos27::integer
    end as match_number_in_round,
    p.list_sub_event_type,
    p.sub_event_name,
    p.sub_event_description,
    p.venue_name,
    p.table_name,
    p.table_number,
    p.duration,
    p.start_date_utc,
    (p.start_date_utc at time zone 'Europe/London') as start_date_local,
    (p.start_date_utc at time zone 'Europe/London')::date as match_date_local,
    p.best_of,
    p.max_points_per_game,
    p.advantage_per_game,
    p.sudden_death_point,
    p.result_status,
    p.overall_scores,
    p.overall_score_parts[1]::smallint as overall_games_p1,
    p.overall_score_parts[2]::smallint as overall_games_p2,
    p.overall_score_parts[3] as result_suffix,
    p.results_game_scores,
    case
        when p.comp_1_tte_id_text is not null
            then 'tte:' || p.comp_1_tte_id_text
    end as comp_1_player_id,
    case
        when
            p.comp_1_tte_id_text is not null
            and char_length(p.comp_1_tte_id_text) <= 10
            and p.comp_1_tte_id_text::bigint <= 2147483647
            then p.comp_1_tte_id_text::integer
    end as comp_1_tte_membership_no,
    p.comp_1_name_raw,
    case
        when
            p.comp_1_name_raw ~ '^[A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)* .+$'
            and regexp_replace(
                p.comp_1_name_raw,
                '^([A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)*) (.+)$',
                '\2'
            ) ~ '[a-z]'
            then regexp_replace(
                p.comp_1_name_raw,
                '^([A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)*) (.+)$',
                '\2 \1'
            )
        else p.comp_1_name_raw
    end as comp_1_name,
    p.comp_1_county_code,
    p.comp_1_timeout,
    p.comp_1_card_y,
    p.comp_1_card_yr1,
    p.comp_1_card_yr2,
    case
        when p.comp_2_tte_id_text is not null
            then 'tte:' || p.comp_2_tte_id_text
    end as comp_2_player_id,
    case
        when
            p.comp_2_tte_id_text is not null
            and char_length(p.comp_2_tte_id_text) <= 10
            and p.comp_2_tte_id_text::bigint <= 2147483647
            then p.comp_2_tte_id_text::integer
    end as comp_2_tte_membership_no,
    p.comp_2_name_raw,
    case
        when
            p.comp_2_name_raw ~ '^[A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)* .+$'
            and regexp_replace(
                p.comp_2_name_raw,
                '^([A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)*) (.+)$',
                '\2'
            ) ~ '[a-z]'
            then regexp_replace(
                p.comp_2_name_raw,
                '^([A-Z][A-Z''\-]+(?: [A-Z][A-Z''\-]+)*) (.+)$',
                '\2 \1'
            )
        else p.comp_2_name_raw
    end as comp_2_name,
    p.comp_2_county_code,
    p.comp_2_timeout,
    p.comp_2_card_y,
    p.comp_2_card_yr1,
    p.comp_2_card_yr2,
    p.fetched_at
from parsed as p
