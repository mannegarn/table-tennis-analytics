-- Ensure strictly 1 row per (rubber_id, game_number) in int_ttbl_damen_senior_singles_games.
select
    rubber_id,
    game_number,
    count(*) as row_count
from {{ ref('int_ttbl_damen_senior_singles_games') }}
group by
    rubber_id,
    game_number
having count(*) > 1
