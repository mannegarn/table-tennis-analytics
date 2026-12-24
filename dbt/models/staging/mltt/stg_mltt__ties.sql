{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per MLTT team tie (regular weekend and Championship Weekend),
-- FULL OUTER JOINing schedule_matches_raw and matches_raw so a landed tie
-- never disappears if upstream edits a schedule response. Side 1 (team1/teamA)
-- maps to home_* and side 2 (team2/teamB) maps to away_* to match shared
-- warehouse tie/rubber conventions on neutral-site team matches.
with matches_slim as materialized (
    -- Detoast each large matches_raw JSONB payload once and strip free_agents
    -- and team_info.players so downstream macro expansions never re-detoast.
    select
        mr.match_id,
        mr.schedule_id,
        mr.season_id,
        mr.team1_id,
        mr.team2_id,
        case
            when mr.schedule_team1_points between 0 and 32767
                then mr.schedule_team1_points::smallint
        end as schedule_team1_points,
        case
            when mr.schedule_team2_points between 0 and 32767
                then mr.schedule_team2_points::smallint
        end as schedule_team2_points,
        case
            when jsonb_typeof(mr.payload -> 'teamA') = 'object'
                then (mr.payload -> 'teamA') - 'free_agents' - 'team_info'
        end as team_a_body,
        case
            when jsonb_typeof(mr.payload -> 'teamB') = 'object'
                then (mr.payload -> 'teamB') - 'free_agents' - 'team_info'
        end as team_b_body,
        case
            when
                jsonb_typeof(mr.payload -> 'teamA') = 'object'
                and jsonb_typeof(mr.payload -> 'teamA' -> 'team_info') = 'object'
                then (mr.payload -> 'teamA' -> 'team_info') - 'players'
        end as team_a_info,
        case
            when
                jsonb_typeof(mr.payload -> 'teamB') = 'object'
                and jsonb_typeof(mr.payload -> 'teamB' -> 'team_info') = 'object'
                then (mr.payload -> 'teamB' -> 'team_info') - 'players'
        end as team_b_info,
        mr.fetched_at
    from {{ source('mltt', 'matches_raw') }} as mr
),

schedule_ties_raw as (
    select
        case
            when
                jsonb_typeof(m.value -> 'id') = 'string'
                and lower(btrim(m.value ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value ->> 'id'))
        end as match_id,
        sm.schedule_id,
        sm.season_id,
        m.ord as item_ordinal,
        sm.fetched_at as schedule_fetched_at,
        {{ jsonb_safe_int('m.value', 'matchId', 'bigint', positive_only=true) }}
            as upstream_match_number,
        case
            when
                jsonb_typeof(m.value -> 'spindexEventId') = 'string'
                and lower(btrim(m.value ->> 'spindexEventId'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value ->> 'spindexEventId'))
        end as spindex_event_id,
        {{ jsonb_safe_iso_date('m.value', 'date', allow_timestamp_prefix=true) }}
            as sched_match_date_local,
        nullif(btrim(m.value ->> 'time'), '') as sched_match_time_raw,
        {{ jsonb_safe_iso_timestamptz('m.value', 'startDateTime') }} as sched_start_utc,
        nullif(
            btrim(regexp_replace(coalesce(m.value ->> 'venue', ''), '\s+', ' ', 'g')), ''
        ) as sched_venue,
        nullif(
            btrim(regexp_replace(coalesce(m.value ->> 'city', ''), '\s+', ' ', 'g')), ''
        ) as sched_city,
        nullif(
            btrim(regexp_replace(coalesce(m.value ->> 'state', ''), '\s+', ' ', 'g')), ''
        ) as sched_state,
        case
            when
                jsonb_typeof(m.value -> 'team1Id') = 'string'
                and lower(btrim(m.value ->> 'team1Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value ->> 'team1Id'))
            when
                jsonb_typeof(m.value -> 'team1') = 'object'
                and jsonb_typeof(m.value -> 'team1' -> 'id') = 'string'
                and lower(btrim(m.value -> 'team1' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value -> 'team1' ->> 'id'))
        end as sched_home_team_id,
        case
            when jsonb_typeof(m.value -> 'team1') = 'object'
                then
                    nullif(
                        btrim(
                            regexp_replace(
                                coalesce(m.value -> 'team1' ->> 'name', ''), '\s+', ' ', 'g'
                            )
                        ),
                        ''
                    )
        end as sched_home_team_name,
        case
            when jsonb_typeof(m.value -> 'team1') = 'object'
                then {{ jsonb_safe_int("m.value -> 'team1'", 'points', 'smallint') }}
        end as sched_home_points,
        case
            when
                jsonb_typeof(m.value -> 'team2Id') = 'string'
                and lower(btrim(m.value ->> 'team2Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value ->> 'team2Id'))
            when
                jsonb_typeof(m.value -> 'team2') = 'object'
                and jsonb_typeof(m.value -> 'team2' -> 'id') = 'string'
                and lower(btrim(m.value -> 'team2' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(m.value -> 'team2' ->> 'id'))
        end as sched_away_team_id,
        case
            when jsonb_typeof(m.value -> 'team2') = 'object'
                then
                    nullif(
                        btrim(
                            regexp_replace(
                                coalesce(m.value -> 'team2' ->> 'name', ''), '\s+', ' ', 'g'
                            )
                        ),
                        ''
                    )
        end as sched_away_team_name,
        case
            when jsonb_typeof(m.value -> 'team2') = 'object'
                then {{ jsonb_safe_int("m.value -> 'team2'", 'points', 'smallint') }}
        end as sched_away_points
    from {{ source('mltt', 'schedule_matches_raw') }} as sm
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sm.payload) = 'array' then sm.payload
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

schedule_ties as (
    select distinct on (str.match_id)
        str.match_id,
        str.schedule_id,
        str.season_id,
        str.upstream_match_number,
        str.spindex_event_id,
        str.sched_match_date_local,
        str.sched_match_time_raw,
        str.sched_start_utc,
        str.sched_venue,
        str.sched_city,
        str.sched_state,
        str.sched_home_team_id,
        str.sched_home_team_name,
        str.sched_home_points,
        str.sched_away_team_id,
        str.sched_away_team_name,
        str.sched_away_points,
        str.schedule_fetched_at
    from schedule_ties_raw as str
    left join {{ ref('stg_mltt__schedules') }} as sc
        on str.schedule_id = sc.schedule_id
    where str.match_id is not null
    order by
        str.match_id asc,
        sc.end_date desc nulls last,
        str.schedule_id desc,
        (coalesce(str.sched_home_points, 0) + coalesce(str.sched_away_points, 0)) desc,
        (str.sched_home_points is not null and str.sched_away_points is not null) desc,
        str.sched_match_date_local desc nulls last,
        str.item_ordinal asc
),

raw_rubber_slots as materialized (
    select
        ms.match_id,
        slot.slot_name,
        slot.is_doubles,
        case
            when jsonb_typeof(ms.team_a_body -> slot.slot_name) = 'object'
                then ms.team_a_body -> slot.slot_name
        end as side_a,
        case
            when jsonb_typeof(ms.team_b_body -> slot.slot_name) = 'object'
                then ms.team_b_body -> slot.slot_name
        end as side_b
    from matches_slim as ms
    cross join (
        values
            ('singles_1', false),
            ('singles_2', false),
            ('doubles_1', true),
            ('singles_3', false),
            ('singles_4', false)
    ) as slot (slot_name, is_doubles)
),

rubber_slot_stats as (
    select
        rrs.match_id,
        rrs.slot_name,
        rrs.is_doubles,
        {{ jsonb_safe_int('rrs.side_a', 'round_score', 'smallint') }} as home_games_won,
        {{ jsonb_safe_int('rrs.side_b', 'round_score', 'smallint') }} as away_games_won,
        (
            coalesce({{ jsonb_safe_int('rrs.side_a', 'gm_1', 'smallint') }}, 0) > 0
            or coalesce({{ jsonb_safe_int('rrs.side_b', 'gm_1', 'smallint') }}, 0) > 0
            or coalesce({{ jsonb_safe_int('rrs.side_a', 'gm_2', 'smallint') }}, 0) > 0
            or coalesce({{ jsonb_safe_int('rrs.side_b', 'gm_2', 'smallint') }}, 0) > 0
            or coalesce({{ jsonb_safe_int('rrs.side_a', 'gm_3', 'smallint') }}, 0) > 0
            or coalesce({{ jsonb_safe_int('rrs.side_b', 'gm_3', 'smallint') }}, 0) > 0
        ) as has_played_game,
        case
            when rrs.is_doubles
                then (
                    case
                        when
                            jsonb_typeof(rrs.side_a -> 'playerA') = 'object'
                            and jsonb_typeof(rrs.side_a -> 'playerA' -> 'id') = 'string'
                            and lower(btrim(rrs.side_a -> 'playerA' ->> 'id'))
                            ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                            then 1
                        else 0
                    end
                    + case
                        when
                            jsonb_typeof(rrs.side_a -> 'playerB') = 'object'
                            and jsonb_typeof(rrs.side_a -> 'playerB' -> 'id') = 'string'
                            and lower(btrim(rrs.side_a -> 'playerB' ->> 'id'))
                            ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                            then 1
                        else 0
                    end
                )
            when
                jsonb_typeof(rrs.side_a -> 'player') = 'object'
                and jsonb_typeof(rrs.side_a -> 'player' -> 'id') = 'string'
                and lower(btrim(rrs.side_a -> 'player' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then 1
            else 0
        end as home_player_count,
        case
            when rrs.is_doubles
                then (
                    case
                        when
                            jsonb_typeof(rrs.side_b -> 'playerA') = 'object'
                            and jsonb_typeof(rrs.side_b -> 'playerA' -> 'id') = 'string'
                            and lower(btrim(rrs.side_b -> 'playerA' ->> 'id'))
                            ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                            then 1
                        else 0
                    end
                    + case
                        when
                            jsonb_typeof(rrs.side_b -> 'playerB') = 'object'
                            and jsonb_typeof(rrs.side_b -> 'playerB' -> 'id') = 'string'
                            and lower(btrim(rrs.side_b -> 'playerB' ->> 'id'))
                            ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                            then 1
                        else 0
                    end
                )
            when
                jsonb_typeof(rrs.side_b -> 'player') = 'object'
                and jsonb_typeof(rrs.side_b -> 'player' -> 'id') = 'string'
                and lower(btrim(rrs.side_b -> 'player' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then 1
            else 0
        end as away_player_count
    from raw_rubber_slots as rrs
),

rubber_totals as (
    select
        rss.match_id,
        count(*)::smallint as rubber_count,
        count(*) filter (
            where
            coalesce(rss.home_games_won, 0) > 0
            or coalesce(rss.away_games_won, 0) > 0
            or rss.has_played_game
        )::smallint as played_rubber_count,
        count(*) filter (
            where rss.home_player_count = 1 and rss.away_player_count = 1
        )::smallint as singles_rubber_count,
        count(*) filter (
            where rss.home_player_count = 2 and rss.away_player_count = 2
        )::smallint as doubles_rubber_count,
        coalesce(sum(rss.home_games_won), 0)::integer as home_rubber_points,
        coalesce(sum(rss.away_games_won), 0)::integer as away_rubber_points
    from rubber_slot_stats as rss
    group by rss.match_id
),

combined as (
    select
        coalesce(st.match_id, ms.match_id) as tie_id,
        coalesce(st.schedule_id, ms.schedule_id) as schedule_id,
        coalesce(st.season_id, ms.season_id) as season_id,
        (st.match_id is not null) as is_in_schedule,
        (ms.match_id is not null) as has_match_detail,
        st.upstream_match_number,
        st.spindex_event_id,
        coalesce(
            st.sched_match_date_local,
            (st.sched_start_utc at time zone 'UTC')::date,
            sc.start_date
        ) as match_date_local,
        st.sched_match_time_raw as match_time_raw,
        -- Parse 12-hour ('4:00 PM') or 24-hour ('16:00') local time with regex
        -- capture into a naive PostgreSQL TIME (immune to tabs/NBSP and TimeZone).
        case
            when
                upper(coalesce(st.sched_match_time_raw, ''))
                ~ '^(0?[1-9]|1[0-2]):[0-5][0-9][[:space:]]+[AP]M$'
                then
                    make_time(
                        case
                            when
                                right(upper(st.sched_match_time_raw), 2) = 'AM'
                                and substring(
                                    st.sched_match_time_raw from '^([0-9]{1,2}):'
                                )::integer = 12
                                then 0
                            when
                                right(upper(st.sched_match_time_raw), 2) = 'PM'
                                and substring(
                                    st.sched_match_time_raw from '^([0-9]{1,2}):'
                                )::integer <> 12
                                then
                                    substring(
                                        st.sched_match_time_raw from '^([0-9]{1,2}):'
                                    )::integer + 12
                            else
                                substring(
                                    st.sched_match_time_raw from '^([0-9]{1,2}):'
                                )::integer
                        end,
                        substring(st.sched_match_time_raw from ':([0-9]{2})')::integer,
                        0.0
                    )
            when coalesce(st.sched_match_time_raw, '') ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then
                    make_time(
                        substring(st.sched_match_time_raw from '^([0-9]{2}):')::integer,
                        substring(st.sched_match_time_raw from ':([0-9]{2})$')::integer,
                        0.0
                    )
        end as match_time_local,
        st.sched_start_utc as match_start_utc,
        coalesce(st.sched_venue, sc.venue) as venue,
        coalesce(st.sched_city, sc.city) as city,
        coalesce(st.sched_state, sc.state) as state,
        coalesce(
            sc.is_championship_weekend,
            coalesce(st.sched_venue, '') ilike '%championship%'
        ) as is_championship_weekend,
        coalesce(
            case
                when
                    jsonb_typeof(ms.team_a_info -> 'id') = 'string'
                    and lower(btrim(ms.team_a_info ->> 'id'))
                    ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    then lower(btrim(ms.team_a_info ->> 'id'))
            end,
            ms.team1_id,
            st.sched_home_team_id
        ) as home_team_id,
        coalesce(
            nullif(
                btrim(regexp_replace(coalesce(ms.team_a_info ->> 'name', ''), '\s+', ' ', 'g')),
                ''
            ),
            st.sched_home_team_name
        ) as home_team_name,
        nullif(btrim(ms.team_a_info ->> 'region'), '') as home_team_region,
        coalesce(
            case
                when
                    jsonb_typeof(ms.team_b_info -> 'id') = 'string'
                    and lower(btrim(ms.team_b_info ->> 'id'))
                    ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    then lower(btrim(ms.team_b_info ->> 'id'))
            end,
            ms.team2_id,
            st.sched_away_team_id
        ) as away_team_id,
        coalesce(
            nullif(
                btrim(regexp_replace(coalesce(ms.team_b_info ->> 'name', ''), '\s+', ' ', 'g')),
                ''
            ),
            st.sched_away_team_name
        ) as away_team_name,
        nullif(btrim(ms.team_b_info ->> 'region'), '') as away_team_region,
        coalesce(st.sched_home_points, ms.schedule_team1_points) as schedule_home_points,
        coalesce(st.sched_away_points, ms.schedule_team2_points) as schedule_away_points,
        {{ jsonb_safe_int('ms.team_a_body', 'team_score', 'smallint') }} as result_home_points,
        {{ jsonb_safe_int('ms.team_b_body', 'team_score', 'smallint') }} as result_away_points,
        case
            when jsonb_typeof(ms.team_a_body -> 'golden_game') = 'object'
                then
                    {{ jsonb_safe_int(
                        "ms.team_a_body -> 'golden_game'", 'round_score', 'smallint'
                    ) }}
        end as home_golden_game_points,
        case
            when jsonb_typeof(ms.team_b_body -> 'golden_game') = 'object'
                then
                    {{ jsonb_safe_int(
                        "ms.team_b_body -> 'golden_game'", 'round_score', 'smallint'
                    ) }}
        end as away_golden_game_points,
        case
            when jsonb_typeof(ms.team_a_body -> 'golden_game') = 'object'
                then
                    {{ jsonb_safe_int("ms.team_a_body -> 'golden_game'", 'score', 'smallint') }}
        end as home_golden_game_score,
        case
            when jsonb_typeof(ms.team_b_body -> 'golden_game') = 'object'
                then
                    {{ jsonb_safe_int("ms.team_b_body -> 'golden_game'", 'score', 'smallint') }}
        end as away_golden_game_score,
        coalesce(rt.rubber_count, 0)::smallint as rubber_count,
        coalesce(rt.played_rubber_count, 0)::smallint as played_rubber_count,
        coalesce(rt.singles_rubber_count, 0)::smallint as singles_rubber_count,
        coalesce(rt.doubles_rubber_count, 0)::smallint as doubles_rubber_count,
        coalesce(rt.home_rubber_points, 0)::integer as home_rubber_points,
        coalesce(rt.away_rubber_points, 0)::integer as away_rubber_points,
        st.schedule_fetched_at,
        ms.fetched_at as match_fetched_at
    from schedule_ties as st
    full outer join matches_slim as ms
        on st.match_id = ms.match_id
    left join {{ ref('stg_mltt__schedules') }} as sc
        on coalesce(st.schedule_id, ms.schedule_id) = sc.schedule_id
    left join rubber_totals as rt
        on coalesce(st.match_id, ms.match_id) = rt.match_id
),

scored as (
    select
        c.*,
        sn.source_event_id,
        sn.season_number,
        sn.season,
        sn.season_start_year,
        sn.season_name,
        case
            when c.venue is not null and c.city is not null and c.state is not null
                then c.venue || ' (' || c.city || ', ' || c.state || ')'
            when c.venue is not null and c.city is not null
                then c.venue || ' (' || c.city || ')'
            when c.venue is not null
                then c.venue
            when c.city is not null and c.state is not null
                then c.city || ', ' || c.state
            else coalesce(c.city, c.state)
        end as venue_label,
        -- Pair result scores together so home and away never mix endpoints.
        case
            when c.result_home_points is not null or c.result_away_points is not null
                then c.result_home_points
            else c.schedule_home_points
        end as home_team_score,
        case
            when c.result_home_points is not null or c.result_away_points is not null
                then c.result_away_points
            else c.schedule_away_points
        end as away_team_score,
        case
            when c.match_date_local is not null and c.match_time_local is not null
                then (c.match_date_local + c.match_time_local)::timestamp
        end as match_datetime_local
    from combined as c
    left join {{ ref('stg_mltt__seasons') }} as sn
        on c.season_id = sn.season_id
),

with_state as (
    select
        s.*,
        (
            s.has_match_detail
            and s.played_rubber_count = 0
            and s.home_team_score is not null
            and s.away_team_score is not null
            and greatest(s.home_team_score, s.away_team_score) = 21
            and least(s.home_team_score, s.away_team_score) = 0
        ) as is_team_walkover,
        case
            when
                s.has_match_detail
                and s.home_team_score is not null
                and s.away_team_score is not null
                and (
                    (
                        s.played_rubber_count > 0
                        and (
                            (s.home_team_score + s.away_team_score) = 21
                            or (
                                greatest(s.home_team_score, s.away_team_score) >= 11
                                and (
                                    coalesce(s.home_golden_game_points, 0)
                                    + coalesce(s.away_golden_game_points, 0)
                                ) = 6
                            )
                        )
                    )
                    or (
                        s.played_rubber_count = 0
                        and greatest(s.home_team_score, s.away_team_score) = 21
                        and least(s.home_team_score, s.away_team_score) = 0
                    )
                )
                then 'Finished'
            when
                s.has_match_detail
                and (
                    s.played_rubber_count > 0
                    or coalesce(s.result_home_points, 0) + coalesce(s.result_away_points, 0) > 0
                )
                then 'Live'
            else 'Scheduled'
        end as tie_state
    from scored as s
),

with_schedule_ranks as (
    select
        ws.*,
        case
            when ws.tie_state <> 'Finished' then null::text
            when ws.home_team_score > ws.away_team_score then 'Home'
            when ws.away_team_score > ws.home_team_score then 'Away'
        end as winner_side,
        case
            when ws.tie_state <> 'Finished' then null::text
            when ws.home_team_score > ws.away_team_score then ws.home_team_id
            when ws.away_team_score > ws.home_team_score then ws.away_team_id
        end as winner_team_id,
        case
            when ws.tie_state <> 'Finished' then null::text
            when ws.home_team_score > ws.away_team_score then ws.away_team_id
            when ws.away_team_score > ws.home_team_score then ws.home_team_id
        end as loser_team_id,
        count(*) over (partition by ws.schedule_id)::integer as ties_in_schedule,
        count(ws.match_date_local) over (partition by ws.schedule_id)::integer
            as non_null_date_count,
        dense_rank() over (
            partition by ws.schedule_id
            order by ws.match_date_local asc nulls last
        )::integer as schedule_day_rank,
        row_number() over (
            partition by ws.schedule_id, ws.match_date_local
            order by
                ws.match_start_utc asc nulls last,
                ws.match_datetime_local asc nulls last,
                ws.tie_id asc
        )::integer as day_tie_rank
    from with_state as ws
),

schedule_shape as (
    select
        schedule_id,
        count(distinct match_date_local)::integer as distinct_day_count,
        count(*) filter (where schedule_day_rank = 1)::integer as day1_tie_count,
        count(*) filter (where schedule_day_rank = 2)::integer as day2_tie_count
    from with_schedule_ranks
    group by schedule_id
),

championship_day1_outcomes as (
    select
        wsr.schedule_id,
        count(*) filter (where wsr.winner_team_id is not null)::integer as finished_sf_count,
        array_agg(wsr.winner_team_id) filter (where wsr.winner_team_id is not null)
            as sf_winner_ids,
        array_agg(wsr.loser_team_id) filter (where wsr.loser_team_id is not null)
            as sf_loser_ids
    from with_schedule_ranks as wsr
    inner join schedule_shape as sh
        on wsr.schedule_id = sh.schedule_id
    where
        wsr.is_championship_weekend
        and wsr.ties_in_schedule = 4
        and wsr.non_null_date_count = 4
        and sh.distinct_day_count = 2
        and sh.day1_tie_count = 2
        and sh.day2_tie_count = 2
        and wsr.schedule_day_rank = 1
    group by wsr.schedule_id
),

with_round as (
    select
        wsr.*,
        case
            when not wsr.is_championship_weekend then 'regular'
            when
                not (
                    wsr.ties_in_schedule = 4
                    and wsr.non_null_date_count = 4
                    and sh.distinct_day_count = 2
                    and sh.day1_tie_count = 2
                    and sh.day2_tie_count = 2
                )
                then 'playoff'
            when wsr.schedule_day_rank = 1 then 'semifinal'
            when
                wsr.schedule_day_rank = 2
                and coalesce(cdo.finished_sf_count, 0) = 2
                and wsr.home_team_id is not null
                and wsr.away_team_id is not null
                and wsr.home_team_id <> wsr.away_team_id
                and wsr.home_team_id = any(cdo.sf_winner_ids)
                and wsr.away_team_id = any(cdo.sf_winner_ids)
                then 'final'
            when
                wsr.schedule_day_rank = 2
                and coalesce(cdo.finished_sf_count, 0) = 2
                and wsr.home_team_id is not null
                and wsr.away_team_id is not null
                and wsr.home_team_id <> wsr.away_team_id
                and wsr.home_team_id = any(cdo.sf_loser_ids)
                and wsr.away_team_id = any(cdo.sf_loser_ids)
                then 'bronze'
            when
                wsr.schedule_day_rank = 2
                and (
                    coalesce(cdo.finished_sf_count, 0) < 2
                    or wsr.home_team_id is null
                    or wsr.away_team_id is null
                )
                and wsr.day_tie_rank = 1
                then 'bronze'
            when
                wsr.schedule_day_rank = 2
                and (
                    coalesce(cdo.finished_sf_count, 0) < 2
                    or wsr.home_team_id is null
                    or wsr.away_team_id is null
                )
                and wsr.day_tie_rank = 2
                then 'final'
            else 'playoff'
        end as stage
    from with_schedule_ranks as wsr
    left join schedule_shape as sh
        on wsr.schedule_id = sh.schedule_id
    left join championship_day1_outcomes as cdo
        on wsr.schedule_id = cdo.schedule_id
)

select
    wr.tie_id,
    wr.schedule_id,
    wr.season_id,
    wr.source_event_id,
    wr.season_number,
    wr.season,
    wr.season_start_year,
    wr.season_name,
    wr.is_in_schedule,
    wr.has_match_detail,
    wr.is_championship_weekend,
    wr.is_team_walkover,
    wr.upstream_match_number,
    wr.spindex_event_id,
    wr.stage,
    case wr.stage
        when 'regular' then 'Regular Season'
        when 'semifinal' then 'Championship Semifinal'
        when 'bronze' then 'Championship 3rd Place'
        when 'final' then 'Championship Final'
        else 'Championship Playoff'
    end as raw_round_token,
    case wr.stage
        when 'regular' then 'LEAGUE'
        when 'semifinal' then 'SF'
        when 'bronze' then 'BRONZE'
        when 'final' then 'F'
        else 'PLAYOFF'
    end as round_code,
    case wr.stage
        when 'regular' then 'Regular Season'
        when 'semifinal' then 'Semifinal'
        when 'bronze' then 'Bronze Medal / 3rd Place'
        when 'final' then 'Final'
        else 'Championship Playoff'
    end as round_name,
    case wr.stage
        when 'regular' then 'league'
        else 'knockout'
    end as round_stage,
    case wr.stage
        when 'regular' then 20::smallint
        when 'semifinal' then 80::smallint
        when 'bronze' then 85::smallint
        when 'final' then 90::smallint
        else 70::smallint
    end as round_order,
    wr.match_date_local,
    wr.match_time_raw,
    wr.match_time_local,
    wr.match_datetime_local,
    wr.match_start_utc,
    wr.venue,
    wr.city,
    wr.state,
    wr.venue_label,
    wr.home_team_id,
    wr.home_team_name,
    wr.home_team_region,
    wr.away_team_id,
    wr.away_team_name,
    wr.away_team_region,
    wr.home_team_score,
    wr.away_team_score,
    wr.schedule_home_points,
    wr.schedule_away_points,
    wr.result_home_points,
    wr.result_away_points,
    wr.home_rubber_points,
    wr.away_rubber_points,
    wr.home_golden_game_points,
    wr.away_golden_game_points,
    wr.home_golden_game_score,
    wr.away_golden_game_score,
    case
        when wr.tie_state <> 'Finished' then null::text
        when wr.home_golden_game_points > wr.away_golden_game_points then 'Home'
        when wr.away_golden_game_points > wr.home_golden_game_points then 'Away'
    end as golden_game_winner_side,
    wr.tie_state,
    wr.winner_side,
    wr.ties_in_schedule,
    wr.rubber_count,
    wr.played_rubber_count,
    wr.singles_rubber_count,
    wr.doubles_rubber_count,
    wr.schedule_fetched_at,
    wr.match_fetched_at
from with_round as wr
