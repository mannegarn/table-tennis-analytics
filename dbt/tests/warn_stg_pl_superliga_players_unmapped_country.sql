{{ config(severity='warn') }}

-- Surface any upstream Polish country_name_pl that did not map to a 3-letter
-- IOC country_code in stg_pl_superliga__players so future seasons never drop
-- new nationalities silently.
select
    player_id,
    player_name,
    season,
    country_name_pl
from {{ ref('stg_pl_superliga__players') }}
where
    country_name_pl is not null
    and country_code is null
