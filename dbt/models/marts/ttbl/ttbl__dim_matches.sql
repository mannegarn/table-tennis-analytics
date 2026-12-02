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

-- Master TTBL match dimension covering all deduplicated TTBL rubbers (singles
-- and doubles, Finished and Inactive), mirroring marts_wtt.dim_matches.
select
    {{ surrogate_key("'ttbl'", ['r.season', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'ttbl'::text as source_system,
    r.season as source_event_id,
    r.rubber_id as document_code,
    r.match_id as parent_document_code,
    r.rubber_index as rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    'men'::text as gender_category,
    'Men''s Team'::text as sub_event_type,
    t.gameday_name as sub_event_name,
    t.home_team_name || ' vs ' || t.away_team_name as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    case
        when t.gameday_type = 'SemiFinals' then 'SFNL'
        when t.gameday_type = 'Finals' then 'FNL-'
        else 'GD' || lpad(r.gameday_index::text, 2, '0')
    end as raw_round_token,
    case
        when t.gameday_type = 'SemiFinals' then 'SF'
        when t.gameday_type = 'Finals' then 'F'
        else 'LEAGUE'
    end as round_code,
    coalesce(t.gameday_name, t.gameday_type) as round_name,
    case
        when t.gameday_type in ('SemiFinals', 'Finals') then 'knockout'
        else 'league'
    end as round_stage,
    case
        when t.gameday_type = 'SemiFinals' then 80::smallint
        when t.gameday_type = 'Finals' then 90::smallint
        else 20::smallint
    end as round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    t.start_date_utc,
    t.start_date_local,
    t.venue_name,
    null::text as table_name,
    t.table_number,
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
from {{ ref('stg_ttbl__rubbers') }} as r
inner join {{ ref('stg_ttbl__ties') }} as t
    on r.match_id = t.match_id
inner join {{ ref('ttbl__dim_events') }} as ev
    on r.season = ev.source_event_id
