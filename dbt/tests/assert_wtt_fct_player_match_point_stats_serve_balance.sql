-- Players take turns to serve, so in one game nobody serves more than 2 points more
-- than the opponent. Only matches where the log does not say who served first may
-- break this, and there are few of them (8 of 13,450 in December 2026). More than
-- 0.5% means that the server is wrong again: it was 3% when the log was believed.
with matches as (
    select
        s.match_sk,
        abs(s.serve_points - s.receive_points) as serve_gap,
        count(g.match_sk) as games
    from {{ ref('wtt__fct_player_match_point_stats') }} as s
    inner join {{ ref('wtt__fct_senior_singles_games') }} as g
        on s.match_sk = g.match_sk
    where
        s.player_side = 1
        and s.is_point_log_complete
    group by s.match_sk, s.serve_points, s.receive_points
)

select
    count(*) as matches,
    count(*) filter (where serve_gap > 2 * games) as impossible_matches
from matches
having count(*) filter (where serve_gap > 2 * games) > 0.005 * count(*)
