{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- ITTF-hosted senior tournament events dimension (1 row per active
-- results.ittf.com event), mirroring other source dim_events tables for
-- unified marts.dim_events while retaining Bornan competition metadata.
with match_flags as (
    select
        source_event_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_results_ittf__rubbers') }}
    group by source_event_id
)

select
    {{ surrogate_key("'results_ittf'", ['e.source_event_id']) }} as event_sk,
    'results_ittf'::text as source_system,
    e.source_event_id,
    e.event_name,
    case e.competition_family
        when 'continental_championships' then 'Continental Championships'::text
        when 'continental_cup' then 'Continental Cups'::text
        when 'regional_championships' then 'Regional Championships'::text
        when 'olympic_qualification' then 'Olympic Qualification'::text
        when 'wttc_qualification' then 'WTTC Qualification'::text
        when 'multi_sport_games' then 'Multi-Sport Games'::text
        when 'international_open' then 'ITTF International Open'::text
    end as event_type,
    case e.competition_family
        when 'continental_championships' then 'Continental Championships'::text
        when 'continental_cup' then 'Continental Cups'::text
        when 'regional_championships' then 'Regional Championships'::text
        when 'olympic_qualification' then 'Olympic Qualification'::text
        when 'wttc_qualification' then 'WTTC Qualification'::text
        when 'multi_sport_games' then 'Multi-Sport Games'::text
        when 'international_open' then 'ITTF International Open'::text
    end as event_tier_name,
    e.event_year,
    e.start_date,
    e.end_date,
    case
        when e.start_date <= e.end_date then (e.end_date - e.start_date + 1)::integer
    end as duration_days,
    e.country,
    e.city,
    e.continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(mf.has_matches, false) as has_matches,
    coalesce(mf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    e.competition_family,
    e.upstream_source,
    e.wtt_event_id,
    e.logo_country_code,
    e.location,
    e.season
from {{ ref('stg_results_ittf__events') }} as e
left join match_flags as mf
    on e.source_event_id = mf.source_event_id
