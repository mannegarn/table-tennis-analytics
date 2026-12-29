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

-- Master USA National Championships and US Open senior singles match dimension
-- covering all staged MS and WS bracket/group slots (retaining knockout byes
-- and RR skipped matches as catalog rows; byes, skipped matches, and unplayed
-- scheduled slots are excluded from usa__fct_senior_singles_matches).
select
    {{ surrogate_key("'usa'", ['r.source_event_id', 'r.rubber_id']) }}
        as match_sk,
    ev.event_sk,
    'usa'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    null::text as parent_document_code,
    null::smallint as rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    false as is_team_rubber,
    r.gender_category,
    case r.gender_category
        when 'men' then 'Men''s Singles'::text
        when 'women' then 'Women''s Singles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    r.round_label_raw as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.round_label_raw as raw_round_token,
    r.round_code,
    coalesce(r.round_name, r.round_code) as round_name,
    r.round_stage,
    r.round_order,
    r.group_number,
    r.match_number_in_round,
    r.start_date_utc,
    r.start_date_local,
    null::text as venue_name,
    case
        when r.table_number is not null then 'Table ' || r.table_number
    end as table_name,
    r.table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        else 'SCHEDULED'::text
    end as result_status,
    false as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.tournament_id,
    r.event_family,
    r.event_year,
    r.match_key,
    r.stage_type,
    r.round_label_raw,
    r.match_format,
    r.best_of,
    r.decider_game_rule,
    r.is_bye,
    r.is_skipped,
    r.is_walkover,
    r.is_double_walkover,
    r.match_date_local,
    {{ is_excluded_mart_round_stage('usa', 'r.round_stage') }}
        as is_mart_excluded
from {{ ref('stg_usa__rubbers') }} as r
inner join {{ ref('usa__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
