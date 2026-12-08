-- Assert that summed actual points played per match in fct_senior_singles_games
-- match fct_senior_singles_matches.points_won_p1/p2 across all sources
-- (including T.League 6-6 deciding games where starting_points = 6).
with game_sums as (
    select
        match_sk,
        sum(p1_points_played)::integer as games_p1_points_played,
        sum(p2_points_played)::integer as games_p2_points_played,
        bool_and(is_rating_eligible) as games_rating_eligible,
        bool_or(is_rating_eligible) as any_rating_eligible
    from {{ ref('fct_senior_singles_games') }}
    group by match_sk
)

select
    fm.match_sk,
    fm.source_system,
    fm.points_won_p1,
    fm.points_won_p2,
    gs.games_p1_points_played,
    gs.games_p2_points_played,
    fm.is_rating_eligible,
    gs.games_rating_eligible
from {{ ref('fct_senior_singles_matches') }} as fm
inner join game_sums as gs
    on fm.match_sk = gs.match_sk
where
    fm.result_type in ('played', 'draw')
    and (
        gs.games_p1_points_played is distinct from fm.points_won_p1
        or gs.games_p2_points_played is distinct from fm.points_won_p2
        or gs.games_rating_eligible is distinct from fm.is_rating_eligible
        or gs.any_rating_eligible is distinct from fm.is_rating_eligible
    )
