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

-- Master UK British League Premier match dimension covering all unpacked
-- rubbers (singles and doubles, INCLUDING cross-gender Senior Premier rubbers
-- and team-forfeit rubbers without player UUIDs). Unified marts.dim_matches
-- excludes cross-gender rubbers so Men's and Women's pools stay single-gender.
select
    {{ surrogate_key("'uk'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'uk'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    r.upstream_set_id::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    r.gender_category,
    case r.competition_group
        when 'women_premier' then 'Women''s Team'::text
        else 'Men''s Team'::text
    end as sub_event_type,
    case r.competition_group
        when 'women_premier' then 'British League Premier (Women)'::text
        else 'British League Premier (Men)'::text
    end as sub_event_name,
    case
        when
            t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        else coalesce(t.division_name, ev.event_name)
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.raw_round_token,
    r.round_code,
    r.round_name,
    r.round_stage,
    r.round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    t.match_start_utc as start_date_utc,
    t.match_datetime_local as start_date_local,
    t.venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    'OFFICIAL'::text as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary,
    r.is_cross_gender,
    r.competition_group,
    r.division_id,
    r.division_stage,
    r.season,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    t.home_team_id,
    t.home_team_name,
    t.away_team_id,
    t.away_team_name,
    t.home_score as home_team_score,
    t.away_score as away_team_score,
    t.is_tie_forfeit
from {{ ref('stg_uk__rubbers') }} as r
inner join {{ ref('stg_uk__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('uk__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
