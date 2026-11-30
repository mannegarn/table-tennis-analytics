-- Verify every card in a rubber's cards array is attributed to Home or Away.
select
    rubber_id,
    match_id,
    rubber_index,
    cards_total_count,
    home_yellow_cards,
    away_yellow_cards,
    home_yellow_red_cards,
    away_yellow_red_cards
from {{ ref('stg_ttbl__rubbers') }}
where
    home_yellow_cards
    + away_yellow_cards
    + home_yellow_red_cards
    + away_yellow_red_cards <> cards_total_count
