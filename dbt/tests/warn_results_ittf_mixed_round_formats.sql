{{ config(severity='warn', meta={'review_ui_fix': {
    'kind': 'score',
    'source_system': 'results_ittf',
    'hint': 'Rating-eligible results.ittf.com matches in the same event/gender/round disagree on best_of (e.g. a Bo5 score inside a Bo7 knockout round or a 4-0 typo in a Bo5 group). Inspect raw Bornan JSON and override corrupted matches in corrections.league_match_score.',
}}) }}

-- Warn whenever rating-eligible results.ittf.com senior singles matches in the
-- same (source_event_id, gender_category, round_code, is_team_rubber) bucket
-- disagree on best_of, catching future truncated Bo7 scores or 4-0 Bo5 typos.
with rated_rounds as (
    select
        source_event_id,
        gender_category,
        round_code,
        is_team_rubber,
        count(*) as match_count,
        count(distinct best_of) as distinct_best_of_count,
        min(best_of) as min_best_of,
        max(best_of) as max_best_of
    from {{ ref('results_ittf__fct_senior_singles_matches') }}
    where
        is_rating_eligible
        and best_of is not null
    group by
        source_event_id,
        gender_category,
        round_code,
        is_team_rubber
)

select
    source_event_id,
    gender_category,
    round_code,
    is_team_rubber,
    match_count,
    distinct_best_of_count,
    min_best_of,
    max_best_of
from rated_rounds
where distinct_best_of_count > 1
