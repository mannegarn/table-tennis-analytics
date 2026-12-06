-- Ensure strictly 1 player row per (season, competition_type, person_id, team_id).
select
    season,
    competition_type,
    person_id,
    team_id,
    count(*) as row_count
from {{ ref('stg_ttbl_damen__players') }}
group by
    season,
    competition_type,
    person_id,
    team_id
having count(*) > 1
