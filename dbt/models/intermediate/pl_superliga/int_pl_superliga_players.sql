{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Polish player profile table (1 row per
-- canonical_pl_superliga_player_id). Consolidates display name, gender ('M'/'F'),
-- birth_year, coupled (country_name_pl, country_code), latest license number,
-- latest club (team_id, team_name), season bounds, and match totals across all
-- stitched per-season PZTS zawodnik_ids.
with joined as (
    select
        m.canonical_pl_superliga_player_id,
        m.pl_superliga_player_sk,
        m.player_id,
        p.player_id_num,
        p.season,
        p.season_start_year,
        p.division,
        case p.gender
            when 'men' then 'M'
            when 'women' then 'F'
        end as gender,
        p.player_name,
        p.birth_year,
        p.country_name_pl,
        p.country_code,
        p.license_number,
        p.team_id,
        p.team_name,
        p.singles_rubbers_played,
        p.doubles_rubbers_played
    from {{ ref('int_pl_superliga_player_id_map') }} as m
    inner join {{ ref('stg_pl_superliga__players') }} as p
        on m.player_id = p.player_id
),

latest_country as (
    select distinct on (canonical_pl_superliga_player_id)
        canonical_pl_superliga_player_id,
        country_name_pl,
        country_code
    from joined
    where country_name_pl is not null
    order by
        canonical_pl_superliga_player_id asc,
        season_start_year desc nulls last,
        (player_id = canonical_pl_superliga_player_id) desc,
        player_id_num desc nulls last
),

latest_team as (
    select distinct on (canonical_pl_superliga_player_id)
        canonical_pl_superliga_player_id,
        team_id as latest_team_id,
        team_name as latest_team_name
    from joined
    where team_id is not null
    order by
        canonical_pl_superliga_player_id asc,
        season_start_year desc nulls last,
        (player_id = canonical_pl_superliga_player_id) desc,
        player_id_num desc nulls last
),

compiled as (
    select
        canonical_pl_superliga_player_id,
        min(pl_superliga_player_sk) as pl_superliga_player_sk,
        (
            array_agg(
                player_name
                order by
                    season_start_year desc nulls last,
                    (player_id = canonical_pl_superliga_player_id) desc,
                    player_id_num desc nulls last
            ) filter (where player_name is not null)
        )[1] as full_name,
        (
            array_agg(
                gender
                order by
                    (player_id = canonical_pl_superliga_player_id) desc,
                    season_start_year desc nulls last,
                    player_id_num desc nulls last
            ) filter (where gender is not null)
        )[1] as gender,
        (
            array_agg(
                birth_year
                order by
                    season_start_year desc nulls last,
                    (player_id = canonical_pl_superliga_player_id) desc,
                    player_id_num desc nulls last
            ) filter (where birth_year is not null)
        )[1] as birth_year,
        (
            array_agg(
                license_number
                order by
                    season_start_year desc nulls last,
                    (player_id = canonical_pl_superliga_player_id) desc,
                    player_id_num desc nulls last
            ) filter (where license_number is not null)
        )[1] as latest_license_number,
        (
            array_agg(
                division
                order by
                    season_start_year desc nulls last,
                    (player_id = canonical_pl_superliga_player_id) desc,
                    player_id_num desc nulls last
            ) filter (where division is not null)
        )[1] as latest_division,
        min(season_start_year)::smallint as first_season_start_year,
        max(season_start_year)::smallint as last_season_start_year,
        count(distinct season)::integer as seasons_played_count,
        sum(singles_rubbers_played)::integer as singles_rubbers_played,
        sum(doubles_rubbers_played)::integer as doubles_rubbers_played,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_pl_superliga_player_id
)

select
    c.canonical_pl_superliga_player_id,
    c.pl_superliga_player_sk,
    c.full_name,
    c.gender,
    c.birth_year,
    lc.country_name_pl,
    lc.country_code,
    c.latest_license_number,
    lt.latest_team_id,
    lt.latest_team_name,
    c.latest_division,
    c.first_season_start_year,
    c.last_season_start_year,
    c.seasons_played_count,
    c.singles_rubbers_played,
    c.doubles_rubbers_played,
    c.source_id_count
from compiled as c
left join latest_country as lc
    on c.canonical_pl_superliga_player_id = lc.canonical_pl_superliga_player_id
left join latest_team as lt
    on c.canonical_pl_superliga_player_id = lt.canonical_pl_superliga_player_id
