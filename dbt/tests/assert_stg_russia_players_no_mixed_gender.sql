{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Russia player appeared in both Men and Women Finished singles rubbers; inspect stg_russia__rubbers and gender classification.'
}}) }}

with player_appearances as (
    select
        home_player_1_id as player_id,
        gender_category,
        is_cross_gender
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        gender_category,
        is_cross_gender
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
),

grouped as (
    select
        player_id,
        count(distinct gender_category) as distinct_gender_count,
        bool_or(is_cross_gender) as has_cross_gender_flag
    from player_appearances
    group by player_id
)

select
    player_id,
    distinct_gender_count,
    has_cross_gender_flag
from grouped
where
    distinct_gender_count <> 1
    or has_cross_gender_flag
