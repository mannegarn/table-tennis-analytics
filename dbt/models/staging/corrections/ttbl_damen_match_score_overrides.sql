-- Active TTBL Damen singles rubber overrides from corrections.league_match_score.
select
    match_key as rubber_id,
    tie_id as meeting_id,
    rubber_ordinal as rubber_index,
    overall_scores,
    results_game_scores,
    result_code,
    note as notes
from {{ source('corrections', 'league_match_score') }}
where
    source_system = 'ttbl_damen'
    and status = 'active'
