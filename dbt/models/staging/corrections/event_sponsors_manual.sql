-- Active verified WTT event equipment sponsors from corrections.event_sponsor.
select
    event_id::integer as event_id,
    ball_sponsor,
    table_sponsor,
    null::date as start_date,
    null::text as event_name,
    table_sponsor_source
from {{ source('corrections', 'event_sponsor') }}
where status = 'active'
