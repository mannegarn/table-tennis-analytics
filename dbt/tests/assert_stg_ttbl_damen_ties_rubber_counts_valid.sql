-- Ensure deduplicated rubber totals per tie stay within competition bounds
-- (<= 10 for ligen, <= 5 for pokalspiele) and resolve a winner or Draw.
select
    meeting_id,
    season,
    competition_type,
    meeting_state,
    has_rubbers,
    team_home_wo,
    team_guest_wo,
    finished_rubber_count,
    home_rubbers_won,
    away_rubbers_won,
    winner_side
from {{ ref('stg_ttbl_damen__ties') }}
where
    (
        competition_type = 'ligen'
        and home_rubbers_won + away_rubbers_won > 10
    )
    or (
        competition_type = 'pokalspiele'
        and home_rubbers_won + away_rubbers_won > 5
    )
    or (
        (lower(coalesce(meeting_state, '')) = 'done' or is_meeting_complete)
        and (finished_rubber_count > 0 or team_home_wo or team_guest_wo)
        and winner_side is null
    )
