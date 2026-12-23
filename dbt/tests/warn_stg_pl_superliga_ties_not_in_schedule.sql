{{ config(severity='warn') }}

-- Surface any matches_raw protocol row whose match_id is no longer present in
-- schedules_raw (e.g. PZTS temporarily edited or removed a schedule entry).
select
    tie_id,
    match_id,
    league_id,
    season,
    division,
    tie_state
from {{ ref('stg_pl_superliga__ties') }}
where not is_in_schedule
