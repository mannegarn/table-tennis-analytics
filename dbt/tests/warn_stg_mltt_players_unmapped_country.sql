{{ config(severity='warn') }}

-- Surface any upstream MLTT citizenship name that did not map to a 3-letter
-- IOC country_code in stg_mltt__players so new countries are caught right away.
select
    player_id,
    player_name,
    citizenship
from {{ ref('stg_mltt__players') }}
where
    citizenship is not null
    and country_code is null
