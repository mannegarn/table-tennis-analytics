{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A staged multisport singles player_id is missing from '
        'int_multisport_player_id_map, or a manual intra-multisport merge is '
        'not idempotent.'
    )
}}) }}

-- Verify 100% of Finished singles player_ids in stg_multisport__players and
-- stg_multisport__rubbers (strictly discipline = 'singles') appear in
-- int_multisport_player_id_map, and that every canonical_multisport_player_id
-- maps to itself (idempotence, no redirect chains).
with expected_ids as (
    select player_id
    from {{ ref('stg_multisport__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_multisport__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null
        and away_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_multisport__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null
        and away_player_1_id is not null
),

missing_ids as (
    select
        e.player_id,
        'missing_from_id_map'::text as violation
    from expected_ids as e
    left join {{ ref('int_multisport_player_id_map') }} as m
        on e.player_id = m.player_id
    where m.player_id is null
),

non_idempotent as (
    select
        m1.player_id,
        'non_idempotent_canonical_id'::text as violation
    from {{ ref('int_multisport_player_id_map') }} as m1
    left join {{ ref('int_multisport_player_id_map') }} as m2
        on m1.canonical_multisport_player_id = m2.player_id
    where
        m2.player_id is null
        or m2.canonical_multisport_player_id <> m1.canonical_multisport_player_id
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
