{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- One row per active Spanish Superdivisión division target (regular season
-- liga_id=1 across all seasons, plus 2021-2022 Title Play-off liga_id=11 and
-- Relegation Play-off liga_id=12), enriched with standings totals.
with standings_teams as materialized (
    select
        sr.season,
        sr.liga_id,
        sr.grupo,
        sr.subgrupo,
        sr.sexo,
        {{ jsonb_safe_int('tm.value', 'team_id', 'integer', positive_only=true) }}
            as team_id,
        {{ jsonb_safe_int('tm.value', 'played_ties', 'integer') }} as played_ties,
        {{ jsonb_safe_int('tm.value', 'points_for', 'integer') }} as points_for,
        sr.fetched_at as standings_fetched_at
    from {{ source('spain', 'standings_raw') }} as sr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.payload -> 'teams') = 'array'
                    then sr.payload -> 'teams'
                else '[]'::jsonb
            end
        ) as tm (value)
    where jsonb_typeof(tm.value) = 'object'
),

standings_agg as (
    select
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo,
        count(distinct team_id)::integer as standings_team_count,
        coalesce(sum(played_ties), 0)::integer as standings_played_ties_sum,
        coalesce(sum(points_for), 0)::integer as standings_points_for_sum,
        max(standings_fetched_at) as standings_fetched_at
    from standings_teams
    where team_id is not null
    group by
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
)

select
    dt.season
    || ':'
    || dt.liga_id::text
    || ':'
    || dt.grupo::text
    || ':'
    || dt.sexo
    || case
        when nullif(btrim(dt.subgrupo), '') is not null
            then ':' || btrim(dt.subgrupo)
        else ''
    end as division_key,
    case dt.sexo
        when 'M' then 'superdivision-men-' || dt.season
        when 'F' then 'superdivision-women-' || dt.season
    end as source_event_id,
    dt.season,
    dt.season_start_year::smallint as season_start_year,
    dt.liga_id::smallint as liga_id,
    dt.liga_code,
    dt.grupo::smallint as grupo,
    dt.subgrupo,
    dt.sexo,
    case dt.sexo
        when 'M' then 'men'::text
        when 'F' then 'women'::text
    end as gender_category,
    case dt.liga_id
        when 1 then 'LEAGUE'::text
        when 11 then 'PLAYOFF'::text
        when 12 then 'PLACEMENT'::text
    end as round_code,
    dt.tempo_b64,
    nullif(btrim(dt.division_name), '') as division_name,
    dt.collection_mode,
    dt.jornada_numbers,
    coalesce(cardinality(dt.jornada_numbers), 0)::smallint as jornada_count,
    dt.is_current_season,
    coalesce(sa.standings_team_count, 0)::integer as standings_team_count,
    coalesce(sa.standings_played_ties_sum, 0)::integer as standings_played_ties_sum,
    coalesce(sa.standings_points_for_sum, 0)::integer as standings_points_for_sum,
    sa.standings_fetched_at,
    dt.discovered_at,
    dt.updated_at
from {{ source('spain', 'division_targets') }} as dt
left join standings_agg as sa
    on
        dt.season = sa.season
        and dt.liga_id = sa.liga_id
        and dt.grupo = sa.grupo
        and dt.subgrupo = sa.subgrupo
        and dt.sexo = sa.sexo
where dt.is_active
