-- Assert (rubber_id, game_number) is unique in stg_tleague__games.
select
    rubber_id,
    game_number,
    count(*) as row_count
from {{ ref('stg_tleague__games') }}
group by
    rubber_id,
    game_number
having count(*) > 1
