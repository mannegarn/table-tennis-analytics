{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A results_ittf player_id from stg_results_ittf__players or Finished stg_results_ittf__rubbers is missing from int_results_ittf_player_id_map, or the map is not idempotent. Check int_results_ittf_player_id_map SQL.',
}}) }}

-- Assert every Finished results_ittf singles rubber player_id and
-- stg_results_ittf__players player_id is mapped in
-- int_results_ittf_player_id_map, and that every emitted
-- canonical_results_ittf_player_id maps to itself (strict idempotence).
with expected as (
    select player_id
    from {{ ref('stg_results_ittf__players') }}
    union
    select home_player_1_id as player_id
    from {{ ref('stg_results_ittf__rubbers') }}
    where
        discipline = 'singles'
        and not is_cross_gender
        and game_state = 'Finished'
        and home_player_1_id is not null
    union
    select away_player_1_id as player_id
    from {{ ref('stg_results_ittf__rubbers') }}
    where
        discipline = 'singles'
        and not is_cross_gender
        and game_state = 'Finished'
        and away_player_1_id is not null
),

missing_ids as (
    select
        e.player_id,
        'missing_from_map'::text as violation
    from expected as e
    left join {{ ref('int_results_ittf_player_id_map') }} as m
        on e.player_id = m.player_id
    where m.player_id is null
),

non_idempotent as (
    select
        m1.player_id,
        'non_idempotent_canonical_id'::text as violation
    from {{ ref('int_results_ittf_player_id_map') }} as m1
    left join {{ ref('int_results_ittf_player_id_map') }} as m2
        on m1.canonical_results_ittf_player_id = m2.player_id
    where
        m2.player_id is null
        or m2.canonical_results_ittf_player_id
        <> m1.canonical_results_ittf_player_id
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
