{{ config(severity='warn') }}

-- Surface any results.ittf.com player_id observed in both Men's and Women's
-- senior draws so upstream wrong-gender entries are triaged.
select
    player_id,
    player_name,
    gender as resolved_gender,
    country_code,
    distinct_gender_count
from {{ ref('stg_results_ittf__players') }}
where distinct_gender_count > 1
