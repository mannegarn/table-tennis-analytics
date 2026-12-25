-- Active WTT per-match player-ID overrides from corrections.wtt_match_player.
select
    event_id::integer as event_id,
    document_code,
    player_side,
    wrong_player_id,
    correct_player_id,
    note as notes
from {{ source('corrections', 'wtt_match_player') }}
where status = 'active'
