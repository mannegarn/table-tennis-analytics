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

-- Master UK match dimension covering British League Premier team rubbers
-- (singles and doubles, INCLUDING cross-gender Senior Premier rubbers and
-- team-forfeit rubbers without player UUIDs) and English Senior National
-- Championships senior singles matches (including excluded 2026 Friday
-- qualifying groups). Unified marts.dim_matches filters out is_cross_gender
-- and is_mart_excluded.
select
    {{ surrogate_key("'uk'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'uk'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    case when r.is_team_rubber then r.parent_tie_id end as parent_document_code,
    case when r.is_team_rubber then r.rubber_number end as rubber_number,
    r.upstream_set_id::bigint as source_match_id,
    r.discipline,
    r.is_team_rubber,
    r.gender_category,
    case
        when r.is_team_rubber and r.competition_group = 'women_premier'
            then 'Women''s Team'::text
        when r.is_team_rubber then 'Men''s Team'::text
        when r.gender_category = 'women' then 'Women''s Singles'::text
        else 'Men''s Singles'::text
    end as sub_event_type,
    case
        when r.is_team_rubber and r.competition_group = 'women_premier'
            then 'British League Premier (Women)'::text
        when r.is_team_rubber then 'British League Premier (Men)'::text
        else ev.event_tier_name
    end as sub_event_name,
    case
        when
            r.is_team_rubber
            and t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        when r.is_team_rubber
            then coalesce(t.division_name, ev.event_name)
        else coalesce(r.sub_event_description, r.round_name)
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
    r.group_number,
    r.match_number_in_round,
    coalesce(t.match_start_utc, r.match_start_utc) as start_date_utc,
    coalesce(t.match_datetime_local, r.match_datetime_local) as start_date_local,
    coalesce(t.venue_name, r.venue_name) as venue_name,
    r.table_name,
    r.table_number,
    r.duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    'OFFICIAL'::text as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary,
    r.is_cross_gender,
    r.competition_type,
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
    coalesce(t.is_tie_forfeit, false) as is_tie_forfeit,
    {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
        as is_mart_excluded
from {{ ref('stg_uk__rubbers') }} as r
left join {{ ref('stg_uk__ties') }} as t
    on
        r.is_team_rubber
        and r.parent_tie_id = t.tie_id
inner join {{ ref('uk__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
