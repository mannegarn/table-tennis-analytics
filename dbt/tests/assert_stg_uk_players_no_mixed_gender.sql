{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An English Senior Nationals player ID appeared in both Men and Women senior singles in stg_uk__rubbers. Inspect stg_uk__nationals_cards and stg_uk__players.',
}}) }}

-- Assert no English Senior National Championships player ID appears in both
-- Men's and Women's senior singles in stg_uk__rubbers.
with appearances as (
    select
        home_player_1_id as player_id,
        gender_category
    from {{ ref('stg_uk__rubbers') }}
    where
        competition_type = 'nationals'
        and discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        gender_category
    from {{ ref('stg_uk__rubbers') }}
    where
        competition_type = 'nationals'
        and discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
)

select
    player_id,
    count(distinct gender_category) as gender_count,
    array_agg(distinct gender_category order by gender_category) as genders
from appearances
group by player_id
having count(distinct gender_category) > 1
