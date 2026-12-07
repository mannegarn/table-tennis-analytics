-- Assert every Finished T.League rubber player_id and stg_tleague__players
-- player_id is mapped in int_tleague_player_id_map.
with expected as (
    select player_id from {{ ref('stg_tleague__players') }}
    union
    select home_player_1_id from {{ ref('stg_tleague__rubbers') }}
    where game_state = 'Finished' and home_player_1_id is not null
    union
    select home_player_2_id from {{ ref('stg_tleague__rubbers') }}
    where game_state = 'Finished' and home_player_2_id is not null
    union
    select away_player_1_id from {{ ref('stg_tleague__rubbers') }}
    where game_state = 'Finished' and away_player_1_id is not null
    union
    select away_player_2_id from {{ ref('stg_tleague__rubbers') }}
    where game_state = 'Finished' and away_player_2_id is not null
)

select e.player_id
from expected as e
left join {{ ref('int_tleague_player_id_map') }} as m
    on e.player_id = m.player_id
where m.player_id is null
