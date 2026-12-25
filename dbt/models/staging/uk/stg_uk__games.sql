-- Staged British Clubs League Premier games (1 row per complete game with
-- non-null home and away points inside a Finished match card set/rubber).
with sets_unpacked as (
    select
        mr.match_id::text as tie_id,
        mr.match_id as upstream_match_id,
        mr.division_id,
        mr.competition_group,
        mr.season,
        mr.season_start_year,
        'premier-' || mr.season as source_event_id,
        {{ jsonb_safe_int('s.value', 'id') }} as upstream_set_id,
        coalesce({{ jsonb_safe_int('s.value', 'ordering') }} + 1, s.set_ord::integer)
            as rubber_number,
        s.value as set_json
    from {{ source('uk', 'matches_raw') }} as mr
    inner join {{ ref('stg_uk__ties') }} as t
        on mr.match_id = t.upstream_match_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'sets') = 'array'
                    then mr.payload -> 'sets'
                else '[]'::jsonb
            end
        ) with ordinality as s (value, set_ord)
    where jsonb_typeof(s.value) = 'object'
),

games_raw as (
    select
        su.tie_id || ':' || su.rubber_number::text as rubber_id,
        su.tie_id,
        su.upstream_match_id,
        su.upstream_set_id,
        su.division_id,
        su.competition_group,
        su.season,
        su.season_start_year,
        su.source_event_id,
        su.rubber_number::smallint as rubber_number,
        coalesce({{ jsonb_safe_int('g.value', 'ordering') }} + 1, g.game_ord::integer)
            as raw_game_number,
        g.game_ord::integer as game_ord,
        {{ jsonb_safe_int('g.value', 'home') }} as home_points,
        {{ jsonb_safe_int('g.value', 'away') }} as away_points
    from sets_unpacked as su
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(su.set_json -> 'games') = 'array'
                    then su.set_json -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, game_ord)
    where jsonb_typeof(g.value) = 'object'
)

select
    rubber_id,
    tie_id,
    upstream_match_id,
    upstream_set_id,
    division_id,
    competition_group,
    season,
    season_start_year,
    source_event_id,
    rubber_number,
    row_number() over (
        partition by rubber_id
        order by raw_game_number asc, game_ord asc
    )::smallint as game_number,
    home_points::smallint as home_points,
    away_points::smallint as away_points
from games_raw
where
    home_points is not null
    and away_points is not null
