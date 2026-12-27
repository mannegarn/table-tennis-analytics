{{ config(severity='warn') }}

-- Surface any upstream Spanish eqdat= NACIONALIDAD value (outside the explicit
-- generic foreign catch-all buckets OTRO PAIS ETTU, OTRO PAIS EXT.,
-- EXTRANJERA, and COMUNITARIA) that did not map to a 3-letter IOC country_code
-- in stg_spain__players so future seasons never drop new nationalities silently.
select
    player_id,
    player_name,
    raw_name,
    nacionalidad_raw,
    latest_team_name
from {{ ref('stg_spain__players') }}
where
    nacionalidad_raw is not null
    and not is_generic_foreign_nationality
    and country_code is null
