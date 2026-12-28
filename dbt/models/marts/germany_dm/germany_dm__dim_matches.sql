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

-- Master German National Championships senior singles match dimension covering
-- all staged MS and WS matches (including any byes or Scheduled rows as catalog
-- rows; only Finished 2-player matches enter
-- germany_dm__fct_senior_singles_matches).
select
    {{ surrogate_key("'germany_dm'", ['r.source_event_id', 'r.rubber_id']) }}
        as match_sk,
    ev.event_sk,
    'germany_dm'::text as source_system,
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
    r.round_label_de as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.round_label_de as raw_round_token,
    r.round_code,
    coalesce(r.round_name, r.round_code) as round_name,
    r.round_stage,
    r.round_order,
    r.group_number,
    r.match_ordinal as match_number_in_round,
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
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        else 'SCHEDULED'::text
    end as result_status,
    false as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.event_year,
    r.match_key,
    r.draw_file,
    r.stage,
    r.group_label,
    r.match_format,
    r.best_of,
    r.decider_game_rule,
    r.is_bye,
    r.is_walkover,
    r.is_double_walkover,
    r.match_date_local,
    r.has_schedule_slot,
    r.schedule_slot_source
from {{ ref('stg_germany_dm__rubbers') }} as r
inner join {{ ref('germany_dm__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
