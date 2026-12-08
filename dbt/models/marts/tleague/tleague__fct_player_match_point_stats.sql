{{ config(
    alias='fct_player_match_point_stats',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, player_sk)",
        "create index on {{ this }} (player_sk)",
        "analyze {{ this }}",
    ],
) }}

-- Per-player, per-match serve and receive point totals for played Japan
-- T.League senior singles rubbers (2 rows per tracked match).
with match_rallies as materialized (
    select
        fm.match_sk,
        fm.event_sk,
        fm.p1_player_sk,
        fm.p2_player_sk,
        fm.gender_category,
        fm.best_of,
        fm.is_rating_eligible,
        fm.points_won_p1,
        fm.points_won_p2,
        (
            coalesce(fm.sudden_death_point, 99) = 11
            and coalesce(fm.advantage_per_game, 2) = 1
        ) as has_sudden_death_11_10,
        bool_or(r.starts_at_6_6) as has_6_6_decider,
        count(*)::smallint as total_points,
        count(*) filter (where r.winner_side = 1)::smallint as p1_won,
        count(*) filter (where r.winner_side = 2)::smallint as p2_won,
        count(*) filter (where r.server_side = 1)::smallint as p1_serve_points,
        count(*) filter (where r.server_side = 1 and r.winner_side = 1)::smallint as p1_serve_won,
        count(*) filter (where r.server_side = 2)::smallint as p2_serve_points,
        count(*) filter (where r.server_side = 2 and r.winner_side = 2)::smallint as p2_serve_won
    from {{ ref('tleague__fct_senior_singles_matches') }} as fm
    inner join {{ ref('stg_tleague__rallies') }} as r
        on
            fm.source_event_id = r.source_event_id
            and fm.document_code = r.rubber_id
    where
        fm.has_result
        and not fm.is_default_result
        and fm.result_type = 'played'
        and fm.p1_player_sk is not null
        and fm.p2_player_sk is not null
        and r.server_side in (1, 2)
        and r.winner_side in (1, 2)
    group by
        fm.match_sk,
        fm.event_sk,
        fm.p1_player_sk,
        fm.p2_player_sk,
        fm.gender_category,
        fm.best_of,
        fm.is_rating_eligible,
        fm.points_won_p1,
        fm.points_won_p2,
        fm.sudden_death_point,
        fm.advantage_per_game
    having count(*) > 0
)

select
    match_sk,
    event_sk,
    p1_player_sk as player_sk,
    p2_player_sk as opponent_player_sk,
    1::smallint as player_side,
    'tleague'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    has_6_6_decider,
    has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p1_won as points_won,
    p2_won as points_lost,
    p1_serve_points as serve_points,
    p1_serve_won as serve_won,
    (p1_serve_points - p1_serve_won)::smallint as serve_lost,
    p2_serve_points as receive_points,
    (p2_serve_points - p2_serve_won)::smallint as receive_won,
    p2_serve_won as receive_lost
from match_rallies

union all

select
    match_sk,
    event_sk,
    p2_player_sk as player_sk,
    p1_player_sk as opponent_player_sk,
    2::smallint as player_side,
    'tleague'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    has_6_6_decider,
    has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p2_won as points_won,
    p1_won as points_lost,
    p2_serve_points as serve_points,
    p2_serve_won as serve_won,
    (p2_serve_points - p2_serve_won)::smallint as serve_lost,
    p1_serve_points as receive_points,
    (p1_serve_points - p1_serve_won)::smallint as receive_won,
    p1_serve_won as receive_lost
from match_rallies
