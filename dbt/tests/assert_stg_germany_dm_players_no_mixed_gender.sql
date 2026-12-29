{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Germany DM player_id appeared in both Men''s and Women''s Finished singles rubbers. Check starters_raw and stg_germany_dm__rubbers player scoping.',
}}) }}

-- Assert no Germany DM player_id appears in both Men's and Women's Finished
-- singles rubbers in stg_germany_dm__rubbers.
with player_appearances as (
    select
        home_player_1_id as player_id,
        gender
    from {{ ref('stg_germany_dm__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        gender
    from {{ ref('stg_germany_dm__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
),

grouped as (
    select
        player_id,
        count(distinct gender) as distinct_gender_count
    from player_appearances
    group by player_id
)

select
    player_id,
    distinct_gender_count
from grouped
where distinct_gender_count <> 1
