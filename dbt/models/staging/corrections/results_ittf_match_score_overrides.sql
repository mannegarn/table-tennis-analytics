-- Active results.ittf.com senior singles match and team-rubber overrides from
-- corrections.league_match_score.
select
    match_key as rubber_id,
    tie_id,
    rubber_ordinal as rubber_number,
    overall_scores,
    results_game_scores,
    result_code,
    note as notes
from {{ source('corrections', 'league_match_score') }}
where
    source_system = 'results_ittf'
    and status = 'active'
