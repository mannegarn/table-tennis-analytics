{{ config(severity='warn') }}

select
    player_id,
    player_name,
    gender,
    ittf_id
from {{ ref('stg_ukraine__players') }}
where has_conflicting_ittf_ids
