{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged USA National Championships and US Open editions (1 row per Omnipong
-- tournament_id). Derives canonical event_name, event_type, event_tier_name,
-- and host IANA timezone from US state code so estimated match timestamps cap
-- against fetched_at in the tournament's local timezone.
select
    tournament_id,
    tournament_id::text as source_event_id,
    event_family,
    event_year::smallint as event_year,
    case event_family
        when 'us_nationals'
            then 'US National Championships ' || event_year::text
        when 'us_open'
            then 'US Open ' || event_year::text
    end as event_name,
    case event_family
        when 'us_nationals' then 'National Championships'::text
        when 'us_open' then 'National Open'::text
    end as event_type,
    case event_family
        when 'us_nationals' then 'US National Championships'::text
        when 'us_open' then 'US Open'::text
    end as event_tier_name,
    btrim(tournament_name) as tournament_name,
    nullif(btrim(city), '') as city,
    upper(nullif(btrim(state), '')) as state,
    case upper(nullif(btrim(state), ''))
        when 'CA' then 'America/Los_Angeles'::text
        when 'NV' then 'America/Los_Angeles'::text
        when 'OR' then 'America/Los_Angeles'::text
        when 'WA' then 'America/Los_Angeles'::text
        when 'AZ' then 'America/Phoenix'::text
        when 'CO' then 'America/Denver'::text
        when 'ID' then 'America/Denver'::text
        when 'MT' then 'America/Denver'::text
        when 'NM' then 'America/Denver'::text
        when 'UT' then 'America/Denver'::text
        when 'WY' then 'America/Denver'::text
        when 'AL' then 'America/Chicago'::text
        when 'AR' then 'America/Chicago'::text
        when 'IA' then 'America/Chicago'::text
        when 'IL' then 'America/Chicago'::text
        when 'KS' then 'America/Chicago'::text
        when 'LA' then 'America/Chicago'::text
        when 'MN' then 'America/Chicago'::text
        when 'MO' then 'America/Chicago'::text
        when 'MS' then 'America/Chicago'::text
        when 'ND' then 'America/Chicago'::text
        when 'NE' then 'America/Chicago'::text
        when 'OK' then 'America/Chicago'::text
        when 'SD' then 'America/Chicago'::text
        when 'TN' then 'America/Chicago'::text
        when 'TX' then 'America/Chicago'::text
        when 'WI' then 'America/Chicago'::text
        when 'HI' then 'Pacific/Honolulu'::text
        when 'AK' then 'America/Anchorage'::text
        else 'America/New_York'::text
    end as event_timezone,
    least(start_date, end_date) as start_date,
    greatest(start_date, end_date) as end_date,
    nullif(btrim(ball_info), '') as ball_info,
    has_results_link,
    is_current_edition,
    first_seen_at,
    last_seen_at
from {{ source('usa', 'tournament_targets') }}
