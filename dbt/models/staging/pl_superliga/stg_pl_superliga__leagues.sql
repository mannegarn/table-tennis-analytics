{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Discovered Polish top-flight leagues (LOTTO Superliga Men and Ekstraklasa
-- Women, 2021-2022 onward) enriched with deduplicated schedule tie counts
-- and calendar-validated date bounds.
with schedule_matches_raw as (
    select
        s.league_id,
        {{ jsonb_safe_int('m.value', 'match_id', 'bigint', positive_only=true) }} as match_id,
        {{ jsonb_safe_bool('m.value', 'is_completed', 'false') }} as is_completed,
        {{ jsonb_safe_bool('m.value', 'is_verified_badge', 'false') }} as is_verified_badge,
        {{ jsonb_safe_iso_date('m.value', 'match_date') }} as match_date
    from {{ source('pl_superliga', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'matches') = 'array'
                    then s.payload -> 'matches'
                else '[]'::jsonb
            end
        ) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

schedule_matches_dedup as (
    select
        league_id,
        match_id,
        bool_or(is_completed or is_verified_badge) as is_completed_or_verified,
        min(match_date) as match_date
    from schedule_matches_raw
    where match_id is not null
    group by league_id, match_id
),

schedule_bounds as (
    select
        league_id,
        count(*)::integer as scheduled_tie_count,
        count(*) filter (where is_completed_or_verified)::integer as completed_tie_count,
        min(match_date) as first_match_date,
        max(match_date) as last_match_date
    from schedule_matches_dedup
    group by league_id
)

select
    lt.league_id,
    lt.league_id::text as source_event_id,
    lt.season_id,
    lt.season,
    lt.season_start_year::smallint as season_start_year,
    lt.division,
    case lt.division
        when 'men_superliga' then 'men'
        when 'women_ekstraklasa' then 'women'
    end as gender,
    btrim(lt.league_name) as league_name,
    lt.is_current_season,
    coalesce(sb.scheduled_tie_count, 0) as scheduled_tie_count,
    coalesce(sb.completed_tie_count, 0) as completed_tie_count,
    coalesce(
        case
            when jsonb_typeof(sr.payload -> 'standings') = 'array'
                then jsonb_array_length(sr.payload -> 'standings')
        end,
        0
    )::smallint as standings_team_count,
    sb.first_match_date,
    sb.last_match_date,
    lt.first_seen_at,
    lt.last_seen_at,
    sr.fetched_at as schedule_fetched_at
from {{ source('pl_superliga', 'league_targets') }} as lt
left join {{ source('pl_superliga', 'schedules_raw') }} as sr
    on lt.league_id = sr.league_id
left join schedule_bounds as sb
    on lt.league_id = sb.league_id
