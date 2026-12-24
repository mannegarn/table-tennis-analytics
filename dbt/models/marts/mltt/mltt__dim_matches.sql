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

-- Master MLTT match dimension covering all unpacked rubbers with valid
-- discipline (singles and doubles, INCLUDING Season 2 cross-gender M-vs-F
-- singles and asymmetric doubles where is_cross_gender = true; Finished, Live,
-- and Inactive), mirroring other source dim_matches tables while preserving
-- MLTT cross-gender flags, slot names, team scores, and Golden Game details
-- on the source mart. Unified marts.dim_matches filters out is_cross_gender.
select
    {{ surrogate_key("'mltt'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'mltt'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    t.upstream_match_number as source_match_id,
    case
        when
            r.discipline = 'doubles'
            and r.gender_category = 'mixed'
            and not r.is_cross_gender
            then 'mixed_doubles'::text
        else r.discipline
    end as discipline,
    true as is_team_rubber,
    r.gender_category,
    'Mixed Team'::text as sub_event_type,
    case
        when r.is_championship_weekend then 'MLTT Championship'::text
        else 'MLTT'::text
    end as sub_event_name,
    case
        when
            t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        else coalesce(t.venue_label, ev.event_name)
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    t.raw_round_token,
    t.round_code,
    t.round_name,
    t.round_stage,
    t.round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    coalesce(
        t.match_start_utc,
        coalesce(t.match_datetime_local, t.match_date_local::timestamp) at time zone 'UTC'
    ) as start_date_utc,
    coalesce(
        t.match_datetime_local,
        t.match_date_local::timestamp,
        (t.match_start_utc at time zone 'UTC')
    ) as start_date_local,
    t.venue_label as venue_name,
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
    r.is_cross_gender,
    r.slot_name,
    r.season,
    r.season_number,
    r.is_championship_weekend,
    r.stage,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    t.home_team_id,
    t.home_team_name,
    t.away_team_id,
    t.away_team_name,
    t.home_team_score,
    t.away_team_score,
    t.home_golden_game_points,
    t.away_golden_game_points,
    t.home_golden_game_score,
    t.away_golden_game_score,
    t.golden_game_winner_side,
    t.is_team_walkover
from {{ ref('stg_mltt__rubbers') }} as r
inner join {{ ref('stg_mltt__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('mltt__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
