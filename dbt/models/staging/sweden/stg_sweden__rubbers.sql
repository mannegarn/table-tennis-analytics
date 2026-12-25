{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Swedish matches and Pingisligan team rubbers (1 row per rubber_id:
-- 'ttstat:<tie_id>:<rubber_number>' for Pingisligan or 'sbtf:<match_id>' for
-- Bordtennis-SM senior singles).
--
-- Key invariants:
--   1. Pingisligan walkovers with 'overall_score_raw = w.o.' derive
--      winner_side deterministically from the 1-point step in
--      running_tie_score relative to the previous rubber in the same tie.
--   2. Pingisligan placeholder 'Okänd' slots leave player_id NULL (never
--      minting synthetic player IDs).
--   3. Bordtennis-SM (SBTF Stupa) game winners and results_game_scores are
--      derived strictly from participants[].points, never Stupa sets_won.
--   4. Date-only SM 2025 matches anchor at 12:00 Europe/Stockholm (11:00 UTC
--      same calendar day) so UTC date conversion never shifts a match backward.
with ttstat_raw_rubbers as (
    select
        'ttstat:' || m.tie_id::text || ':' || (
            {{ jsonb_safe_int(
                'r.value', 'rubber_number', sql_type='smallint', positive_only=true
            ) }}
        )::text as rubber_id,
        m.tie_id::text as tie_id,
        m.tie_id::text as parent_tie_id,
        {{ jsonb_safe_int('r.value', 'rubber_number', sql_type='smallint', positive_only=true) }}
            as rubber_number,
        coalesce(t.source_event_id, 'pingisligan-' || m.season) as source_event_id,
        coalesce(t.season, m.season) as season,
        coalesce(t.season_start_year, m.season_start_year) as season_start_year,
        coalesce(t.phase, m.phase) as phase,
        coalesce(
            t.gender_category,
            case m.gender_scope
                when 'M' then 'men'::text
                when 'F' then 'women'::text
            end
        ) as gender_category,
        coalesce(
            case t.gender_category
                when 'men' then 'M'::text
                when 'women' then 'F'::text
            end,
            m.gender_scope
        ) as gender,
        coalesce(
            t.round_code,
            case
                when m.phase = 'playoffs' then 'PLAYOFF'::text
                else 'LEAGUE'::text
            end
        ) as round_code,
        coalesce(t.round_label, {{ jsonb_text('m.payload', 'round_label') }})
            as round_label,
        coalesce(
            t.round_stage,
            case
                when m.phase = 'playoffs' then 'knockout'::text
                else 'league'::text
            end
        ) as round_stage,
        coalesce(
            t.round_order,
            case
                when m.phase = 'playoffs' then 55::smallint
                else 10::smallint
            end
        ) as round_order,
        coalesce(
            t.match_date_local,
            {{ jsonb_safe_iso_date('m.payload', 'match_date_local') }}
        ) as match_date_local,
        coalesce(t.match_time_local, {{ jsonb_text('m.payload', 'match_time_local') }})
            as match_time_local,
        coalesce(t.home_team, {{ jsonb_text('m.payload', 'home_team') }})
            as home_team_name,
        coalesce(t.away_team, {{ jsonb_text('m.payload', 'away_team') }})
            as away_team_name,
        coalesce(
            {{ jsonb_text('r.value', 'discipline') }},
            case
                when
                    jsonb_array_length(
                        case
                            when jsonb_typeof(r.value -> 'home_players') = 'array'
                                then r.value -> 'home_players'
                            else '[]'::jsonb
                        end
                    ) = 2
                    or jsonb_array_length(
                        case
                            when jsonb_typeof(r.value -> 'away_players') = 'array'
                                then r.value -> 'away_players'
                            else '[]'::jsonb
                        end
                    ) = 2
                    then 'doubles'::text
            end
        ) as discipline,
        case
            when
                btrim(coalesce(r.value -> 'home_players' -> 0 ->> 'player_id', ''))
                ~ '^[1-9][0-9]*$'
                then 'ttstat:' || btrim(r.value -> 'home_players' -> 0 ->> 'player_id')
        end as home_player_1_id,
        nullif(btrim(r.value -> 'home_players' -> 0 ->> 'name'), '')
            as home_player_1_name,
        case
            when
                btrim(coalesce(r.value -> 'home_players' -> 1 ->> 'player_id', ''))
                ~ '^[1-9][0-9]*$'
                then 'ttstat:' || btrim(r.value -> 'home_players' -> 1 ->> 'player_id')
        end as home_player_2_id,
        nullif(btrim(r.value -> 'home_players' -> 1 ->> 'name'), '')
            as home_player_2_name,
        case
            when
                btrim(coalesce(r.value -> 'away_players' -> 0 ->> 'player_id', ''))
                ~ '^[1-9][0-9]*$'
                then 'ttstat:' || btrim(r.value -> 'away_players' -> 0 ->> 'player_id')
        end as away_player_1_id,
        nullif(btrim(r.value -> 'away_players' -> 0 ->> 'name'), '')
            as away_player_1_name,
        case
            when
                btrim(coalesce(r.value -> 'away_players' -> 1 ->> 'player_id', ''))
                ~ '^[1-9][0-9]*$'
                then 'ttstat:' || btrim(r.value -> 'away_players' -> 1 ->> 'player_id')
        end as away_player_2_id,
        nullif(btrim(r.value -> 'away_players' -> 1 ->> 'name'), '')
            as away_player_2_name,
        {{ jsonb_text('r.value', 'overall_score_raw') }} as overall_score_raw,
        {{ jsonb_safe_int('r.value', 'home_games_won', sql_type='smallint') }}
            as home_games_won,
        {{ jsonb_safe_int('r.value', 'away_games_won', sql_type='smallint') }}
            as away_games_won,
        {{ jsonb_text('r.value', 'running_tie_score') }} as running_tie_score,
        coalesce({{ jsonb_safe_bool('r.value', 'is_walkover') }}, false)
            as is_walkover_flag,
        case
            when jsonb_typeof(r.value -> 'games') = 'array'
                then r.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        m.fetched_at
    from {{ source('sweden', 'ttstat_matches_raw') }} as m
    left join {{ ref('stg_sweden__ties') }} as t
        on m.tie_id::text = t.tie_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    where
        jsonb_typeof(r.value) = 'object'
        and {{ jsonb_safe_int(
            'r.value', 'rubber_number', sql_type='smallint', positive_only=true
        ) }} is not null
),

ttstat_with_running as (
    select
        r.*,
        coalesce(
            r.is_walkover_flag
            or lower(coalesce(r.overall_score_raw, ''))
            ~ '(w\.?\s*o\.?|walkover|ret|inj)',
            false
        ) as is_default_upstream,
        case
            when lower(coalesce(r.overall_score_raw, '')) ~ '\bret\b' then 'RET'::text
            when lower(coalesce(r.overall_score_raw, '')) ~ '\binj\b' then 'INJ'::text
            when
                r.is_walkover_flag
                or lower(coalesce(r.overall_score_raw, ''))
                ~ '(w\.?\s*o\.?|walkover)'
                then 'WO'::text
        end as result_suffix,
        case
            when r.running_tie_score ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(r.running_tie_score, '-', 1)::smallint
        end as run_home,
        case
            when r.running_tie_score ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(r.running_tie_score, '-', 2)::smallint
        end as run_away
    from ttstat_raw_rubbers as r
),

ttstat_with_lag as (
    select
        r.*,
        coalesce(
            lag(r.run_home) over (
                partition by r.tie_id
                order by r.rubber_number asc
            ),
            0::smallint
        ) as prev_run_home,
        coalesce(
            lag(r.run_away) over (
                partition by r.tie_id
                order by r.rubber_number asc
            ),
            0::smallint
        ) as prev_run_away
    from ttstat_with_running as r
),

ttstat_game_stats as (
    select
        r.rubber_id,
        count(*)::smallint as games_count,
        count(*) filter (
            where
            {{ jsonb_safe_int('g.value', 'home_points', sql_type='smallint') }}
            > {{ jsonb_safe_int('g.value', 'away_points', sql_type='smallint') }}
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            {{ jsonb_safe_int('g.value', 'away_points', sql_type='smallint') }}
            > {{ jsonb_safe_int('g.value', 'home_points', sql_type='smallint') }}
        )::smallint as derived_away_games_won,
        string_agg(
            (g.value ->> 'home_points') || '-' || (g.value ->> 'away_points'),
            ','
            order by g.ord asc
        ) as results_game_scores_raw
    from ttstat_with_lag as r
    cross join
        lateral jsonb_array_elements(r.games_json)
        with ordinality as g (value, ord)
    where
        not r.is_default_upstream
        and jsonb_typeof(g.value) = 'object'
        and {{ jsonb_safe_int('g.value', 'home_points', sql_type='smallint') }} is not null
        and {{ jsonb_safe_int('g.value', 'away_points', sql_type='smallint') }} is not null
    group by r.rubber_id
),

ttstat_final as (
    select
        r.rubber_id,
        r.tie_id,
        r.parent_tie_id,
        r.rubber_number,
        true as is_team_rubber,
        r.source_event_id,
        'ttstat'::text as upstream_source,
        'pingisligan'::text as competition_type,
        r.season,
        r.season_start_year,
        r.phase,
        r.discipline,
        r.gender,
        r.gender_category,
        'Finished'::text as game_state,
        r.round_code,
        r.round_label,
        r.round_stage,
        r.round_order,
        case
            when
                r.discipline = 'doubles'
                and coalesce(greatest(r.home_games_won, r.away_games_won), 2) <= 2
                then 'best_of_3'::text
            else 'best_of_5'::text
        end as match_format,
        case
            when
                r.discipline = 'doubles'
                and coalesce(greatest(r.home_games_won, r.away_games_won), 2) <= 2
                then 3::smallint
            else 5::smallint
        end as best_of,
        null::smallint as scheduled_games,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        r.home_player_1_id,
        r.home_player_1_name,
        r.home_player_2_id,
        r.home_player_2_name,
        r.home_team_name,
        r.away_player_1_id,
        r.away_player_1_name,
        r.away_player_2_id,
        r.away_player_2_name,
        r.away_team_name,
        r.overall_score_raw,
        r.result_suffix,
        r.is_default_upstream,
        r.home_games_won,
        r.away_games_won,
        coalesce(gs.games_count, 0::smallint) as games_count,
        gs.derived_home_games_won,
        gs.derived_away_games_won,
        gs.results_game_scores_raw,
        case
            when
                not r.is_default_upstream
                and r.home_games_won is not null
                and r.away_games_won is not null
                and r.home_games_won <> r.away_games_won
                then
                    case
                        when r.home_games_won > r.away_games_won then 1::smallint
                        else 2::smallint
                    end
            when
                r.run_home is not null
                and r.run_away is not null
                and (r.run_home - r.prev_run_home) = 1
                and (r.run_away - r.prev_run_away) = 0
                then 1::smallint
            when
                r.run_home is not null
                and r.run_away is not null
                and (r.run_away - r.prev_run_away) = 1
                and (r.run_home - r.prev_run_home) = 0
                then 2::smallint
            when
                r.home_games_won is not null
                and r.away_games_won is not null
                and r.home_games_won <> r.away_games_won
                then
                    case
                        when r.home_games_won > r.away_games_won then 1::smallint
                        else 2::smallint
                    end
        end as winner_side,
        r.match_date_local,
        (
            r.match_date_local::text
            || ' '
            || coalesce(r.match_time_local, '12:00')
            || ':00'
        )::timestamp as start_date_local,
        (
            (
                r.match_date_local::text
                || ' '
                || coalesce(r.match_time_local, '12:00')
                || ':00'
            )::timestamp at time zone 'Europe/Stockholm'
        ) as start_date_utc,
        r.fetched_at
    from ttstat_with_lag as r
    left join ttstat_game_stats as gs
        on r.rubber_id = gs.rubber_id
),

-- Branch 2: Bordtennis-SM senior singles via SBTF Stupa OTT API
sbtf_raw_matches as (
    select
        'sbtf:' || btrim(m.value ->> 'id') as rubber_id,
        'sm-' || e.event_year::text as source_event_id,
        e.event_year::text as season,
        e.event_year::smallint as season_start_year,
        e.start_date as event_start_date,
        e.end_date as event_end_date,
        case c.gender_category
            when 'men' then 'M'::text
            when 'women' then 'F'::text
        end as gender,
        c.gender_category,
        nullif(btrim(m.value ->> 'status'), '') as status,
        nullif(btrim(m.value -> 'round' ->> 'name'), '') as round_label,
        case
            when btrim(coalesce(m.value ->> 'winner', '')) ~ '^[1-9][0-9]*$'
                then (btrim(m.value ->> 'winner'))::bigint
        end as winner_participant_id,
        case
            when
                btrim(coalesce(m.value ->> 'start_time', ''))
                ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then (btrim(m.value ->> 'start_time'))::timestamp
            when
                btrim(coalesce(m.value ->> 'start_time', ''))
                ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$'
                then (
                    (btrim(m.value ->> 'start_time'))::timestamptz
                    at time zone 'Europe/Stockholm'
                )
        end as parsed_start_local,
        m.value -> 'participants' as participants_json,
        r.fetched_at
    from {{ source('sweden', 'sbtf_category_matches_raw') }} as r
    inner join {{ source('sweden', 'sbtf_category_targets') }} as c
        on r.event_category_id = c.event_category_id
    inner join {{ source('sweden', 'sbtf_event_targets') }} as e
        on c.event_id = e.event_id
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

sbtf_sides as (
    select
        sm.rubber_id,
        row_number() over (
            partition by sm.rubber_id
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
            when
                jsonb_typeof(p.value -> 'participant_details') = 'array'
                and btrim(
                    coalesce(
                        p.value -> 'participant_details' -> 0 ->> 'user_role_id', ''
                    )
                ) ~ '^[1-9][0-9]*$'
                then
                    'sbtf:'
                    || btrim(p.value -> 'participant_details' -> 0 ->> 'user_role_id')
        end as player_id,
        coalesce(
            nullif(
                btrim(
                    regexp_replace(
                        coalesce(
                            p.value -> 'participant_details' -> 0 ->> 'name', ''
                        ),
                        '\s+',
                        ' ',
                        'g'
                    )
                ),
                ''
            ),
            nullif(
                btrim(
                    regexp_replace(
                        coalesce(p.value ->> 'participant_name', ''), '\s+', ' ', 'g'
                    )
                ),
                ''
            )
        ) as player_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(
                        p.value -> 'participant_details' -> 0 ->> 'parent_name', ''
                    ),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as club_name,
        coalesce({{ jsonb_safe_bool('p.value', 'walkover') }}, false)
            as is_walkover_side,
        case
            when jsonb_typeof(p.value -> 'points') = 'array'
                then p.value -> 'points'
            else '[]'::jsonb
        end as points_json
    from sbtf_raw_matches as sm
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sm.participants_json) = 'array'
                    then sm.participants_json
                else '[]'::jsonb
            end
        ) with ordinality as p (value, ord)
    where jsonb_typeof(p.value) = 'object'
),

sbtf_paired as (
    select
        rubber_id,
        (array_agg(participant_id) filter (where side_num = 1))[1] as p1_participant_id,
        (array_agg(player_id) filter (where side_num = 1))[1] as home_player_1_id,
        (array_agg(player_name) filter (where side_num = 1))[1] as home_player_1_name,
        (array_agg(club_name) filter (where side_num = 1))[1] as home_team_name,
        coalesce(
            (array_agg(points_json) filter (where side_num = 1))[1],
            '[]'::jsonb
        ) as home_points_json,
        (array_agg(participant_id) filter (where side_num = 2))[1] as p2_participant_id,
        (array_agg(player_id) filter (where side_num = 2))[1] as away_player_1_id,
        (array_agg(player_name) filter (where side_num = 2))[1] as away_player_1_name,
        (array_agg(club_name) filter (where side_num = 2))[1] as away_team_name,
        coalesce(
            (array_agg(points_json) filter (where side_num = 2))[1],
            '[]'::jsonb
        ) as away_points_json,
        bool_or(is_walkover_side) as any_walkover_flag
    from sbtf_sides
    group by rubber_id
),

sbtf_points_parsed as (
    select
        sp.rubber_id,
        hp.ord,
        case
            when btrim(coalesce(hp.val, '')) ~ '^[0-9]{1,4}$'
                then btrim(hp.val)::smallint
        end as home_points,
        case
            when btrim(coalesce(ap.val, '')) ~ '^[0-9]{1,4}$'
                then btrim(ap.val)::smallint
        end as away_points
    from sbtf_paired as sp
    cross join
        lateral jsonb_array_elements_text(sp.home_points_json)
        with ordinality as hp (val, ord)
    inner join
        lateral jsonb_array_elements_text(sp.away_points_json)
        with ordinality as ap (val, ord)
        on hp.ord = ap.ord
    where not sp.any_walkover_flag
),

sbtf_game_stats as (
    select
        rubber_id,
        count(*)::smallint as games_count,
        count(*) filter (where home_points > away_points)::smallint
            as derived_home_games_won,
        count(*) filter (where away_points > home_points)::smallint
            as derived_away_games_won,
        string_agg(
            home_points::text || '-' || away_points::text,
            ','
            order by ord asc
        ) as results_game_scores_raw
    from sbtf_points_parsed
    where
        home_points is not null
        and away_points is not null
        and (home_points > 0 or away_points > 0)
    group by rubber_id
),

sbtf_enriched as (
    select
        sm.rubber_id,
        sm.source_event_id,
        sm.season,
        sm.season_start_year,
        sm.event_start_date,
        sm.event_end_date,
        sm.gender,
        sm.gender_category,
        sm.status,
        sm.round_label,
        case
            when lower(coalesce(sm.round_label, '')) ~ '^round\s+[1-9][0-9]*$'
                then 'GROUP'::text
            when lower(coalesce(sm.round_label, '')) = 'round of 64' then 'R64'::text
            when lower(coalesce(sm.round_label, '')) = 'round of 32' then 'R32'::text
            when lower(coalesce(sm.round_label, '')) = 'round of 16' then 'R16'::text
            when lower(coalesce(sm.round_label, '')) like 'quarter%' then 'QF'::text
            when lower(coalesce(sm.round_label, '')) like 'semi%' then 'SF'::text
            when lower(coalesce(sm.round_label, '')) like 'bronze%' then 'BRONZE'::text
            when lower(coalesce(sm.round_label, '')) = 'final' then 'F'::text
            else 'PLAYOFF'::text
        end as round_code,
        case
            when lower(coalesce(sm.round_label, '')) ~ '^round\s+[1-9][0-9]*$'
                then 'group'::text
            else 'knockout'::text
        end as round_stage,
        case
            when lower(coalesce(sm.round_label, '')) = 'round 1' then 11::smallint
            when lower(coalesce(sm.round_label, '')) = 'round 2' then 12::smallint
            when lower(coalesce(sm.round_label, '')) = 'round 3' then 13::smallint
            when lower(coalesce(sm.round_label, '')) ~ '^round\s+[0-9]+$' then 15::smallint
            when lower(coalesce(sm.round_label, '')) = 'round of 64' then 40::smallint
            when lower(coalesce(sm.round_label, '')) = 'round of 32' then 50::smallint
            when lower(coalesce(sm.round_label, '')) = 'round of 16' then 60::smallint
            when lower(coalesce(sm.round_label, '')) like 'quarter%' then 70::smallint
            when lower(coalesce(sm.round_label, '')) like 'semi%' then 80::smallint
            when lower(coalesce(sm.round_label, '')) like 'bronze%' then 85::smallint
            when lower(coalesce(sm.round_label, '')) = 'final' then 90::smallint
            else 55::smallint
        end as round_order,
        case
            when
                lower(coalesce(sm.round_label, '')) ~ '^round\s+[1-9][0-9]*$'
                or jsonb_array_length(sp.home_points_json) = 5
                then 5::smallint
            else 7::smallint
        end as best_of,
        sp.p1_participant_id,
        sp.home_player_1_id,
        sp.home_player_1_name,
        sp.home_team_name,
        sp.p2_participant_id,
        sp.away_player_1_id,
        sp.away_player_1_name,
        sp.away_team_name,
        (
            sp.any_walkover_flag
            or (
                sm.status = 'SCORED'
                and sm.winner_participant_id is not null
                and coalesce(gs.games_count, 0) = 0
            )
        ) as is_default_upstream,
        sm.winner_participant_id,
        coalesce(gs.games_count, 0::smallint) as games_count,
        gs.derived_home_games_won,
        gs.derived_away_games_won,
        gs.results_game_scores_raw,
        sm.parsed_start_local,
        sm.fetched_at
    from sbtf_raw_matches as sm
    inner join sbtf_paired as sp
        on sm.rubber_id = sp.rubber_id
    left join sbtf_game_stats as gs
        on sm.rubber_id = gs.rubber_id
    where
        sm.status = 'SCORED'
        and sp.home_player_1_id is not null
        and sp.away_player_1_id is not null
        and lower(coalesce(sp.home_player_1_name, '')) <> 'bye'
        and lower(coalesce(sp.away_player_1_name, '')) <> 'bye'
),

sbtf_dated as (
    select
        se.*,
        coalesce(
            se.parsed_start_local::date,
            case
                when se.round_code in ('GROUP', 'R64', 'R32')
                    then least(se.event_start_date + 1, se.event_end_date)
                when se.round_code in ('R16', 'QF')
                    then least(se.event_start_date + 2, se.event_end_date)
                else se.event_end_date
            end
        ) as match_date_local
    from sbtf_enriched as se
),

sbtf_final as (
    select
        se.rubber_id,
        se.rubber_id as tie_id,
        null::text as parent_tie_id,
        1::smallint as rubber_number,
        false as is_team_rubber,
        se.source_event_id,
        'sbtf'::text as upstream_source,
        'sm'::text as competition_type,
        se.season,
        se.season_start_year,
        'championships'::text as phase,
        'singles'::text as discipline,
        se.gender,
        se.gender_category,
        'Finished'::text as game_state,
        se.round_code,
        se.round_label,
        se.round_stage,
        se.round_order,
        case se.best_of
            when 5 then 'best_of_5'::text
            else 'best_of_7'::text
        end as match_format,
        se.best_of,
        null::smallint as scheduled_games,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        se.home_player_1_id,
        se.home_player_1_name,
        null::text as home_player_2_id,
        null::text as home_player_2_name,
        se.home_team_name,
        se.away_player_1_id,
        se.away_player_1_name,
        null::text as away_player_2_id,
        null::text as away_player_2_name,
        se.away_team_name,
        case
            when se.is_default_upstream then 'w.o.'::text
            when
                se.derived_home_games_won is not null
                and se.derived_away_games_won is not null
                then
                    se.derived_home_games_won::text
                    || '-'
                    || se.derived_away_games_won::text
        end as overall_score_raw,
        case when se.is_default_upstream then 'WO'::text end as result_suffix,
        se.is_default_upstream,
        case
            when not se.is_default_upstream then se.derived_home_games_won
        end as home_games_won,
        case
            when not se.is_default_upstream then se.derived_away_games_won
        end as away_games_won,
        se.games_count,
        se.derived_home_games_won,
        se.derived_away_games_won,
        se.results_game_scores_raw,
        case
            when se.winner_participant_id = se.p1_participant_id then 1::smallint
            when se.winner_participant_id = se.p2_participant_id then 2::smallint
            when se.derived_home_games_won > se.derived_away_games_won then 1::smallint
            when se.derived_away_games_won > se.derived_home_games_won then 2::smallint
        end as winner_side,
        se.match_date_local,
        coalesce(
            se.parsed_start_local,
            (se.match_date_local::timestamp + interval '12 hours')
        ) as start_date_local,
        (
            coalesce(
                se.parsed_start_local,
                (se.match_date_local::timestamp + interval '12 hours')
            ) at time zone 'Europe/Stockholm'
        ) as start_date_utc,
        se.fetched_at
    from sbtf_dated as se
)

select * from ttstat_final
union all
select * from sbtf_final
