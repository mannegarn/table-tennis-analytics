{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL competition-season events dimension (1 row per Bundesliga season and
-- 1 row per DTTB-Pokal Herren season with scheduled ties), mirroring
-- marts_wtt.dim_events for unified marts.dim_events compatibility.
with season_bounds as (
    select
        competition,
        source_event_id,
        season,
        min(start_date_local)::date as start_date,
        max(start_date_local)::date as end_date,
        bool_or(has_rubbers) as has_matches,
        bool_or(has_match_detail) as has_match_details
    from {{ ref('stg_ttbl__ties') }}
    group by
        competition,
        source_event_id,
        season
    having min(start_date_local) is not null
)

select
    {{ surrogate_key("'ttbl'", ['source_event_id']) }} as event_sk,
    'ttbl'::text as source_system,
    source_event_id,
    case
        when competition = 'pokal' then 'DTTB-Pokal Herren ' || season
        else 'TTBL ' || season
    end as event_name,
    case
        when competition = 'pokal' then 'National Cup'::text
        else 'National League'::text
    end as event_type,
    case
        when competition = 'pokal' then 'DTTB-Pokal Herren'::text
        else '1. Bundesliga'::text
    end as event_tier_name,
    split_part(season, '-', 1)::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    'Germany'::text as country,
    null::text as city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors
from season_bounds
