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

-- Master Ukrainian match catalog covering all non-cloned, non-0-0 singles
-- matches and team rubbers (including walkovers, null-player quarantined rows,
-- and any cross-gender or invalid rows for audit traceability).
select
    {{ surrogate_key("'ukraine'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'ukraine'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.parent_document_code,
    r.rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    r.is_team_rubber,
    r.gender_category,
    case
        when r.is_team_rubber and r.gender_category = 'men' then 'Men''s Team'::text
        when r.is_team_rubber and r.gender_category = 'women' then 'Women''s Team'::text
        when r.gender_category = 'men' then 'Men''s Singles'::text
        else 'Women''s Singles'::text
    end as sub_event_type,
    coalesce(r.series_name, ev.event_tier_name) as sub_event_name,
    case
        when
            r.is_team_rubber
            and r.home_team_name is not null
            and r.away_team_name is not null
            then r.home_team_name || ' vs ' || r.away_team_name
        else ev.event_name
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    coalesce(r.draw_name, r.round_name) as raw_round_token,
    r.round_code,
    r.round_name,
    r.round_stage,
    r.round_order,
    null::smallint as group_number,
    r.match_index as match_number_in_round,
    r.start_date_utc,
    r.start_date_local,
    r.venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        else 'INVALID'::text
    end as result_status,
    false as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.tournament_slug,
    r.series_slug,
    r.season,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    r.is_cross_gender,
    r.is_self_match,
    r.is_walkover,
    r.home_team_name,
    r.away_team_name,
    r.home_player_1_id,
    r.away_player_1_id,
    (
        ev.is_mart_excluded
        or {{ is_excluded_mart_round_stage('ukraine', 'r.round_stage') }}
    ) as is_mart_excluded
from {{ ref('stg_ukraine__rubbers') }} as r
inner join {{ ref('ukraine__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
