-- Assert structural symmetry and conservation of points in
-- marts.fct_player_match_point_stats:
--   1. Every tracked match has exactly 2 rows (player_side 1 and 2) with
--      distinct players.
--   2. Within each row: points_played = points_won + points_lost =
--      serve_points + receive_points, serve_points = serve_won + serve_lost,
--      receive_points = receive_won + receive_lost, and all counts >= 0.
--   3. Across the pair: p1.serve_points = p2.receive_points,
--      p1.serve_won = p2.receive_lost, p2.serve_points = p1.receive_points,
--      and p2.serve_won = p1.receive_lost.
with per_match as (
    select
        match_sk,
        count(*) as row_count,
        count(distinct player_sk) as distinct_players,
        count(*) filter (where player_side = 1) as p1_rows,
        count(*) filter (where player_side = 2) as p2_rows,
        max(case when player_side = 1 then points_played end) as p1_pts,
        max(case when player_side = 2 then points_played end) as p2_pts,
        max(case when player_side = 1 then serve_points end) as p1_srv,
        max(case when player_side = 1 then serve_won end) as p1_srv_w,
        max(case when player_side = 1 then receive_points end) as p1_rcv,
        max(case when player_side = 1 then receive_lost end) as p1_rcv_l,
        max(case when player_side = 2 then serve_points end) as p2_srv,
        max(case when player_side = 2 then serve_won end) as p2_srv_w,
        max(case when player_side = 2 then receive_points end) as p2_rcv,
        max(case when player_side = 2 then receive_lost end) as p2_rcv_l,
        bool_or(
            points_played <= 0
            or points_won < 0
            or points_lost < 0
            or serve_points < 0
            or serve_won < 0
            or serve_lost < 0
            or receive_points < 0
            or receive_won < 0
            or receive_lost < 0
            or points_played <> (points_won + points_lost)
            or points_played <> (serve_points + receive_points)
            or serve_points <> (serve_won + serve_lost)
            or receive_points <> (receive_won + receive_lost)
            or points_won <> (serve_won + receive_won)
            or player_sk = opponent_player_sk
        ) as has_row_violation
    from {{ ref('fct_player_match_point_stats') }}
    group by match_sk
)

select *
from per_match
where
    row_count <> 2
    or distinct_players <> 2
    or p1_rows <> 1
    or p2_rows <> 1
    or p1_pts <> p2_pts
    or p1_srv <> p2_rcv
    or p1_srv_w <> p2_rcv_l
    or p2_srv <> p1_rcv
    or p2_srv_w <> p1_rcv_l
    or has_row_violation
