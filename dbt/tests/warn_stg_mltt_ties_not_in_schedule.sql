{{ config(severity='warn') }}

-- Surface any matches_raw row whose match_id is no longer present in
-- schedule_matches_raw (e.g. upstream temporarily edited a schedule payload).
select
    tie_id,
    schedule_id,
    season,
    match_date_local as match_date,
    tie_state
from {{ ref('stg_mltt__ties') }}
where not is_in_schedule
