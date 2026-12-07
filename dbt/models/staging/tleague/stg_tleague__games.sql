{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpivot played T.League games from matches_raw.payload.rubbers[].games[],
-- preserving 6-6 deciding game flags, timeout flags, and rally counts.
with raw_games as (
    select
        m.tie_id || ':' || (r.value ->> 'rubber_number') as rubber_id,
        m.tie_id,
        m.season,
        m.season_start_year::smallint as season_start_year,
        m.season as source_event_id,
        m.gender,
        m.stage,
        (r.value ->> 'rubber_number')::smallint as rubber_number,
        case
            when coalesce((r.value ->> 'is_doubles')::boolean, false) then 'doubles'
            else 'singles'
        end as discipline,
        coalesce((r.value ->> 'is_victory_match')::boolean, false) as is_victory_match,
        (g.value ->> 'game_number')::smallint as game_number,
        (g.value ->> 'home_points')::smallint as home_points,
        (g.value ->> 'away_points')::smallint as away_points,
        coalesce((g.value ->> 'starts_at_6_6')::boolean, false) as starts_at_6_6,
        coalesce((g.value ->> 'home_timeout')::boolean, false) as home_timeout,
        coalesce((g.value ->> 'away_timeout')::boolean, false) as away_timeout,
        coalesce(
            case
                when jsonb_typeof(g.value -> 'rallies') = 'array'
                    then jsonb_array_length(g.value -> 'rallies')
            end,
            0
        )::smallint as rally_count
    from {{ source('tleague', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(r.value) = 'object'
                    and jsonb_typeof(r.value -> 'games') = 'array'
                    then r.value -> 'games'
                else '[]'::jsonb
            end
        ) as g (value)
    where
        jsonb_typeof(r.value) = 'object'
        and jsonb_typeof(g.value) = 'object'
        and coalesce((r.value ->> 'is_played')::boolean, false)
)

select
    rg.rubber_id,
    rg.tie_id,
    rg.season,
    rg.season_start_year,
    rg.source_event_id,
    rg.gender,
    rg.stage,
    rg.rubber_number,
    rg.discipline,
    rg.is_victory_match,
    rg.game_number,
    rg.home_points,
    rg.away_points,
    abs(rg.home_points - rg.away_points)::smallint as point_margin,
    case
        when rg.home_points > rg.away_points then 'Home'
        when rg.away_points > rg.home_points then 'Away'
    end as winner_side,
    rg.starts_at_6_6,
    rg.home_timeout,
    rg.away_timeout,
    rg.rally_count,
    (
        (
            greatest(rg.home_points, rg.away_points) = 11
            and least(rg.home_points, rg.away_points) between 0 and 9
        )
        or (
            greatest(rg.home_points, rg.away_points) > 11
            and least(rg.home_points, rg.away_points) >= 10
            and abs(rg.home_points - rg.away_points) = 2
        )
        or (
            greatest(rg.home_points, rg.away_points) = 11
            and least(rg.home_points, rg.away_points) = 10
        )
    ) as is_standard_tleague_score
from raw_games as rg
