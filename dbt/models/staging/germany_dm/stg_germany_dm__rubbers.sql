{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged German National Championships senior singles matches
-- (1 row per event_year:match_key). Unpacks draws_raw once in a materialized
-- CTE and computes per-match game rollups via LEFT JOIN LATERAL to avoid
-- JSONB self-join planner blowups. Joins starters_raw for per-edition starter
-- IDs/club/QTTR and stg_germany_dm__schedule_slots for exact Europe/Berlin times.
with starter_payloads as (
    select
        event_year,
        case
            when jsonb_typeof(payload -> 'players') = 'array'
                then payload -> 'players'
            else '[]'::jsonb
        end as players_json
    from {{ source('germany_dm', 'starters_raw') }}
),

starters_unpacked as materialized (
    select
        sp.event_year,
        {{ jsonb_text('p.value', 'category') }} as category,
        {{ jsonb_text('p.value', 'gender') }} as gender,
        {{ jsonb_safe_int(
            'p.value',
            'starter_no',
            sql_type='integer',
            positive_only=true
        ) }} as starter_no,
        {{ jsonb_text('p.value', 'player_id') }} as player_id,
        {{ jsonb_text('p.value', 'display_name_comma') }} as display_name_comma,
        {{ jsonb_text('p.value', 'full_name') }} as full_name,
        {{ jsonb_text('p.value', 'club_name') }} as club_name,
        {{ jsonb_safe_int(
            'p.value',
            'qttr_value',
            sql_type='integer',
            positive_only=true
        ) }} as qttr_value
    from starter_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.players_json) as p (value)
    where jsonb_typeof(p.value) = 'object'
),

starters_lookup as (
    select
        event_year,
        category,
        gender,
        starter_no,
        player_id,
        full_name,
        club_name,
        qttr_value,
        lower(regexp_replace(btrim(display_name_comma), '\s+', ' ', 'g')) as name_key
    from (
        select
            *,
            row_number() over (
                partition by
                    event_year,
                    category,
                    lower(regexp_replace(btrim(display_name_comma), '\s+', ' ', 'g'))
                order by starter_no asc nulls last
            ) as rn
        from starters_unpacked
        where
            category in ('MS', 'WS')
            and display_name_comma is not null
            and player_id is not null
    ) as deduped
    where rn = 1
),

draw_payloads as (
    select
        event_year,
        draw_file,
        category as raw_category,
        stage as raw_stage,
        {{ jsonb_safe_int(
            'payload',
            'draw_size',
            sql_type='smallint',
            positive_only=true
        ) }} as draw_size,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'matches') = 'array'
                then payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('germany_dm', 'draws_raw') }}
),

unpacked as materialized (
    select
        dp.event_year,
        dp.draw_file,
        dp.raw_category,
        dp.raw_stage,
        dp.draw_size,
        dp.fetched_at,
        {{ jsonb_text('m.value', 'match_key') }} as match_key,
        {{ jsonb_text('m.value', 'category') }} as category,
        {{ jsonb_text('m.value', 'stage') }} as stage,
        upper({{ jsonb_text('m.value', 'group_label') }}) as group_label,
        {{ jsonb_safe_int(
            'm.value',
            'group_round',
            sql_type='smallint',
            positive_only=true
        ) }} as group_round,
        {{ jsonb_safe_int(
            'm.value',
            'match_ordinal',
            sql_type='integer',
            positive_only=true
        ) }} as match_ordinal,
        upper({{ jsonb_text('m.value', 'round_code') }}) as round_code,
        {{ jsonb_text('m.value', 'round_label_de') }} as round_label_de,
        {{ jsonb_text('m.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('m.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_text('m.value', 'advancing_name_raw') }} as advancing_name_raw,
        {{ jsonb_text('m.value', 'game_state') }} as game_state,
        {{ jsonb_safe_bool('m.value', 'is_bye', 'false') }} as is_bye,
        {{ jsonb_safe_bool('m.value', 'is_walkover', 'false') }} as is_walkover,
        {{ jsonb_safe_bool('m.value', 'is_double_walkover', 'false') }}
            as is_double_walkover,
        upper({{ jsonb_text('m.value', 'result_hint') }}) as result_hint,
        {{ jsonb_safe_int(
            'm.value',
            'winner_side_hint',
            sql_type='smallint',
            positive_only=true
        ) }} as winner_side_hint,
        {{ jsonb_text('m.value', 'overall_score_raw') }} as overall_score_raw,
        case
            when
                {{ jsonb_text('m.value', 'result_time_local') }}
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                and {{ jsonb_text('m.value', 'result_time_local') }} <> '00:00'
                then {{ jsonb_text('m.value', 'result_time_local') }}
        end as result_time_local,
        case
            when jsonb_typeof(m.value -> 'game_scores_raw') = 'array'
                then m.value -> 'game_scores_raw'
            else '[]'::jsonb
        end as game_scores_json
    from draw_payloads as dp
    cross join
        lateral jsonb_array_elements(dp.matches_json) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

with_game_rows as (
    select
        u.event_year,
        u.draw_file,
        u.raw_category,
        u.raw_stage,
        u.draw_size,
        u.fetched_at,
        u.match_key,
        u.category,
        u.stage,
        u.group_label,
        u.group_round,
        u.match_ordinal,
        u.round_code,
        u.round_label_de,
        u.p1_name_raw,
        u.p2_name_raw,
        u.advancing_name_raw,
        u.game_state,
        u.is_bye,
        u.is_walkover,
        u.is_double_walkover,
        u.result_hint,
        u.winner_side_hint,
        u.overall_score_raw,
        u.result_time_local,
        g.ord,
        jsonb_typeof(g.val) as token_type,
        case
            when g.ord is null then null::text
            when jsonb_typeof(g.val) = 'string'
                then btrim(g.val #>> '{}')
            else g.val::text
        end as token_text,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.val) <> 'string' then null::smallint
            when btrim(g.val #>> '{}') !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            when split_part(btrim(g.val #>> '{}'), '-', 1)::integer > 32767
                then null::smallint
            else split_part(btrim(g.val #>> '{}'), '-', 1)::smallint
        end as home_pts,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.val) <> 'string' then null::smallint
            when btrim(g.val #>> '{}') !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            when split_part(btrim(g.val #>> '{}'), '-', 2)::integer > 32767
                then null::smallint
            else split_part(btrim(g.val #>> '{}'), '-', 2)::smallint
        end as away_pts
    from unpacked as u
    left join
        lateral jsonb_array_elements(u.game_scores_json)
        with ordinality as g (val, ord)
        on true
    where u.match_key is not null
),

with_game_stats as (
    select
        event_year,
        draw_file,
        raw_category,
        raw_stage,
        draw_size,
        fetched_at,
        match_key,
        category,
        stage,
        group_label,
        group_round,
        match_ordinal,
        round_code,
        round_label_de,
        p1_name_raw,
        p2_name_raw,
        advancing_name_raw,
        game_state,
        is_bye,
        is_walkover,
        is_double_walkover,
        result_hint,
        winner_side_hint,
        overall_score_raw,
        result_time_local,
        count(*) filter (
            where ord is not null and home_pts is not null and away_pts is not null
        )::smallint as games_count,
        count(*) filter (
            where
            ord is not null
            and home_pts is not null
            and away_pts is not null
            and home_pts > away_pts
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            ord is not null
            and home_pts is not null
            and away_pts is not null
            and away_pts > home_pts
        )::smallint as derived_away_games_won,
        coalesce(
            bool_or(
                ord is not null
                and (
                    token_type <> 'string'
                    or (
                        (home_pts is null or away_pts is null)
                        and lower(coalesce(token_text, '')) not in (
                            'w/o', 'w.o.', 'wo', 'kampflos', 'o.k.', 'n.a.', 'k.a.', '--'
                        )
                    )
                )
            ),
            false
        ) as has_malformed_game_token,
        string_agg(token_text, ',' order by ord asc) filter (
            where ord is not null
        ) as results_game_scores_raw
    from with_game_rows
    group by
        event_year,
        draw_file,
        raw_category,
        raw_stage,
        draw_size,
        fetched_at,
        match_key,
        category,
        stage,
        group_label,
        group_round,
        match_ordinal,
        round_code,
        round_label_de,
        p1_name_raw,
        p2_name_raw,
        advancing_name_raw,
        game_state,
        is_bye,
        is_walkover,
        is_double_walkover,
        result_hint,
        winner_side_hint,
        overall_score_raw,
        result_time_local
),

enriched as (
    select
        u.event_year,
        coalesce(e.source_event_id, u.event_year::text) as source_event_id,
        coalesce(e.source_event_id, u.event_year::text) as season,
        u.event_year::text || ':' || u.match_key as rubber_id,
        u.event_year::text || ':' || u.match_key as tie_id,
        1::smallint as rubber_number,
        u.match_key,
        u.draw_file,
        u.raw_category,
        u.raw_stage,
        u.category,
        u.stage,
        u.group_label,
        case
            when u.group_label ~ '^[A-Z]$'
                then (ascii(u.group_label) - ascii('A') + 1)::smallint
            when u.group_label ~ '^[1-9][0-9]{0,2}$'
                then u.group_label::smallint
        end as group_number,
        u.group_round,
        u.draw_size,
        u.match_ordinal,
        case u.category
            when 'MS' then 'M'
            when 'WS' then 'F'
        end as gender,
        case u.category
            when 'MS' then 'men'
            when 'WS' then 'women'
        end as gender_category,
        'singles'::text as discipline,
        coalesce(u.game_state, 'Scheduled') as game_state,
        u.round_label_de,
        u.round_code,
        case u.round_code
            when 'GROUP' then 'Group Stage'
            when 'R64' then 'Round of 64'
            when 'R32' then 'Round of 32'
            when 'R16' then 'Round of 16'
            when 'QF' then 'Quarterfinal'
            when 'SF' then 'Semifinal'
            when 'BRONZE' then 'Bronze Medal / 3rd Place'
            when 'F' then 'Final'
        end as round_name,
        case
            when u.round_code = 'GROUP' then 'group'
            when u.round_code in ('R64', 'R32', 'R16', 'QF', 'SF', 'BRONZE', 'F')
                then 'knockout'
        end as round_stage,
        case u.round_code
            when 'GROUP' then 20::smallint
            when 'R64' then 40::smallint
            when 'R32' then 50::smallint
            when 'R16' then 60::smallint
            when 'QF' then 70::smallint
            when 'SF' then 80::smallint
            when 'BRONZE' then 85::smallint
            when 'F' then 90::smallint
        end as round_order,
        case
            when u.stage = 'group' then 'best_of_5'
            when u.stage = 'ko' then 'best_of_7'
        end as match_format,
        case
            when u.stage = 'group' then 5::smallint
            when u.stage = 'ko' then 7::smallint
        end as best_of,
        null::smallint as scheduled_games,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        case
            when u.p1_name_raw is null then null::text
            when s1.player_id is not null then s1.player_id
            else
                u.event_year::text
                || ':'
                || case u.category when 'MS' then 'M' else 'F' end
                || ':name:'
                || lower(regexp_replace(btrim(u.p1_name_raw), '\s+', ' ', 'g'))
        end as home_player_1_id,
        s1.starter_no as home_player_1_starter_no,
        case
            when u.p1_name_raw is null then null::text
            when s1.full_name is not null then s1.full_name
            when position(',' in u.p1_name_raw) > 0
                then btrim(
                    btrim(substring(u.p1_name_raw from position(',' in u.p1_name_raw) + 1))
                    || ' '
                    || btrim(split_part(u.p1_name_raw, ',', 1))
                )
            else u.p1_name_raw
        end as home_player_1_name,
        u.p1_name_raw as home_player_1_name_raw,
        s1.club_name as home_player_1_club,
        s1.qttr_value as home_player_1_qttr,
        (s1.player_id is not null) as home_player_1_has_starter,
        case
            when u.p2_name_raw is null then null::text
            when s2.player_id is not null then s2.player_id
            else
                u.event_year::text
                || ':'
                || case u.category when 'MS' then 'M' else 'F' end
                || ':name:'
                || lower(regexp_replace(btrim(u.p2_name_raw), '\s+', ' ', 'g'))
        end as away_player_1_id,
        s2.starter_no as away_player_1_starter_no,
        case
            when u.p2_name_raw is null then null::text
            when s2.full_name is not null then s2.full_name
            when position(',' in u.p2_name_raw) > 0
                then btrim(
                    btrim(substring(u.p2_name_raw from position(',' in u.p2_name_raw) + 1))
                    || ' '
                    || btrim(split_part(u.p2_name_raw, ',', 1))
                )
            else u.p2_name_raw
        end as away_player_1_name,
        u.p2_name_raw as away_player_1_name_raw,
        s2.club_name as away_player_1_club,
        s2.qttr_value as away_player_1_qttr,
        (s2.player_id is not null) as away_player_1_has_starter,
        u.advancing_name_raw,
        (
            u.is_bye
            or u.p1_name_raw is null
            or u.p2_name_raw is null
        ) as is_bye,
        u.is_walkover,
        u.is_double_walkover,
        u.result_hint,
        u.winner_side_hint,
        u.overall_score_raw,
        case
            when u.overall_score_raw is null then null::smallint
            when u.overall_score_raw !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            when split_part(u.overall_score_raw, '-', 1)::integer > 32767
                then null::smallint
            else split_part(u.overall_score_raw, '-', 1)::smallint
        end as home_games_won,
        case
            when u.overall_score_raw is null then null::smallint
            when u.overall_score_raw !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            when split_part(u.overall_score_raw, '-', 2)::integer > 32767
                then null::smallint
            else split_part(u.overall_score_raw, '-', 2)::smallint
        end as away_games_won,
        u.games_count,
        u.derived_home_games_won,
        u.derived_away_games_won,
        u.has_malformed_game_token,
        u.results_game_scores_raw,
        (ts.match_date_local is not null) as has_schedule_slot,
        ts.slot_source as schedule_slot_source,
        ts.table_number,
        coalesce(ts.start_time_local, u.result_time_local) as start_time_local,
        e.start_date as event_start_date,
        coalesce(
            ts.match_date_local,
            case
                when u.game_state = 'Finished' and not u.is_bye
                    then greatest(
                        e.start_date,
                        least(
                            e.start_date,
                            (u.fetched_at at time zone 'Europe/Berlin')::date
                        )
                    )
                else e.start_date
            end
        ) as match_date_local,
        u.fetched_at
    from with_game_stats as u
    left join {{ ref('stg_germany_dm__events') }} as e
        on u.event_year = e.event_year
    left join starters_lookup as s1
        on
            u.event_year = s1.event_year
            and u.category = s1.category
            and lower(regexp_replace(btrim(u.p1_name_raw), '\s+', ' ', 'g'))
            = s1.name_key
    left join starters_lookup as s2
        on
            u.event_year = s2.event_year
            and u.category = s2.category
            and lower(regexp_replace(btrim(u.p2_name_raw), '\s+', ' ', 'g'))
            = s2.name_key
    left join {{ ref('stg_germany_dm__schedule_slots') }} as ts
        on
            u.event_year = ts.event_year
            and u.category = ts.category
            and u.round_code = ts.round_code
            and coalesce(u.group_label, '') = ts.group_label_key
            and u.p1_name_raw is not null
            and u.p2_name_raw is not null
            and (
                least(
                    lower(regexp_replace(btrim(u.p1_name_raw), '\s+', ' ', 'g')),
                    lower(regexp_replace(btrim(u.p2_name_raw), '\s+', ' ', 'g'))
                )
                || '|'
                || greatest(
                    lower(regexp_replace(btrim(u.p1_name_raw), '\s+', ' ', 'g')),
                    lower(regexp_replace(btrim(u.p2_name_raw), '\s+', ' ', 'g'))
                )
            ) = ts.player_pair_key
),

capped as (
    select
        e.*,
        case
            when
                e.game_state = 'Finished'
                and not e.is_bye
                and not e.has_schedule_slot
                and (
                    e.match_date_local::text
                    || ' '
                    || coalesce(e.start_time_local, '12:00')
                    || ':00'
                )::timestamp > (e.fetched_at at time zone 'Europe/Berlin')
                then greatest(
                    e.event_start_date::timestamp,
                    date_trunc(
                        'minute',
                        e.fetched_at at time zone 'Europe/Berlin'
                    )
                )
            else (
                e.match_date_local::text
                || ' '
                || coalesce(e.start_time_local, '12:00')
                || ':00'
            )::timestamp
        end as match_datetime_local
    from enriched as e
)

select
    c.event_year,
    c.source_event_id,
    c.season,
    c.rubber_id,
    c.tie_id,
    c.rubber_number,
    c.match_key,
    c.draw_file,
    c.raw_category,
    c.raw_stage,
    c.category,
    c.stage,
    c.group_label,
    c.group_number,
    c.group_round,
    c.draw_size,
    c.match_ordinal,
    c.gender,
    c.gender_category,
    c.discipline,
    c.game_state,
    c.round_label_de,
    c.round_code,
    c.round_name,
    c.round_stage,
    c.round_order,
    c.match_format,
    c.best_of,
    c.scheduled_games,
    c.scoring_rule,
    c.max_points_per_game,
    c.advantage_per_game,
    c.sudden_death_point,
    c.decider_game_rule,
    c.home_player_1_id,
    c.home_player_1_starter_no,
    c.home_player_1_name,
    c.home_player_1_name_raw,
    c.home_player_1_club,
    c.home_player_1_qttr,
    c.home_player_1_has_starter,
    c.away_player_1_id,
    c.away_player_1_starter_no,
    c.away_player_1_name,
    c.away_player_1_name_raw,
    c.away_player_1_club,
    c.away_player_1_qttr,
    c.away_player_1_has_starter,
    c.advancing_name_raw,
    c.is_bye,
    c.is_walkover,
    c.is_double_walkover,
    c.result_hint,
    c.winner_side_hint,
    c.overall_score_raw,
    c.home_games_won,
    c.away_games_won,
    c.games_count,
    c.derived_home_games_won,
    c.derived_away_games_won,
    c.has_malformed_game_token,
    c.results_game_scores_raw,
    c.has_schedule_slot,
    c.schedule_slot_source,
    c.table_number,
    c.start_time_local,
    c.match_date_local,
    c.fetched_at,
    c.match_datetime_local,
    (c.match_datetime_local at time zone 'Europe/Berlin') as match_start_utc,
    case
        when c.is_double_walkover then null::smallint
        when c.game_state <> 'Finished' then null::smallint
        when c.home_games_won > c.away_games_won then 1::smallint
        when c.away_games_won > c.home_games_won then 2::smallint
        when c.winner_side_hint in (1, 2) then c.winner_side_hint
    end as winner_side
from capped as c
