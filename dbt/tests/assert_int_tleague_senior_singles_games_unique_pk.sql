-- Assert (rubber_id, game_number) is unique in int_tleague_senior_singles_games.
select
    rubber_id,
    game_number,
    count(*) as row_count
from {{ ref('int_tleague_senior_singles_games') }}
group by
    rubber_id,
    game_number
having count(*) > 1
