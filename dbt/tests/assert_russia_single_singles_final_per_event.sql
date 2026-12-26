{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'More than one non-team singles Final (round_code = F) appeared in the same Russia (event_sk, gender_category); check consolation/placement bracket round mapping in stg_russia__fntr_final_games.'
}}) }}

-- Ensure at most 1 standalone singles Final per (event_sk, gender_category)
-- so recent.py singles_titles() and clutch.py stay deterministic.
select
    event_sk,
    source_event_id,
    gender_category,
    count(*) as final_count
from {{ ref('russia__fct_senior_singles_matches') }}
where
    not is_team_rubber
    and round_code = 'F'
group by
    event_sk,
    source_event_id,
    gender_category
having count(*) > 1
