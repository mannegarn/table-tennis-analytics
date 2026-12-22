{{ config(
    alias='dim_matches',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk)",
        "create index on {{ this }} (event_sk)",
        "create unique index on {{ this }} (source_system, source_event_id, document_code)",
        "analyze {{ this }}",
    ],
) }}

-- Master ETTU match dimension covering all unpacked ETTU matches and team-tie
-- rubbers (singles, doubles, and mixed doubles; Finished, Live, and Inactive),
-- mirroring marts_wtt.dim_matches, marts_ttbl.dim_matches,
-- marts_ttbl_damen.dim_matches, and marts_tleague.dim_matches while keeping
-- ETTU-specific format and timer attributes on the source mart.
select
    {{ surrogate_key("'ettu'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'ettu'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    case
        when r.is_team_rubber then r.tie_id
    end as parent_document_code,
    case
        when r.is_team_rubber then r.rubber_ordinal
    end as rubber_number,
    r.rubber_id_num as source_match_id,
    r.discipline,
    r.is_team_rubber,
    r.gender_category,
    case
        when r.is_team_rubber and r.gender_category = 'men' then 'Men''s Team'::text
        when r.is_team_rubber and r.gender_category = 'women' then 'Women''s Team'::text
        when r.is_team_rubber and r.gender_category = 'mixed' then 'Mixed Team'::text
        when r.discipline = 'singles' and r.gender_category = 'men' then 'Men''s Singles'::text
        when r.discipline = 'singles' and r.gender_category = 'women' then 'Women''s Singles'::text
        when r.discipline = 'doubles' and r.gender_category = 'men' then 'Men''s Doubles'::text
        when r.discipline = 'doubles' and r.gender_category = 'women' then 'Women''s Doubles'::text
        when r.discipline = 'mixed_doubles' then 'Mixed Doubles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    case
        when
            r.is_team_rubber
            and t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        when t.group_name ilike 'Group %' then t.group_name
        else coalesce(t.round_name, t.group_name)
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    t.raw_round_token,
    t.round_code,
    case
        when t.group_name ilike 'Group %'
            then coalesce(t.group_name || ' - ' || t.round_name, t.group_name)
        else coalesce(t.round_name, t.round_code)
    end as round_name,
    t.round_stage,
    t.round_order,
    case
        when t.group_name ~ '^Group [0-9]+$'
            then substring(t.group_name from '^Group ([0-9]+)$')::smallint
    end as group_number,
    t.tie_order::integer as match_number_in_round,
    case
        when r.is_golden_match and r.sub_scored_at_utc is not null
            then r.sub_scored_at_utc
        else t.start_date_utc
    end as start_date_utc,
    case
        when r.is_golden_match and r.sub_scored_at_utc is not null
            then (r.sub_scored_at_utc at time zone t.iana_timezone)
        else t.start_date_local
    end as start_date_local,
    t.venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'
        when r.game_state = 'Live' then 'LIVE'
        else 'INACTIVE'
    end as result_status,
    (r.game_state = 'Live') as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.competition_family,
    r.season,
    r.is_golden_match,
    r.has_6pt_decider_rule,
    t.group_name,
    t.leg,
    r.last_game_elapsed_seconds
from {{ ref('stg_ettu__rubbers') }} as r
inner join {{ ref('stg_ettu__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('ettu__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
