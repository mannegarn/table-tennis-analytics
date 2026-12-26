{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'More than one singles Final (round_code = F) appeared in the same Korea (event_sk, gender_category); check Nationals split merging or dual-bracket event splitting in stg_korea__events.sql.'
}}) }}

-- Ensure at most 1 standalone singles Final per (event_sk, gender_category)
-- so ongoing events pass (0 Finals) while catching duplicate Finals from
-- unmerged Nationals main+본선 pairs or unsplit dual-bracket events.
select
    event_sk,
    source_event_id,
    gender_category,
    count(*) as final_count
from {{ ref('korea__fct_senior_singles_matches') }}
where
    not is_team_rubber
    and round_code = 'F'
group by
    event_sk,
    source_event_id,
    gender_category
having count(*) > 1
