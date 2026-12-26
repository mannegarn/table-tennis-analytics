{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged senior able-bodied matches and team-tie rubbers unpacked from
-- ingest_results_ittf.day_matches_raw via stg_results_ittf__ties.
-- Emits 1 row per direct match (<champ_code>:<key>) and 1 row per active
-- team-tie rubber (<champ_code>:<key>:<rubber_number>), excluding dead/unplayed
-- team rubber slots and BYE placeholders. Preserves per-game Split summaries,
-- default result codes (WO/INJ/RET/DSQ/DNS), and Bornan serve/receive Stats.
-- Materialize day_items so each TOAST-compressed day_matches_raw.payload
-- (410 rows) is decompressed once rather than per tie (~11.6k times).
with day_items as materialized (
    select
        dm.champ_code,
        dm.match_date,
        item.ord::integer as item_ord,
        nullif(btrim(item.value ->> 'Key'), '') as match_key,
        item.value as match_json
    from {{ source('results_ittf', 'day_matches_raw') }} as dm
    cross join
        lateral jsonb_array_elements(dm.payload)
        with ordinality as item (value, ord)
    where jsonb_typeof(item.value) = 'object'
),

tie_payloads as (
    select
        t.tie_id,
        t.champ_code,
        t.source_event_id,
        t.competition_family,
        t.season,
        t.event_year,
        t.match_key,
        t.source_match_date,
        t.source_item_ord,
        t.is_team_tie,
        t.gender_category as tie_gender_category,
        t.key_part_1,
        t.key_part_2,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        t.group_number,
        t.match_number_in_round,
        t.match_date_local,
        t.start_date_local,
        t.start_date_utc,
        t.status_code as tie_status_code,
        t.match_desc as tie_desc,
        t.venue_name,
        t.table_number,
        t.table_name,
        t.duration,
        t.home_team_code,
        t.away_team_code,
        t.home_team_name,
        t.away_team_name,
        t.fetched_at,
        di.match_json
    from {{ ref('stg_results_ittf__ties') }} as t
    inner join day_items as di
        on
            t.champ_code = di.champ_code
            and t.source_match_date = di.match_date
            and t.source_item_ord = di.item_ord
            and t.match_key = di.match_key
),

direct_rows as (
    select
        tp.tie_id as rubber_id,
        tp.tie_id,
        null::text as parent_tie_id,
        1::smallint as rubber_number,
        false as is_team_rubber,
        tp.champ_code,
        tp.source_event_id,
        tp.competition_family,
        tp.season,
        tp.event_year,
        tp.source_match_date,
        tp.source_item_ord,
        case
            when tp.key_part_2 like 'SINGLES%' then 'singles'::text
            when tp.key_part_1 = 'X' and tp.key_part_2 like 'DOUBLES%'
                then 'mixed_doubles'::text
            when tp.key_part_2 like 'DOUBLES%' then 'doubles'::text
        end as discipline,
        tp.tie_gender_category as gender_category,
        tp.tie_status_code as status_code,
        tp.tie_desc as rubber_desc,
        tp.raw_round_token,
        tp.round_code,
        tp.round_name,
        tp.round_stage,
        tp.round_order,
        tp.group_number,
        tp.match_number_in_round,
        tp.match_date_local,
        tp.start_date_local,
        tp.start_date_utc,
        tp.venue_name,
        tp.table_number,
        tp.table_name,
        tp.duration,
        null::text as home_team_code,
        null::text as away_team_code,
        null::text as home_team_name,
        null::text as away_team_name,
        tp.match_json -> 'Home' as home_obj,
        tp.match_json -> 'Away' as away_obj,
        tp.fetched_at
    from tie_payloads as tp
    where not tp.is_team_tie
),

submatch_rows as (
    select
        tp.tie_id || ':' || sub.ord::text as rubber_id,
        tp.tie_id,
        tp.tie_id as parent_tie_id,
        sub.ord::smallint as rubber_number,
        true as is_team_rubber,
        tp.champ_code,
        tp.source_event_id,
        tp.competition_family,
        tp.season,
        tp.event_year,
        tp.source_match_date,
        tp.source_item_ord,
        case
            when
                (
                    jsonb_typeof(sub.value -> 'Home' -> 'Members') = 'array'
                    and jsonb_array_length(sub.value -> 'Home' -> 'Members') > 0
                )
                or (
                    jsonb_typeof(sub.value -> 'Away' -> 'Members') = 'array'
                    and jsonb_array_length(sub.value -> 'Away' -> 'Members') > 0
                )
                or coalesce(btrim(sub.value -> 'Home' ->> 'Reg'), '') ~ '^D'
                or coalesce(btrim(sub.value -> 'Away' ->> 'Reg'), '') ~ '^D'
                or coalesce(sub.value ->> 'Desc', '') ~* '\ydoubles?\y'
                then
                    case
                        when tp.tie_gender_category = 'mixed' then 'mixed_doubles'::text
                        else 'doubles'::text
                    end
            else 'singles'::text
        end as discipline,
        case
            when tp.tie_gender_category in ('men', 'women') then tp.tie_gender_category
            when coalesce(sub.value ->> 'Desc', '') ~* '\y(women|female)\y' then 'women'::text
            when coalesce(sub.value ->> 'Desc', '') ~* '\y(men|male)\y' then 'men'::text
            else 'mixed'::text
        end as gender_category,
        tp.tie_status_code as status_code,
        nullif(btrim(regexp_replace(coalesce(sub.value ->> 'Desc', ''), '\s+', ' ', 'g')), '')
            as rubber_desc,
        tp.raw_round_token,
        tp.round_code,
        tp.round_name,
        tp.round_stage,
        tp.round_order,
        tp.group_number,
        tp.match_number_in_round,
        tp.match_date_local,
        tp.start_date_local,
        tp.start_date_utc,
        tp.venue_name,
        tp.table_number,
        tp.table_name,
        nullif(btrim(sub.value ->> 'Duration'), '') as duration,
        tp.home_team_code,
        tp.away_team_code,
        tp.home_team_name,
        tp.away_team_name,
        sub.value -> 'Home' as home_obj,
        sub.value -> 'Away' as away_obj,
        tp.fetched_at
    from tie_payloads as tp
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tp.match_json -> 'SubMatches') = 'array'
                    then tp.match_json -> 'SubMatches'
                else '[]'::jsonb
            end
        ) with ordinality as sub (value, ord)
    where
        tp.is_team_tie
        and jsonb_typeof(sub.value) = 'object'
),

combined as (
    select * from direct_rows
    union all
    select * from submatch_rows
),

-- Materialize narrow integer split tuples before aggregating so Sort stays in
-- RAM (~5 MB) instead of carrying full Home/Away JSONB objects to disk.
split_parsed as materialized (
    select
        c.rubber_id,
        gs.ord::smallint as split_ord,
        case
            when
                btrim(coalesce((c.home_obj -> 'Splits' -> (gs.ord - 1)) ->> 'Res', ''))
                ~ '^[0-9]{1,4}$'
                then
                    btrim((c.home_obj -> 'Splits' -> (gs.ord - 1)) ->> 'Res')::smallint
        end as home_pts,
        case
            when
                btrim(coalesce((c.away_obj -> 'Splits' -> (gs.ord - 1)) ->> 'Res', ''))
                ~ '^[0-9]{1,4}$'
                then
                    btrim((c.away_obj -> 'Splits' -> (gs.ord - 1)) ->> 'Res')::smallint
        end as away_pts
    from combined as c
    cross join lateral generate_series(
        1,
        greatest(
            case
                when jsonb_typeof(c.home_obj -> 'Splits') = 'array'
                    then jsonb_array_length(c.home_obj -> 'Splits')
                else 0
            end,
            case
                when jsonb_typeof(c.away_obj -> 'Splits') = 'array'
                    then jsonb_array_length(c.away_obj -> 'Splits')
                else 0
            end
        )
    ) as gs (ord)
),

split_agg as (
    select
        rubber_id,
        count(*)::smallint as splits_total_slots,
        count(*) filter (
            where home_pts = 0 and away_pts = 0
        )::smallint as splits_zero_only_count,
        count(*) filter (
            where
            home_pts is not null
            and away_pts is not null
            and (home_pts > 0 or away_pts > 0)
        )::smallint as splits_played_count,
        count(*) filter (
            where
            home_pts is not null
            and away_pts is not null
            and (home_pts > 0 or away_pts > 0)
            and home_pts > away_pts
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            home_pts is not null
            and away_pts is not null
            and (home_pts > 0 or away_pts > 0)
            and away_pts > home_pts
        )::smallint as derived_away_games_won,
        string_agg(
            home_pts::text || '-' || away_pts::text,
            ',' order by split_ord asc
        ) filter (
            where
            home_pts is not null
            and away_pts is not null
            and (home_pts > 0 or away_pts > 0)
        ) as results_game_scores_raw
    from split_parsed
    group by rubber_id
),

parsed as (
    select
        c.*,
        nullif(btrim(c.home_obj ->> 'Reg'), '') as home_reg_raw,
        nullif(btrim(c.away_obj ->> 'Reg'), '') as away_reg_raw,
        nullif(
            btrim(regexp_replace(coalesce(c.home_obj ->> 'Desc', ''), '\s+', ' ', 'g')),
            ''
        ) as home_desc_clean,
        nullif(
            btrim(regexp_replace(coalesce(c.away_obj ->> 'Desc', ''), '\s+', ' ', 'g')),
            ''
        ) as away_desc_clean,
        case
            when upper(btrim(coalesce(c.home_obj ->> 'Org', ''))) ~ '^[A-Z]{3}$'
                then upper(btrim(c.home_obj ->> 'Org'))
        end as home_country_code,
        case
            when upper(btrim(coalesce(c.away_obj ->> 'Org', ''))) ~ '^[A-Z]{3}$'
                then upper(btrim(c.away_obj ->> 'Org'))
        end as away_country_code,
        upper(nullif(btrim(c.home_obj ->> 'Res'), '')) as home_res_raw,
        upper(nullif(btrim(c.away_obj ->> 'Res'), '')) as away_res_raw,
        {{ jsonb_safe_int("c.home_obj", "Res", sql_type="smallint") }} as home_res_num,
        {{ jsonb_safe_int("c.away_obj", "Res", sql_type="smallint") }} as away_res_num,
        {{ jsonb_safe_bool("c.home_obj", "Win") }} as home_win,
        {{ jsonb_safe_bool("c.away_obj", "Win") }} as away_win,
        coalesce(sa.splits_total_slots, 0)::smallint as splits_total_slots,
        coalesce(sa.splits_zero_only_count, 0)::smallint as splits_zero_only_count,
        coalesce(sa.splits_played_count, 0)::smallint as splits_played_count,
        sa.derived_home_games_won,
        sa.derived_away_games_won,
        sa.results_game_scores_raw,
        {{ jsonb_safe_int("c.home_obj -> 'Stats'", "ST_PWOS", sql_type="integer") }}
            as home_stats_pwos,
        {{ jsonb_safe_int("c.home_obj -> 'Stats'", "ST_PLOS", sql_type="integer") }}
            as home_stats_plos,
        {{ jsonb_safe_int("c.home_obj -> 'Stats'", "ST_PWOPS", sql_type="integer") }}
            as home_stats_pwops,
        {{ jsonb_safe_int("c.home_obj -> 'Stats'", "ST_PLOPS", sql_type="integer") }}
            as home_stats_plops,
        {{ jsonb_safe_int("c.away_obj -> 'Stats'", "ST_PWOS", sql_type="integer") }}
            as away_stats_pwos,
        {{ jsonb_safe_int("c.away_obj -> 'Stats'", "ST_PLOS", sql_type="integer") }}
            as away_stats_plos,
        {{ jsonb_safe_int("c.away_obj -> 'Stats'", "ST_PWOPS", sql_type="integer") }}
            as away_stats_pwops,
        {{ jsonb_safe_int("c.away_obj -> 'Stats'", "ST_PLOPS", sql_type="integer") }}
            as away_stats_plops
    from combined as c
    left join split_agg as sa
        on c.rubber_id = sa.rubber_id
),

classified as (
    select
        p.*,
        case
            when
                p.discipline = 'singles'
                and p.home_reg_raw is not null
                and p.home_reg_raw !~* '^(0+|bye|tbd|tba|none)$'
                and p.home_reg_raw !~ '^(D|TM)'
                then p.home_reg_raw
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.home_obj -> 'Members') = 'array'
                and jsonb_array_length(p.home_obj -> 'Members') >= 1
                then nullif(btrim(p.home_obj -> 'Members' -> 0 ->> 'Reg'), '')
        end as home_player_1_id,
        case
            when p.discipline = 'singles' then p.home_desc_clean
            when
                jsonb_typeof(p.home_obj -> 'Members') = 'array'
                and jsonb_array_length(p.home_obj -> 'Members') >= 1
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(p.home_obj -> 'Members' -> 0 ->> 'Desc', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as home_player_1_name,
        case
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.home_obj -> 'Members') = 'array'
                and jsonb_array_length(p.home_obj -> 'Members') >= 2
                then nullif(btrim(p.home_obj -> 'Members' -> 1 ->> 'Reg'), '')
        end as home_player_2_id,
        case
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.home_obj -> 'Members') = 'array'
                and jsonb_array_length(p.home_obj -> 'Members') >= 2
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(p.home_obj -> 'Members' -> 1 ->> 'Desc', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as home_player_2_name,
        case
            when
                p.discipline = 'singles'
                and p.away_reg_raw is not null
                and p.away_reg_raw !~* '^(0+|bye|tbd|tba|none)$'
                and p.away_reg_raw !~ '^(D|TM)'
                then p.away_reg_raw
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.away_obj -> 'Members') = 'array'
                and jsonb_array_length(p.away_obj -> 'Members') >= 1
                then nullif(btrim(p.away_obj -> 'Members' -> 0 ->> 'Reg'), '')
        end as away_player_1_id,
        case
            when p.discipline = 'singles' then p.away_desc_clean
            when
                jsonb_typeof(p.away_obj -> 'Members') = 'array'
                and jsonb_array_length(p.away_obj -> 'Members') >= 1
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(p.away_obj -> 'Members' -> 0 ->> 'Desc', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as away_player_1_name,
        case
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.away_obj -> 'Members') = 'array'
                and jsonb_array_length(p.away_obj -> 'Members') >= 2
                then nullif(btrim(p.away_obj -> 'Members' -> 1 ->> 'Reg'), '')
        end as away_player_2_id,
        case
            when
                p.discipline <> 'singles'
                and jsonb_typeof(p.away_obj -> 'Members') = 'array'
                and jsonb_array_length(p.away_obj -> 'Members') >= 2
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(p.away_obj -> 'Members' -> 1 ->> 'Desc', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as away_player_2_name,
        case
            when p.home_res_raw in ('INJ') or p.away_res_raw in ('INJ') then 'INJ'::text
            when p.home_res_raw in ('RET', 'ABD') or p.away_res_raw in ('RET', 'ABD')
                then 'RET'::text
            when p.home_res_raw in ('DSQ', 'DQ') or p.away_res_raw in ('DSQ', 'DQ')
                then 'DSQ'::text
            when p.home_res_raw in ('DNS') or p.away_res_raw in ('DNS') then 'DNS'::text
            when
                p.home_res_raw in ('WO', 'W/O', 'W.O.', 'FF', 'DEF')
                or p.away_res_raw in ('WO', 'W/O', 'W.O.', 'FF', 'DEF')
                then 'WO'::text
        end as explicit_default_code,
        (
            p.splits_zero_only_count >= 3
            and p.splits_played_count = 0
            and (
                (coalesce(p.home_res_num, 0) > 0 and coalesce(p.away_res_num, 0) = 0)
                or (coalesce(p.away_res_num, 0) > 0 and coalesce(p.home_res_num, 0) = 0)
            )
        ) as is_zero_point_walkover,
        (
            upper(coalesce(p.home_desc_clean, '')) = 'BYE'
            or upper(coalesce(p.away_desc_clean, '')) = 'BYE'
            or upper(coalesce(p.home_reg_raw, '')) = 'BYE'
            or upper(coalesce(p.away_reg_raw, '')) = 'BYE'
        ) as is_bye_row
    from parsed as p
),

resolved as (
    select
        c.*,
        coalesce(
            c.explicit_default_code,
            case when c.is_zero_point_walkover then 'WO'::text end
        ) as result_code_upstream,
        (c.explicit_default_code is not null or c.is_zero_point_walkover)
            as is_default_upstream,
        (
            c.is_team_rubber
            and not c.home_win
            and not c.away_win
            and c.explicit_default_code is null
            and not c.is_zero_point_walkover
            and coalesce(c.home_res_num, 0) = 0
            and coalesce(c.away_res_num, 0) = 0
            and c.splits_played_count = 0
        ) as is_dead_rubber,
        case
            when c.status_code = 1 then 'Finished'::text
            when c.status_code = 2 then 'Live'::text
            else 'Scheduled'::text
        end as game_state,
        case
            when c.home_win and not c.away_win then 1::smallint
            when c.away_win and not c.home_win then 2::smallint
            when
                c.explicit_default_code is not null
                and c.home_res_num is not null
                and c.away_res_num is null
                then 1::smallint
            when
                c.explicit_default_code is not null
                and c.away_res_num is not null
                and c.home_res_num is null
                then 2::smallint
            when
                c.home_res_num is not null
                and c.away_res_num is not null
                and c.home_res_num > c.away_res_num
                then 1::smallint
            when
                c.home_res_num is not null
                and c.away_res_num is not null
                and c.away_res_num > c.home_res_num
                then 2::smallint
        end as winner_side
    from classified as c
),

-- Compute round-level and SF-level Bo7 flags with window functions instead of
-- self-joining resolved (which previously triggered an O(N*M) Nested Loop).
resolved_with_formats as (
    select
        r.*,
        bool_or(
            not r.is_team_rubber
            and r.discipline = 'singles'
            and not r.is_bye_row
            and not r.is_dead_rubber
            and r.game_state = 'Finished'
            and not r.is_default_upstream
            and (r.splits_total_slots >= 7 or r.splits_total_slots = 0)
            and (
                greatest(
                    coalesce(r.home_res_num, r.derived_home_games_won, 0),
                    coalesce(r.away_res_num, r.derived_away_games_won, 0)
                ) = 4
                or r.splits_played_count >= 6
            )
        ) over (
            partition by r.source_event_id, r.gender_category, r.round_code
        ) as round_has_bo7,
        bool_or(
            r.round_code = 'SF'
            and not r.is_team_rubber
            and r.discipline = 'singles'
            and not r.is_bye_row
            and not r.is_dead_rubber
            and r.game_state = 'Finished'
            and not r.is_default_upstream
            and (r.splits_total_slots >= 7 or r.splits_total_slots = 0)
            and (
                greatest(
                    coalesce(r.home_res_num, r.derived_home_games_won, 0),
                    coalesce(r.away_res_num, r.derived_away_games_won, 0)
                ) = 4
                or r.splits_played_count >= 6
            )
        ) over (
            partition by r.source_event_id, r.gender_category
        ) as sf_has_bo7
    from resolved as r
),

finalized as (
    select
        r.*,
        (
            r.is_team_rubber
            and r.splits_total_slots = 3
        ) as is_fixed_3_games_rubber,
        (
            r.game_state = 'Finished'
            and not r.is_default_upstream
            and (
                (
                    not r.home_win
                    and not r.away_win
                    and coalesce(r.home_res_num, 0) = 0
                    and coalesce(r.away_res_num, 0) = 0
                    and r.splits_played_count = 0
                )
                or (
                    not (r.is_team_rubber and r.splits_total_slots = 3)
                    and not r.home_win
                    and not r.away_win
                    and greatest(
                        coalesce(r.home_res_num, r.derived_home_games_won, 0),
                        coalesce(r.away_res_num, r.derived_away_games_won, 0)
                    ) < 3
                )
            )
        ) as is_no_score_upstream,
        (
            r.discipline = 'singles'
            and r.gender_category = 'mixed'
        ) as is_cross_gender,
        case
            when r.is_team_rubber and r.splits_total_slots = 3
                then null::smallint
            when
                not r.is_team_rubber
                and (r.splits_total_slots >= 7 or r.splits_total_slots = 0)
                and (
                    greatest(
                        coalesce(r.home_res_num, r.derived_home_games_won, 0),
                        coalesce(r.away_res_num, r.derived_away_games_won, 0)
                    ) = 4
                    or r.splits_played_count >= 6
                    or (
                        r.discipline = 'singles'
                        and r.splits_total_slots >= 7
                        and (
                            coalesce(r.round_has_bo7, false)
                            or (
                                r.round_code in ('F', 'BRONZE')
                                and coalesce(r.sf_has_bo7, false)
                            )
                        )
                    )
                )
                then 7::smallint
            else 5::smallint
        end as best_of
    from resolved_with_formats as r
    where
        r.discipline is not null
        and not r.is_bye_row
        and not r.is_dead_rubber
)

select
    rubber_id,
    tie_id,
    parent_tie_id,
    rubber_number,
    is_team_rubber,
    champ_code,
    source_event_id,
    competition_family,
    season,
    event_year,
    source_match_date,
    source_item_ord,
    discipline,
    gender_category,
    case gender_category
        when 'men' then 'M'::text
        when 'women' then 'F'::text
    end as gender,
    is_cross_gender,
    game_state,
    status_code,
    rubber_desc,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    case
        when is_fixed_3_games_rubber then 'fixed_3_games'::text
        when best_of = 7 then 'best_of_7'::text
        else 'best_of_5'::text
    end as match_format,
    best_of,
    case
        when is_fixed_3_games_rubber then 3::smallint
    end as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    null::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    home_player_1_id,
    home_player_1_name,
    home_player_2_id,
    home_player_2_name,
    home_country_code,
    home_team_code,
    home_team_name,
    away_player_1_id,
    away_player_1_name,
    away_player_2_id,
    away_player_2_name,
    away_country_code,
    away_team_code,
    away_team_name,
    nullif(
        btrim(coalesce(home_res_raw, '') || '-' || coalesce(away_res_raw, '')),
        '-'
    ) as overall_score_raw,
    result_code_upstream,
    is_default_upstream,
    is_no_score_upstream,
    case
        when not is_default_upstream and not is_no_score_upstream
            then coalesce(home_res_num, derived_home_games_won)
    end as home_games_won,
    case
        when not is_default_upstream and not is_no_score_upstream
            then coalesce(away_res_num, derived_away_games_won)
    end as away_games_won,
    case
        when
            game_state = 'Finished'
            and not is_default_upstream
            and not is_no_score_upstream
            then splits_played_count
        else 0::smallint
    end as games_count,
    case
        when
            game_state = 'Finished'
            and not is_default_upstream
            and not is_no_score_upstream
            then derived_home_games_won
    end as derived_home_games_won,
    case
        when
            game_state = 'Finished'
            and not is_default_upstream
            and not is_no_score_upstream
            then derived_away_games_won
    end as derived_away_games_won,
    results_game_scores_raw,
    winner_side,
    match_date_local,
    start_date_local,
    start_date_utc,
    venue_name,
    table_number,
    table_name,
    duration,
    home_stats_pwos,
    home_stats_plos,
    home_stats_pwops,
    home_stats_plops,
    away_stats_pwos,
    away_stats_plos,
    away_stats_pwops,
    away_stats_plops,
    (
        home_stats_pwos is not null
        and home_stats_plos is not null
        and away_stats_pwos is not null
        and away_stats_plos is not null
    ) as has_point_stats,
    fetched_at
from finalized
