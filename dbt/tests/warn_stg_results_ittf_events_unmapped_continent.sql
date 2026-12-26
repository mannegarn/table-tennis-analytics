{{ config(severity='warn') }}

-- Surface any results.ittf.com event whose host continent_code could not be
-- derived from logo_country_code, location country, or event title.
select
    champ_code,
    event_name,
    location,
    logo_country_code,
    country
from {{ ref('stg_results_ittf__events') }}
where continent_code is null
