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

-- Master UTT match dimension covering all unpacked rubbers with valid
-- discipline (singles and mixed doubles; Finished, Live, Unplayed, and
-- Invalid, including missing-player rubbers such as S7 TIE 4 M1). Falls back
-- sub_event_description to ev.event_name whenever either team name is NULL
-- (avoiding raw TBD/broken upstream tie titles).
select
    {{ surrogate_key("'utt'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'utt'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    r.gender_category,
    'Mixed Team'::text as sub_event_type,
    'UTT'::text as sub_event_name,
    case
        when
            t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        else ev.event_name
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    coalesce(t.raw_round_token, t.round_name) as raw_round_token,
    t.round_code,
    t.round_name,
    t.round_stage,
    t.round_order,
    null::smallint as group_number,
    null::integer as match_number_in_round,
    t.start_date_utc,
    t.start_date_local,
    t.venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        when r.game_state = 'Live' then 'LIVE'::text
        when r.game_state = 'Invalid' then 'INVALID'::text
        else 'UNPLAYED'::text
    end as result_status,
    (r.game_state = 'Live') as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.season,
    r.season_number,
    r.match_format,
    r.best_of,
    r.scheduled_games,
    r.decider_game_rule,
    t.home_team_name,
    t.away_team_name,
    t.home_team_score,
    t.away_team_score,
    r.home_player_1_id,
    r.away_player_1_id
from {{ ref('stg_utt__rubbers') }} as r
inner join {{ ref('stg_utt__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('utt__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
