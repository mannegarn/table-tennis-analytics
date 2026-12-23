{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per Polish top-flight team tie (regular season, relegation, and
-- play-offs), FULL OUTER JOINing schedules_raw and matches_raw so a tie never
-- disappears if PZTS edits a schedule page after protocol collection. Naive
-- local Poland timestamps are built from calendar-validated dates and converted
-- explicitly via Europe/Warsaw.
with schedule_ties_raw as (
    select
        {{ jsonb_safe_int('m.value', 'match_id', 'bigint', positive_only=true) }} as match_id,
        s.league_id,
        s.season,
        s.season_start_year::smallint as season_start_year,
        s.division,
        nullif(btrim(m.value ->> 'section_title'), '') as section_title,
        nullif(btrim(m.value ->> 'tie_number'), '') as tie_number,
        nullif(btrim(m.value ->> 'round_number'), '') as round_number,
        nullif(btrim(m.value ->> 'schedule_note'), '') as schedule_note,
        {{ jsonb_safe_iso_date('m.value', 'match_date') }} as sched_match_date,
        case
            when
                jsonb_typeof(m.value -> 'match_time') = 'string'
                and btrim(m.value ->> 'match_time') ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then btrim(m.value ->> 'match_time')
        end as sched_match_time,
        {{ jsonb_safe_int('m.value', 'home_team_id', 'bigint', positive_only=true) }}
            as sched_home_team_id,
        nullif(btrim(m.value ->> 'home_team_name'), '') as sched_home_team_name,
        {{ jsonb_safe_int('m.value', 'away_team_id', 'bigint', positive_only=true) }}
            as sched_away_team_id,
        nullif(btrim(m.value ->> 'away_team_name'), '') as sched_away_team_name,
        nullif(btrim(m.value ->> 'score_raw'), '') as sched_score_raw,
        {{ jsonb_safe_int('m.value', 'home_score', 'smallint') }} as sched_home_score,
        {{ jsonb_safe_int('m.value', 'away_score', 'smallint') }} as sched_away_score,
        {{ jsonb_safe_bool('m.value', 'is_completed', 'false') }} as is_completed_on_schedule,
        {{ jsonb_safe_bool('m.value', 'is_verified_badge', 'false') }} as is_verified_badge,
        m.ord as row_ord,
        s.fetched_at as schedule_fetched_at
    from {{ source('pl_superliga', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'matches') = 'array'
                    then s.payload -> 'matches'
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

schedule_ties as (
    select distinct on (match_id)
        match_id,
        league_id,
        season,
        season_start_year,
        division,
        section_title,
        tie_number,
        round_number,
        schedule_note,
        sched_match_date,
        sched_match_time,
        sched_home_team_id,
        sched_home_team_name,
        sched_away_team_id,
        sched_away_team_name,
        sched_score_raw,
        sched_home_score,
        sched_away_score,
        is_completed_on_schedule,
        is_verified_badge,
        schedule_fetched_at
    from schedule_ties_raw
    where match_id is not null
    order by
        match_id asc,
        season_start_year desc,
        is_verified_badge desc,
        is_completed_on_schedule desc,
        league_id desc,
        row_ord asc
),

raw_tie_rubbers as (
    select
        mr.match_id,
        {{ jsonb_safe_int('r.value', 'rubber_number', 'smallint', positive_only=true) }}
            as rubber_number,
        case
            when jsonb_typeof(r.value -> 'home_players') = 'array'
                then jsonb_array_length(r.value -> 'home_players')
            else 0
        end as home_player_count,
        case
            when jsonb_typeof(r.value -> 'away_players') = 'array'
                then jsonb_array_length(r.value -> 'away_players')
            else 0
        end as away_player_count,
        {{ jsonb_safe_int('r.value', 'home_games_won', 'smallint') }} as home_games_won,
        {{ jsonb_safe_int('r.value', 'away_games_won', 'smallint') }} as away_games_won
    from {{ source('pl_superliga', 'matches_raw') }} as mr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'rubbers') = 'array'
                    then mr.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    where jsonb_typeof(r.value) = 'object'
),

rubber_totals as (
    select
        match_id,
        count(*)::smallint as rubber_count,
        count(*) filter (
            where coalesce(home_games_won, 0) > 0 or coalesce(away_games_won, 0) > 0
        )::smallint as played_rubber_count,
        count(*) filter (
            where home_player_count = 1 and away_player_count = 1
        )::smallint as singles_rubber_count,
        count(*) filter (
            where home_player_count = 2 and away_player_count = 2
        )::smallint as doubles_rubber_count,
        count(*) filter (where home_games_won > away_games_won)::smallint as home_rubbers_won,
        count(*) filter (where away_games_won > home_games_won)::smallint as away_rubbers_won
    from raw_tie_rubbers
    where rubber_number is not null
    group by match_id
),

referee_lists as (
    select
        mr.match_id,
        string_agg(
            nullif(btrim(ref_item.value ->> 'full_name'), ''),
            ', '
            order by ref_item.ord
        ) as referees
    from {{ source('pl_superliga', 'matches_raw') }} as mr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'referees') = 'array'
                    then mr.payload -> 'referees'
                else '[]'::jsonb
            end
        ) with ordinality as ref_item (value, ord)
    where
        jsonb_typeof(ref_item.value) = 'object'
        and nullif(btrim(ref_item.value ->> 'full_name'), '') is not null
    group by mr.match_id
),

combined as (
    select
        coalesce(st.match_id, mr.match_id) as match_id,
        coalesce(st.league_id, mr.league_id) as league_id,
        coalesce(st.season, mr.season) as season,
        coalesce(st.season_start_year, mr.season_start_year::smallint) as season_start_year,
        coalesce(st.division, mr.division) as division,
        (st.match_id is not null) as is_in_schedule,
        st.section_title,
        translate(
            lower(coalesce(st.section_title, '')),
            'ąćęłńóśźżĄĆĘŁŃÓŚŹŻ',
            'acelnoszzacelnoszz'
        ) as section_title_folded,
        coalesce(st.tie_number, nullif(btrim(mr.payload ->> 'tie_number'), '')) as tie_number,
        coalesce(st.round_number, nullif(btrim(mr.payload ->> 'round_label'), '')) as round_number,
        st.schedule_note,
        coalesce(
            {{ jsonb_safe_iso_date('mr.payload', 'match_date') }},
            st.sched_match_date
        ) as match_date_local,
        coalesce(
            case
                when
                    jsonb_typeof(mr.payload -> 'match_time') = 'string'
                    and btrim(mr.payload ->> 'match_time') ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                    then btrim(mr.payload ->> 'match_time')
            end,
            st.sched_match_time
        ) as match_time_local,
        coalesce(
            {{ jsonb_safe_int('mr.payload', 'home_team_id', 'bigint', positive_only=true) }},
            st.sched_home_team_id
        ) as home_team_id,
        coalesce(
            nullif(btrim(mr.payload ->> 'home_team_name'), ''),
            st.sched_home_team_name
        ) as home_team_name,
        coalesce(
            {{ jsonb_safe_int('mr.payload', 'away_team_id', 'bigint', positive_only=true) }},
            st.sched_away_team_id
        ) as away_team_id,
        coalesce(
            nullif(btrim(mr.payload ->> 'away_team_name'), ''),
            st.sched_away_team_name
        ) as away_team_name,
        coalesce(
            {{ jsonb_safe_int('mr.payload', 'home_score', 'smallint') }},
            st.sched_home_score
        ) as home_score,
        coalesce(
            {{ jsonb_safe_int('mr.payload', 'away_score', 'smallint') }},
            st.sched_away_score
        ) as away_score,
        coalesce(
            nullif(btrim(mr.payload ->> 'tie_score_raw'), ''),
            st.sched_score_raw
        ) as score_raw,
        coalesce(st.is_completed_on_schedule, false) as is_completed_on_schedule,
        coalesce(st.is_verified_badge, mr.schedule_is_verified_badge, false) as is_verified_badge,
        mr.is_verified,
        (mr.match_id is not null) as has_match_detail,
        coalesce(rt.rubber_count, 0)::smallint as rubber_count,
        coalesce(rt.played_rubber_count, 0)::smallint as played_rubber_count,
        coalesce(rt.singles_rubber_count, 0)::smallint as singles_rubber_count,
        coalesce(rt.doubles_rubber_count, 0)::smallint as doubles_rubber_count,
        coalesce(rt.home_rubbers_won, 0)::smallint as home_rubbers_won,
        coalesce(rt.away_rubbers_won, 0)::smallint as away_rubbers_won,
        rl.referees,
        nullif(btrim(mr.payload ->> 'cards_raw'), '') as cards_raw,
        nullif(btrim(mr.payload ->> 'notes'), '') as notes,
        st.schedule_fetched_at,
        mr.fetched_at as match_fetched_at
    from schedule_ties as st
    full outer join {{ source('pl_superliga', 'matches_raw') }} as mr
        on st.match_id = mr.match_id
    left join rubber_totals as rt
        on coalesce(st.match_id, mr.match_id) = rt.match_id
    left join referee_lists as rl
        on coalesce(st.match_id, mr.match_id) = rl.match_id
),

with_state as (
    select
        c.*,
        case
            when c.match_date_local is not null and c.match_time_local is not null
                then (c.match_date_local::text || ' ' || c.match_time_local)::timestamp
        end as match_datetime_local,
        case
            when
                c.has_match_detail
                and (
                    (
                        c.is_verified is true
                        and not (
                            c.played_rubber_count = 0
                            and coalesce(c.home_score, 0) = 0
                            and coalesce(c.away_score, 0) = 0
                        )
                    )
                    or (
                        c.is_verified is not true
                        and c.home_score is not null
                        and c.away_score is not null
                        and greatest(c.home_score, c.away_score) >= 3
                        and c.played_rubber_count between 3 and 5
                        and c.home_rubbers_won = c.home_score
                        and c.away_rubbers_won = c.away_score
                    )
                )
                then 'Finished'
            when
                c.has_match_detail
                and (
                    c.played_rubber_count > 0
                    or (
                        c.home_score is not null
                        and c.away_score is not null
                        and (c.home_score > 0 or c.away_score > 0)
                    )
                )
                then 'Live'
            else 'Scheduled'
        end as tie_state
    from combined as c
),

with_round as (
    select
        ws.*,
        case
            when ws.section_title_folded like '%zasadnicz%' then 'regular'
            when ws.section_title_folded like '%utrzyman%' then 'relegation'
            when ws.section_title_folded like '%cwiercfinal%' then 'quarterfinal'
            when ws.section_title_folded like '%polfinal%' then 'semifinal'
            when
                ws.section_title_folded like '%braz%'
                or ws.section_title_folded like '%3. miejsc%'
                or ws.section_title_folded like '%maly final%'
                then 'bronze'
            when ws.section_title_folded like '%final%' then 'final'
            when
                ws.section_title_folded like '%play-off%'
                or ws.section_title_folded like '%playoff%'
                then 'playoff'
        end as stage
    from with_state as ws
)

select
    ws.match_id::text as tie_id,
    ws.match_id,
    ws.league_id,
    ws.league_id::text as source_event_id,
    ws.season,
    ws.season_start_year,
    ws.division,
    case ws.division
        when 'men_superliga' then 'men'
        when 'women_ekstraklasa' then 'women'
    end as gender,
    ws.is_in_schedule,
    ws.section_title,
    ws.stage,
    coalesce(ws.section_title, 'Faza zasadnicza') as raw_round_token,
    case ws.stage
        when 'regular' then 'LEAGUE'
        when 'relegation' then 'PLACEMENT'
        when 'quarterfinal' then 'QF'
        when 'semifinal' then 'SF'
        when 'bronze' then 'BRONZE'
        when 'final' then 'F'
        when 'playoff' then 'PLAYOFF'
    end as round_code,
    case ws.stage
        when 'regular'
            then
                case
                    when ws.round_number is not null then 'Round ' || ws.round_number
                    else 'Regular Season'
                end
        when 'relegation' then 'Relegation Round'
        when 'quarterfinal' then 'Quarterfinal'
        when 'semifinal' then 'Semifinal'
        when 'bronze' then 'Bronze Medal / 3rd Place'
        when 'final' then 'Final'
        when 'playoff' then coalesce(ws.section_title, 'Playoff')
        else coalesce(ws.section_title, 'Regular Season')
    end as round_name,
    case ws.stage
        when 'quarterfinal' then 'knockout'
        when 'semifinal' then 'knockout'
        when 'bronze' then 'knockout'
        when 'final' then 'knockout'
        when 'playoff' then 'knockout'
        when 'relegation' then 'placement'
        else 'league'
    end as round_stage,
    case ws.stage
        when 'quarterfinal' then 70::smallint
        when 'semifinal' then 80::smallint
        when 'bronze' then 85::smallint
        when 'final' then 90::smallint
        when 'relegation' then 110::smallint
        when 'playoff' then 70::smallint
        else 20::smallint
    end as round_order,
    ws.tie_number,
    ws.round_number,
    ws.schedule_note,
    ws.match_date_local,
    ws.match_time_local,
    ws.match_datetime_local,
    (ws.match_datetime_local at time zone 'Europe/Warsaw') as match_start_utc,
    ws.home_team_id,
    ws.home_team_name,
    ws.away_team_id,
    ws.away_team_name,
    ws.home_score,
    ws.away_score,
    ws.score_raw,
    ws.is_completed_on_schedule,
    ws.is_verified_badge,
    ws.is_verified,
    ws.has_match_detail,
    (
        ws.tie_state = 'Finished'
        and ws.is_verified is true
        and ws.played_rubber_count = 0
        and ws.home_score is not null
        and ws.away_score is not null
        and greatest(ws.home_score, ws.away_score) = 3
        and least(ws.home_score, ws.away_score) = 0
    ) as is_team_walkover,
    (
        ws.tie_state = 'Finished'
        and ws.is_verified is true
        and ws.played_rubber_count > 0
        and ws.home_score is not null
        and ws.away_score is not null
        and (
            ws.home_score <> ws.home_rubbers_won
            or ws.away_score <> ws.away_rubbers_won
        )
    ) as is_admin_overturned_tie,
    ws.tie_state,
    ws.rubber_count,
    ws.played_rubber_count,
    ws.singles_rubber_count,
    ws.doubles_rubber_count,
    ws.home_rubbers_won,
    ws.away_rubbers_won,
    ws.referees,
    ws.cards_raw,
    ws.notes,
    ht.venue_address,
    ht.table_model as home_table_model,
    ht.ball_model as home_ball_model,
    ht.flooring as home_flooring,
    ws.schedule_fetched_at,
    ws.match_fetched_at
from with_round as ws
left join {{ ref('stg_pl_superliga__teams') }} as ht
    on ws.home_team_id = ht.team_id
