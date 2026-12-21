{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'TTBL sent a card type, or a card for a player, that the SQL does not '
        'count yet. Update the card counts in '
        'dbt/models/staging/ttbl/stg_ttbl__rubbers.sql.'
    )
}}) }}

-- Verify every card in a rubber's cards array is attributed to Home or Away.
-- Fails when TTBL sends a new card type or a card whose player is not on
-- either roster; then update the card counts in stg_ttbl__rubbers.
select
    rubber_id,
    match_id,
    rubber_index,
    cards_total_count,
    home_yellow_cards,
    away_yellow_cards,
    home_yellow_red_cards,
    away_yellow_red_cards,
    home_red_cards,
    away_red_cards
from {{ ref('stg_ttbl__rubbers') }}
where
    home_yellow_cards
    + away_yellow_cards
    + home_yellow_red_cards
    + away_yellow_red_cards
    + home_red_cards
    + away_red_cards <> cards_total_count
