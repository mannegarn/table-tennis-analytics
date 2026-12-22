{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack all individual ETTU matches (standalone singles/doubles/mixed_doubles
-- plus nested team-tie sub_matches) from category_matches_raw.payload.
-- Game winners and results_game_scores are derived strictly from
-- participants[].points (never from Stupa's buggy sets/sets_won fields).
-- Dummy 'Bye' player slots (user_role_id = '17383' or name = 'Bye') are
-- normalized to NULL (both ID and name).
with parent_matches as (
    select
        btrim(m.value ->> 'id') as tie_id,
        c.event_id,
        c.source_event_id,
        c.season,
        c.event_category_id,
        c.competition_family,
        c.is_club_competition,
        c.is_fixed_3_games_category,
        c.discipline as category_discipline,
        c.gender_category,
        case
            when jsonb_typeof(m.value -> 'is_golden_match') = 'boolean'
                then (m.value ->> 'is_golden_match')::boolean
            else false
        end as parent_is_golden_match,
        nullif(btrim(m.value ->> 'status'), '') as parent_status,
        m.value as match_json,
        r.fetched_at
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    where
        jsonb_typeof(m.value) = 'object'
        and btrim(coalesce(m.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
),

raw_items as (
    -- Unpacked team-tie rubbers (sub_matches[])
    select
        btrim(sm.value ->> 'id') as rubber_id,
        (btrim(sm.value ->> 'id'))::bigint as rubber_id_num,
        pm.tie_id,
        coalesce(
            case
                when btrim(coalesce(sm.value ->> 'order', '')) ~ '^[1-9][0-9]*$'
                    then (btrim(sm.value ->> 'order'))::smallint
            end,
            sm.ord::smallint
        ) as rubber_ordinal,
        true as is_team_rubber,
        (
            case
                when jsonb_typeof(sm.value -> 'is_golden_match') = 'boolean'
                    then (sm.value ->> 'is_golden_match')::boolean
                else false
            end
            or pm.parent_is_golden_match
        ) as is_golden_match,
        pm.event_id,
        pm.source_event_id,
        pm.season,
        pm.event_category_id,
        pm.competition_family,
        pm.is_club_competition,
        pm.is_fixed_3_games_category,
        pm.category_discipline,
        pm.gender_category,
        nullif(btrim(sm.value ->> 'status'), '') as status,
        pm.parent_status,
        case
            when btrim(coalesce(sm.value ->> 'winner', '')) ~ '^[1-9][0-9]*$'
                then (btrim(sm.value ->> 'winner'))::bigint
        end as winner_participant_id,
        case
            when
                jsonb_typeof(sm.value -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        sm.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$'
                then (
                    btrim(
                        sm.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                    )
                )::timestamptz
            when
                jsonb_typeof(sm.value -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        sm.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then (
                    (
                        btrim(
                            sm.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                        )
                    )::timestamp at time zone 'UTC'
                )
        end as sub_scored_at_utc,
        sm.value -> 'participants' as participants_json,
        case
            when jsonb_typeof(sm.value -> 'live_score_json') = 'object'
                then sm.value -> 'live_score_json'
        end as live_score_json,
        pm.fetched_at
    from parent_matches as pm
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(pm.match_json -> 'sub_matches') = 'array'
                    then pm.match_json -> 'sub_matches'
                else '[]'::jsonb
            end
        ) with ordinality as sm (value, ord)
    where
        jsonb_typeof(sm.value) = 'object'
        and btrim(coalesce(sm.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            sm.value -> 'is_deleted' is null
            or jsonb_typeof(sm.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(sm.value -> 'is_deleted') = 'boolean'
                and not (sm.value ->> 'is_deleted')::boolean
            )
        )

    union all

    -- Standalone non-team matches (singles, doubles, mixed_doubles)
    select
        pm.tie_id as rubber_id,
        pm.tie_id::bigint as rubber_id_num,
        pm.tie_id,
        1::smallint as rubber_ordinal,
        false as is_team_rubber,
        pm.parent_is_golden_match as is_golden_match,
        pm.event_id,
        pm.source_event_id,
        pm.season,
        pm.event_category_id,
        pm.competition_family,
        pm.is_club_competition,
        pm.is_fixed_3_games_category,
        pm.category_discipline,
        pm.gender_category,
        nullif(btrim(pm.match_json ->> 'status'), '') as status,
        pm.parent_status,
        case
            when btrim(coalesce(pm.match_json ->> 'winner', '')) ~ '^[1-9][0-9]*$'
                then (btrim(pm.match_json ->> 'winner'))::bigint
        end as winner_participant_id,
        case
            when
                jsonb_typeof(pm.match_json -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        pm.match_json -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$'
                then (
                    btrim(
                        pm.match_json -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                    )
                )::timestamptz
            when
                jsonb_typeof(pm.match_json -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        pm.match_json -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then (
                    (
                        btrim(
                            pm.match_json -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                        )
                    )::timestamp at time zone 'UTC'
                )
        end as sub_scored_at_utc,
        pm.match_json -> 'participants' as participants_json,
        case
            when jsonb_typeof(pm.match_json -> 'live_score_json') = 'object'
                then pm.match_json -> 'live_score_json'
        end as live_score_json,
        pm.fetched_at
    from parent_matches as pm
    where
        pm.category_discipline <> 'team'
        and (
            jsonb_typeof(pm.match_json -> 'sub_matches') <> 'array'
            or jsonb_array_length(pm.match_json -> 'sub_matches') = 0
        )
),

-- Stupa leaves superseded NOT_STARTED / NOT_SCORED lineup stubs in sub_matches[]
-- with is_deleted = false when a rubber is substituted or re-created. Drop
-- inactive stubs superseded by an active (SCORED/IN_PROGRESS) rubber on the same
-- (tie_id, rubber_ordinal), and keep only the newest inactive stub when multiple
-- inactive stubs share an unplayed slot, while leaving duplicate active rubbers
-- untouched so assert_stg_ettu_rubbers_unique_tie_ordinal still catches them.
slot_state as (
    select
        tie_id,
        rubber_ordinal,
        bool_or(status in ('SCORED', 'IN_PROGRESS')) as has_active_rubber,
        max(rubber_id_num) filter (
            where status in ('NOT_STARTED', 'NOT_SCORED')
        ) as max_inactive_rubber_id_num
    from raw_items
    where is_team_rubber
    group by tie_id, rubber_ordinal
),

deduped_items as (
    select ri.*
    from raw_items as ri
    left join slot_state as ss
        on
            ri.is_team_rubber
            and ri.tie_id = ss.tie_id
            and ri.rubber_ordinal = ss.rubber_ordinal
    where
        not ri.is_team_rubber
        or ri.status not in ('NOT_STARTED', 'NOT_SCORED')
        or (
            not coalesce(ss.has_active_rubber, false)
            and ri.rubber_id_num = ss.max_inactive_rubber_id_num
        )
),

ordered_sides as (
    select
        ri.rubber_id,
        row_number() over (
            partition by ri.rubber_id
            order by
                case
                    when btrim(coalesce(p.value ->> 'display_order', '')) ~ '^[0-9]+$'
                        then (btrim(p.value ->> 'display_order'))::integer
                end asc nulls last,
                p.ord asc
        ) as side_num,
        case
            when btrim(coalesce(p.value ->> 'participant_id', '')) ~ '^[1-9][0-9]*$'
                then (btrim(p.value ->> 'participant_id'))::bigint
        end as participant_id,
        case
            when jsonb_typeof(p.value -> 'walkover') = 'boolean'
                then (p.value ->> 'walkover')::boolean
            else false
        end as is_walkover,
        case
            when jsonb_typeof(p.value -> 'participant_details') = 'array'
                then jsonb_array_length(p.value -> 'participant_details')::smallint
            else 0::smallint
        end as detail_count,
        case
            when jsonb_typeof(p.value -> 'participant_details') = 'array'
                then p.value -> 'participant_details' -> 0
        end as p1_detail,
        case
            when jsonb_typeof(p.value -> 'participant_details') = 'array'
                then p.value -> 'participant_details' -> 1
        end as p2_detail,
        case
            when jsonb_typeof(p.value -> 'points') = 'array'
                then p.value -> 'points'
            else '[]'::jsonb
        end as points_json
    from deduped_items as ri
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ri.participants_json) = 'array'
                    then ri.participants_json
                else '[]'::jsonb
            end
        ) with ordinality as p (value, ord)
    where jsonb_typeof(p.value) = 'object'
),

side_pair as (
    select
        rubber_id,
        count(*)::smallint as side_count,
        max(participant_id) filter (where side_num = 1) as home_participant_id,
        max(participant_id) filter (where side_num = 2) as away_participant_id,
        coalesce(bool_or(is_walkover) filter (where side_num = 1), false)
            as home_walkover,
        coalesce(bool_or(is_walkover) filter (where side_num = 2), false)
            as away_walkover,
        coalesce(max(detail_count) filter (where side_num = 1), 0::smallint)
            as home_player_count,
        coalesce(max(detail_count) filter (where side_num = 2), 0::smallint)
            as away_player_count,
        (array_agg(p1_detail) filter (where side_num = 1))[1] as hp1,
        (array_agg(p2_detail) filter (where side_num = 1))[1] as hp2,
        (array_agg(p1_detail) filter (where side_num = 2))[1] as ap1,
        (array_agg(p2_detail) filter (where side_num = 2))[1] as ap2,
        coalesce(
            (array_agg(points_json) filter (where side_num = 1))[1],
            '[]'::jsonb
        ) as home_points_json,
        coalesce(
            (array_agg(points_json) filter (where side_num = 2))[1],
            '[]'::jsonb
        ) as away_points_json
    from ordered_sides
    group by rubber_id
),

unpacked_points as (
    select
        ri.rubber_id,
        gs.game_number::smallint as game_number,
        case
            when btrim(coalesce(sp.home_points_json ->> (gs.game_number - 1), '')) ~ '^[0-9]+$'
                then (btrim(sp.home_points_json ->> (gs.game_number - 1)))::smallint
        end as home_points,
        case
            when btrim(coalesce(sp.away_points_json ->> (gs.game_number - 1), '')) ~ '^[0-9]+$'
                then (btrim(sp.away_points_json ->> (gs.game_number - 1)))::smallint
        end as away_points
    from deduped_items as ri
    inner join side_pair as sp
        on ri.rubber_id = sp.rubber_id
    cross join
        lateral generate_series(
            1,
            greatest(
                jsonb_array_length(sp.home_points_json),
                jsonb_array_length(sp.away_points_json)
            )
        ) as gs (game_number)
    where
        ri.status = 'SCORED'
        or (
            ri.is_team_rubber
            and ri.parent_status = 'SCORED'
            and ri.status = 'IN_PROGRESS'
        )
),

game_rollups as (
    select
        rubber_id,
        count(*) filter (
            where home_points is not null
            and away_points is not null
            and (home_points > 0 or away_points > 0)
        )::smallint as games_count,
        count(*) filter (
            where home_points is not null
            and away_points is not null
            and (home_points > 0 or away_points > 0)
            and home_points > away_points
        )::smallint as home_games_won,
        count(*) filter (
            where home_points is not null
            and away_points is not null
            and (home_points > 0 or away_points > 0)
            and away_points > home_points
        )::smallint as away_games_won,
        count(*) filter (
            where home_points is not null
            and away_points is not null
            and (home_points > 0 or away_points > 0)
            and home_points = away_points
        )::smallint as tied_games_count,
        bool_or(home_points is null or away_points is null) as has_null_point_slot,
        string_agg(
            home_points::text || '-' || away_points::text,
            ','
            order by game_number asc
        ) filter (
            where home_points is not null
            and away_points is not null
            and (home_points > 0 or away_points > 0)
        ) as results_game_scores
    from unpacked_points
    group by rubber_id
),

-- Stupa leaves tie-clinching 1-1 fixed_3_games rubbers (and occasional
-- finished club rubbers) as status = 'IN_PROGRESS' inside parent ties whose
-- status is already 'SCORED'. Promote IN_PROGRESS rubbers in SCORED parent
-- ties with played games or a recorded winner to Finished, and never expose
-- any rubber inside a SCORED parent tie as Live.
item_states as (
    select
        ri.rubber_id,
        (
            ri.status = 'SCORED'
            or (
                ri.is_team_rubber
                and ri.parent_status = 'SCORED'
                and ri.status = 'IN_PROGRESS'
                and (
                    coalesce(gr.games_count, 0) > 0
                    or ri.winner_participant_id is not null
                )
            )
        ) as is_finished,
        (
            ri.status = 'IN_PROGRESS'
            and (not ri.is_team_rubber or coalesce(ri.parent_status, '') <> 'SCORED')
        ) as is_live_rubber
    from deduped_items as ri
    left join game_rollups as gr
        on ri.rubber_id = gr.rubber_id
),

assembled as (
    select
        ri.rubber_id,
        ri.rubber_id_num,
        ri.tie_id,
        ri.rubber_ordinal,
        ri.is_team_rubber,
        ri.is_golden_match,
        ri.event_id,
        ri.source_event_id,
        ri.season,
        ri.event_category_id,
        ri.competition_family,
        ri.is_club_competition,
        ri.is_fixed_3_games_category,
        ri.gender_category,
        case
            when
                ri.is_team_rubber
                and greatest(
                    coalesce(sp.home_player_count, 0),
                    coalesce(sp.away_player_count, 0)
                ) > 2
                then null::text
            when
                ri.is_team_rubber
                and (
                    coalesce(sp.home_player_count, 0) = 2
                    or coalesce(sp.away_player_count, 0) = 2
                )
                then 'doubles'
            when ri.is_team_rubber then 'singles'
            else ri.category_discipline
        end as discipline,
        ri.status,
        st.is_finished,
        case
            when st.is_finished then 'Finished'
            when st.is_live_rubber then 'Live'
            else 'Inactive'
        end as game_state,
        greatest(
            jsonb_array_length(coalesce(sp.home_points_json, '[]'::jsonb)),
            jsonb_array_length(coalesce(sp.away_points_json, '[]'::jsonb))
        )::smallint as points_slots_count,
        (
            st.is_finished
            and (
                jsonb_array_length(coalesce(sp.home_points_json, '[]'::jsonb))
                <> jsonb_array_length(coalesce(sp.away_points_json, '[]'::jsonb))
                or coalesce(gr.has_null_point_slot, false)
            )
        ) as has_malformed_points,
        sp.home_participant_id,
        sp.away_participant_id,
        ri.winner_participant_id,
        case
            when
                ri.winner_participant_id is not null
                and ri.winner_participant_id = sp.home_participant_id
                and ri.winner_participant_id is distinct from sp.away_participant_id
                then 1::smallint
            when
                ri.winner_participant_id is not null
                and ri.winner_participant_id = sp.away_participant_id
                and ri.winner_participant_id is distinct from sp.home_participant_id
                then 2::smallint
        end as upstream_winner_side,
        coalesce(sp.home_player_count, 0::smallint) as home_player_count,
        coalesce(sp.away_player_count, 0::smallint) as away_player_count,
        -- Player slots with dummy 'Bye' normalized to NULL (ID and name)
        -- and trailing '^' footnote markers stripped consistently with stg_ettu__players.
        case
            when
                btrim(coalesce(sp.hp1 ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
                and btrim(sp.hp1 ->> 'user_role_id') <> '17383'
                and lower(btrim(coalesce(sp.hp1 ->> 'name', ''))) <> 'bye'
                then btrim(sp.hp1 ->> 'user_role_id')
        end as home_player_1_id,
        case
            when
                btrim(coalesce(sp.hp1 ->> 'user_role_id', '')) <> '17383'
                and lower(btrim(coalesce(sp.hp1 ->> 'name', ''))) <> 'bye'
                then nullif(
                    btrim(
                        regexp_replace(
                            btrim(regexp_replace(coalesce(sp.hp1 ->> 'name', ''), '\s+', ' ', 'g')),
                            '\s+\^$',
                            ''
                        )
                    ),
                    ''
                )
        end as home_player_1_name,
        case
            when
                btrim(coalesce(sp.hp2 ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
                and btrim(sp.hp2 ->> 'user_role_id') <> '17383'
                and lower(btrim(coalesce(sp.hp2 ->> 'name', ''))) <> 'bye'
                then btrim(sp.hp2 ->> 'user_role_id')
        end as home_player_2_id,
        case
            when
                btrim(coalesce(sp.hp2 ->> 'user_role_id', '')) <> '17383'
                and lower(btrim(coalesce(sp.hp2 ->> 'name', ''))) <> 'bye'
                then nullif(
                    btrim(
                        regexp_replace(
                            btrim(regexp_replace(coalesce(sp.hp2 ->> 'name', ''), '\s+', ' ', 'g')),
                            '\s+\^$',
                            ''
                        )
                    ),
                    ''
                )
        end as home_player_2_name,
        case
            when
                btrim(coalesce(sp.ap1 ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
                and btrim(sp.ap1 ->> 'user_role_id') <> '17383'
                and lower(btrim(coalesce(sp.ap1 ->> 'name', ''))) <> 'bye'
                then btrim(sp.ap1 ->> 'user_role_id')
        end as away_player_1_id,
        case
            when
                btrim(coalesce(sp.ap1 ->> 'user_role_id', '')) <> '17383'
                and lower(btrim(coalesce(sp.ap1 ->> 'name', ''))) <> 'bye'
                then nullif(
                    btrim(
                        regexp_replace(
                            btrim(regexp_replace(coalesce(sp.ap1 ->> 'name', ''), '\s+', ' ', 'g')),
                            '\s+\^$',
                            ''
                        )
                    ),
                    ''
                )
        end as away_player_1_name,
        case
            when
                btrim(coalesce(sp.ap2 ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
                and btrim(sp.ap2 ->> 'user_role_id') <> '17383'
                and lower(btrim(coalesce(sp.ap2 ->> 'name', ''))) <> 'bye'
                then btrim(sp.ap2 ->> 'user_role_id')
        end as away_player_2_id,
        case
            when
                btrim(coalesce(sp.ap2 ->> 'user_role_id', '')) <> '17383'
                and lower(btrim(coalesce(sp.ap2 ->> 'name', ''))) <> 'bye'
                then nullif(
                    btrim(
                        regexp_replace(
                            btrim(regexp_replace(coalesce(sp.ap2 ->> 'name', ''), '\s+', ' ', 'g')),
                            '\s+\^$',
                            ''
                        )
                    ),
                    ''
                )
        end as away_player_2_name,
        (
            btrim(coalesce(sp.hp1 ->> 'user_role_id', '')) = '17383'
            or lower(btrim(coalesce(sp.hp1 ->> 'name', ''))) = 'bye'
            or btrim(coalesce(sp.hp2 ->> 'user_role_id', '')) = '17383'
            or lower(btrim(coalesce(sp.hp2 ->> 'name', ''))) = 'bye'
            or btrim(coalesce(sp.ap1 ->> 'user_role_id', '')) = '17383'
            or lower(btrim(coalesce(sp.ap1 ->> 'name', ''))) = 'bye'
            or btrim(coalesce(sp.ap2 ->> 'user_role_id', '')) = '17383'
            or lower(btrim(coalesce(sp.ap2 ->> 'name', ''))) = 'bye'
        ) as has_bye_player,
        coalesce(sp.home_walkover, false) as home_walkover,
        coalesce(sp.away_walkover, false) as away_walkover,
        (
            coalesce(sp.home_walkover, false)
            or coalesce(sp.away_walkover, false)
        ) as is_walkover,
        (
            st.is_finished
            and coalesce(gr.games_count, 0) = 0
            and not coalesce(sp.home_walkover, false)
            and not coalesce(sp.away_walkover, false)
        ) as is_zero_point_scored,
        case
            when st.is_finished then coalesce(gr.home_games_won, 0::smallint)
        end as home_games_won,
        case
            when st.is_finished then coalesce(gr.away_games_won, 0::smallint)
        end as away_games_won,
        coalesce(gr.games_count, 0::smallint) as games_count,
        coalesce(gr.tied_games_count, 0::smallint) as tied_games_count,
        gr.results_game_scores,
        case
            when
                st.is_finished
                and ri.live_score_json is not null
                and sp.home_participant_id is not null
                and sp.away_participant_id is not null
                and btrim(coalesce(ri.live_score_json ->> 'participant_id_A', ''))
                = sp.home_participant_id::text
                and btrim(coalesce(ri.live_score_json ->> 'participant_id_B', ''))
                = sp.away_participant_id::text
                then 'normal'
            when
                st.is_finished
                and ri.live_score_json is not null
                and sp.home_participant_id is not null
                and sp.away_participant_id is not null
                and btrim(coalesce(ri.live_score_json ->> 'participant_id_A', ''))
                = sp.away_participant_id::text
                and btrim(coalesce(ri.live_score_json ->> 'participant_id_B', ''))
                = sp.home_participant_id::text
                then 'swapped'
        end as lsj_side_alignment,
        ri.live_score_json,
        case
            when
                st.is_finished
                and ri.live_score_json is not null
                and btrim(coalesce(ri.live_score_json ->> 'matchElapsedSeconds', ''))
                ~ '^[1-9][0-9]*$'
                then (btrim(ri.live_score_json ->> 'matchElapsedSeconds'))::integer
        end as last_game_elapsed_seconds,
        ri.sub_scored_at_utc,
        ri.fetched_at
    from deduped_items as ri
    inner join item_states as st
        on ri.rubber_id = st.rubber_id
    left join side_pair as sp
        on ri.rubber_id = sp.rubber_id
    left join game_rollups as gr
        on ri.rubber_id = gr.rubber_id
)

select
    a.rubber_id,
    a.rubber_id_num,
    a.tie_id,
    a.rubber_ordinal,
    a.is_team_rubber,
    a.is_golden_match,
    a.event_id,
    a.source_event_id,
    a.season,
    a.event_category_id,
    a.competition_family,
    a.is_club_competition,
    a.discipline,
    a.gender_category,
    a.status,
    a.game_state,
    a.points_slots_count,
    a.has_malformed_points,
    case
        when a.is_golden_match or a.points_slots_count = 1 then 'best_of_1'
        when a.points_slots_count = 7 then 'best_of_7'
        when a.points_slots_count = 5 then 'best_of_5'
        when a.points_slots_count = 3 and a.is_fixed_3_games_category then 'fixed_3_games'
        when a.points_slots_count = 3 then 'best_of_3'
        when a.points_slots_count = 0 and a.is_fixed_3_games_category then 'fixed_3_games'
        when a.points_slots_count = 0 then 'best_of_5'
    end as match_format,
    case
        when a.is_golden_match or a.points_slots_count = 1 then 1::smallint
        when a.points_slots_count = 7 then 7::smallint
        when a.points_slots_count = 5 then 5::smallint
        when a.points_slots_count = 3 and a.is_fixed_3_games_category then null::smallint
        when a.points_slots_count = 3 then 3::smallint
        when a.points_slots_count = 0 and a.is_fixed_3_games_category then null::smallint
        when a.points_slots_count = 0 then 5::smallint
    end as best_of,
    case
        when
            not a.is_golden_match
            and a.points_slots_count in (0, 3)
            and a.is_fixed_3_games_category
            then 3::smallint
    end as scheduled_games,
    (
        a.is_club_competition
        and not a.is_golden_match
        and (
            a.points_slots_count = 5
            or (a.points_slots_count = 0 and not a.is_fixed_3_games_category)
        )
    ) as has_6pt_decider_rule,
    a.home_participant_id,
    a.away_participant_id,
    a.winner_participant_id,
    a.upstream_winner_side,
    case
        when a.is_finished then
            case
                when a.home_games_won > a.away_games_won then 'Home'
                when a.away_games_won > a.home_games_won then 'Away'
                when a.upstream_winner_side = 1 then 'Home'
                when a.upstream_winner_side = 2 then 'Away'
            end
    end as winner_side,
    a.home_player_count,
    a.away_player_count,
    a.home_player_1_id,
    a.home_player_1_name,
    a.home_player_2_id,
    a.home_player_2_name,
    a.away_player_1_id,
    a.away_player_1_name,
    a.away_player_2_id,
    a.away_player_2_name,
    a.has_bye_player,
    a.home_walkover,
    a.away_walkover,
    a.is_walkover,
    a.is_zero_point_scored,
    a.home_games_won,
    a.away_games_won,
    a.games_count,
    a.tied_games_count,
    a.results_game_scores,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerATimeoutCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerATimeoutCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerBTimeoutCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerBTimeoutCount'))::smallint
    end as home_timeout,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerBTimeoutCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerBTimeoutCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerATimeoutCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerATimeoutCount'))::smallint
    end as away_timeout,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerAyellowCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerAyellowCardCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerByellowCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerByellowCardCount'))::smallint
    end as home_yellow_cards,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerByellowCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerByellowCardCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerAyellowCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerAyellowCardCount'))::smallint
    end as away_yellow_cards,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerAredCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerAredCardCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerBredCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerBredCardCount'))::smallint
    end as home_red_cards,
    case
        when
            a.lsj_side_alignment = 'normal'
            and btrim(coalesce(a.live_score_json ->> 'PlayerBredCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerBredCardCount'))::smallint
        when
            a.lsj_side_alignment = 'swapped'
            and btrim(coalesce(a.live_score_json ->> 'PlayerAredCardCount', '')) ~ '^[0-9]+$'
            then (btrim(a.live_score_json ->> 'PlayerAredCardCount'))::smallint
    end as away_red_cards,
    a.last_game_elapsed_seconds,
    a.sub_scored_at_utc,
    a.fetched_at
from assembled as a
