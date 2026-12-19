-- Active WTT match score overrides from corrections.wtt_match_score.
select
    event_id::integer as event_id,
    document_code,
    overall_scores,
    results_game_scores,
    note as notes
from {{ source('corrections', 'wtt_match_score') }}
where status = 'active'
