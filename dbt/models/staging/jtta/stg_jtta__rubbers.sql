{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged All-Japan senior singles matches (1 row per fiscal_year:match_code).
-- Named stg_jtta__rubbers so shared match_score_overrides_valid and Review UI
-- score discovery work uniformly across all non-WTT sources.
with source_payloads as (
    select
        fiscal_year,
        category as raw_category,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'matches') = 'array'
                then payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('jtta', 'matches_raw') }}
),

unpacked as materialized (
    select
        sp.fiscal_year,
        sp.raw_category,
        sp.fetched_at,
        {{ jsonb_text('m.value', 'match_code') }} as match_code,
        {{ jsonb_safe_int(
            'm.value',
            'match_number',
            sql_type='integer',
            positive_only=true
        ) }} as match_number,
        {{ jsonb_text('m.value', 'category') }} as category,
        {{ jsonb_text('m.value', 'round_label_ja') }} as round_label_ja,
        {{ jsonb_safe_int(
            'm.value',
            'p1_draw_number',
            sql_type='integer',
            positive_only=true
        ) }} as p1_draw_number,
        {{ jsonb_text('m.value', 'p1_name_ja') }} as p1_name_ja,
        {{ jsonb_text('m.value', 'p1_affiliation_raw') }} as p1_affiliation_raw,
        {{ jsonb_text('m.value', 'p1_club_ja') }} as p1_club_ja,
        {{ jsonb_text('m.value', 'p1_prefecture_ja') }} as p1_prefecture_ja,
        {{ jsonb_safe_int(
            'm.value',
            'p2_draw_number',
            sql_type='integer',
            positive_only=true
        ) }} as p2_draw_number,
        {{ jsonb_text('m.value', 'p2_name_ja') }} as p2_name_ja,
        {{ jsonb_text('m.value', 'p2_affiliation_raw') }} as p2_affiliation_raw,
        {{ jsonb_text('m.value', 'p2_club_ja') }} as p2_club_ja,
        {{ jsonb_text('m.value', 'p2_prefecture_ja') }} as p2_prefecture_ja,
        {{ jsonb_text('m.value', 'overall_score_raw') }} as overall_score_raw,
        {{ jsonb_text('m.value', 'winner_name_ja') }} as winner_name_ja,
        case
            when jsonb_typeof(m.value -> 'game_scores_raw') = 'array'
                then m.value -> 'game_scores_raw'
            else '[]'::jsonb
        end as game_scores_json
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.matches_json) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

game_tokens as (
    select
        u.fiscal_year,
        u.match_code,
        g.ord,
        jsonb_typeof(g.val) as token_type,
        case
            when jsonb_typeof(g.val) = 'string'
                then btrim(g.val #>> '{}')
            else g.val::text
        end as token_text
    from unpacked as u
    cross join
        lateral jsonb_array_elements(u.game_scores_json)
        with ordinality as g (val, ord)
    where u.match_code is not null
),

game_tokens_parsed as (
    select
        fiscal_year,
        match_code,
        ord,
        token_type,
        token_text,
        case
            when token_type <> 'string' then null::smallint
            when token_text !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(token_text, '-', 1)) > 5 then null::smallint
            when split_part(token_text, '-', 1)::integer > 32767 then null::smallint
            else split_part(token_text, '-', 1)::smallint
        end as home_points,
        case
            when token_type <> 'string' then null::smallint
            when token_text !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(token_text, '-', 2)) > 5 then null::smallint
            when split_part(token_text, '-', 2)::integer > 32767 then null::smallint
            else split_part(token_text, '-', 2)::smallint
        end as away_points
    from game_tokens
),

game_stats as (
    select
        fiscal_year,
        match_code,
        count(*) filter (
            where home_points is not null and away_points is not null
        )::smallint as games_count,
        count(*) filter (
            where
            home_points is not null
            and away_points is not null
            and home_points > away_points
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            home_points is not null
            and away_points is not null
            and away_points > home_points
        )::smallint as derived_away_games_won,
        bool_or(
            token_type <> 'string'
            or (
                (home_points is null or away_points is null)
                and lower(coalesce(token_text, '')) not in ('w / o', 'w/o', '--')
            )
        ) as has_malformed_game_token,
        string_agg(token_text, ',' order by ord asc) as results_game_scores_raw
    from game_tokens_parsed
    group by
        fiscal_year,
        match_code
),

parsed as (
    select
        u.fiscal_year,
        coalesce(e.event_year, (u.fiscal_year + 1)::smallint) as event_year,
        coalesce(e.source_event_id, (u.fiscal_year + 1)::text) as source_event_id,
        coalesce(e.source_event_id, (u.fiscal_year + 1)::text) as season,
        u.fiscal_year::text || ':' || u.match_code as rubber_id,
        u.fiscal_year::text || ':' || u.match_code as tie_id,
        1::smallint as rubber_number,
        u.match_code,
        u.match_number,
        u.raw_category,
        u.category,
        case u.category
            when 'MS' then 'M'
            when 'WS' then 'F'
        end as gender,
        case u.category
            when 'MS' then 'men'
            when 'WS' then 'women'
        end as gender_category,
        'singles'::text as discipline,
        'Finished'::text as game_state,
        u.round_label_ja,
        case u.round_label_ja
            when '1回戦' then 'QUAL'
            when '2回戦' then 'QUAL'
            when '3回戦' then 'QUAL'
            when '4回戦' then 'R64'
            when '5回戦' then 'R32'
            when '6回戦' then 'R16'
            when '準々決勝' then 'QF'
            when '準決勝' then 'SF'
            when '決勝' then 'F'
        end as round_code,
        case u.round_label_ja
            when '1回戦' then 'Round 1'
            when '2回戦' then 'Round 2'
            when '3回戦' then 'Round 3'
            when '4回戦' then 'Round of 64'
            when '5回戦' then 'Round of 32'
            when '6回戦' then 'Round of 16'
            when '準々決勝' then 'Quarterfinal'
            when '準決勝' then 'Semifinal'
            when '決勝' then 'Final'
        end as round_name,
        case u.round_label_ja
            when '1回戦' then 'qualifying'
            when '2回戦' then 'qualifying'
            when '3回戦' then 'qualifying'
            when '4回戦' then 'knockout'
            when '5回戦' then 'knockout'
            when '6回戦' then 'knockout'
            when '準々決勝' then 'knockout'
            when '準決勝' then 'knockout'
            when '決勝' then 'knockout'
        end as round_stage,
        case u.round_label_ja
            when '1回戦' then 11::smallint
            when '2回戦' then 12::smallint
            when '3回戦' then 13::smallint
            when '4回戦' then 40::smallint
            when '5回戦' then 50::smallint
            when '6回戦' then 60::smallint
            when '準々決勝' then 70::smallint
            when '準決勝' then 80::smallint
            when '決勝' then 90::smallint
        end as round_order,
        case
            when u.round_label_ja in ('1回戦', '2回戦', '3回戦') then 'best_of_5'
            when u.round_label_ja in ('4回戦', '5回戦', '6回戦', '準々決勝', '準決勝', '決勝')
                then 'best_of_7'
        end as match_format,
        case
            when u.round_label_ja in ('1回戦', '2回戦', '3回戦') then 5::smallint
            when u.round_label_ja in ('4回戦', '5回戦', '6回戦', '準々決勝', '準決勝', '決勝')
                then 7::smallint
        end as best_of,
        null::smallint as scheduled_games,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        u.p1_draw_number,
        case
            when u.p1_draw_number is not null
                then u.fiscal_year::text || ':' || u.category || ':' || u.p1_draw_number::text
        end as home_player_1_id,
        u.p1_name_ja as home_player_1_name,
        u.p1_affiliation_raw as home_player_1_affiliation_raw,
        u.p1_club_ja as home_player_1_club_ja,
        u.p1_prefecture_ja as home_player_1_prefecture_ja,
        u.p2_draw_number,
        case
            when u.p2_draw_number is not null
                then u.fiscal_year::text || ':' || u.category || ':' || u.p2_draw_number::text
        end as away_player_1_id,
        u.p2_name_ja as away_player_1_name,
        u.p2_affiliation_raw as away_player_1_affiliation_raw,
        u.p2_club_ja as away_player_1_club_ja,
        u.p2_prefecture_ja as away_player_1_prefecture_ja,
        (
            u.p1_draw_number is null
            or u.p1_name_ja is null
            or u.p2_draw_number is null
            or u.p2_name_ja is null
        ) as is_bye,
        coalesce(u.overall_score_raw = 'L-L', false) as is_double_walkover,
        coalesce(
            u.overall_score_raw in ('W-L', 'L-W', 'L-L'),
            false
        ) as is_walkover,
        u.overall_score_raw,
        case
            when u.overall_score_raw is null then null::smallint
            when u.overall_score_raw !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(u.overall_score_raw, '-', 1)) > 5
                then null::smallint
            when split_part(u.overall_score_raw, '-', 1)::integer > 32767
                then null::smallint
            else split_part(u.overall_score_raw, '-', 1)::smallint
        end as home_games_won,
        case
            when u.overall_score_raw is null then null::smallint
            when u.overall_score_raw !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(u.overall_score_raw, '-', 2)) > 5
                then null::smallint
            when split_part(u.overall_score_raw, '-', 2)::integer > 32767
                then null::smallint
            else split_part(u.overall_score_raw, '-', 2)::smallint
        end as away_games_won,
        u.winner_name_ja,
        coalesce(gs.games_count, 0::smallint) as games_count,
        coalesce(gs.derived_home_games_won, 0::smallint) as derived_home_games_won,
        coalesce(gs.derived_away_games_won, 0::smallint) as derived_away_games_won,
        coalesce(gs.has_malformed_game_token, false) as has_malformed_game_token,
        gs.results_game_scores_raw,
        (ts.match_code is not null) as has_timetable_slot,
        ts.slot_source as timetable_slot_source,
        ts.table_number,
        ts.start_time_jst,
        coalesce(ts.match_date_local, e.start_date) as match_date_local,
        coalesce(ts.match_datetime_local, e.start_date::timestamp)
            as match_datetime_local,
        coalesce(
            ts.match_start_utc,
            e.start_date::timestamp at time zone 'Asia/Tokyo'
        ) as match_start_utc,
        u.fetched_at
    from unpacked as u
    left join {{ ref('stg_jtta__editions') }} as e
        on u.fiscal_year = e.fiscal_year
    left join {{ ref('stg_jtta__timetable_slots') }} as ts
        on
            u.fiscal_year = ts.fiscal_year
            and u.match_code = ts.match_code
    left join game_stats as gs
        on
            u.fiscal_year = gs.fiscal_year
            and u.match_code = gs.match_code
    where u.match_code is not null
)

select
    p.*,
    case
        when p.overall_score_raw = 'W-L' then 1::smallint
        when p.overall_score_raw = 'L-W' then 2::smallint
        when p.overall_score_raw = 'L-L' then null::smallint
        when p.home_games_won > p.away_games_won then 1::smallint
        when p.away_games_won > p.home_games_won then 2::smallint
    end as winner_side
from parsed as p
