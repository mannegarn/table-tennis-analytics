{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Polish PZTS player_id from stg_pl_superliga__players or Finished stg_pl_superliga__rubbers is missing from int_pl_superliga_player_id_map. Check int_pl_superliga_player_id_map SQL.',
}}) }}

-- Assert every Finished Polish rubber player_id and stg_pl_superliga__players
-- player_id is mapped in int_pl_superliga_player_id_map, and that the mapping
-- is strictly idempotent (every emitted canonical_pl_superliga_player_id maps
-- to itself with zero phantom canonical IDs).
with expected as (
    select player_id from {{ ref('stg_pl_superliga__players') }}
    union
    select home_player_1_id from {{ ref('stg_pl_superliga__rubbers') }}
    where game_state = 'Finished' and home_player_1_id is not null
    union
    select home_player_2_id from {{ ref('stg_pl_superliga__rubbers') }}
    where game_state = 'Finished' and home_player_2_id is not null
    union
    select away_player_1_id from {{ ref('stg_pl_superliga__rubbers') }}
    where game_state = 'Finished' and away_player_1_id is not null
    union
    select away_player_2_id from {{ ref('stg_pl_superliga__rubbers') }}
    where game_state = 'Finished' and away_player_2_id is not null
)

select
    e.player_id,
    'missing_from_id_map'::text as violation
from expected as e
left join {{ ref('int_pl_superliga_player_id_map') }} as m
    on e.player_id = m.player_id
where m.player_id is null

union all

select
    m1.player_id,
    'non_idempotent_canonical_id'::text as violation
from {{ ref('int_pl_superliga_player_id_map') }} as m1
left join {{ ref('int_pl_superliga_player_id_map') }} as m2
    on m1.canonical_pl_superliga_player_id = m2.player_id
where
    m2.player_id is null
    or m2.canonical_pl_superliga_player_id <> m1.canonical_pl_superliga_player_id
