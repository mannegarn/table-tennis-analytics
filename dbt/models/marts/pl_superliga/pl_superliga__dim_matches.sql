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

-- Master Polish Superliga/Ekstraklasa match dimension covering all unpacked
-- rubbers with valid discipline (singles and doubles; Finished, Live, and
-- Inactive), mirroring marts_wtt.dim_matches, marts_ttbl.dim_matches,
-- marts_ttbl_damen.dim_matches, marts_tleague.dim_matches, and
-- marts_ettu.dim_matches while keeping Polish club equipment, referees, cards,
-- verification, and notes on the source mart.
select
    {{ surrogate_key("'pl_superliga'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'pl_superliga'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    r.match_id::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    r.gender as gender_category,
    case r.gender
        when 'men' then 'Men''s Team'::text
        when 'women' then 'Women''s Team'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    case
        when
            t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        else t.section_title
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    t.raw_round_token,
    coalesce(t.round_code, 'LEAGUE') as round_code,
    t.round_name,
    t.round_stage,
    t.round_order,
    null::smallint as group_number,
    case
        when t.tie_number ~ '^[0-9]+$' and char_length(t.tie_number) <= 9
            then t.tie_number::integer
    end as match_number_in_round,
    coalesce(
        t.match_start_utc,
        t.match_date_local::timestamp at time zone 'Europe/Warsaw'
    ) as start_date_utc,
    coalesce(
        t.match_datetime_local,
        t.match_date_local::timestamp
    ) as start_date_local,
    t.venue_address as venue_name,
    null::text as table_name,
    r.table_number,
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
    r.division,
    r.season,
    t.section_title,
    t.stage,
    t.round_number,
    r.match_order_number,
    r.match_format,
    r.best_of,
    r.has_6pt_decider_rule,
    r.has_10_10_sudden_death_rule,
    r.decider_game_rule,
    t.home_team_id,
    t.home_team_name,
    t.away_team_id,
    t.away_team_name,
    t.is_verified,
    t.is_admin_overturned_tie,
    t.referees,
    t.cards_raw,
    t.notes,
    t.venue_address,
    t.home_table_model,
    t.home_ball_model,
    t.home_flooring
from {{ ref('stg_pl_superliga__rubbers') }} as r
inner join {{ ref('stg_pl_superliga__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('pl_superliga__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
