{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A Finished TTBL tie older than 7 days has a match detail payload but no '
        'Finished rubbers. Collect its official click-TT report into '
        'ingest_ttbl.clicktt_matches_raw, or fix the rubber unpacking in '
        'dbt/models/staging/ttbl/stg_ttbl__rubbers.sql.'
    )
}}) }}

-- Verify every Finished TTBL tie with a matches_raw payload, older than 7 days,
-- has at least one Finished rubber (from matches_raw or the click-TT fallback).
-- The 7-day grace leaves room for upstream to fill in a just-played tie.
select
    match_id,
    competition,
    season,
    gameday_index,
    gameday_name,
    gameday_type,
    start_date_local,
    home_team_name,
    away_team_name,
    rubber_count,
    finished_rubber_count
from {{ ref('stg_ttbl__ties') }}
where
    match_state = 'Finished'
    and has_match_detail
    and start_date_local < current_date - interval '7 days'
    and finished_rubber_count = 0
