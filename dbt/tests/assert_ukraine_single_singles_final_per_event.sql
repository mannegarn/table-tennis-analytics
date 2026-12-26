{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'More than one non-team singles Final (round_code = F) appeared in the same Ukraine (event_sk, gender_category); check olympic bracket round mapping.'
}}) }}

-- Ensure at most 1 standalone singles Final per (event_sk, gender_category)
-- so recent.py singles_titles() and unlikely_winners.py stay deterministic.
select
    event_sk,
    source_event_id,
    gender_category,
    count(*) as final_count
from {{ ref('ukraine__fct_senior_singles_matches') }}
where
    not is_team_rubber
    and round_code = 'F'
group by
    event_sk,
    source_event_id,
    gender_category
having count(*) > 1
