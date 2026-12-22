{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A non-standard decider_game_rule was emitted on a non-Bo5/Bo7 match in marts.fct_senior_singles_matches. Check source mart SQL.',
}}) }}

-- Assert that non-standard deciding-game rules ('start_6_6', 'first_to_6_sd')
-- only appear on Best-of-5 or Best-of-7 matches (never on best_of = 1,
-- best_of = 3, or fixed_*_games formats).
select
    match_sk,
    source_system,
    match_format,
    best_of,
    decider_game_rule
from {{ ref('fct_senior_singles_matches') }}
where
    decider_game_rule <> 'standard'
    and (
        best_of is null
        or best_of not in (5, 7)
        or match_format not in ('best_of_5', 'best_of_7')
    )
