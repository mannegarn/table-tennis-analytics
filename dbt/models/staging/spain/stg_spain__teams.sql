{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- One row per Spanish Superdivisión club per season (season, team_id),
-- combining eqdat= equipment/venue metadata from teams_raw with team_targets
-- and standings_raw across active divisions.
with active_divisions as (
    select
        season,
        season_start_year,
        liga_id,
        grupo,
        subgrupo,
        sexo,
        tempo_b64,
        is_current_season
    from {{ ref('stg_spain__divisions') }}
),

standings_unpacked as materialized (
    select
        sr.season,
        ad.season_start_year,
        sr.liga_id,
        ad.tempo_b64,
        ad.is_current_season,
        {{ jsonb_safe_int('tm.value', 'team_id', 'integer', positive_only=true) }}
            as team_id,
        nullif(btrim(tm.value ->> 'team_name'), '') as team_name,
        {{ jsonb_safe_int('tm.value', 'rank', 'smallint', positive_only=true) }}
            as standings_rank,
        {{ jsonb_safe_bool('tm.value', 'is_withdrawn', 'false') }} as is_withdrawn,
        sr.fetched_at
    from {{ source('spain', 'standings_raw') }} as sr
    inner join active_divisions as ad
        on
            sr.season = ad.season
            and sr.liga_id = ad.liga_id
            and sr.grupo = ad.grupo
            and sr.subgrupo = ad.subgrupo
            and sr.sexo = ad.sexo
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

standings_per_team as (
    select
        season,
        team_id,
        max(season_start_year)::smallint as season_start_year,
        max(tempo_b64) as tempo_b64,
        bool_or(is_current_season) as is_current_season,
        (
            array_agg(
                team_name
                order by (liga_id = 1) desc, fetched_at desc, team_name asc
            ) filter (where team_name is not null)
        )[1] as standings_team_name,
        min(standings_rank) filter (where liga_id = 1) as standings_rank,
        bool_or(is_withdrawn) as is_withdrawn
    from standings_unpacked
    where team_id is not null
    group by
        season,
        team_id
),

teams_unpacked as materialized (
    select
        tr.season,
        tr.team_id,
        nullif(btrim(tr.payload ->> 'team_name'), '') as team_name,
        nullif(btrim(tr.payload ->> 'club_name'), '') as club_name,
        nullif(btrim(tr.payload ->> 'ball_model'), '') as ball_model,
        nullif(btrim(tr.payload ->> 'table_model'), '') as table_model,
        nullif(btrim(tr.payload ->> 'venue_name'), '') as venue_name,
        nullif(btrim(tr.payload ->> 'venue_address'), '') as venue_address,
        nullif(btrim(tr.payload ->> 'venue_city'), '') as venue_city,
        nullif(btrim(tr.payload ->> 'venue_province'), '') as venue_province,
        tr.received_count as roster_count,
        tr.fetched_at
    from {{ source('spain', 'teams_raw') }} as tr
),

all_team_keys as (
    select
        season,
        team_id
    from {{ source('spain', 'team_targets') }}
    where is_active

    union

    select
        season,
        team_id
    from teams_unpacked

    union

    select
        season,
        team_id
    from standings_per_team
)

select
    k.season || ':' || k.team_id::text as team_key,
    k.season,
    coalesce(
        tt.season_start_year::smallint,
        sp.season_start_year,
        case
            when left(k.season, 4) ~ '^[0-9]{4}$'
                then left(k.season, 4)::smallint
        end
    ) as season_start_year,
    k.team_id,
    coalesce(tt.tempo_b64, sp.tempo_b64) as tempo_b64,
    coalesce(
        tu.team_name,
        nullif(btrim(tt.team_name), ''),
        sp.standings_team_name,
        'Team ' || k.team_id::text
    ) as team_name,
    tu.club_name,
    tu.ball_model,
    tu.table_model,
    tu.venue_name,
    tu.venue_address,
    tu.venue_city,
    tu.venue_province,
    coalesce(tu.roster_count, 0)::integer as roster_count,
    sp.standings_rank,
    coalesce(sp.is_withdrawn, false) as is_withdrawn,
    coalesce(tt.is_current_season, sp.is_current_season, false) as is_current_season,
    tu.fetched_at
from all_team_keys as k
left join {{ source('spain', 'team_targets') }} as tt
    on
        k.season = tt.season
        and k.team_id = tt.team_id
left join teams_unpacked as tu
    on
        k.season = tu.season
        and k.team_id = tu.team_id
left join standings_per_team as sp
    on
        k.season = sp.season
        and k.team_id = sp.team_id
