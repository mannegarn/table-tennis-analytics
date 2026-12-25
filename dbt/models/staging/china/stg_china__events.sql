{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Chinese domestic events (1 row per event_key across National Games,
-- All-China Championships, and CTTSL).
select
    t.event_key,
    t.event_key as source_event_id,
    t.upstream_source,
    t.competition_type,
    t.season::smallint as season,
    t.event_name,
    t.gender_scope,
    t.source_identifier,
    t.start_date,
    t.end_date,
    t.country,
    t.city,
    t.is_first_to_8_games,
    t.is_current_season,
    t.is_active,
    t.stage_dates,
    (r.event_key is not null) as is_collected,
    coalesce(r.received_count, 0) as raw_match_count,
    r.fetched_at
from {{ source('china', 'event_targets') }} as t
left join {{ source('china', 'events_raw') }} as r
    on t.event_key = r.event_key
where t.is_active
