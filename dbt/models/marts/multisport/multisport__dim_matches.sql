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

-- Master Multi-Sport Games and European majors match dimension covering all
-- staged senior singles matches and team rubbers (both singles and team
-- doubles).
select
    {{ surrogate_key("'multisport'", ['r.source_event_id', 'r.rubber_id']) }}
        as match_sk,
    ev.event_sk,
    'multisport'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    case when r.is_team_rubber then r.tie_id end as parent_document_code,
    case when r.is_team_rubber then r.rubber_number end as rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    r.is_team_rubber,
    r.gender_category,
    case
        when r.is_team_rubber and r.gender_category = 'men' then 'Men''s Team'::text
        when r.is_team_rubber and r.gender_category = 'women'
            then 'Women''s Team'::text
        when r.discipline = 'singles' and r.gender_category = 'men'
            then 'Men''s Singles'::text
        when r.discipline = 'singles' and r.gender_category = 'women'
            then 'Women''s Singles'::text
        when r.discipline = 'doubles' and r.gender_category = 'men'
            then 'Men''s Doubles'::text
        when r.discipline = 'doubles' and r.gender_category = 'women'
            then 'Women''s Doubles'::text
        else 'Mixed Doubles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    coalesce(r.group_label, r.round_label_raw) as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.round_label_raw as raw_round_token,
    r.round_code,
    case r.round_code
        when 'QUAL' then 'Preliminary Round'::text
        when 'GROUP' then coalesce(r.group_label, 'Group Stage'::text)
        when 'R128' then 'Round of 128'::text
        when 'R64' then 'Round of 64'::text
        when 'R32' then 'Round of 32'::text
        when 'R16' then 'Round of 16'::text
        when 'QF' then 'Quarterfinal'::text
        when 'SF' then 'Semifinal'::text
        when 'BRONZE' then 'Bronze Medal Match'::text
        when 'F' then 'Final'::text
        else coalesce(r.round_label_raw, r.round_code)
    end as round_name,
    r.round_stage,
    r.round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    r.start_date_utc,
    r.start_date_local,
    null::text as venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    'OFFICIAL'::text as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary,
    r.page_key,
    r.lang,
    r.data_tier,
    r.season,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    r.match_date_local
from {{ ref('stg_multisport__rubbers') }} as r
inner join {{ ref('multisport__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
