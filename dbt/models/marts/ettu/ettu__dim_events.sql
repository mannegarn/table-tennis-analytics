{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- ETTU events dimension (1 row per discovered senior ETTU event from ettu.tv),
-- mirroring marts_wtt.dim_events, marts_ttbl.dim_events,
-- marts_ttbl_damen.dim_events, and marts_tleague.dim_events for unified
-- marts.dim_events while retaining ETTU-specific competition metadata.
with event_match_flags as (
    select
        event_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_ettu__rubbers') }}
    group by event_id
),

cleaned_location as (
    select
        e.*,
        case
            when
                not e.is_club_competition
                and e.venue_label is not null
                and e.venue_label
                !~* '(\ymultiple\y|\ytbc\y|\ytbd\y|https?://|^ettu$|^eu$|^europe$)'
                then e.venue_label
        end as usable_venue_label
    from {{ ref('stg_ettu__events') }} as e
),

parsed_location as (
    select
        c.*,
        string_to_array(c.usable_venue_label, ',') as venue_parts
    from cleaned_location as c
)

select
    {{ surrogate_key("'ettu'", ['e.source_event_id']) }} as event_sk,
    'ettu'::text as source_system,
    e.source_event_id,
    e.event_name,
    case
        when
            e.competition_family in (
                'european_individual_championships',
                'european_team_championships'
            )
            then 'Continental Championships'::text
        when e.competition_family = 'europe_top_16'
            then 'Continental Cups'::text
        else 'European Club Competition'::text
    end as event_type,
    case e.competition_family
        when 'european_individual_championships' then 'European Individual Championships'::text
        when 'european_team_championships' then 'European Team Championships'::text
        when 'europe_top_16' then 'Europe Top 16'::text
        when 'champions_league_men' then 'ETTU Champions League Men'::text
        when 'champions_league_women' then 'ETTU Champions League Women'::text
        when 'europe_cup_men' then 'ETTU Europe Cup Men'::text
        when 'europe_cup_women' then 'ETTU Europe Cup Women'::text
    end as event_tier_name,
    extract(year from e.start_date)::smallint as event_year,
    e.start_date,
    e.end_date,
    case
        when e.start_date <= e.end_date then (e.end_date - e.start_date + 1)::integer
    end as duration_days,
    case
        when coalesce(array_length(e.venue_parts, 1), 0) >= 2
            then nullif(btrim(e.venue_parts[array_length(e.venue_parts, 1)]), '')
    end as country,
    case
        when coalesce(array_length(e.venue_parts, 1), 0) >= 2
            then nullif(btrim(e.venue_parts[array_length(e.venue_parts, 1) - 1]), '')
        else e.usable_venue_label
    end as city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    e.competition_family,
    e.season,
    e.is_club_competition,
    e.event_status,
    e.venue_label,
    e.address_label
from parsed_location as e
left join event_match_flags as emf
    on e.event_id = emf.event_id
