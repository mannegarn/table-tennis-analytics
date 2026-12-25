{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Chinese domestic per-game scores (1 row per rubber_id, game_number)
-- for Tier A matches (National Games M&W, 2023-2024 Women's CTTSL, 2025 Men's
-- CTTSL, 2026 All-China R16-F). Tier B matches emit 0 rows here.
with source_payloads as (
    select
        event_key,
        case
            when jsonb_typeof(payload -> 'matches') = 'array'
                then payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('china', 'events_raw') }}
),

unpacked_matches as materialized (
    select
        sp.event_key,
        {{ jsonb_text('m.value', 'source_match_id') }} as rubber_id,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then m.value -> 'games'
            else '[]'::jsonb
        end as games_json
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.matches_json) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

raw_games as (
    select
        r.rubber_id,
        r.event_key,
        r.season,
        r.best_of,
        r.scheduled_games,
        g.ord,
        {{ jsonb_safe_int('g.value', 'p1_points', sql_type='smallint') }}
            as home_points,
        {{ jsonb_safe_int('g.value', 'p2_points', sql_type='smallint') }}
            as away_points,
        r.fetched_at
    from unpacked_matches as u
    inner join {{ ref('stg_china__rubbers') }} as r
        on u.rubber_id = r.rubber_id
    cross join
        lateral jsonb_array_elements(u.games_json)
        with ordinality as g (value, ord)
    where
        not r.is_default_upstream
        and jsonb_typeof(g.value) = 'object'
),

numbered as (
    select
        rubber_id,
        event_key,
        season,
        best_of,
        scheduled_games,
        row_number() over (
            partition by rubber_id
            order by ord asc
        )::smallint as game_number,
        home_points,
        away_points,
        fetched_at
    from raw_games
    where
        home_points is not null
        and away_points is not null
)

select
    rubber_id,
    event_key,
    season,
    game_number,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    coalesce(
        game_number between 1 and coalesce(best_of, scheduled_games, 7)
        and greatest(home_points, away_points) >= 11
        and abs(home_points - away_points) >= 2
        and (
            greatest(home_points, away_points) = 11
            or abs(home_points - away_points) = 2
        ),
        false
    ) as is_valid_11pt_game,
    fetched_at
from numbered
