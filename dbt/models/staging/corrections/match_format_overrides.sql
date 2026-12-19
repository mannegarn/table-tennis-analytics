-- Active WTT match format overrides from corrections.wtt_match_format.
select
    override_id,
    event_id::integer as event_id,
    discipline,
    is_team_rubber,
    round_code,
    document_code,
    match_format,
    best_of::integer as best_of,
    scheduled_games::integer as scheduled_games,
    scoring_rule,
    note as notes
from {{ source('corrections', 'wtt_match_format') }}
where status = 'active'
