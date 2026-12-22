{{ config(severity='warn') }}

-- Surface any upstream ETTU country_name that did not map to a 3-letter IOC
-- country_code in stg_ettu__players so future events never drop new countries.
select
    player_id,
    player_name,
    country_name
from {{ ref('stg_ettu__players') }}
where
    country_name is not null
    and country_code is null
