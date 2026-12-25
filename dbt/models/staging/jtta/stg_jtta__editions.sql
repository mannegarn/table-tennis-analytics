{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged All-Japan Table Tennis Championships editions (1 row per fiscal_year).
select
    fiscal_year,
    event_year,
    event_year::text as source_event_id,
    'All-Japan Championships ' || event_year::text as event_name,
    btrim(edition_label) as edition_label,
    least(start_date, end_date) as start_date,
    greatest(start_date, end_date) as end_date,
    is_current_edition,
    first_seen_at,
    last_seen_at
from {{ source('jtta', 'edition_targets') }}
