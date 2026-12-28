{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged USA National Championships and US Open senior singles matches
-- (1 row per tournament_id:match_key). Unpacks ingest_usa.draws_raw once in a
-- materialized CTE, derives best_of by strict majority mode per stage and round
-- (handling both Bo5 RR and 2021 US Open Bo7 RR as well as Bo5/Bo7 KO cutoffs),
-- expands Omnipong signed loser-point tokens cleanly via flat LATERAL CTEs, and
-- caps estimated finished match timestamps against fetched_at in the
-- tournament's local timezone.
with source_payloads as (
    select
        tournament_id,
        ev,
        st,
        category as raw_category,
        stage_type as raw_stage_type,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'matches') = 'array'
                then payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('usa', 'draws_raw') }}
),

unpacked as materialized (
    select
        sp.tournament_id,
        sp.ev,
        sp.st,
        sp.raw_category,
        sp.raw_stage_type,
        sp.fetched_at,
        {{ jsonb_text('m.value', 'match_key') }} as match_key,
        coalesce({{ jsonb_text('m.value', 'category') }}, sp.raw_category)
            as category,
        coalesce({{ jsonb_text('m.value', 'stage_type') }}, sp.raw_stage_type)
            as stage_type,
        {{ jsonb_text('m.value', 'round_label_raw') }} as round_label_raw,
        {{ jsonb_text('m.value', 'round_code') }} as round_code,
        {{ jsonb_safe_int('m.value', 'round_order', sql_type='smallint') }}
            as round_order,
        {{ jsonb_safe_int(
            'm.value',
            'group_number',
            sql_type='smallint',
            positive_only=true
        ) }} as group_number,
        {{ jsonb_safe_int(
            'm.value',
            'match_number_in_round',
            sql_type='integer',
            positive_only=true
        ) }} as match_number_in_round,
        {{ jsonb_text('m.value', 'table_number') }} as table_number,
        {{ jsonb_safe_int(
            'm.value',
            'p1_omnipong_player_id',
            sql_type='integer',
            positive_only=true
        ) }} as p1_omnipong_player_id,
        {{ jsonb_text('m.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('m.value', 'p1_full_name') }} as p1_full_name,
        {{ jsonb_safe_int(
            'm.value',
            'p1_seed',
            sql_type='smallint',
            positive_only=true
        ) }} as p1_seed,
        {{ jsonb_safe_int(
            'm.value',
            'p1_rating',
            sql_type='smallint',
            positive_only=true
        ) }} as p1_rating,
        {{ jsonb_safe_int(
            'm.value',
            'p2_omnipong_player_id',
            sql_type='integer',
            positive_only=true
        ) }} as p2_omnipong_player_id,
        {{ jsonb_text('m.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_text('m.value', 'p2_full_name') }} as p2_full_name,
        {{ jsonb_safe_int(
            'm.value',
            'p2_seed',
            sql_type='smallint',
            positive_only=true
        ) }} as p2_seed,
        {{ jsonb_safe_int(
            'm.value',
            'p2_rating',
            sql_type='smallint',
            positive_only=true
        ) }} as p2_rating,
        {{ jsonb_safe_bool('m.value', 'is_bye') }} as is_bye,
        {{ jsonb_safe_bool('m.value', 'is_skipped') }} as is_skipped,
        {{ jsonb_safe_bool('m.value', 'is_default') }} as is_default,
        {{ jsonb_safe_bool('m.value', 'is_double_default') }}
            as is_double_default,
        coalesce({{ jsonb_text('m.value', 'game_state') }}, 'Scheduled')
            as game_state,
        {{ jsonb_safe_int(
            'm.value',
            'winner_side',
            sql_type='smallint',
            positive_only=true
        ) }} as upstream_winner_side,
        {{ jsonb_text('m.value', 'raw_score_str') }} as raw_score_str,
        {{ jsonb_safe_bool('m.value', 'has_malformed_token') }}
            as parser_has_malformed_token,
        {{ jsonb_safe_bool('m.value', 'mirror_consistent', 'true') }}
            as mirror_consistent,
        case
            when jsonb_typeof(m.value -> 'winner_score_tokens') = 'array'
                then m.value -> 'winner_score_tokens'
            else '[]'::jsonb
        end as winner_score_tokens_json
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.matches_json) as m (value)
    where
        jsonb_typeof(m.value) = 'object'
        and {{ jsonb_text('m.value', 'match_key') }} is not null
),

raw_tokens as materialized (
    select
        u.tournament_id,
        u.match_key,
        tok.ord,
        jsonb_typeof(tok.val) as tok_type,
        case
            when jsonb_typeof(tok.val) = 'string'
                then btrim(tok.val #>> '{}')
        end as tok_str
    from unpacked as u
    cross join
        lateral jsonb_array_elements(u.winner_score_tokens_json)
        with ordinality as tok (val, ord)
),

token_summary as materialized (
    select
        tournament_id,
        match_key,
        count(*)::smallint as raw_token_count,
        count(*) filter (
            where
            tok_type = 'string'
            and (
                tok_str ~ '^\+?[1-9][0-9]?$'
                or tok_str = '+0'
            )
        )::smallint as raw_pos_count,
        count(*) filter (
            where
            tok_type = 'string'
            and tok_str ~ '^-[0-9]{1,2}$'
        )::smallint as raw_neg_count,
        count(*) filter (
            where
            tok_type = 'string'
            and tok_str = '0'
        )::smallint as raw_bare_zero_count,
        coalesce(
            bool_or(
                tok_type <> 'string'
                or tok_str !~ '^[+-]?[0-9]{1,2}$'
            ),
            false
        ) as sql_has_malformed_token
    from raw_tokens
    group by
        tournament_id,
        match_key
),

unpacked_with_tokens as (
    select
        u.*,
        coalesce(ts.raw_token_count, 0::smallint) as raw_token_count,
        coalesce(ts.raw_pos_count, 0::smallint) as raw_pos_count,
        coalesce(ts.raw_neg_count, 0::smallint) as raw_neg_count,
        coalesce(ts.raw_bare_zero_count, 0::smallint) as raw_bare_zero_count,
        coalesce(ts.sql_has_malformed_token, false) as sql_has_malformed_token
    from unpacked as u
    left join token_summary as ts
        on
            u.tournament_id = ts.tournament_id
            and u.match_key = ts.match_key
),

-- Strict majority-mode best_of per (tournament_id, category, stage_type,
-- round_code). Excludes matches with bare '0' tokens when tallying votes so
-- bare zeros never bias format detection. Covers both Stage 1 RR (mostly Bo5,
-- with 2021 US Open played as Bo7) and Stage 2 KO cutoffs.
round_votes as (
    select
        tournament_id,
        category,
        stage_type,
        round_code,
        min(round_order)::smallint as round_order,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_bye
            and not is_skipped
            and not is_default
            and not parser_has_malformed_token
            and not sql_has_malformed_token
            and (
                (raw_bare_zero_count = 0 and raw_pos_count = 4)
                or raw_token_count >= 6
            )
        )::integer as round_bo7_votes,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_bye
            and not is_skipped
            and not is_default
            and not parser_has_malformed_token
            and not sql_has_malformed_token
            and raw_bare_zero_count = 0
            and raw_pos_count = 3
            and raw_token_count <= 5
        )::integer as round_bo5_votes
    from unpacked_with_tokens
    group by
        tournament_id,
        category,
        stage_type,
        round_code
),

round_formats as (
    select
        rv.tournament_id,
        rv.category,
        rv.stage_type,
        rv.round_code,
        rv.round_bo7_votes,
        rv.round_bo5_votes,
        case
            when rv.round_bo7_votes > rv.round_bo5_votes then 7::smallint
            when rv.round_bo5_votes > rv.round_bo7_votes then 5::smallint
            when
                coalesce(
                    bool_or(rv.round_bo7_votes > rv.round_bo5_votes) over (
                        partition by
                            rv.tournament_id,
                            rv.category,
                            rv.stage_type
                        order by rv.round_order asc
                        rows between unbounded preceding and 1 preceding
                    ),
                    false
                )
                then 7::smallint
            else 5::smallint
        end as best_of
    from round_votes as rv
),

with_best_of as materialized (
    select
        u.*,
        coalesce(rf.best_of, 5::smallint) as best_of,
        ((coalesce(rf.best_of, 5::smallint) + 1) / 2)::smallint as target_wins,
        (
            ((coalesce(rf.best_of, 5::smallint) + 1) / 2) - u.raw_pos_count
        )::smallint as needed_zero_wins
    from unpacked_with_tokens as u
    left join round_formats as rf
        on
            u.tournament_id = rf.tournament_id
            and u.category = rf.category
            and u.stage_type = rf.stage_type
            and u.round_code = rf.round_code
),

scored_tokens as (
    select
        wb.tournament_id,
        wb.match_key,
        wb.upstream_winner_side,
        rt.ord,
        case
            when rt.tok_type <> 'string' then null::smallint
            when rt.tok_str !~ '^[+-]?[0-9]{1,2}$' then null::smallint
            when rt.tok_str ~ '^[+-]'
                then substring(rt.tok_str from 2)::smallint
            else rt.tok_str::smallint
        end as mag,
        case
            when rt.tok_type <> 'string' then null::boolean
            when rt.tok_str !~ '^[+-]?[0-9]{1,2}$' then null::boolean
            when rt.tok_str = '0' and wb.needed_zero_wins = 0 then false
            when rt.tok_str = '0' then true
            when left(rt.tok_str, 1) = '-' then false
            else true
        end as winner_won_game
    from with_best_of as wb
    inner join raw_tokens as rt
        on
            wb.tournament_id = rt.tournament_id
            and wb.match_key = rt.match_key
    where
        wb.game_state = 'Finished'
        and not wb.is_bye
        and not wb.is_skipped
        and not wb.is_default
        and wb.upstream_winner_side in (1, 2)
),

scored_points as (
    select
        tournament_id,
        match_key,
        ord,
        case
            when upstream_winner_side = 1 and winner_won_game
                then greatest(11, mag + 2)::smallint
            when upstream_winner_side = 1 then mag
            when winner_won_game then mag
            else greatest(11, mag + 2)::smallint
        end as home_pts,
        case
            when upstream_winner_side = 1 and winner_won_game then mag
            when upstream_winner_side = 1
                then greatest(11, mag + 2)::smallint
            when winner_won_game then greatest(11, mag + 2)::smallint
            else mag
        end as away_pts
    from scored_tokens
    where
        mag is not null
        and winner_won_game is not null
),

game_stats as materialized (
    select
        tournament_id,
        match_key,
        count(*)::smallint as games_count,
        count(*) filter (where home_pts > away_pts)::smallint
            as derived_home_games_won,
        count(*) filter (where away_pts > home_pts)::smallint
            as derived_away_games_won,
        string_agg(
            home_pts::text || '-' || away_pts::text,
            ',' order by ord asc
        ) as results_game_scores_raw
    from scored_points
    group by
        tournament_id,
        match_key
),

expanded as (
    select
        wb.*,
        (
            wb.raw_bare_zero_count > 0
            and wb.needed_zero_wins > 0
            and wb.needed_zero_wins < wb.raw_bare_zero_count
        ) as has_ambiguous_zero_score,
        coalesce(gs.games_count, 0::smallint) as games_count,
        coalesce(gs.derived_home_games_won, 0::smallint)
            as derived_home_games_won,
        coalesce(gs.derived_away_games_won, 0::smallint)
            as derived_away_games_won,
        gs.results_game_scores_raw
    from with_best_of as wb
    left join game_stats as gs
        on
            wb.tournament_id = gs.tournament_id
            and wb.match_key = gs.match_key
),

timed as (
    select
        x.*,
        ev.source_event_id,
        ev.event_family,
        ev.event_year,
        ev.event_timezone,
        ev.start_date as event_start_date,
        ev.end_date as event_end_date,
        case
            when x.stage_type = 'rr' or x.round_code = 'QUAL'
                then 'qualifying'::text
            else 'knockout'::text
        end as round_stage,
        case x.round_code
            when 'QUAL' then 'Stage 1 Round Robin'::text
            when 'R256' then 'Round of 256'::text
            when 'R128' then 'Round of 128'::text
            when 'R64' then 'Round of 64'::text
            when 'R32' then 'Round of 32'::text
            when 'R16' then 'Round of 16'::text
            when 'QF' then 'Quarterfinal'::text
            when 'SF' then 'Semifinal'::text
            when 'BRONZE' then 'Bronze Medal Match'::text
            when 'F' then 'Final'::text
            else coalesce(x.round_label_raw, x.round_code)
        end as round_name,
        case
            when x.stage_type = 'rr' or x.round_code = 'QUAL'
                then ev.start_date
            when x.round_code in ('R256', 'R128', 'R64')
                then least(
                    ev.end_date,
                    ev.start_date
                    + greatest(0, ((ev.end_date - ev.start_date) / 2)::integer)
                )
            when x.round_code in ('R32', 'R16', 'QF')
                then least(
                    ev.end_date,
                    greatest(ev.start_date, ev.end_date - 1)
                )
            else ev.end_date
        end as planned_match_date,
        -- Strictly 09:00..13:30 local so UTC conversion across all US timezones
        -- (UTC-4 through UTC-10) preserves the exact same calendar date.
        case x.round_code
            when 'QUAL' then interval '9 hours'
            when 'R256' then interval '9 hours 30 minutes'
            when 'R128' then interval '10 hours'
            when 'R64' then interval '10 hours 30 minutes'
            when 'R32' then interval '11 hours'
            when 'R16' then interval '11 hours 30 minutes'
            when 'QF' then interval '12 hours'
            when 'SF' then interval '12 hours 30 minutes'
            when 'BRONZE' then interval '13 hours'
            when 'F' then interval '13 hours 30 minutes'
            else interval '11 hours'
        end as local_time_offset
    from expanded as x
    inner join {{ ref('stg_usa__events') }} as ev
        on x.tournament_id = ev.tournament_id
),

-- Cap estimated finished match timestamps with fetched_at in the tournament's
-- local timezone so an ongoing tournament never produces future-dated finished
-- matches, while never moving below event_start_date.
capped as (
    select
        t.*,
        case
            when
                t.game_state = 'Finished'
                and t.planned_match_date::timestamp + t.local_time_offset
                > t.fetched_at at time zone t.event_timezone
                then
                    least(
                        greatest(
                            t.event_start_date,
                            (
                                (t.fetched_at at time zone t.event_timezone)
                                - t.local_time_offset
                            )::date
                        )::timestamp + t.local_time_offset,
                        greatest(
                            t.event_start_date::timestamp,
                            date_trunc(
                                'minute',
                                t.fetched_at at time zone t.event_timezone
                            )
                        )
                    )
            else t.planned_match_date::timestamp + t.local_time_offset
        end as start_date_local
    from timed as t
)

select
    c.tournament_id::text || ':' || c.match_key as rubber_id,
    c.tournament_id::text || ':' || c.match_key as tie_id,
    1::smallint as rubber_number,
    c.tournament_id,
    c.source_event_id,
    c.event_family,
    c.event_year,
    c.event_year::text as season,
    c.ev,
    c.st,
    c.match_key,
    c.stage_type,
    c.category,
    case c.category
        when 'MS' then 'M'::text
        when 'WS' then 'F'::text
    end as gender,
    case c.category
        when 'MS' then 'men'::text
        when 'WS' then 'women'::text
    end as gender_category,
    'singles'::text as discipline,
    c.game_state,
    c.round_label_raw,
    c.round_code,
    c.round_name,
    c.round_stage,
    coalesce(c.round_order, 10::smallint) as round_order,
    c.group_number,
    c.match_number_in_round,
    c.table_number,
    case c.best_of
        when 7 then 'best_of_7'::text
        else 'best_of_5'::text
    end as match_format,
    c.best_of,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    null::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    c.p1_omnipong_player_id,
    c.p1_omnipong_player_id::text as home_player_1_id,
    c.p1_full_name as home_player_1_name,
    c.p1_name_raw as home_player_1_name_raw,
    c.p1_seed,
    c.p1_rating,
    c.p2_omnipong_player_id,
    c.p2_omnipong_player_id::text as away_player_1_id,
    c.p2_full_name as away_player_1_name,
    c.p2_name_raw as away_player_1_name_raw,
    c.p2_seed,
    c.p2_rating,
    c.is_bye,
    c.is_skipped,
    c.is_default as is_walkover,
    c.is_double_default as is_double_walkover,
    case
        when c.is_default and c.is_double_default then 'L-L'::text
        when c.is_default and c.upstream_winner_side = 1 then 'W-L'::text
        when c.is_default and c.upstream_winner_side = 2 then 'L-W'::text
        when c.game_state = 'Finished' and c.games_count > 0
            then
                c.derived_home_games_won::text
                || '-'
                || c.derived_away_games_won::text
        else c.raw_score_str
    end as overall_score_raw,
    case
        when c.game_state = 'Finished' and not c.is_default and c.games_count > 0
            then c.derived_home_games_won
    end as home_games_won,
    case
        when c.game_state = 'Finished' and not c.is_default and c.games_count > 0
            then c.derived_away_games_won
    end as away_games_won,
    c.games_count,
    c.derived_home_games_won,
    c.derived_away_games_won,
    (c.parser_has_malformed_token or c.sql_has_malformed_token)
        as has_malformed_game_token,
    c.has_ambiguous_zero_score,
    c.mirror_consistent,
    c.raw_score_str,
    c.results_game_scores_raw,
    case
        when c.is_default and c.is_double_default then null::smallint
        when c.game_state = 'Finished' then c.upstream_winner_side
    end as winner_side,
    c.start_date_local::date as match_date_local,
    c.start_date_local,
    (c.start_date_local at time zone c.event_timezone) as start_date_utc,
    c.fetched_at
from capped as c
