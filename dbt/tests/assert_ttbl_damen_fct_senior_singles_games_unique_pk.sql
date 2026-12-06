-- Ensure strictly 1 row per (match_sk, game_number) in
-- ttbl_damen__fct_senior_singles_games.
select
    match_sk,
    game_number,
    count(*) as row_count
from {{ ref('ttbl_damen__fct_senior_singles_games') }}
group by
    match_sk,
    game_number
having count(*) > 1
