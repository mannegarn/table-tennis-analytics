{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpivot played games (gm_1..gm_3) for all Finished MLTT rubbers from
-- matches_raw, joining Finished stg_mltt__rubbers first and validating MLTT's
-- fixed 3-game, 11-point, 10-10 Golden Point sudden-death scoring rules.
with matches_slim as materialized (
    -- Detoast each large matches_raw payload once and strip free_agents/team_info.
    select
        m.match_id as tie_id,
        case
            when jsonb_typeof(m.payload -> 'teamA') = 'object'
                then (m.payload -> 'teamA') - 'free_agents' - 'team_info'
        end as team_a_body,
        case
            when jsonb_typeof(m.payload -> 'teamB') = 'object'
                then (m.payload -> 'teamB') - 'free_agents' - 'team_info'
        end as team_b_body
    from {{ source('mltt', 'matches_raw') }} as m
),

finished_rubbers as materialized (
    select
        rub.rubber_id,
        rub.tie_id,
        rub.schedule_id,
        rub.season_id,
        rub.source_event_id,
        rub.season_number,
        rub.season,
        rub.season_start_year,
        rub.rubber_number,
        rub.slot_name,
        rub.discipline,
        rub.gender_category,
        rub.is_cross_gender,
        rub.home_games_won,
        rub.away_games_won,
        case
            when jsonb_typeof(ms.team_a_body -> rub.slot_name) = 'object'
                then ms.team_a_body -> rub.slot_name
        end as side_a,
        case
            when jsonb_typeof(ms.team_b_body -> rub.slot_name) = 'object'
                then ms.team_b_body -> rub.slot_name
        end as side_b
    from {{ ref('stg_mltt__rubbers') }} as rub
    inner join matches_slim as ms
        on rub.tie_id = ms.tie_id
    where rub.game_state = 'Finished'
),

unpivoted as materialized (
    select
        fr.rubber_id,
        fr.tie_id,
        fr.schedule_id,
        fr.season_id,
        fr.source_event_id,
        fr.season_number,
        fr.season,
        fr.season_start_year,
        fr.rubber_number,
        fr.slot_name,
        fr.discipline,
        fr.gender_category,
        fr.is_cross_gender,
        fr.home_games_won,
        fr.away_games_won,
        g.game_number::smallint as game_number,
        case g.game_key
            when 'gm_1' then {{ jsonb_safe_int('fr.side_a', 'gm_1', 'smallint') }}
            when 'gm_2' then {{ jsonb_safe_int('fr.side_a', 'gm_2', 'smallint') }}
            when 'gm_3' then {{ jsonb_safe_int('fr.side_a', 'gm_3', 'smallint') }}
        end as home_points,
        case g.game_key
            when 'gm_1' then {{ jsonb_safe_int('fr.side_b', 'gm_1', 'smallint') }}
            when 'gm_2' then {{ jsonb_safe_int('fr.side_b', 'gm_2', 'smallint') }}
            when 'gm_3' then {{ jsonb_safe_int('fr.side_b', 'gm_3', 'smallint') }}
        end as away_points
    from finished_rubbers as fr
    cross join (
        values
            (1, 'gm_1'),
            (2, 'gm_2'),
            (3, 'gm_3')
    ) as g (game_number, game_key)
)

select
    u.rubber_id,
    u.tie_id,
    u.schedule_id,
    u.season_id,
    u.source_event_id,
    u.season_number,
    u.season,
    u.season_start_year,
    u.rubber_number,
    u.slot_name,
    u.discipline,
    u.gender_category,
    u.is_cross_gender,
    u.game_number,
    u.home_points,
    u.away_points,
    abs(u.home_points - u.away_points)::smallint as point_margin,
    case
        when u.home_points > u.away_points then 'Home'
        when u.away_points > u.home_points then 'Away'
    end as winner_side,
    (
        greatest(u.home_points, u.away_points) = 11
        and least(u.home_points, u.away_points) = 10
    ) as is_10_10_sudden_death_game,
    (
        u.game_number between 1 and 3
        and greatest(u.home_points, u.away_points) = 11
        and least(u.home_points, u.away_points) between 0 and 10
    ) as is_standard_mltt_score
from unpivoted as u
where
    u.home_points is not null
    and u.away_points is not null
    and (
        coalesce(u.home_games_won, 0) + coalesce(u.away_games_won, 0) > 0
        or u.home_points > 0
        or u.away_points > 0
    )
