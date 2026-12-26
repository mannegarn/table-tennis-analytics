{{ config(severity='warn') }}

select
    player_id,
    player_slug,
    player_name,
    gender,
    singles_rubbers_played
from {{ ref('stg_ukraine__players') }}
where not has_overview_payload
