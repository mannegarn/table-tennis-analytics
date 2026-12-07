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

-- Master T.League match dimension covering all unpacked T.League rubbers
-- (singles and doubles, Finished and Inactive, including dummy-slot walkovers),
-- mirroring marts_wtt.dim_matches, marts_ttbl.dim_matches, and
-- marts_ttbl_damen.dim_matches.
select
    {{ surrogate_key("'tleague'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'tleague'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    case
        when r.gender = 'M' then 'men'::text
        else 'women'::text
    end as gender_category,
    case
        when r.gender = 'M' then 'Men''s Team'::text
        else 'Women''s Team'::text
    end as sub_event_type,
    case
        when r.stage = 'PlayOff' then 'T.League Play-Off'::text
        else 'T.League'::text
    end as sub_event_name,
    t.home_team_name || ' vs ' || t.away_team_name as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    case
        when r.stage = 'PlayOff' and t.round_label = 'SF' then 'SFNL'
        when r.stage = 'PlayOff' and t.round_label = 'F' then 'FNL-'
        else 'LEAG'
    end as raw_round_token,
    case
        when r.stage = 'PlayOff' and t.round_label = 'SF' then 'SF'
        when r.stage = 'PlayOff' and t.round_label = 'F' then 'F'
        else 'LEAGUE'
    end as round_code,
    coalesce(t.round_label, r.stage) as round_name,
    case
        when r.stage = 'PlayOff' then 'knockout'
        else 'league'
    end as round_stage,
    case
        when r.stage = 'PlayOff' and t.round_label = 'SF' then 80::smallint
        when r.stage = 'PlayOff' and t.round_label = 'F' then 90::smallint
        else 20::smallint
    end as round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    case
        when
            t.match_date_local is not null
            and t.start_time_local ~ '^[0-9]{2}:[0-9]{2}$'
            then (
                (t.match_date_local::text || ' ' || t.start_time_local)::timestamp
                at time zone 'Asia/Tokyo'
            )
        when t.match_date_local is not null
            then (t.match_date_local::timestamp at time zone 'Asia/Tokyo')
    end as start_date_utc,
    case
        when
            t.match_date_local is not null
            and t.start_time_local ~ '^[0-9]{2}:[0-9]{2}$'
            then (t.match_date_local::text || ' ' || t.start_time_local)::timestamp
        when t.match_date_local is not null
            then t.match_date_local::timestamp
    end as start_date_local,
    t.venue as venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'
        else 'INACTIVE'
    end as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary
from {{ ref('stg_tleague__rubbers') }} as r
inner join {{ ref('stg_tleague__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('tleague__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
