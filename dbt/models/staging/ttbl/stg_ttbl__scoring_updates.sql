{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='match_id',
    on_schema_change='fail',
    pre_hook="set local enable_memoize = off",
    indexes=[
        {'columns': ['scoring_update_id'], 'unique': True},
        {'columns': ['match_id']},
        {'columns': ['source_ingested_at']},
    ],
    post_hook="analyze {{ this }}",
) }}

-- Incremental point-by-point and umpire scoringUpdates events for deduplicated
-- rubbers at match_id grain (delete+insert on source_ingested_at). Deduplicates
-- source game objects per match inside a LATERAL subquery before unnesting
-- scoringUpdates and omits the 0%-filled point field per ADR 0003.
-- Materializing and analyzing this table gives downstream ttbl__fct_scoring_updates
-- accurate row statistics (avoiding a Nested Loop over int_player_identity).
-- Note: edits to stg_ttbl__rubbers deduplication logic require --full-refresh.
with source_matches as (
    select
        m.match_id,
        m.payload,
        m.ingested_at as source_ingested_at
    from {{ source('ttbl', 'matches_raw') }} as m
    {% if is_incremental() %}
        where m.ingested_at > (
            select coalesce(max(existing.source_ingested_at), '1970-01-01'::timestamptz)
            from {{ this }} as existing
        )
    {% endif %}
),

deduped_games as (
    select
        r.rubber_id,
        r.match_id,
        r.competition,
        r.source_event_id,
        r.season,
        m.source_ingested_at,
        gm.value as game_json
    from source_matches as m
    cross join
        lateral (
            select distinct on (nullif(btrim(g.value ->> 'id'), ''))
                nullif(btrim(g.value ->> 'id'), '') as game_id,
                g.value
            from
                jsonb_array_elements(
                    case
                        when jsonb_typeof(m.payload -> 'games') = 'array'
                            then m.payload -> 'games'
                        else '[]'::jsonb
                    end
                ) with ordinality as g (value, ord)
            where
                jsonb_typeof(g.value) = 'object'
                and nullif(btrim(g.value ->> 'id'), '') is not null
            order by
                nullif(btrim(g.value ->> 'id'), '') asc,
                g.ord asc
        ) as gm
    inner join {{ ref('stg_ttbl__rubbers') }} as r
        on
            m.match_id = r.match_id
            and gm.game_id = r.rubber_id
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
    su."appVersion" as app_version,
    dg.source_ingested_at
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
