{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An ETTU player_id from stg_ettu__players or Finished stg_ettu__rubbers is missing from int_ettu_player_id_map. Check int_ettu_player_id_map SQL.',
}}) }}

-- Assert every Finished ETTU rubber player_id and stg_ettu__players player_id
-- is mapped in int_ettu_player_id_map.
with expected as (
    select player_id from {{ ref('stg_ettu__players') }}
    union
    select home_player_1_id from {{ ref('stg_ettu__rubbers') }}
    where game_state = 'Finished' and home_player_1_id is not null
    union
    select home_player_2_id from {{ ref('stg_ettu__rubbers') }}
    where game_state = 'Finished' and home_player_2_id is not null
    union
    select away_player_1_id from {{ ref('stg_ettu__rubbers') }}
    where game_state = 'Finished' and away_player_1_id is not null
    union
    select away_player_2_id from {{ ref('stg_ettu__rubbers') }}
    where game_state = 'Finished' and away_player_2_id is not null
)

select e.player_id
from expected as e
left join {{ ref('int_ettu_player_id_map') }} as m
    on e.player_id = m.player_id
where m.player_id is null
