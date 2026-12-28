{{ config(
    alias='dim_matches',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk)",
        "create index on {{ this }} (event_sk)",
        "create unique index on {{ this }} (source_system, source_event_id, document_code)",
        "analyze {{ this }}",
    ],
) }}

-- Master All-Japan senior singles match dimension covering all staged
-- senior MS and WS matches (including the 3 Jan 2022 cascade byes as catalog
-- rows with is_bye = true; cascade byes are excluded from
-- jtta__fct_senior_singles_matches).
select
    {{ surrogate_key("'jtta'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'jtta'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    null::text as parent_document_code,
    null::smallint as rubber_number,
    r.match_number::bigint as source_match_id,
    r.discipline,
    false as is_team_rubber,
    r.gender_category,
    case r.gender_category
        when 'men' then 'Men''s Singles'::text
        when 'women' then 'Women''s Singles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    r.round_label_ja as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.round_label_ja as raw_round_token,
    r.round_code,
    coalesce(r.round_name, r.round_code) as round_name,
    r.round_stage,
    r.round_order,
    null::smallint as group_number,
    nullif(
        substring(r.match_code from '^[MW]S[12][1-9]([0-9]+)$'),
        ''
    )::integer as match_number_in_round,
    r.match_start_utc as start_date_utc,
    r.match_datetime_local as start_date_local,
    null::text as venue_name,
    case
        when r.table_number is not null then 'Table ' || r.table_number::text
    end as table_name,
    r.table_number::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    'OFFICIAL'::text as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary,
    r.fiscal_year,
    r.event_year,
    r.match_code,
    r.round_label_ja,
    r.match_format,
    r.best_of,
    r.decider_game_rule,
    r.is_bye,
    r.is_walkover,
    r.is_double_walkover,
    r.match_date_local,
    r.has_timetable_slot,
    r.timetable_slot_source,
    {{ is_excluded_mart_round_stage('jtta', 'r.round_stage') }} as is_mart_excluded
from {{ ref('stg_jtta__rubbers') }} as r
inner join {{ ref('jtta__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
