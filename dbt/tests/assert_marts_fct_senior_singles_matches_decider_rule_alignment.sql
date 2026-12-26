{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A non-standard decider_game_rule was emitted on an incompatible match format in marts.fct_senior_singles_matches. Check source mart SQL.',
}}) }}

-- Assert that non-standard deciding-game rules only appear on compatible
-- best-of formats: 'start_6_6' on Bo5/Bo7 (T.League R1-R4),
-- 'first_to_6_sd' on Bo3/Bo5/Bo7 (ETTU club Bo5, Polish Superliga Bo5 and
-- 2026-2027 Men R5 Bo3 with 6-point sudden-death 3rd set),
-- 'first_to_7_sd' on Bo3/Bo5/Bo7 (Russian PLNT Premier & Super League Bo5
-- Game 5 played first-to-7 sudden death), and 'first_to_6_deuce' on
-- Bo3/Bo5/Bo7 (Korean KTTP Pro League Bo5 Game 5 played first-to-6 win-by-2).
-- Never on best_of = 1 or fixed_*_games formats.
select
    match_sk,
    source_system,
    match_format,
    best_of,
    decider_game_rule
from {{ ref('fct_senior_singles_matches') }}
where
    (
        decider_game_rule = 'start_6_6'
        and (
            best_of is null
            or best_of not in (5, 7)
            or match_format not in ('best_of_5', 'best_of_7')
        )
    )
    or (
        decider_game_rule in ('first_to_6_sd', 'first_to_7_sd', 'first_to_6_deuce')
        and (
            best_of is null
            or best_of not in (3, 5, 7)
            or match_format not in ('best_of_3', 'best_of_5', 'best_of_7')
        )
    )
    or decider_game_rule not in (
        'standard',
        'start_6_6',
        'first_to_6_sd',
        'first_to_7_sd',
        'first_to_6_deuce'
    )
