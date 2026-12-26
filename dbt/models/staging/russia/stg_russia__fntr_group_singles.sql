{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged FNTR group-stage singles matches (1 canonical row per played or
-- walkover game in fntr_schedules_raw WHERE stage_type='group').
--
-- Architecture:
--   1. Canonical pairs and unflipped (player_a, player_b, score_a, score_b)
--      come from fntr_schedules_raw (stage_type='group').
--   2. per_event_id -> global_player_id combines 3 tiers:
--        Tier 1: v2/game-page + schedule(final) bindings from stg_russia__fntr_final_games
--        Tier 2: meetings owner-frequency mapping across each player's games
--        Tier 3: exact Ё/ё->Е/е normalized (first_name, last_name) match vs
--                fntr_participants_raw (with ratio/city tiebreak if needed).
--   3. Set scores come from stg_russia__fntr_meetings_events (single[].games[]),
--      strictly anti-joined against stg_russia__fntr_final_games so group->KO
--      rematches are NEVER duplicated.
with group_table_rows as (
    select
        sr.championship_id,
        sr.discipline_id,
        dt.discipline_kind,
        ev.source_event_id,
        ev.season,
        ev.event_year,
        ev.start_date as event_start_date,
        ev.end_date as event_end_date,
        ev.utc_diff,
        {{ jsonb_safe_int('grp.value', 'order', sql_type='smallint') }} as group_order,
        {{ jsonb_safe_int('row_p.value', 'id', sql_type='bigint', positive_only=true) }}
            as row_per_event_id,
        nullif(btrim(row_p.value ->> 'name'), '') as row_given_raw,
        nullif(btrim(row_p.value ->> 'surname'), '') as row_family_raw,
        nullif(btrim(row_p.value ->> 'city'), '') as row_city_raw,
        nullif(btrim(row_p.value ->> 'ratio'), '') as row_ratio_raw,
        case
            when jsonb_typeof(row_p.value -> 'games') = 'array'
                then row_p.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        sr.fetched_at as schedule_fetched_at
    from {{ source('russia', 'fntr_schedules_raw') }} as sr
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            sr.championship_id = dt.championship_id
            and sr.discipline_id = dt.discipline_id
    inner join {{ ref('stg_russia__events') }} as ev
        on sr.championship_id = ev.championship_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.payload) = 'array' then sr.payload
                else '[]'::jsonb
            end
        ) as st (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(st.value) = 'object'
                    and jsonb_typeof(st.value -> 'groups') = 'array'
                    then st.value -> 'groups'
                else '[]'::jsonb
            end
        ) as grp (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(grp.value) = 'object'
                    and jsonb_typeof(grp.value -> 'table') = 'array'
                    then grp.value -> 'table'
                else '[]'::jsonb
            end
        ) as row_p (value)
    where
        sr.stage_type = 'group'
        and dt.is_active
        and dt.discipline_kind in ('mens_singles', 'womens_singles')
        and jsonb_typeof(row_p.value) = 'object'
        and {{ jsonb_safe_int('row_p.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
),

group_roster as (
    select distinct on (championship_id, discipline_id, row_per_event_id)
        championship_id,
        discipline_id,
        row_per_event_id as per_event_id,
        row_given_raw as given_raw,
        row_family_raw as family_raw,
        {{ normalize_cyrillic_match_key('row_given_raw') }} as norm_first,
        {{ normalize_cyrillic_match_key('row_family_raw') }} as norm_last,
        {{ normalize_cyrillic_match_key('row_city_raw') }} as norm_city,
        row_ratio_raw as ratio_raw
    from group_table_rows
    order by
        championship_id asc,
        discipline_id asc,
        row_per_event_id asc
),

-- Unflip first_points/second_points from row player's perspective back to
-- fixed (player_a, player_b) order and deduplicate to 1 row per group game.
group_games_raw as (
    select
        tr.championship_id,
        tr.discipline_id,
        tr.discipline_kind,
        tr.source_event_id,
        tr.season,
        tr.event_year,
        tr.event_start_date,
        tr.event_end_date,
        tr.utc_diff,
        tr.group_order,
        tr.row_per_event_id,
        {{ jsonb_safe_int('g.value', 'id', sql_type='bigint', positive_only=true) }}
            as group_game_id,
        {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
            as per_event_player_a_id,
        {{ jsonb_safe_int('g.value', 'player_b', sql_type='bigint', positive_only=true) }}
            as per_event_player_b_id,
        case
            when
                tr.row_per_event_id
                = {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
                then {{ jsonb_safe_int('g.value', 'first_points', sql_type='smallint') }}
            else {{ jsonb_safe_int('g.value', 'second_points', sql_type='smallint') }}
        end as sched_score_a,
        case
            when
                tr.row_per_event_id
                = {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
                then {{ jsonb_safe_int('g.value', 'second_points', sql_type='smallint') }}
            else {{ jsonb_safe_int('g.value', 'first_points', sql_type='smallint') }}
        end as sched_score_b,
        case
            when
                tr.row_per_event_id
                = {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
                then {{ normalize_cyrillic_match_key("g.value ->> 'first_points'") }}
            else {{ normalize_cyrillic_match_key("g.value ->> 'second_points'") }}
        end as sched_score_a_norm,
        case
            when
                tr.row_per_event_id
                = {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
                then {{ normalize_cyrillic_match_key("g.value ->> 'second_points'") }}
            else {{ normalize_cyrillic_match_key("g.value ->> 'first_points'") }}
        end as sched_score_b_norm,
        {{ jsonb_safe_iso_date('g.value', 'date', allow_timestamp_prefix=true) }}
            as sched_date_local,
        nullif(btrim(g.value ->> 'table'), '') as sched_table_name,
        (
            coalesce({{ jsonb_safe_bool('g.value', 'game_has_absence', 'false') }}, false)
            or (
                g.value -> 'competitor_absence' is not null
                and jsonb_typeof(g.value -> 'competitor_absence') <> 'null'
                and lower(btrim(coalesce(g.value ->> 'competitor_absence', '')))
                not in ('', '0', 'false', 'null')
            )
            or coalesce({{ normalize_cyrillic_match_key("g.value ->> 'first_points'") }}, '')
            in ('wo', 'в', 'п', 'н/я', 'т.п.')
            or coalesce({{ normalize_cyrillic_match_key("g.value ->> 'second_points'") }}, '')
            in ('wo', 'в', 'п', 'н/я', 'т.п.')
        ) as is_walkover_sched,
        tr.schedule_fetched_at
    from group_table_rows as tr
    cross join
        lateral jsonb_array_elements(tr.games_json) as g (value)
    where
        jsonb_typeof(g.value) = 'object'
        and {{ jsonb_safe_int('g.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'player_a', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'player_b', sql_type='bigint', positive_only=true) }}
        is not null
),

canonical_group_games as (
    select distinct on (championship_id, discipline_id, group_game_id)
        championship_id,
        discipline_id,
        discipline_kind,
        source_event_id,
        season,
        event_year,
        event_start_date,
        event_end_date,
        utc_diff,
        group_order,
        group_game_id,
        per_event_player_a_id,
        per_event_player_b_id,
        sched_score_a,
        sched_score_b,
        sched_score_a_norm,
        sched_score_b_norm,
        sched_date_local,
        sched_table_name,
        is_walkover_sched,
        schedule_fetched_at
    from group_games_raw
    where
        is_walkover_sched
        or coalesce(sched_score_a, 0) > 0
        or coalesce(sched_score_b, 0) > 0
    order by
        championship_id asc,
        discipline_id asc,
        group_game_id asc,
        (row_per_event_id = per_event_player_a_id) desc
),

-- Participants for singles disciplines (global FNTR player IDs + names).
singles_participants as (
    select
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('pl.value', 'id', sql_type='bigint', positive_only=true) }}::text
            as global_player_id,
        nullif(btrim(pl.value ->> 'first_name'), '') as first_name_raw,
        nullif(btrim(pl.value ->> 'last_name'), '') as last_name_raw,
        {{ normalize_cyrillic_match_key("pl.value ->> 'first_name'") }} as norm_first,
        {{ normalize_cyrillic_match_key("pl.value ->> 'last_name'") }} as norm_last,
        {{ normalize_cyrillic_match_key("pl.value ->> 'city'") }} as norm_city,
        nullif(btrim(pl.value ->> 'score'), '') as score_raw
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
        ) as pl (value)
    where
        dt.is_active
        and dt.discipline_kind in ('mens_singles', 'womens_singles')
        and jsonb_typeof(pl.value) = 'object'
        and {{ jsonb_safe_int('pl.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
),

-- Unpack meetings.single[].games[] ONCE from matched flagship meetings.
meeting_singles_raw as (
    select
        me.owner_player_id::text as owner_global_id,
        me.championship_id,
        me.meetings_year,
        me.event_ord,
        blk.ord::integer as blk_ord,
        g.ord::integer as game_ord,
        {{ jsonb_safe_int('g.value', 'player_a_id', sql_type='bigint', positive_only=true) }}
            as player_a_id,
        {{ jsonb_safe_int('g.value', 'player_b_id', sql_type='bigint', positive_only=true) }}
            as player_b_id,
        {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}
            as winner_id,
        nullif(btrim(g.value ->> 'player_a_name'), '') as player_a_given_raw,
        nullif(btrim(g.value ->> 'player_a_surname'), '') as player_a_family_raw,
        nullif(btrim(g.value ->> 'player_b_name'), '') as player_b_given_raw,
        nullif(btrim(g.value ->> 'player_b_surname'), '') as player_b_family_raw,
        nullif(btrim(g.value ->> 'table_name'), '') as table_name,
        nullif(btrim(g.value ->> 'date'), '') as raw_date,
        case
            when jsonb_typeof(g.value -> 'sets') = 'array' then g.value -> 'sets'
            else '[]'::jsonb
        end as sets_json,
        me.fetched_at as meetings_fetched_at
    from {{ ref('stg_russia__fntr_meetings_events') }} as me
    cross join
        lateral jsonb_array_elements(me.single_json)
        with ordinality as blk (value, ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(blk.value) = 'object'
                    and jsonb_typeof(blk.value -> 'games') = 'array'
                    then blk.value -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, ord)
    where
        jsonb_typeof(g.value) = 'object'
        and {{ jsonb_safe_int('g.value', 'player_a_id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'player_b_id', sql_type='bigint', positive_only=true) }}
        is not null
),

-- Tier 1 per_event_id -> global_player_id: from stage=final + v2/game-page.
id_map_tier1 as (
    select distinct
        championship_id,
        discipline_id,
        per_event_player_a_id as per_event_id,
        home_player_1_id as global_player_id,
        1::smallint as tier
    from {{ ref('stg_russia__fntr_final_games') }}
    where
        not is_team_rubber
        and per_event_player_a_id is not null
        and home_player_1_id is not null

    union

    select distinct
        championship_id,
        discipline_id,
        per_event_player_b_id as per_event_id,
        away_player_1_id as global_player_id,
        1::smallint as tier
    from {{ ref('stg_russia__fntr_final_games') }}
    where
        not is_team_rubber
        and per_event_player_b_id is not null
        and away_player_1_id is not null
),

-- Tier 2 per_event_id -> global_player_id: meetings owner-frequency mapping
-- (unique per_event_id appearing in every game of that player's discipline).
owner_disc_games as (
    select
        ms.owner_global_id,
        ms.championship_id,
        gr.discipline_id,
        ms.player_a_id,
        ms.player_b_id,
        ms.blk_ord,
        ms.game_ord
    from meeting_singles_raw as ms
    inner join group_roster as gr
        on
            ms.championship_id = gr.championship_id
            and ms.player_a_id = gr.per_event_id
    inner join group_roster as gr_b
        on
            ms.championship_id = gr_b.championship_id
            and gr.discipline_id = gr_b.discipline_id
            and ms.player_b_id = gr_b.per_event_id
),

owner_game_totals as (
    select
        owner_global_id,
        championship_id,
        discipline_id,
        count(*)::integer as total_games
    from owner_disc_games
    group by
        owner_global_id,
        championship_id,
        discipline_id
),

owner_side_counts as (
    select
        owner_global_id,
        championship_id,
        discipline_id,
        per_event_id,
        count(*)::integer as appearances
    from (
        select
            owner_global_id,
            championship_id,
            discipline_id,
            player_a_id as per_event_id
        from owner_disc_games
        union all
        select
            owner_global_id,
            championship_id,
            discipline_id,
            player_b_id as per_event_id
        from owner_disc_games
    ) as sides
    group by
        owner_global_id,
        championship_id,
        discipline_id,
        per_event_id
),

owner_freq_candidates as (
    select
        sc.championship_id,
        sc.discipline_id,
        sc.per_event_id,
        sc.owner_global_id as global_player_id,
        count(*) over (
            partition by sc.owner_global_id, sc.championship_id, sc.discipline_id
        ) as full_match_cnt
    from owner_side_counts as sc
    inner join owner_game_totals as tot
        on
            sc.owner_global_id = tot.owner_global_id
            and sc.championship_id = tot.championship_id
            and sc.discipline_id = tot.discipline_id
            and sc.appearances = tot.total_games
    where tot.total_games >= 2
),

id_map_tier2_freq as (
    select distinct
        championship_id,
        discipline_id,
        per_event_id,
        global_player_id,
        2::smallint as tier
    from owner_freq_candidates
    where full_match_cnt = 1
),

-- Single-game fallback for Tier 2: match owner's participant name to one side.
owner_single_game_candidates as (
    select
        sc.championship_id,
        sc.discipline_id,
        sc.per_event_id,
        sc.owner_global_id as global_player_id,
        count(*) over (
            partition by sc.owner_global_id, sc.championship_id, sc.discipline_id
        ) as name_match_cnt
    from owner_side_counts as sc
    inner join owner_game_totals as tot
        on
            sc.owner_global_id = tot.owner_global_id
            and sc.championship_id = tot.championship_id
            and sc.discipline_id = tot.discipline_id
    inner join group_roster as gr
        on
            sc.championship_id = gr.championship_id
            and sc.discipline_id = gr.discipline_id
            and sc.per_event_id = gr.per_event_id
    inner join singles_participants as sp
        on
            sc.championship_id = sp.championship_id
            and sc.discipline_id = sp.discipline_id
            and sc.owner_global_id = sp.global_player_id
            and gr.norm_first = sp.norm_first
            and gr.norm_last = sp.norm_last
    where tot.total_games = 1
),

id_map_tier2_single as (
    select distinct
        championship_id,
        discipline_id,
        per_event_id,
        global_player_id,
        2::smallint as tier
    from owner_single_game_candidates
    where name_match_cnt = 1
),

-- Tier 3 per_event_id -> global_player_id: exact normalized (first, last)
-- match against fntr_participants_raw (1:1 on both sides, with optional
-- ratio/city disambiguation if namesakes share a discipline).
roster_name_counts as (
    select
        gr.*,
        count(*) over (
            partition by gr.championship_id, gr.discipline_id, gr.norm_first, gr.norm_last
        ) as roster_name_cnt
    from group_roster as gr
    where
        gr.norm_first is not null
        and gr.norm_last is not null
),

part_name_counts as (
    select
        sp.*,
        count(*) over (
            partition by sp.championship_id, sp.discipline_id, sp.norm_first, sp.norm_last
        ) as part_name_cnt
    from singles_participants as sp
    where
        sp.norm_first is not null
        and sp.norm_last is not null
),

id_map_tier3 as (
    select distinct
        r.championship_id,
        r.discipline_id,
        r.per_event_id,
        p.global_player_id,
        3::smallint as tier
    from roster_name_counts as r
    inner join part_name_counts as p
        on
            r.championship_id = p.championship_id
            and r.discipline_id = p.discipline_id
            and r.norm_first = p.norm_first
            and r.norm_last = p.norm_last
    where
        (r.roster_name_cnt = 1 and p.part_name_cnt = 1)
        or (
            r.ratio_raw is not null
            and p.score_raw is not null
            and r.ratio_raw = p.score_raw
            and (r.norm_city is null or p.norm_city is null or r.norm_city = p.norm_city)
        )
),

resolved_id_map as (
    select distinct on (championship_id, discipline_id, per_event_id)
        championship_id,
        discipline_id,
        per_event_id,
        global_player_id
    from (
        select * from id_map_tier1
        union all
        select * from id_map_tier2_freq
        union all
        select * from id_map_tier2_single
        union all
        select * from id_map_tier3
    ) as all_tiers
    order by
        championship_id asc,
        discipline_id asc,
        per_event_id asc,
        tier asc,
        global_player_id asc
),

-- Deduplicate identical meetings game rows across owners BEFORE unpacking
-- sets_json so two players reporting the same date=NULL game can never be
-- concatenated into duplicate sets, and key sets strictly on unique ms_row_id.
meeting_singles_ranked as (
    select
        ms.*,
        row_number() over (
            partition by
                ms.championship_id,
                least(ms.player_a_id, ms.player_b_id),
                greatest(ms.player_a_id, ms.player_b_id),
                coalesce(ms.raw_date, ''),
                ms.sets_json::text
            order by
                ms.owner_global_id asc,
                ms.meetings_year desc,
                ms.event_ord asc,
                ms.blk_ord asc,
                ms.game_ord asc
        ) as dup_rn,
        row_number() over (
            order by
                ms.owner_global_id asc,
                ms.championship_id asc,
                ms.meetings_year asc,
                ms.event_ord asc,
                ms.blk_ord asc,
                ms.game_ord asc
        ) as ms_row_id
    from meeting_singles_raw as ms
),

meeting_singles_deduped as (
    select *
    from meeting_singles_ranked
    where dup_rn = 1
),

mtg_sets as (
    select
        ms.ms_row_id,
        st.ord::smallint as set_ord,
        {{ jsonb_safe_int('st.value', 'points_a', sql_type='smallint') }} as pa,
        {{ jsonb_safe_int('st.value', 'points_b', sql_type='smallint') }} as pb
    from meeting_singles_deduped as ms
    cross join
        lateral jsonb_array_elements(ms.sets_json)
        with ordinality as st (value, ord)
    where jsonb_typeof(st.value) = 'object'
),

mtg_sets_bounded as (
    select
        ms_row_id,
        set_ord,
        pa,
        pb,
        max(set_ord) filter (
            where pa is null or pb is null or pa > 0 or pb > 0
        ) over (partition by ms_row_id) as last_non_pad_ord
    from mtg_sets
),

mtg_set_agg as (
    select
        ms_row_id,
        count(*) filter (where pa is not null and pb is not null)::smallint
            as games_count,
        count(*) filter (where pa is not null and pb is not null and pa > pb)::smallint
            as derived_score_a,
        count(*) filter (where pa is not null and pb is not null and pb > pa)::smallint
            as derived_score_b,
        bool_or(pa is null or pb is null) as has_malformed_game_score,
        string_agg(
            pa::text || '-' || pb::text,
            ','
            order by set_ord asc
        ) filter (where pa is not null and pb is not null) as sets_a_to_b,
        string_agg(
            pb::text || '-' || pa::text,
            ','
            order by set_ord asc
        ) filter (where pa is not null and pb is not null) as sets_b_to_a
    from mtg_sets_bounded
    where
        last_non_pad_ord is not null
        and set_ord <= last_non_pad_ord
    group by ms_row_id
),

mtg_games_enriched as (
    select
        ms.championship_id,
        least(ms.player_a_id, ms.player_b_id) as pair_lo,
        greatest(ms.player_a_id, ms.player_b_id) as pair_hi,
        ms.player_a_id,
        ms.player_b_id,
        ms.winner_id,
        ms.player_a_given_raw,
        ms.player_a_family_raw,
        ms.player_b_given_raw,
        ms.player_b_family_raw,
        ms.table_name,
        case
            when
                ms.raw_date ~ (
                    '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])'
                    || '[Tt ]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?$'
                )
                and not (
                    substring(ms.raw_date from 6 for 2) in ('04', '06', '09', '11')
                    and substring(ms.raw_date from 9 for 2)::integer > 30
                )
                and not (
                    substring(ms.raw_date from 6 for 2) = '02'
                    and substring(ms.raw_date from 9 for 2)::integer > 29
                )
                and not (
                    substring(ms.raw_date from 6 for 2) = '02'
                    and substring(ms.raw_date from 9 for 2) = '29'
                    and not (
                        (
                            substring(ms.raw_date from 1 for 4)::integer % 4 = 0
                            and substring(ms.raw_date from 1 for 4)::integer % 100 <> 0
                        )
                        or substring(ms.raw_date from 1 for 4)::integer % 400 = 0
                    )
                )
                then ms.raw_date::timestamp
        end as mtg_ts_local,
        {{ jsonb_safe_iso_date(
            "jsonb_build_object('d', ms.raw_date)", 'd', allow_timestamp_prefix=true
        ) }} as mtg_date_local,
        coalesce(sa.games_count, 0::smallint) as games_count,
        sa.derived_score_a,
        sa.derived_score_b,
        coalesce(sa.has_malformed_game_score, false) as has_malformed_game_score,
        sa.sets_a_to_b,
        sa.sets_b_to_a,
        case
            when ms.player_a_id <= ms.player_b_id then sa.sets_a_to_b
            else sa.sets_b_to_a
        end as canonical_set_sig,
        case
            when ms.player_a_id <= ms.player_b_id then sa.derived_score_a
            else sa.derived_score_b
        end as canonical_score_a,
        case
            when ms.player_a_id <= ms.player_b_id then sa.derived_score_b
            else sa.derived_score_a
        end as canonical_score_b,
        ms.meetings_fetched_at
    from meeting_singles_deduped as ms
    left join mtg_set_agg as sa
        on ms.ms_row_id = sa.ms_row_id
),

mtg_games_deduped as (
    select distinct on (
        championship_id,
        pair_lo,
        pair_hi,
        coalesce(mtg_ts_local, timestamp '1900-01-01 00:00:00'),
        coalesce(canonical_set_sig, '')
    )
        row_number() over (
            order by
                championship_id asc,
                pair_lo asc,
                pair_hi asc,
                mtg_ts_local asc nulls last,
                canonical_set_sig asc nulls last
        ) as mtg_row_id,
        *
    from mtg_games_enriched
    order by
        championship_id asc,
        pair_lo asc,
        pair_hi asc,
        coalesce(mtg_ts_local, timestamp '1900-01-01 00:00:00') asc,
        coalesce(canonical_set_sig, '') asc,
        games_count desc,
        meetings_fetched_at desc
),

-- Explicit anti-join against stage=final KO matches so group->KO rematches
-- can NEVER leak into group stage as duplicate GROUP matches.
mtg_non_ko as (
    select mg.*
    from mtg_games_deduped as mg
    where
        not exists (
            select 1
            from {{ ref('stg_russia__fntr_final_games') }} as ko
            where
                not ko.is_team_rubber
                and ko.championship_id = mg.championship_id
                and ko.per_event_player_a_id is not null
                and ko.per_event_player_b_id is not null
                and least(ko.per_event_player_a_id, ko.per_event_player_b_id) = mg.pair_lo
                and greatest(ko.per_event_player_a_id, ko.per_event_player_b_id) = mg.pair_hi
                and (
                    (
                        mg.mtg_ts_local is not null
                        and ko.start_date_local is not null
                        and abs(extract(epoch from mg.mtg_ts_local - ko.start_date_local)) <= 3600
                    )
                    or (
                        mg.canonical_set_sig is not null
                        and ko.canonical_set_sig is not null
                        and mg.canonical_set_sig = ko.canonical_set_sig
                        and (
                            mg.mtg_date_local is null
                            or ko.match_date_local is null
                            or abs(mg.mtg_date_local - ko.match_date_local) <= 1
                        )
                    )
                    or (
                        ko.is_default_upstream
                        and mg.games_count = 0
                        and mg.mtg_date_local = ko.match_date_local
                    )
                )
        )
),

-- Match canonical schedule(group) games 1:1 against non-KO meetings games.
-- Score agreement is the top sort priority (rather than a hard filter) so a
-- rare mid-match retirement or upstream set typo still joins cleanly while
-- KO rematches stay strictly excluded by mtg_non_ko.
matched_candidates as (
    select
        gg.championship_id,
        gg.discipline_id,
        gg.group_game_id,
        mg.mtg_row_id,
        mg.player_a_id as mtg_player_a_id,
        mg.player_b_id as mtg_player_b_id,
        mg.winner_id as mtg_winner_id,
        mg.table_name as mtg_table_name,
        mg.mtg_ts_local,
        mg.mtg_date_local,
        mg.games_count,
        mg.has_malformed_game_score,
        case
            when mg.player_a_id = gg.per_event_player_a_id then mg.derived_score_a
            else mg.derived_score_b
        end as oriented_derived_a,
        case
            when mg.player_a_id = gg.per_event_player_a_id then mg.derived_score_b
            else mg.derived_score_a
        end as oriented_derived_b,
        case
            when mg.player_a_id = gg.per_event_player_a_id then mg.sets_a_to_b
            else mg.sets_b_to_a
        end as oriented_set_scores,
        mg.meetings_fetched_at,
        row_number() over (
            partition by gg.championship_id, gg.discipline_id, gg.group_game_id
            order by
                (
                    (
                        mg.player_a_id = gg.per_event_player_a_id
                        and mg.derived_score_a = gg.sched_score_a
                        and mg.derived_score_b = gg.sched_score_b
                    )
                    or (
                        mg.player_a_id = gg.per_event_player_b_id
                        and mg.derived_score_b = gg.sched_score_a
                        and mg.derived_score_a = gg.sched_score_b
                    )
                ) desc,
                (
                    gg.sched_date_local is not null
                    and mg.mtg_date_local = gg.sched_date_local
                ) desc,
                abs(
                    coalesce(mg.mtg_date_local, gg.sched_date_local)
                    - coalesce(gg.sched_date_local, mg.mtg_date_local)
                ) asc nulls last,
                (
                    gg.sched_table_name is not null
                    and mg.table_name = gg.sched_table_name
                ) desc,
                mg.mtg_ts_local asc nulls last,
                mg.mtg_row_id asc
        ) as gg_rn
    from canonical_group_games as gg
    inner join mtg_non_ko as mg
        on
            gg.championship_id = mg.championship_id
            and least(gg.per_event_player_a_id, gg.per_event_player_b_id) = mg.pair_lo
            and greatest(gg.per_event_player_a_id, gg.per_event_player_b_id) = mg.pair_hi
),

matched_unique as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by mtg_row_id
                order by championship_id asc, discipline_id asc, group_game_id asc
            ) as mtg_rn
        from matched_candidates
        where gg_rn = 1
    ) as sub
    where mtg_rn = 1
)

select
    'fntr-grp:'
    || gg.championship_id::text
    || ':'
    || gg.discipline_id::text
    || ':'
    || gg.group_game_id::text as rubber_id,
    'fntr-grp:'
    || gg.championship_id::text
    || ':'
    || gg.discipline_id::text
    || ':'
    || gg.group_game_id::text as tie_id,
    gg.championship_id,
    gg.discipline_id,
    gg.group_game_id,
    gg.group_order,
    gg.discipline_kind,
    gg.source_event_id,
    gg.season,
    gg.event_year,
    case gg.discipline_kind
        when 'mens_singles' then 'M'::text
        when 'womens_singles' then 'F'::text
    end as gender,
    case gg.discipline_kind
        when 'mens_singles' then 'men'::text
        when 'womens_singles' then 'women'::text
    end as gender_category,
    gg.per_event_player_a_id,
    gg.per_event_player_b_id,
    ida.global_player_id as home_player_1_id,
    gra.given_raw as home_player_1_given_raw,
    gra.family_raw as home_player_1_family_raw,
    idb.global_player_id as away_player_1_id,
    grb.given_raw as away_player_1_given_raw,
    grb.family_raw as away_player_1_family_raw,
    coalesce(mu.mtg_table_name, gg.sched_table_name) as table_name,
    (mu.mtg_row_id is not null) as has_meetings_match,
    (
        gg.is_walkover_sched
        or (
            mu.mtg_row_id is not null
            and coalesce(mu.games_count, 0) = 0
        )
    ) as is_default_upstream,
    case
        when
            gg.is_walkover_sched
            or (mu.mtg_row_id is not null and coalesce(mu.games_count, 0) = 0)
            then 'WO'::text
        else 'PLAYED'::text
    end as result_code_upstream,
    gg.sched_score_a as home_games_won,
    gg.sched_score_b as away_games_won,
    case
        when gg.is_walkover_sched then 0::smallint
        else coalesce(mu.games_count, 0::smallint)
    end as games_count,
    case
        when not gg.is_walkover_sched then mu.oriented_derived_a
    end as derived_home_games_won,
    case
        when not gg.is_walkover_sched then mu.oriented_derived_b
    end as derived_away_games_won,
    case
        when gg.is_walkover_sched then false
        else coalesce(mu.has_malformed_game_score, false)
    end as has_malformed_game_score,
    case
        when gg.is_walkover_sched then null::text
        else mu.oriented_set_scores
    end as results_game_scores_raw,
    case
        when gg.sched_score_a > gg.sched_score_b then 1::smallint
        when gg.sched_score_b > gg.sched_score_a then 2::smallint
        when
            coalesce(gg.sched_score_a_norm, '') = 'в'
            and coalesce(gg.sched_score_b_norm, '') <> 'в'
            then 1::smallint
        when
            coalesce(gg.sched_score_b_norm, '') = 'в'
            and coalesce(gg.sched_score_a_norm, '') <> 'в'
            then 2::smallint
        when
            coalesce(gg.sched_score_b_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
            and coalesce(gg.sched_score_a_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
            and (
                gg.sched_score_a is not null
                or coalesce(gg.sched_score_a_norm, '') <> ''
            )
            then 1::smallint
        when
            coalesce(gg.sched_score_a_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
            and coalesce(gg.sched_score_b_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
            and (
                gg.sched_score_b is not null
                or coalesce(gg.sched_score_b_norm, '') <> ''
            )
            then 2::smallint
        when mu.mtg_winner_id = gg.per_event_player_a_id then 1::smallint
        when mu.mtg_winner_id = gg.per_event_player_b_id then 2::smallint
    end as winner_side,
    case
        when
            coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date)
            < gg.event_start_date - interval '1 day'
            or coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date)
            > gg.event_end_date + interval '1 day'
            then least(
                greatest(
                    coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date),
                    gg.event_start_date
                ),
                gg.event_end_date
            )
        else coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date)
    end as match_date_local,
    case
        when
            coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date)
            < gg.event_start_date - interval '1 day'
            or coalesce(mu.mtg_date_local, gg.sched_date_local, gg.event_start_date)
            > gg.event_end_date + interval '1 day'
            then (
                least(
                    greatest(
                        coalesce(
                            mu.mtg_date_local,
                            gg.sched_date_local,
                            gg.event_start_date
                        ),
                        gg.event_start_date
                    ),
                    gg.event_end_date
                )::timestamp
                + coalesce(mu.mtg_ts_local::time, time '12:00:00')
            )
        else coalesce(
            mu.mtg_ts_local,
            (
                coalesce(
                    mu.mtg_date_local,
                    gg.sched_date_local,
                    gg.event_start_date
                )::timestamp
                + interval '12 hours'
            )
        )
    end as start_date_local,
    (
        (
            case
                when
                    coalesce(
                        mu.mtg_date_local,
                        gg.sched_date_local,
                        gg.event_start_date
                    ) < gg.event_start_date - interval '1 day'
                    or coalesce(
                        mu.mtg_date_local,
                        gg.sched_date_local,
                        gg.event_start_date
                    ) > gg.event_end_date + interval '1 day'
                    then (
                        least(
                            greatest(
                                coalesce(
                                    mu.mtg_date_local,
                                    gg.sched_date_local,
                                    gg.event_start_date
                                ),
                                gg.event_start_date
                            ),
                            gg.event_end_date
                        )::timestamp
                        + coalesce(mu.mtg_ts_local::time, time '12:00:00')
                    )
                else coalesce(
                    mu.mtg_ts_local,
                    (
                        coalesce(
                            mu.mtg_date_local,
                            gg.sched_date_local,
                            gg.event_start_date
                        )::timestamp
                        + interval '12 hours'
                    )
                )
            end at time zone 'UTC'
        ) - make_interval(hours => gg.utc_diff)
    ) as start_date_utc,
    greatest(
        gg.schedule_fetched_at,
        coalesce(mu.meetings_fetched_at, gg.schedule_fetched_at)
    ) as fetched_at
from canonical_group_games as gg
left join resolved_id_map as ida
    on
        gg.championship_id = ida.championship_id
        and gg.discipline_id = ida.discipline_id
        and gg.per_event_player_a_id = ida.per_event_id
left join resolved_id_map as idb
    on
        gg.championship_id = idb.championship_id
        and gg.discipline_id = idb.discipline_id
        and gg.per_event_player_b_id = idb.per_event_id
left join group_roster as gra
    on
        gg.championship_id = gra.championship_id
        and gg.discipline_id = gra.discipline_id
        and gg.per_event_player_a_id = gra.per_event_id
left join group_roster as grb
    on
        gg.championship_id = grb.championship_id
        and gg.discipline_id = grb.discipline_id
        and gg.per_event_player_b_id = grb.per_event_id
left join matched_unique as mu
    on
        gg.championship_id = mu.championship_id
        and gg.discipline_id = mu.discipline_id
        and gg.group_game_id = mu.group_game_id
