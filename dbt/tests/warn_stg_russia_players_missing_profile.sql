{{ config(severity='warn') }}

-- Surface any Russian singles player missing a fetched bio row in
-- ingest_russia.fntr_players_raw.
select
    player_id,
    player_name,
    name_ru,
    gender,
    first_match_date,
    latest_match_date
from {{ ref('stg_russia__players') }}
where not has_fntr_profile
