{{ config(severity='warn') }}

-- Surface any active KTTP Pro League competition missing from the verified
-- official date map in stg_korea__events.sql (so new future KTTP stops get
-- exact event dates and cities mapped promptly).
select
    source_event_id,
    event_name,
    event_year,
    start_date,
    end_date
from {{ ref('stg_korea__events') }}
where
    upstream_source = 'kttp'
    and is_unmapped_kttp_date
