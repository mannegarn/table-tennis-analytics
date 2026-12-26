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

-- Master results.ittf.com match dimension covering all staged senior
-- able-bodied matches and active team-tie rubbers (singles, doubles, and
-- mixed doubles; Finished, Live, and Scheduled).
select
    {{ surrogate_key("'results_ittf'", ['r.source_event_id', 'r.rubber_id']) }}
        as match_sk,
    ev.event_sk,
    'results_ittf'::text as source_system,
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
        when r.is_team_rubber and r.gender_category = 'women' then 'Women''s Team'::text
        when r.is_team_rubber and r.gender_category = 'mixed' then 'Mixed Team'::text
        when r.discipline = 'singles' and r.gender_category = 'men'
            then 'Men''s Singles'::text
        when r.discipline = 'singles' and r.gender_category = 'women'
            then 'Women''s Singles'::text
        when r.discipline = 'doubles' and r.gender_category = 'men'
            then 'Men''s Doubles'::text
        when r.discipline = 'doubles' and r.gender_category = 'women'
            then 'Women''s Doubles'::text
        when r.discipline = 'mixed_doubles' then 'Mixed Doubles'::text
        else 'Mixed Singles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    case
        when
            r.is_team_rubber
            and r.home_team_name is not null
            and r.away_team_name is not null
            then r.home_team_name || ' vs ' || r.away_team_name
        else coalesce(r.rubber_desc, r.round_name)
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.raw_round_token,
    coalesce(r.round_code, 'UNKNOWN'::text) as round_code,
    coalesce(r.round_name, r.raw_round_token, 'Unknown'::text) as round_name,
    coalesce(r.round_stage, 'knockout'::text) as round_stage,
    coalesce(r.round_order, 120::smallint) as round_order,
    r.group_number,
    r.match_number_in_round,
    r.start_date_utc,
    r.start_date_local,
    r.venue_name,
    r.table_name,
    r.table_number,
    r.duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        when r.game_state = 'Live' then 'LIVE'::text
        else 'SCHEDULED'::text
    end as result_status,
    (r.game_state = 'Live') as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.competition_family,
    r.season,
    r.match_format,
    r.best_of,
    r.is_cross_gender,
    r.match_date_local,
    r.home_team_code,
    r.away_team_code,
    r.home_team_name,
    r.away_team_name
from {{ ref('stg_results_ittf__rubbers') }} as r
inner join {{ ref('results_ittf__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
