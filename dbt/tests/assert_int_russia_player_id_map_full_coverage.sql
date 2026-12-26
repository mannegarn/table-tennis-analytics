{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A staged Russia singles player_id is missing from int_russia_player_id_map, or a manual intra-Russia merge is not idempotent.'
}}) }}

-- Verify 100% of Finished same-gender singles player_ids in stg_russia__players
-- and stg_russia__rubbers appear in int_russia_player_id_map, and that every
-- canonical_russia_player_id maps to itself (idempotence, no redirect chains).
with expected_ids as (
    select player_id
    from {{ ref('stg_russia__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null
),

missing_ids as (
    select
        e.player_id,
        'missing_from_id_map'::text as violation
    from expected_ids as e
    left join {{ ref('int_russia_player_id_map') }} as m
        on e.player_id = m.player_id
    where m.player_id is null
),

non_idempotent as (
    select
        m1.player_id,
        'non_idempotent_canonical_id'::text as violation
    from {{ ref('int_russia_player_id_map') }} as m1
    left join {{ ref('int_russia_player_id_map') }} as m2
        on m1.canonical_russia_player_id = m2.player_id
    where
        m2.player_id is null
        or m2.canonical_russia_player_id <> m1.canonical_russia_player_id
)

select
    player_id,
    violation
from missing_ids
union all
select
    player_id,
    violation
from non_idempotent
