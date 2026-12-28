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

-- Master Korean match dimension covering all staged KSOC and KTTP senior
-- singles matches (including scheduled/live slots and any quarantined rows
-- for audit traceability).
select
    {{ surrogate_key("'korea'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'korea'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    case when r.is_team_rubber then r.tie_id end as parent_document_code,
    case when r.is_team_rubber then r.rubber_number end as rubber_number,
    null::bigint as source_match_id,
    coalesce(r.discipline, 'singles'::text) as discipline,
    r.is_team_rubber,
    r.gender_category,
    case
        when r.discipline = 'singles' and r.gender_category = 'men'
            then 'Men''s Singles'::text
        when r.discipline = 'singles' and r.gender_category = 'women'
            then 'Women''s Singles'::text
        else 'Singles'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    coalesce(r.round_label, ev.event_name) as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    r.round_label as raw_round_token,
    r.round_code,
    case r.round_code
        when 'GROUP' then coalesce(r.round_label, 'Group Stage'::text)
        when 'QUAL' then coalesce(r.round_label, 'Qualifying'::text)
        when 'PLAYOFF' then coalesce(r.round_label, 'Playoff'::text)
        when 'PLACEMENT' then 'Placement Match'::text
        when 'R128' then 'Round of 128'::text
        when 'R64' then 'Round of 64'::text
        when 'R32' then 'Round of 32'::text
        when 'R16' then 'Round of 16'::text
        when 'QF' then 'Quarterfinal'::text
        when 'SF' then 'Semifinal'::text
        when 'BRONZE' then 'Bronze Medal Match'::text
        when 'F' then 'Final'::text
        else coalesce(r.round_label, r.round_code)
    end as round_name,
    r.round_stage,
    r.round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    r.start_date_utc,
    r.start_date_local,
    null::text as venue_name,
    r.table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        when r.is_live then 'LIVE'::text
        else 'SCHEDULED'::text
    end as result_status,
    r.is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.upstream_source,
    r.competition_family,
    r.season,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    r.is_cross_gender,
    r.is_self_match,
    r.is_default_upstream,
    r.match_date_local,
    r.home_team_name,
    r.away_team_name,
    r.home_player_1_id,
    r.away_player_1_id,
    (
        ev.is_mart_excluded
        or {{ is_excluded_mart_round_stage('korea', 'r.round_stage') }}
    ) as is_mart_excluded
from {{ ref('stg_korea__rubbers') }} as r
inner join {{ ref('korea__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
