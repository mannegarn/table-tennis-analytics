{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged German National Championships editions (1 row per event_year).
select
    event_year,
    event_year::text as source_event_id,
    'German National Championships ' || event_year::text as event_name,
    btrim(mktt_id) as mktt_id,
    btrim(subdir) as subdir,
    edition_number,
    btrim(edition_label) as edition_label,
    btrim(city) as city,
    least(start_date, end_date) as start_date,
    greatest(start_date, end_date) as end_date,
    last_updated_at,
    is_current_edition,
    first_seen_at,
    last_seen_at
from {{ source('germany_dm', 'edition_targets') }}
