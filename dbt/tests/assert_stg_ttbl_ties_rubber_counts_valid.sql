-- Ensure deduplicated rubber totals per tie never exceed 5 rubbers and resolve a winner.
select
    match_id,
    season,
    match_state,
    has_rubbers,
    home_rubbers_won,
    away_rubbers_won,
    winner_side
from {{ ref('stg_ttbl__ties') }}
where
    home_rubbers_won + away_rubbers_won > 5
    or (
        match_state = 'Finished'
        and has_rubbers
        and winner_side is null
    )
