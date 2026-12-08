-- Ensure strictly 1 row per (match_sk, player_sk) in marts.fct_player_match_point_stats.
select
    match_sk,
    player_sk,
    count(*) as row_count
from {{ ref('fct_player_match_point_stats') }}
group by
    match_sk,
    player_sk
having count(*) > 1
