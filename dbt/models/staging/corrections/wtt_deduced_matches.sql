-- Active bracket-deduced missing WTT senior singles matches from
-- corrections.wtt_deduced_match.
select
    event_id::integer as event_id,
    document_code,
    gender_category,
    raw_round_token,
    match_date,
    match_format,
    best_of,
    p1_player_id,
    p2_player_id,
    winner_side,
    note as notes
from {{ source('corrections', 'wtt_deduced_match') }}
where status = 'active'
