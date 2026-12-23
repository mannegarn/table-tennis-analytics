{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Polish top-flight league-season events dimension (1 row per LOTTO Superliga
-- Men or Ekstraklasa Women season from pzts.pl, 2021-2022 onward), mirroring
-- marts_wtt.dim_events, marts_ttbl.dim_events, marts_ttbl_damen.dim_events,
-- marts_tleague.dim_events, and marts_ettu.dim_events for unified
-- marts.dim_events while retaining Polish league counts on the source mart.
with tie_bounds as (
    select
        league_id,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date
    from {{ ref('stg_pl_superliga__ties') }}
    group by league_id
),

event_match_flags as (
    select
        league_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_pl_superliga__rubbers') }}
    where discipline is not null
    group by league_id
),

league_dates as (
    select
        l.*,
        coalesce(tb.start_date, l.first_match_date) as start_date,
        coalesce(tb.end_date, l.last_match_date) as end_date
    from {{ ref('stg_pl_superliga__leagues') }} as l
    left join tie_bounds as tb
        on l.league_id = tb.league_id
)

select
    {{ surrogate_key("'pl_superliga'", ['l.source_event_id']) }} as event_sk,
    'pl_superliga'::text as source_system,
    l.source_event_id,
    case l.division
        when 'men_superliga' then 'LOTTO Superliga ' || l.season
        when 'women_ekstraklasa' then 'Ekstraklasa Kobiet ' || l.season
    end as event_name,
    'National League'::text as event_type,
    case l.division
        when 'men_superliga' then 'LOTTO Superliga'::text
        when 'women_ekstraklasa' then 'Ekstraklasa Kobiet'::text
    end as event_tier_name,
    l.season_start_year::smallint as event_year,
    l.start_date,
    l.end_date,
    case
        when l.start_date <= l.end_date
            then (l.end_date - l.start_date + 1)::integer
    end as duration_days,
    'Poland'::text as country,
    null::text as city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    l.league_id,
    l.division,
    l.gender,
    l.season,
    l.league_name as league_name_pl,
    l.is_current_season,
    l.scheduled_tie_count,
    l.completed_tie_count,
    l.standings_team_count
from league_dates as l
left join event_match_flags as emf
    on l.league_id = emf.league_id
where l.start_date is not null
