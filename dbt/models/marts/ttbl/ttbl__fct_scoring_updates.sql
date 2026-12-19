{{ config(
    alias='fct_scoring_updates',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (scoring_update_id)",
        "create unique index on {{ this }} (match_sk, sequence_ord)",
        "analyze {{ this }}",
    ],
) }}

-- TTBL point-by-point and umpire scoringUpdates fact table (1 row per
-- scoring_update_id across all TTBL rubbers, singles and doubles), promoting
-- staging_ttbl.stg_ttbl__scoring_updates into marts_ttbl with surrogate keys
-- and parsed set-point scores.
select
    u.scoring_update_id,
    {{ surrogate_key("'ttbl'", ['u.source_event_id', 'u.rubber_id']) }} as match_sk,
    {{ surrogate_key("'ttbl'", ['u.source_event_id']) }} as event_sk,
    u.source_event_id,
    u.rubber_id as document_code,
    u.match_id as parent_document_code,
    u.competition,
    u.season,
    u.sequence_ord,
    u.update_index,
    u.event_type,
    u.set_number,
    u.score_text,
    case
        when u.score_text ~ '^[0-9]{1,4}:[0-9]{1,4}$'
            then split_part(u.score_text, ':', 1)::smallint
    end as home_points,
    case
        when u.score_text ~ '^[0-9]{1,4}:[0-9]{1,4}$'
            then split_part(u.score_text, ':', 2)::smallint
    end as away_points,
    u.event_ts_utc,
    u.actor_id,
    pi.player_sk as actor_player_sk,
    pi.source_player_sk as actor_source_player_sk,
    u.home_actor_id,
    u.away_actor_id,
    u.bw_rating,
    u.is_ace_point,
    u.is_edge_ball,
    u.is_lucky_shot,
    u.is_net_roller,
    u.is_server_error_point,
    u.undo_id,
    u.submission_id,
    u.app_version
from {{ ref('stg_ttbl__scoring_updates') }} as u
left join {{ ref('int_ttbl_player_id_map') }} as pm
    on u.actor_id = pm.league_player_id
left join {{ ref('int_player_identity') }} as pi
    on
        pi.source_system = 'ttbl'
        and pm.canonical_ttbl_player_id = pi.canonical_source_player_id
