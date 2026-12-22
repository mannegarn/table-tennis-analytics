-- Active ETTU singles match/rubber overrides from corrections.league_match_score.
select
    match_key as rubber_id,
    tie_id,
    rubber_ordinal,
    overall_scores,
    results_game_scores,
    result_code,
    note as notes
from {{ source('corrections', 'league_match_score') }}
where
    source_system = 'ettu'
    and status = 'active'
