{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Unified staged Russian senior matches and team rubbers across:
--   1. PLNT Premier League & Super League (plnt.ttfr.ru): Bo5, Games 1-4
--      10-10 sudden death (max=11, adv=1, sd=11), Game 5 first_to_7_sd.
--   2. FNTR stage=final KO singles & M/F team rubbers (v2/game-page):
--      standard ITTF 11-pt win-by-2 (adv=2, sd=NULL, decider='standard').
--   3. FNTR stage=group singles (schedule[group] + meetings).
--   4. FNTR stage=group M/F team rubbers (schedule[group] + meetings +
--      Ё/ё->Е/е normalized team roster player resolution).
--
-- Key invariants:
--   - PLNT defaults (status_id 2=RET, 3=WO, 4=forfeit, count_wins wo/В/П)
--     are classified BEFORE filtering sets[].
--   - Null set points (e.g. s14 game_id=29904: 11-null) are NEVER coerced to 0;
--     has_malformed_game_score propagates into int_russia_senior_singles.
--   - Standalone FNTR singles emit tie_id = rubber_id and rubber_number = 1
--     so match_score_overrides_valid accepts overrides cleanly.
--   - FNTR best_of is derived empirically per (championship, discipline,
--     stage_bucket, round_code) and guarded by warn_russia_mixed_round_formats.
with plnt_raw_games as (
    select
        'plnt:' || btrim(g.value ->> 'id') as rubber_id,
        'plnt:' || btrim(t.value ->> 'id') as tie_id,
        'plnt:' || btrim(t.value ->> 'id') as parent_tie_id,
        coalesce(
            {{ jsonb_safe_int('g.value', 'number', sql_type='smallint', positive_only=true) }},
            g.ord::smallint
        ) as rubber_number,
        case pt.league_id
            when 1 then 'plnt-premier-' || pt.season_name
            when 2 then 'plnt-super-' || pt.season_name
            else 'plnt-league-' || pt.league_id::text || '-' || pt.season_name
        end as source_event_id,
        pt.season_name as season,
        pt.season_start_year::smallint as event_year,
        pt.season_id as plnt_season_id,
        pt.league_id as plnt_league_id,
        pt.sex_id as plnt_sex_id,
        case pt.sex_id
            when 1 then 'M'::text
            when 2 then 'F'::text
        end as gender,
        case pt.sex_id
            when 1 then 'men'::text
            when 2 then 'women'::text
        end as gender_category,
        coalesce(st.round_code, 'LEAGUE'::text) as round_code,
        coalesce(st.round_label, nullif(btrim(t.value ->> 'tour'), '')) as round_label,
        coalesce(st.round_stage, 'league'::text) as round_stage,
        coalesce(st.round_order, 10::smallint) as round_order,
        st.match_date_local,
        coalesce(
            st.home_team_id,
            {{ jsonb_safe_int("t.value -> 'team_a'", 'id', sql_type='bigint', positive_only=true) }}
        ) as home_team_id,
        coalesce(st.home_team_name, nullif(btrim(t.value -> 'team_a' ->> 'name'), ''))
            as home_team_name,
        coalesce(
            st.away_team_id,
            {{ jsonb_safe_int("t.value -> 'team_b'", 'id', sql_type='bigint', positive_only=true) }}
        ) as away_team_id,
        coalesce(st.away_team_name, nullif(btrim(t.value -> 'team_b' ->> 'name'), ''))
            as away_team_name,
        case
            when
                jsonb_typeof(g.value -> 'player_a') = 'object'
                and btrim(coalesce(g.value -> 'player_a' ->> 'id', '')) ~ '^[1-9][0-9]*$'
                then btrim(g.value -> 'player_a' ->> 'id')
        end as home_player_1_id,
        case
            when jsonb_typeof(g.value -> 'player_a') = 'object'
                then nullif(btrim(g.value -> 'player_a' ->> 'name'), '')
        end as plnt_home_name_raw,
        case
            when jsonb_typeof(g.value -> 'player_a') = 'object'
                then {{ jsonb_safe_iso_date("g.value -> 'player_a'", 'birth_date') }}
        end as home_player_1_dob,
        case
            when
                jsonb_typeof(g.value -> 'player_b') = 'object'
                and btrim(coalesce(g.value -> 'player_b' ->> 'id', '')) ~ '^[1-9][0-9]*$'
                then btrim(g.value -> 'player_b' ->> 'id')
        end as away_player_1_id,
        case
            when jsonb_typeof(g.value -> 'player_b') = 'object'
                then nullif(btrim(g.value -> 'player_b' ->> 'name'), '')
        end as plnt_away_name_raw,
        case
            when jsonb_typeof(g.value -> 'player_b') = 'object'
                then {{ jsonb_safe_iso_date("g.value -> 'player_b'", 'birth_date') }}
        end as away_player_1_dob,
        {{ jsonb_safe_int('g.value', 'player_a_status_id', sql_type='smallint') }}
            as player_a_status_id,
        {{ jsonb_safe_int('g.value', 'player_b_status_id', sql_type='smallint') }}
            as player_b_status_id,
        nullif(btrim(g.value ->> 'count_wins_a'), '') as cw_a_raw,
        nullif(btrim(g.value ->> 'count_wins_b'), '') as cw_b_raw,
        {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_a'") }} as cw_a_norm,
        {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_b'") }} as cw_b_norm,
        {{ jsonb_safe_int('g.value', 'count_wins_a', sql_type='smallint') }}
            as home_games_won,
        {{ jsonb_safe_int('g.value', 'count_wins_b', sql_type='smallint') }}
            as away_games_won,
        {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}::text
            as winner_id_raw,
        (
            jsonb_typeof(g.value -> 'sets') = 'array'
            and jsonb_array_length(g.value -> 'sets') > 0
        ) as has_sets,
        case
            when jsonb_typeof(g.value -> 'sets') = 'array'
                then g.value -> 'sets'
            else '[]'::jsonb
        end as sets_json,
        r.fetched_at
    from {{ source('russia', 'plnt_results_raw') }} as r
    inner join {{ source('russia', 'plnt_targets') }} as pt
        on
            r.season_id = pt.season_id
            and r.league_id = pt.league_id
            and r.sex_id = pt.sex_id
    cross join
        lateral jsonb_each(
            case
                when jsonb_typeof(r.payload -> 'results') = 'object'
                    then r.payload -> 'results'
                else '{}'::jsonb
            end
        ) as d (key, val)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(d.val) = 'array' then d.val
                else '[]'::jsonb
            end
        ) as t (value)
    left join {{ ref('stg_russia__ties') }} as st
        on ('plnt:' || btrim(t.value ->> 'id')) = st.tie_id
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(t.value) = 'object'
                    and jsonb_typeof(t.value -> 'games') = 'array'
                    then t.value -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, ord)
    where
        pt.is_active
        and jsonb_typeof(g.value) = 'object'
        and btrim(coalesce(g.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
),

plnt_ranked as (
    select
        g.*,
        row_number() over (
            partition by g.rubber_id
            order by g.fetched_at desc
        ) as rn
    from plnt_raw_games as g
),

plnt_deduped as (
    select *
    from plnt_ranked
    where rn = 1
),

-- Classify defaults/forfeits/unplayed BEFORE unpacking or filtering sets[].
plnt_classified as (
    select
        p.*,
        (
            coalesce(p.player_a_status_id, 1) = 4
            or coalesce(p.player_b_status_id, 1) = 4
            or p.home_player_1_id is null
            or p.away_player_1_id is null
        ) as is_null_forfeit,
        (
            coalesce(p.player_a_status_id, 1) = 2
            or coalesce(p.player_b_status_id, 1) = 2
        ) as is_retirement,
        (
            coalesce(p.player_a_status_id, 1) = 3
            or coalesce(p.player_b_status_id, 1) = 3
            or coalesce(p.cw_a_norm, '') in ('wo', 'в', 'п')
            or coalesce(p.cw_b_norm, '') in ('wo', 'в', 'п')
        ) as is_walkover
    from plnt_deduped as p
    where
        not (
            coalesce(p.player_a_status_id, 1) = 1
            and coalesce(p.player_b_status_id, 1) = 1
            and p.winner_id_raw is null
            and not p.has_sets
            and coalesce(p.cw_a_norm, '0') not in ('wo', 'в', 'п')
            and coalesce(p.cw_b_norm, '0') not in ('wo', 'в', 'п')
            and p.home_player_1_id is not null
            and p.away_player_1_id is not null
        )
),

plnt_sets_raw as (
    select
        p.rubber_id,
        coalesce(
            {{ jsonb_safe_int('st.value', 'number', sql_type='smallint', positive_only=true) }},
            st.ord::smallint
        ) as set_ord,
        {{ jsonb_safe_int('st.value', 'points_a', sql_type='smallint') }} as pa,
        {{ jsonb_safe_int('st.value', 'points_b', sql_type='smallint') }} as pb
    from plnt_classified as p
    cross join
        lateral jsonb_array_elements(p.sets_json)
        with ordinality as st (value, ord)
    where
        not (p.is_null_forfeit or p.is_retirement or p.is_walkover)
        and jsonb_typeof(st.value) = 'object'
),

plnt_sets_bounded as (
    select
        rubber_id,
        set_ord,
        pa,
        pb,
        max(set_ord) filter (
            where pa is null or pb is null or pa > 0 or pb > 0
        ) over (partition by rubber_id) as last_non_pad_ord
    from plnt_sets_raw
),

plnt_set_agg as (
    select
        rubber_id,
        count(*) filter (where pa is not null and pb is not null)::smallint
            as games_count,
        count(*) filter (where pa is not null and pb is not null and pa > pb)::smallint
            as derived_home_games_won,
        count(*) filter (where pa is not null and pb is not null and pb > pa)::smallint
            as derived_away_games_won,
        bool_or(pa is null or pb is null) as has_malformed_game_score,
        string_agg(
            pa::text || '-' || pb::text,
            ','
            order by set_ord asc
        ) filter (where pa is not null and pb is not null) as results_game_scores_raw
    from plnt_sets_bounded
    where
        last_non_pad_ord is not null
        and set_ord <= last_non_pad_ord
    group by rubber_id
),

plnt_with_names as (
    select
        p.*,
        (p.is_null_forfeit or p.is_retirement or p.is_walkover) as is_default_upstream,
        case
            when p.is_retirement then 'RET'::text
            when p.is_null_forfeit or p.is_walkover then 'WO'::text
            else 'PLAYED'::text
        end as result_code_upstream,
        -- Derive defaulting_side strictly guarding double defaults -> NULL
        -- (including mixed status_id pairs such as (2, 3) or (2, 4)).
        case
            when p.is_retirement
                then
                    case
                        when
                            coalesce(p.player_a_status_id, 1) = 2
                            and coalesce(p.player_b_status_id, 1) = 1
                            then 1::smallint
                        when
                            coalesce(p.player_b_status_id, 1) = 2
                            and coalesce(p.player_a_status_id, 1) = 1
                            then 2::smallint
                    end
            when p.is_null_forfeit
                then
                    case
                        when
                            (
                                coalesce(p.player_a_status_id, 1) = 4
                                or p.home_player_1_id is null
                            )
                            and coalesce(p.player_b_status_id, 1) = 1
                            and p.away_player_1_id is not null
                            then 1::smallint
                        when
                            (
                                coalesce(p.player_b_status_id, 1) = 4
                                or p.away_player_1_id is null
                            )
                            and coalesce(p.player_a_status_id, 1) = 1
                            and p.home_player_1_id is not null
                            then 2::smallint
                    end
            when p.is_walkover
                then
                    case
                        when
                            (
                                coalesce(p.player_a_status_id, 1) = 3
                                or coalesce(p.cw_a_norm, '') in ('wo', 'п')
                            )
                            and coalesce(p.player_b_status_id, 1) = 1
                            and coalesce(p.cw_b_norm, '') not in ('wo', 'п')
                            then 1::smallint
                        when
                            (
                                coalesce(p.player_b_status_id, 1) = 3
                                or coalesce(p.cw_b_norm, '') in ('wo', 'п')
                            )
                            and coalesce(p.player_a_status_id, 1) = 1
                            and coalesce(p.cw_a_norm, '') not in ('wo', 'п')
                            then 2::smallint
                    end
        end as upstream_defaulting_side,
        -- PLNT names are "Surname Firstname": split first token as family,
        -- rest as given.
        nullif(
            btrim(
                substring(
                    regexp_replace(coalesce(p.plnt_home_name_raw, ''), '\s+', ' ', 'g')
                    from '^\S+\s+(.+)$'
                )
            ),
            ''
        ) as home_player_1_given_raw,
        nullif(
            split_part(
                btrim(regexp_replace(coalesce(p.plnt_home_name_raw, ''), '\s+', ' ', 'g')),
                ' ',
                1
            ),
            ''
        ) as home_player_1_family_raw,
        nullif(
            btrim(
                substring(
                    regexp_replace(coalesce(p.plnt_away_name_raw, ''), '\s+', ' ', 'g')
                    from '^\S+\s+(.+)$'
                )
            ),
            ''
        ) as away_player_1_given_raw,
        nullif(
            split_part(
                btrim(regexp_replace(coalesce(p.plnt_away_name_raw, ''), '\s+', ' ', 'g')),
                ' ',
                1
            ),
            ''
        ) as away_player_1_family_raw,
        coalesce(sa.games_count, 0::smallint) as games_count,
        sa.derived_home_games_won,
        sa.derived_away_games_won,
        coalesce(sa.has_malformed_game_score, false) as has_malformed_game_score,
        sa.results_game_scores_raw
    from plnt_classified as p
    left join plnt_set_agg as sa
        on p.rubber_id = sa.rubber_id
),

plnt_branch as (
    select
        p.rubber_id,
        p.tie_id,
        p.parent_tie_id,
        p.rubber_number,
        true as is_team_rubber,
        p.source_event_id,
        'plnt'::text as upstream_source,
        case p.plnt_league_id
            when 1 then 'plnt_premier'::text
            when 2 then 'plnt_super'::text
            else 'plnt_other'::text
        end as competition_type,
        p.season,
        p.event_year,
        null::integer as championship_id,
        null::integer as discipline_id,
        null::integer as stage_id,
        'plnt'::text as fntr_stage_bucket,
        'singles'::text as discipline,
        p.gender,
        p.gender_category,
        'Finished'::text as game_state,
        false as is_live,
        p.round_code,
        p.round_label,
        p.round_stage,
        p.round_order,
        null::text as table_name,
        p.home_team_id,
        p.home_team_name,
        p.away_team_id,
        p.away_team_name,
        p.home_player_1_id,
        p.home_player_1_given_raw,
        p.home_player_1_family_raw,
        p.home_player_1_dob,
        p.away_player_1_id,
        p.away_player_1_given_raw,
        p.away_player_1_family_raw,
        p.away_player_1_dob,
        p.player_a_status_id,
        p.player_b_status_id,
        coalesce(p.cw_a_raw, '') || '-' || coalesce(p.cw_b_raw, '') as overall_score_raw,
        p.is_default_upstream,
        p.result_code_upstream,
        p.upstream_defaulting_side,
        case when not p.is_default_upstream then p.home_games_won end as home_games_won,
        case when not p.is_default_upstream then p.away_games_won end as away_games_won,
        p.games_count,
        p.derived_home_games_won,
        p.derived_away_games_won,
        p.has_malformed_game_score,
        p.results_game_scores_raw,
        case
            when p.upstream_defaulting_side = 1 then 2::smallint
            when p.upstream_defaulting_side = 2 then 1::smallint
            when p.is_default_upstream then null::smallint
            when p.home_games_won > p.away_games_won then 1::smallint
            when p.away_games_won > p.home_games_won then 2::smallint
            when p.winner_id_raw is not null and p.winner_id_raw = p.home_player_1_id
                then 1::smallint
            when p.winner_id_raw is not null and p.winner_id_raw = p.away_player_1_id
                then 2::smallint
        end as winner_side,
        p.match_date_local,
        (p.match_date_local::timestamp + interval '12 hours') as start_date_local,
        (
            (p.match_date_local::timestamp + interval '12 hours')
            at time zone 'Europe/Moscow'
        ) as start_date_utc,
        p.fetched_at
    from plnt_with_names as p
),

-- Branch 2: FNTR stage=final KO singles & M/F team rubbers
fntr_ko_branch as (
    select
        fg.rubber_id,
        fg.tie_id,
        fg.parent_tie_id,
        fg.rubber_number,
        fg.is_team_rubber,
        fg.source_event_id,
        'fntr'::text as upstream_source,
        ev.competition_type,
        fg.season,
        fg.event_year,
        fg.championship_id,
        fg.discipline_id,
        fg.stage_id,
        'final:' || fg.stage_id::text as fntr_stage_bucket,
        fg.discipline,
        fg.gender,
        fg.gender_category,
        fg.game_state,
        fg.is_live,
        fg.round_code,
        fg.round_label,
        fg.round_stage,
        fg.round_order,
        fg.table_name,
        fg.team_a_id as home_team_id,
        fg.team_a_name as home_team_name,
        fg.team_b_id as away_team_id,
        fg.team_b_name as away_team_name,
        fg.home_player_1_id,
        fg.home_player_1_given_raw,
        fg.home_player_1_family_raw,
        null::date as home_player_1_dob,
        fg.away_player_1_id,
        fg.away_player_1_given_raw,
        fg.away_player_1_family_raw,
        null::date as away_player_1_dob,
        null::smallint as player_a_status_id,
        null::smallint as player_b_status_id,
        case
            when fg.is_default_upstream then 'WO'::text
            when fg.home_games_won is not null and fg.away_games_won is not null
                then fg.home_games_won::text || '-' || fg.away_games_won::text
        end as overall_score_raw,
        fg.is_default_upstream,
        fg.result_code_upstream,
        case
            when fg.is_default_upstream and fg.winner_side = 1 then 2::smallint
            when fg.is_default_upstream and fg.winner_side = 2 then 1::smallint
        end as upstream_defaulting_side,
        case when not fg.is_default_upstream then fg.home_games_won end as home_games_won,
        case when not fg.is_default_upstream then fg.away_games_won end as away_games_won,
        case
            when fg.is_default_upstream then 0::smallint
            else fg.games_count
        end as games_count,
        case when not fg.is_default_upstream then fg.derived_home_games_won end
            as derived_home_games_won,
        case when not fg.is_default_upstream then fg.derived_away_games_won end
            as derived_away_games_won,
        case
            when fg.is_default_upstream then false
            else fg.has_malformed_game_score
        end as has_malformed_game_score,
        case when not fg.is_default_upstream then fg.results_game_scores_raw end
            as results_game_scores_raw,
        fg.winner_side,
        fg.match_date_local,
        fg.start_date_local,
        fg.start_date_utc,
        fg.fetched_at
    from {{ ref('stg_russia__fntr_final_games') }} as fg
    inner join {{ ref('stg_russia__events') }} as ev
        on fg.source_event_id = ev.source_event_id
    where fg.discipline is not null
),

-- Branch 3: FNTR stage=group singles
fntr_grp_singles_branch as (
    select
        gs.rubber_id,
        gs.tie_id,
        null::text as parent_tie_id,
        1::smallint as rubber_number,
        false as is_team_rubber,
        gs.source_event_id,
        'fntr'::text as upstream_source,
        ev.competition_type,
        gs.season,
        gs.event_year,
        gs.championship_id,
        gs.discipline_id,
        0::integer as stage_id,
        'group'::text as fntr_stage_bucket,
        'singles'::text as discipline,
        gs.gender,
        gs.gender_category,
        'Finished'::text as game_state,
        false as is_live,
        'GROUP'::text as round_code,
        case
            when gs.group_order is not null then 'Group ' || gs.group_order::text
            else 'Group Stage'::text
        end as round_label,
        'group'::text as round_stage,
        20::smallint as round_order,
        gs.table_name,
        null::bigint as home_team_id,
        null::text as home_team_name,
        null::bigint as away_team_id,
        null::text as away_team_name,
        gs.home_player_1_id,
        gs.home_player_1_given_raw,
        gs.home_player_1_family_raw,
        null::date as home_player_1_dob,
        gs.away_player_1_id,
        gs.away_player_1_given_raw,
        gs.away_player_1_family_raw,
        null::date as away_player_1_dob,
        null::smallint as player_a_status_id,
        null::smallint as player_b_status_id,
        case
            when gs.is_default_upstream then 'WO'::text
            when gs.home_games_won is not null and gs.away_games_won is not null
                then gs.home_games_won::text || '-' || gs.away_games_won::text
        end as overall_score_raw,
        gs.is_default_upstream,
        gs.result_code_upstream,
        case
            when gs.is_default_upstream and gs.winner_side = 1 then 2::smallint
            when gs.is_default_upstream and gs.winner_side = 2 then 1::smallint
        end as upstream_defaulting_side,
        case when not gs.is_default_upstream then gs.home_games_won end as home_games_won,
        case when not gs.is_default_upstream then gs.away_games_won end as away_games_won,
        case
            when gs.is_default_upstream then 0::smallint
            else gs.games_count
        end as games_count,
        case when not gs.is_default_upstream then gs.derived_home_games_won end
            as derived_home_games_won,
        case when not gs.is_default_upstream then gs.derived_away_games_won end
            as derived_away_games_won,
        case
            when gs.is_default_upstream then false
            else gs.has_malformed_game_score
        end as has_malformed_game_score,
        case when not gs.is_default_upstream then gs.results_game_scores_raw end
            as results_game_scores_raw,
        gs.winner_side,
        gs.match_date_local,
        gs.start_date_local,
        gs.start_date_utc,
        gs.fetched_at
    from {{ ref('stg_russia__fntr_group_singles') }} as gs
    inner join {{ ref('stg_russia__events') }} as ev
        on gs.source_event_id = ev.source_event_id
),

-- Branch 4: FNTR stage=group M/F team rubbers resolved against team rosters
-- using Ё/ё -> Е/е normalized (championship_id, discipline_id, team_id,
-- first_name, last_name).
team_roster_by_name as (
    select
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        {{ normalize_cyrillic_match_key("comp.value ->> 'first_name'") }} as norm_first,
        {{ normalize_cyrillic_match_key("comp.value ->> 'last_name'") }} as norm_last,
        min(
            {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}::text
        ) as global_player_id,
        count(
            distinct {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}
        ) as name_cnt
    from {{ source('russia', 'fntr_participants_raw') }} as p
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            p.championship_id = dt.championship_id
            and p.discipline_id = dt.discipline_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.payload) = 'array' then p.payload
                else '[]'::jsonb
            end
        ) as tm (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(tm.value) = 'object'
                    and jsonb_typeof(tm.value -> 'competitors') = 'array'
                    then tm.value -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(comp.value) = 'object'
        and {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
    group by
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }},
        {{ normalize_cyrillic_match_key("comp.value ->> 'first_name'") }},
        {{ normalize_cyrillic_match_key("comp.value ->> 'last_name'") }}
),

fntr_grp_team_raw as (
    select
        t.tie_id,
        t.championship_id,
        t.discipline_id,
        t.group_order,
        t.discipline_kind,
        t.source_event_id,
        ev.competition_type,
        t.season,
        t.event_year,
        t.utc_diff,
        t.gender_category,
        t.team_a_id,
        t.team_b_id,
        t.home_team_name,
        t.away_team_name,
        t.is_mtg_swapped,
        t.table_name,
        t.match_date_local,
        t.start_date_local,
        t.fetched_at,
        g.ord::smallint as raw_ord,
        case
            when t.is_mtg_swapped then nullif(btrim(g.value ->> 'player_b_name'), '')
            else nullif(btrim(g.value ->> 'player_a_name'), '')
        end as home_given_raw,
        case
            when t.is_mtg_swapped then nullif(btrim(g.value ->> 'player_b_surname'), '')
            else nullif(btrim(g.value ->> 'player_a_surname'), '')
        end as home_family_raw,
        case
            when t.is_mtg_swapped then nullif(btrim(g.value ->> 'player_a_name'), '')
            else nullif(btrim(g.value ->> 'player_b_name'), '')
        end as away_given_raw,
        case
            when t.is_mtg_swapped then nullif(btrim(g.value ->> 'player_a_surname'), '')
            else nullif(btrim(g.value ->> 'player_b_surname'), '')
        end as away_family_raw,
        case
            when t.is_mtg_swapped
                then {{ jsonb_safe_int('g.value', 'count_wins_b', sql_type='smallint') }}
            else {{ jsonb_safe_int('g.value', 'count_wins_a', sql_type='smallint') }}
        end as home_games_won,
        case
            when t.is_mtg_swapped
                then {{ jsonb_safe_int('g.value', 'count_wins_a', sql_type='smallint') }}
            else {{ jsonb_safe_int('g.value', 'count_wins_b', sql_type='smallint') }}
        end as away_games_won,
        case
            when t.is_mtg_swapped
                then {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_b'") }}
            else {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_a'") }}
        end as cw_a_norm,
        case
            when t.is_mtg_swapped
                then {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_a'") }}
            else {{ normalize_cyrillic_match_key("g.value ->> 'count_wins_b'") }}
        end as cw_b_norm,
        {{ jsonb_safe_int('g.value', 'player_a_id', sql_type='bigint', positive_only=true) }}
            as mtg_pa_id,
        {{ jsonb_safe_int('g.value', 'player_b_id', sql_type='bigint', positive_only=true) }}
            as mtg_pb_id,
        {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}
            as mtg_winner_id,
        case
            when jsonb_typeof(g.value -> 'sets') = 'array' then g.value -> 'sets'
            else '[]'::jsonb
        end as sets_json
    from {{ ref('stg_russia__fntr_group_team_ties') }} as t
    inner join {{ ref('stg_russia__events') }} as ev
        on t.source_event_id = ev.source_event_id
    cross join
        lateral jsonb_array_elements(t.matched_games_json)
        with ordinality as g (value, ord)
    where
        t.has_meetings_match
        and jsonb_typeof(g.value) = 'object'
        and not (
            btrim(coalesce(g.value ->> 'count_wins_a', '')) in ('', '0')
            and btrim(coalesce(g.value ->> 'count_wins_b', '')) in ('', '0')
            and {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}
            is null
            and (
                jsonb_typeof(g.value -> 'sets') <> 'array'
                or jsonb_array_length(g.value -> 'sets') = 0
            )
        )
),

fntr_grp_team_numbered as (
    select
        r.*,
        row_number() over (
            partition by r.tie_id
            order by r.raw_ord asc
        )::smallint as rubber_number
    from fntr_grp_team_raw as r
),

fntr_grp_team_sets as (
    select
        r.tie_id,
        r.rubber_number,
        st.ord::smallint as set_ord,
        case
            when r.is_mtg_swapped
                then {{ jsonb_safe_int('st.value', 'points_b', sql_type='smallint') }}
            else {{ jsonb_safe_int('st.value', 'points_a', sql_type='smallint') }}
        end as pa,
        case
            when r.is_mtg_swapped
                then {{ jsonb_safe_int('st.value', 'points_a', sql_type='smallint') }}
            else {{ jsonb_safe_int('st.value', 'points_b', sql_type='smallint') }}
        end as pb
    from fntr_grp_team_numbered as r
    cross join
        lateral jsonb_array_elements(r.sets_json)
        with ordinality as st (value, ord)
    where jsonb_typeof(st.value) = 'object'
),

fntr_grp_team_sets_bounded as (
    select
        tie_id,
        rubber_number,
        set_ord,
        pa,
        pb,
        max(set_ord) filter (
            where pa is null or pb is null or pa > 0 or pb > 0
        ) over (partition by tie_id, rubber_number) as last_non_pad_ord
    from fntr_grp_team_sets
),

fntr_grp_team_set_agg as (
    select
        tie_id,
        rubber_number,
        count(*) filter (where pa is not null and pb is not null)::smallint
            as games_count,
        count(*) filter (where pa is not null and pb is not null and pa > pb)::smallint
            as derived_home_games_won,
        count(*) filter (where pa is not null and pb is not null and pb > pa)::smallint
            as derived_away_games_won,
        bool_or(pa is null or pb is null) as has_malformed_game_score,
        string_agg(
            pa::text || '-' || pb::text,
            ','
            order by set_ord asc
        ) filter (where pa is not null and pb is not null) as results_game_scores_raw
    from fntr_grp_team_sets_bounded
    where
        last_non_pad_ord is not null
        and set_ord <= last_non_pad_ord
    group by
        tie_id,
        rubber_number
),

fntr_grp_team_classified as (
    select
        r.*,
        sa.games_count as raw_games_count,
        sa.derived_home_games_won as raw_derived_home_games_won,
        sa.derived_away_games_won as raw_derived_away_games_won,
        coalesce(sa.has_malformed_game_score, false) as raw_has_malformed_game_score,
        sa.results_game_scores_raw as raw_results_game_scores_raw,
        (
            coalesce(sa.games_count, 0) = 0
            or coalesce(r.cw_a_norm, '') in ('wo', 'в', 'п', 'н/я', 'т.п.')
            or coalesce(r.cw_b_norm, '') in ('wo', 'в', 'п', 'н/я', 'т.п.')
        ) as is_default_upstream,
        case
            when r.home_games_won > r.away_games_won then 1::smallint
            when r.away_games_won > r.home_games_won then 2::smallint
            when
                coalesce(r.cw_a_norm, '') = 'в'
                and coalesce(r.cw_b_norm, '') <> 'в'
                then 1::smallint
            when
                coalesce(r.cw_b_norm, '') = 'в'
                and coalesce(r.cw_a_norm, '') <> 'в'
                then 2::smallint
            when
                coalesce(r.cw_b_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
                and coalesce(r.cw_a_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
                and (
                    r.home_games_won is not null
                    or coalesce(r.cw_a_norm, '') <> ''
                )
                then 1::smallint
            when
                coalesce(r.cw_a_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
                and coalesce(r.cw_b_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
                and (
                    r.away_games_won is not null
                    or coalesce(r.cw_b_norm, '') <> ''
                )
                then 2::smallint
            when
                r.mtg_winner_id is not null
                and (
                    (not r.is_mtg_swapped and r.mtg_winner_id = r.mtg_pa_id)
                    or (r.is_mtg_swapped and r.mtg_winner_id = r.mtg_pb_id)
                )
                then 1::smallint
            when
                r.mtg_winner_id is not null
                and (
                    (not r.is_mtg_swapped and r.mtg_winner_id = r.mtg_pb_id)
                    or (r.is_mtg_swapped and r.mtg_winner_id = r.mtg_pa_id)
                )
                then 2::smallint
        end as winner_side
    from fntr_grp_team_numbered as r
    left join fntr_grp_team_set_agg as sa
        on
            r.tie_id = sa.tie_id
            and r.rubber_number = sa.rubber_number
),

fntr_grp_team_branch as (
    select
        r.tie_id || ':' || r.rubber_number::text as rubber_id,
        r.tie_id,
        r.tie_id as parent_tie_id,
        r.rubber_number,
        true as is_team_rubber,
        r.source_event_id,
        'fntr'::text as upstream_source,
        r.competition_type,
        r.season,
        r.event_year,
        r.championship_id,
        r.discipline_id,
        0::integer as stage_id,
        'group'::text as fntr_stage_bucket,
        'singles'::text as discipline,
        case r.discipline_kind
            when 'mens_team' then 'M'::text
            when 'womens_team' then 'F'::text
        end as gender,
        r.gender_category,
        'Finished'::text as game_state,
        false as is_live,
        'GROUP'::text as round_code,
        case
            when r.group_order is not null then 'Group ' || r.group_order::text
            else 'Group Stage'::text
        end as round_label,
        'group'::text as round_stage,
        20::smallint as round_order,
        r.table_name,
        r.team_a_id as home_team_id,
        r.home_team_name,
        r.team_b_id as away_team_id,
        r.away_team_name,
        case when rh.name_cnt = 1 then rh.global_player_id end as home_player_1_id,
        r.home_given_raw as home_player_1_given_raw,
        r.home_family_raw as home_player_1_family_raw,
        null::date as home_player_1_dob,
        case when ra.name_cnt = 1 then ra.global_player_id end as away_player_1_id,
        r.away_given_raw as away_player_1_given_raw,
        r.away_family_raw as away_player_1_family_raw,
        null::date as away_player_1_dob,
        null::smallint as player_a_status_id,
        null::smallint as player_b_status_id,
        case
            when r.is_default_upstream then 'WO'::text
            when r.home_games_won is not null and r.away_games_won is not null
                then r.home_games_won::text || '-' || r.away_games_won::text
        end as overall_score_raw,
        r.is_default_upstream,
        case
            when r.is_default_upstream then 'WO'::text
            else 'PLAYED'::text
        end as result_code_upstream,
        case
            when r.is_default_upstream and r.winner_side = 1 then 2::smallint
            when r.is_default_upstream and r.winner_side = 2 then 1::smallint
        end as upstream_defaulting_side,
        case when not r.is_default_upstream then r.home_games_won end
            as home_games_won,
        case when not r.is_default_upstream then r.away_games_won end
            as away_games_won,
        case
            when r.is_default_upstream then 0::smallint
            else coalesce(r.raw_games_count, 0::smallint)
        end as games_count,
        case when not r.is_default_upstream then r.raw_derived_home_games_won end
            as derived_home_games_won,
        case when not r.is_default_upstream then r.raw_derived_away_games_won end
            as derived_away_games_won,
        case
            when r.is_default_upstream then false
            else r.raw_has_malformed_game_score
        end as has_malformed_game_score,
        case when not r.is_default_upstream then r.raw_results_game_scores_raw end
            as results_game_scores_raw,
        r.winner_side,
        r.match_date_local,
        r.start_date_local,
        ((r.start_date_local at time zone 'UTC') - make_interval(hours => r.utc_diff))
            as start_date_utc,
        r.fetched_at
    from fntr_grp_team_classified as r
    left join team_roster_by_name as rh
        on
            r.championship_id = rh.championship_id
            and r.discipline_id = rh.discipline_id
            and r.team_a_id = rh.team_id
            and {{ normalize_cyrillic_match_key('r.home_given_raw') }} = rh.norm_first
            and {{ normalize_cyrillic_match_key('r.home_family_raw') }} = rh.norm_last
    left join team_roster_by_name as ra
        on
            r.championship_id = ra.championship_id
            and r.discipline_id = ra.discipline_id
            and r.team_b_id = ra.team_id
            and {{ normalize_cyrillic_match_key('r.away_given_raw') }} = ra.norm_first
            and {{ normalize_cyrillic_match_key('r.away_family_raw') }} = ra.norm_last
),

combined as (
    select * from plnt_branch
    union all
    select * from fntr_ko_branch
    union all
    select * from fntr_grp_singles_branch
    union all
    select * from fntr_grp_team_branch
),

-- Empirically derive FNTR singles-KO best_of by strict majority (mode) per
-- (championship_id, discipline_id, fntr_stage_bucket, round_code) so a single
-- upstream score typo cannot flip an entire Bo5 round to Bo7, while exposing
-- min/max winning sets for warn_russia_mixed_round_formats.
fntr_round_formats as (
    select
        championship_id,
        discipline_id,
        fntr_stage_bucket,
        round_code,
        min(greatest(home_games_won, away_games_won)) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) in (3, 4)
        )::smallint as round_min_winning_games,
        max(greatest(home_games_won, away_games_won)) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) in (3, 4)
        )::smallint as round_max_winning_games,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 4
        )::integer as round_bo7_count,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 3
        )::integer as round_bo5_count
    from combined
    where upstream_source = 'fntr'
    group by
        championship_id,
        discipline_id,
        fntr_stage_bucket,
        round_code
),

fntr_stage_formats as (
    select
        championship_id,
        discipline_id,
        fntr_stage_bucket,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 4
        )::integer as stage_bo7_count,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 3
        )::integer as stage_bo5_count
    from combined
    where upstream_source = 'fntr'
    group by
        championship_id,
        discipline_id,
        fntr_stage_bucket
),

-- Player-level cross-gender quarantine, backed by the hard assertion
-- assert_stg_russia_players_no_mixed_gender.
player_gender_counts as (
    select
        player_id,
        count(distinct gender_category) as gender_count
    from (
        select
            home_player_1_id as player_id,
            gender_category
        from combined
        where
            discipline = 'singles'
            and game_state = 'Finished'
            and home_player_1_id is not null
        union all
        select
            away_player_1_id as player_id,
            gender_category
        from combined
        where
            discipline = 'singles'
            and game_state = 'Finished'
            and away_player_1_id is not null
    ) as pg
    group by player_id
),

with_rules as (
    select
        c.*,
        rf.round_min_winning_games,
        rf.round_max_winning_games,
        case
            when c.upstream_source = 'plnt' then 5::smallint
            when c.is_team_rubber then 5::smallint
            when coalesce(rf.round_bo7_count, 0) + coalesce(rf.round_bo5_count, 0) > 0
                then
                    case
                        when rf.round_bo7_count > rf.round_bo5_count then 7::smallint
                        when rf.round_bo5_count > rf.round_bo7_count then 5::smallint
                        when c.round_code in ('R32', 'R16', 'QF', 'SF', 'F', 'BRONZE')
                            then 7::smallint
                        else 5::smallint
                    end
            when coalesce(sf.stage_bo7_count, 0) > coalesce(sf.stage_bo5_count, 0)
                then 7::smallint
            when coalesce(sf.stage_bo5_count, 0) > coalesce(sf.stage_bo7_count, 0)
                then 5::smallint
            when
                coalesce(sf.stage_bo7_count, 0) > 0
                and c.round_code in ('R32', 'R16', 'QF', 'SF', 'F', 'BRONZE')
                then 7::smallint
            else 5::smallint
        end as best_of,
        coalesce(c.home_player_1_id = c.away_player_1_id, false) as is_self_match,
        (
            coalesce(hpg.gender_count, 0) > 1
            or coalesce(apg.gender_count, 0) > 1
        ) as is_cross_gender
    from combined as c
    left join fntr_round_formats as rf
        on
            c.upstream_source = 'fntr'
            and c.championship_id = rf.championship_id
            and c.discipline_id = rf.discipline_id
            and c.fntr_stage_bucket = rf.fntr_stage_bucket
            and c.round_code = rf.round_code
    left join fntr_stage_formats as sf
        on
            c.upstream_source = 'fntr'
            and c.championship_id = sf.championship_id
            and c.discipline_id = sf.discipline_id
            and c.fntr_stage_bucket = sf.fntr_stage_bucket
    left join player_gender_counts as hpg
        on c.home_player_1_id = hpg.player_id
    left join player_gender_counts as apg
        on c.away_player_1_id = apg.player_id
),

-- Transliterate each distinct raw full name once (~1k strings) instead of
-- running transliterate_cyrillic_ru() 4x per rubber across all ~22k rows.
with_full_names as (
    select
        w.*,
        nullif(
            concat_ws(' ', w.home_player_1_given_raw, w.home_player_1_family_raw),
            ''
        ) as home_full_name_raw,
        nullif(
            concat_ws(' ', w.away_player_1_given_raw, w.away_player_1_family_raw),
            ''
        ) as away_full_name_raw
    from with_rules as w
),

distinct_raw_names as (
    select home_full_name_raw as raw_name
    from with_full_names
    where home_full_name_raw is not null
    union
    select away_full_name_raw as raw_name
    from with_full_names
    where away_full_name_raw is not null
),

transliterated_names as (
    select
        raw_name,
        {{ transliterate_cyrillic_ru('raw_name') }} as translit_name
    from distinct_raw_names
)

select
    w.rubber_id,
    w.tie_id,
    w.parent_tie_id,
    w.rubber_number,
    w.is_team_rubber,
    w.source_event_id,
    w.upstream_source,
    w.competition_type,
    w.season,
    w.event_year,
    w.championship_id,
    w.discipline_id,
    w.stage_id,
    w.fntr_stage_bucket,
    w.discipline,
    w.gender,
    w.gender_category,
    w.game_state,
    w.is_live,
    w.round_code,
    w.round_label,
    w.round_stage,
    w.round_order,
    w.table_name,
    case w.best_of
        when 3 then 'best_of_3'::text
        when 7 then 'best_of_7'::text
        else 'best_of_5'::text
    end as match_format,
    w.best_of,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    case
        when w.upstream_source = 'plnt' then 1::smallint
        else 2::smallint
    end as advantage_per_game,
    case
        when w.upstream_source = 'plnt' then 11::smallint
        else null::smallint
    end as sudden_death_point,
    case
        when w.upstream_source = 'plnt' then 'first_to_7_sd'::text
        else 'standard'::text
    end as decider_game_rule,
    w.round_min_winning_games,
    w.round_max_winning_games,
    w.home_team_id,
    w.home_team_name,
    w.away_team_id,
    w.away_team_name,
    w.home_player_1_id,
    hn.translit_name as home_player_1_name,
    w.home_player_1_given_raw,
    w.home_player_1_family_raw,
    w.home_player_1_dob,
    w.away_player_1_id,
    an.translit_name as away_player_1_name,
    w.away_player_1_given_raw,
    w.away_player_1_family_raw,
    w.away_player_1_dob,
    w.player_a_status_id,
    w.player_b_status_id,
    w.is_self_match,
    w.is_cross_gender,
    w.overall_score_raw,
    w.is_default_upstream,
    w.result_code_upstream,
    w.upstream_defaulting_side,
    w.home_games_won,
    w.away_games_won,
    w.games_count,
    w.derived_home_games_won,
    w.derived_away_games_won,
    w.has_malformed_game_score,
    w.results_game_scores_raw,
    w.winner_side,
    w.match_date_local,
    w.start_date_local,
    w.start_date_utc,
    w.fetched_at
from with_full_names as w
left join transliterated_names as hn
    on w.home_full_name_raw = hn.raw_name
left join transliterated_names as an
    on w.away_full_name_raw = an.raw_name
