{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL Damen season + competition events dimension (up to 2 events per season:
-- '1. Bundesliga Damen <season>' and 'DTTB-Pokal Damen <season>'), mirroring
-- marts_wtt.dim_events and marts_ttbl.dim_events for unified marts.dim_events.
with event_bounds as (
    select
        source_event_id,
        season,
        competition_type,
        min(start_date_local)::date as start_date,
        max(start_date_local)::date as end_date,
        bool_or(has_rubbers) as has_matches,
        bool_or(has_match_detail) as has_match_details
    from {{ ref('stg_ttbl_damen__ties') }}
    group by
        source_event_id,
        season,
        competition_type
    having min(start_date_local) is not null
)

select
    {{ surrogate_key("'ttbl_damen'", ['source_event_id']) }} as event_sk,
    'ttbl_damen'::text as source_system,
    source_event_id,
    case
        when competition_type = 'ligen' then '1. Bundesliga Damen ' || season
        when competition_type = 'pokalspiele' then 'DTTB-Pokal Damen ' || season
    end as event_name,
    case
        when competition_type = 'ligen' then 'National League'
        when competition_type = 'pokalspiele' then 'National Cup'
    end as event_type,
    case
        when competition_type = 'ligen' then '1. Bundesliga Damen'
        when competition_type = 'pokalspiele' then 'DTTB-Pokal Damen'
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
from event_bounds
