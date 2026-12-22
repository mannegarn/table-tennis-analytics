{{ config(severity='warn') }}

-- Surface any non-null ETTU venue_timezone string that fell back to the default
-- Europe/Berlin timezone so new regional timezones get explicit IANA mappings.
select
    tie_id,
    event_id,
    venue_name,
    venue_timezone,
    iana_timezone
from {{ ref('stg_ettu__ties') }}
where not is_recognized_timezone
