{{ config(
    materialized='table',
    post_hook=[
        "create index on {{ this }} (rubber_id, sequence_ord)",
        "analyze {{ this }}",
    ],
) }}

-- Unpack point-by-point and umpire scoringUpdates events for deduplicated rubbers.
-- Deduplicates source game objects per rubber_id before unnesting scoringUpdates
-- and omits the 0%-filled point field per ADR 0003.
with deduped_games as (
    select distinct on (r.rubber_id)
        r.rubber_id,
        r.match_id,
        r.competition,
        r.source_event_id,
        r.season,
        gm.value as game_json
    from {{ source('ttbl', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'games') = 'array'
                    then m.payload -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as gm (value, ord)
    inner join {{ ref('stg_ttbl__rubbers') }} as r
        on
            m.match_id = r.match_id
            and nullif(btrim(gm.value ->> 'id'), '') = r.rubber_id
    where jsonb_typeof(gm.value) = 'object'
    order by
        r.rubber_id asc,
        gm.ord asc
)

select
    su.id as scoring_update_id,
    dg.rubber_id,
    dg.match_id,
    dg.competition,
    dg.source_event_id,
    dg.season,
    su_elem.ord::integer as sequence_ord,
    su.index as update_index,
    nullif(btrim(su.type), '') as event_type,
    su.set as set_number,
    nullif(btrim(su.result), '') as score_text,
    su.ts as event_unix_ms,
    case
        when su.ts is not null
            then to_timestamp(su.ts / 1000.0)
    end as event_ts_utc,
    nullif(btrim(su."playerId"), '') as actor_id,
    nullif(btrim(su."homePlayerId"), '') as home_actor_id,
    nullif(btrim(su."awayPlayerId"), '') as away_actor_id,
    su."bwRating" as bw_rating,
    su."isAcePoint" as is_ace_point,
    su."isEdgeBall" as is_edge_ball,
    su."isLuckyShot" as is_lucky_shot,
    su."isNetRoller" as is_net_roller,
    su."isServerErrorPoint" as is_server_error_point,
    nullif(btrim(su."undoId"), '') as undo_id,
    nullif(btrim(su."submissionID"), '') as submission_id,
    su."appVersion" as app_version
from deduped_games as dg
cross join
    lateral jsonb_array_elements(
        case
            when jsonb_typeof(dg.game_json -> 'scoringUpdates') = 'array'
                then dg.game_json -> 'scoringUpdates'
            else '[]'::jsonb
        end
    ) with ordinality as su_elem (value, ord)
cross join
    lateral jsonb_to_record(
        case
            when jsonb_typeof(su_elem.value) = 'object' then su_elem.value
            else '{}'::jsonb
        end
    )
        as su (
            id bigint,
            index integer,
            type text,
            set smallint,
            result text,
            ts bigint,
            "playerId" text,
            "homePlayerId" text,
            "awayPlayerId" text,
            "bwRating" smallint,
            "isAcePoint" boolean,
            "isEdgeBall" boolean,
            "isLuckyShot" boolean,
            "isNetRoller" boolean,
            "isServerErrorPoint" boolean,
            "undoId" text,
            "submissionID" text,
            "appVersion" smallint
        )
where
    jsonb_typeof(su_elem.value) = 'object'
    and su.id is not null
