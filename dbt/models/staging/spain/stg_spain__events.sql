{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One logical event per Spanish Superdivisión (season, gender):
--   superdivision-men-{season}   -> Superdivisión Masculina {season}
--   superdivision-women-{season} -> Superdivisión Femenina {season}
-- For 2021-2022, regular season (liga_id=1 G1+G2), Title Play-off (liga_id=11),
-- and Relegation Play-off (liga_id=12) roll into the season's single gender event.
with division_rollup as (
    select
        source_event_id,
        season,
        min(season_start_year)::smallint as season_start_year,
        sexo,
        min(gender_category) as gender_category,
        bool_or(is_current_season) as is_current_season,
        count(*)::integer as division_count,
        coalesce(sum(standings_team_count) filter (where liga_id = 1), 0)::integer
            as standings_team_count
    from {{ ref('stg_spain__divisions') }}
    group by
        source_event_id,
        season,
        sexo
),

tie_rollup as (
    select
        source_event_id,
        count(*)::integer as tie_count,
        count(*) filter (where tie_state = 'Finished')::integer as finished_tie_count,
        coalesce(
            min(match_date_local) filter (where tie_state <> 'Cancelled'),
            min(match_date_local)
        ) as start_date,
        coalesce(
            max(match_date_local) filter (where tie_state <> 'Cancelled'),
            max(match_date_local)
        ) as end_date
    from {{ ref('stg_spain__ties') }}
    group by source_event_id
)

select
    d.source_event_id,
    case d.sexo
        when 'M' then 'Superdivisión Masculina ' || d.season
        when 'F' then 'Superdivisión Femenina ' || d.season
    end as event_name,
    'National League'::text as event_type,
    case d.sexo
        when 'M' then 'Superdivisión Masculina'::text
        when 'F' then 'Superdivisión Femenina'::text
    end as event_tier_name,
    d.season,
    d.season_start_year,
    d.season_start_year as event_year,
    d.sexo,
    d.gender_category,
    t.start_date,
    t.end_date,
    'Spain'::text as country,
    null::text as city,
    'europe'::text as continent_code,
    d.is_current_season,
    d.division_count,
    coalesce(t.tie_count, 0)::integer as tie_count,
    coalesce(t.finished_tie_count, 0)::integer as finished_tie_count,
    d.standings_team_count
from division_rollup as d
left join tie_rollup as t
    on d.source_event_id = t.source_event_id
