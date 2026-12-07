-- Assert (match_sk, game_number) is unique in marts_tleague.fct_senior_singles_games.
select
    match_sk,
    game_number,
    count(*) as row_count
from {{ ref('tleague__fct_senior_singles_games') }}
group by
    match_sk,
    game_number
having count(*) > 1
