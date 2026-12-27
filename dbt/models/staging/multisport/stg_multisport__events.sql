{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Multi-Sport Games and European continental events (1 row per active
-- non-superseded event_key from ingest_multisport.event_targets joined to
-- ingest_multisport.pages_raw). Normalizes 2-letter catalog continent codes
-- (AS/EU/AM/AF/OC) to lowercase slugs matching marts.dim_events.
with active_pages as (
    select
        t.page_key,
        t.event_key,
        btrim(t.event_name) as event_name,
        btrim(t.event_type) as event_type,
        btrim(t.city) as city,
        btrim(t.country) as country,
        upper(btrim(t.continent_code)) as continent_code_raw,
        btrim(t.timezone) as timezone,
        t.event_start_date,
        t.event_end_date,
        r.page_key as fetched_page_key,
        r.fetched_at
    from {{ source('multisport', 'event_targets') }} as t
    left join {{ source('multisport', 'pages_raw') }} as r
        on t.page_key = r.page_key
    where
        t.is_active
        and t.superseded_by is null
),

grouped as (
    select
        event_key,
        min(event_name) as event_name,
        min(event_type) as event_type,
        min(city) as city,
        min(country) as country,
        min(continent_code_raw) as continent_code_raw,
        min(timezone) as timezone,
        min(event_start_date) as event_start_date,
        max(event_end_date) as event_end_date,
        count(fetched_page_key)::integer as page_count,
        count(page_key)::integer as target_page_count,
        max(fetched_at) as fetched_at
    from active_pages
    group by event_key
)

select
    event_key,
    event_key as source_event_id,
    event_name,
    event_type,
    city,
    country,
    continent_code_raw,
    case continent_code_raw
        when 'AS' then 'asia'::text
        when 'EU' then 'europe'::text
        when 'AM' then 'americas'::text
        when 'AF' then 'africa'::text
        when 'OC' then 'oceania'::text
        else lower(continent_code_raw)
    end as continent_code,
    timezone,
    event_start_date,
    event_end_date,
    extract(year from event_start_date)::integer as event_year,
    extract(year from event_start_date)::integer::text as season,
    page_count,
    target_page_count,
    fetched_at
from grouped
