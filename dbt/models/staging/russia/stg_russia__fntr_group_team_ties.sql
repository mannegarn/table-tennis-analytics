{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged FNTR group-stage M/F team ties (1 canonical row per group team tie
-- from fntr_schedules_raw WHERE stage_type='group'), matched 1:1 against
-- meetings.team[].series[] from stg_russia__fntr_meetings_events while
-- explicitly anti-joining stage=final KO team ties so group->KO team rematches
-- are NEVER duplicated.
--
-- Fixed-width padded score strings ("3    ", "1    ") are btrim()-ed before
-- casting. Matched rubber arrays stay oriented to (team_a_id, team_b_id) via
-- is_mtg_swapped so downstream stg_russia__rubbers aligns p1 to team_a_id.
with team_names as (
    select distinct on (p.championship_id, p.discipline_id, team_id)
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        nullif(btrim(tm.value ->> 'name'), '') as team_name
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
    where
        dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(tm.value) = 'object'
        and {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
    order by
        p.championship_id asc,
        p.discipline_id asc,
        team_id asc,
        (nullif(btrim(tm.value ->> 'name'), '') is not null) desc
),

group_series_raw as (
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
        {{ jsonb_safe_int('row_t.value', 'id', sql_type='bigint', positive_only=true) }}
            as row_team_id,
        {{ jsonb_safe_int('ser.value', 'id', sql_type='bigint', positive_only=true) }}
            as group_serie_id,
        {{ jsonb_safe_int('ser.value', 'team_a', sql_type='bigint', positive_only=true) }}
            as team_a_id,
        {{ jsonb_safe_int('ser.value', 'team_b', sql_type='bigint', positive_only=true) }}
            as team_b_id,
        case
            when
                {{ jsonb_safe_int('row_t.value', 'id', sql_type='bigint', positive_only=true) }}
                = {{ jsonb_safe_int('ser.value', 'team_a', sql_type='bigint', positive_only=true) }}
                then {{ jsonb_safe_int('ser.value', 'first_points', sql_type='smallint') }}
            else {{ jsonb_safe_int('ser.value', 'second_points', sql_type='smallint') }}
        end as tie_score_a,
        case
            when
                {{ jsonb_safe_int('row_t.value', 'id', sql_type='bigint', positive_only=true) }}
                = {{ jsonb_safe_int('ser.value', 'team_a', sql_type='bigint', positive_only=true) }}
                then {{ jsonb_safe_int('ser.value', 'second_points', sql_type='smallint') }}
            else {{ jsonb_safe_int('ser.value', 'first_points', sql_type='smallint') }}
        end as tie_score_b,
        {{ jsonb_safe_iso_date('ser.value', 'date', allow_timestamp_prefix=true) }}
            as sched_date_local,
        case
            when jsonb_typeof(ser.value -> 'games') = 'array'
                then ser.value -> 'games'
            else '[]'::jsonb
        end as sched_games_json,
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
        ) as row_t (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(row_t.value) = 'object'
                    and jsonb_typeof(row_t.value -> 'series') = 'array'
                    then row_t.value -> 'series'
                else '[]'::jsonb
            end
        ) as ser (value)
    where
        sr.stage_type = 'group'
        and dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(ser.value) = 'object'
        and {{ jsonb_safe_int('ser.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('ser.value', 'team_a', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('ser.value', 'team_b', sql_type='bigint', positive_only=true) }}
        is not null
),

canonical_group_ties_base as (
    select distinct on (championship_id, discipline_id, group_serie_id)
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
        group_serie_id,
        team_a_id,
        team_b_id,
        tie_score_a,
        tie_score_b,
        sched_date_local,
        sched_games_json,
        schedule_fetched_at
    from group_series_raw
    where
        coalesce(tie_score_a, 0) > 0
        or coalesce(tie_score_b, 0) > 0
    order by
        championship_id asc,
        discipline_id asc,
        group_serie_id asc,
        (row_team_id = team_a_id) desc
),

-- Compute trimmed rubber score sequence per canonical group tie (e.g. '3-1,0-3,3-2,3-0').
sched_rubber_seqs as (
    select
        t.championship_id,
        t.discipline_id,
        t.group_serie_id,
        count(*) filter (
            where not (
                btrim(coalesce(g.value ->> 'points_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'points_b', '')) in ('', '0')
            )
        )::smallint as sched_played_rubbers,
        string_agg(
            btrim(coalesce(g.value ->> 'points_a', ''))
            || '-'
            || btrim(coalesce(g.value ->> 'points_b', '')),
            ','
            order by g.ord asc
        ) filter (
            where not (
                btrim(coalesce(g.value ->> 'points_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'points_b', '')) in ('', '0')
            )
        ) as sched_score_seq_a_to_b,
        string_agg(
            btrim(coalesce(g.value ->> 'points_b', ''))
            || '-'
            || btrim(coalesce(g.value ->> 'points_a', '')),
            ','
            order by g.ord asc
        ) filter (
            where not (
                btrim(coalesce(g.value ->> 'points_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'points_b', '')) in ('', '0')
            )
        ) as sched_score_seq_b_to_a
    from canonical_group_ties_base as t
    cross join
        lateral jsonb_array_elements(t.sched_games_json)
        with ordinality as g (value, ord)
    where jsonb_typeof(g.value) = 'object'
    group by
        t.championship_id,
        t.discipline_id,
        t.group_serie_id
),

-- Stage=final KO team tie signatures for explicit anti-join.
ko_team_ties as (
    select
        championship_id,
        discipline_id,
        serie_id,
        least(team_a_id, team_b_id) as pair_lo,
        greatest(team_a_id, team_b_id) as pair_hi,
        min(match_date_local) as ko_date_local,
        string_agg(
            case
                when team_a_id <= team_b_id
                    then
                        coalesce(home_games_won::text, '')
                        || '-'
                        || coalesce(away_games_won::text, '')
                else
                    coalesce(away_games_won::text, '')
                    || '-'
                    || coalesce(home_games_won::text, '')
            end,
            ','
            order by rubber_number asc
        ) as ko_canonical_score_seq
    from {{ ref('stg_russia__fntr_final_games') }}
    where
        is_team_rubber
        and serie_id is not null
        and team_a_id is not null
        and team_b_id is not null
    group by
        championship_id,
        discipline_id,
        serie_id,
        team_a_id,
        team_b_id
),

-- Unpack meetings.team[].series[] from matched flagship meetings.
mtg_team_series_raw as (
    select
        me.owner_player_id,
        me.championship_id,
        blk.ord::integer as blk_ord,
        ser.ord::integer as ser_ord,
        {{ jsonb_safe_int('ser.value', 'team_a_id', sql_type='bigint', positive_only=true) }}
            as team_a_id,
        {{ jsonb_safe_int('ser.value', 'team_b_id', sql_type='bigint', positive_only=true) }}
            as team_b_id,
        nullif(btrim(ser.value ->> 'team_a_name'), '') as team_a_name,
        nullif(btrim(ser.value ->> 'team_b_name'), '') as team_b_name,
        {{ jsonb_safe_int('ser.value', 'count_wins_a', sql_type='smallint') }} as cw_a,
        {{ jsonb_safe_int('ser.value', 'count_wins_b', sql_type='smallint') }} as cw_b,
        nullif(btrim(ser.value ->> 'table_name'), '') as table_name,
        nullif(btrim(ser.value ->> 'date'), '') as raw_date,
        case
            when jsonb_typeof(ser.value -> 'games') = 'array'
                then ser.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        me.fetched_at as meetings_fetched_at
    from {{ ref('stg_russia__fntr_meetings_events') }} as me
    cross join
        lateral jsonb_array_elements(me.team_json)
        with ordinality as blk (value, ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(blk.value) = 'object'
                    and jsonb_typeof(blk.value -> 'series') = 'array'
                    then blk.value -> 'series'
                else '[]'::jsonb
            end
        ) with ordinality as ser (value, ord)
    where
        jsonb_typeof(ser.value) = 'object'
        and {{ jsonb_safe_int('ser.value', 'team_a_id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('ser.value', 'team_b_id', sql_type='bigint', positive_only=true) }}
        is not null
),

mtg_series_seqs as (
    select
        ms.owner_player_id,
        ms.championship_id,
        ms.blk_ord,
        ms.ser_ord,
        count(*) filter (
            where not (
                btrim(coalesce(g.value ->> 'count_wins_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'count_wins_b', '')) in ('', '0')
                and (
                    jsonb_typeof(g.value -> 'sets') <> 'array'
                    or jsonb_array_length(g.value -> 'sets') = 0
                )
            )
        )::smallint as mtg_played_rubbers,
        string_agg(
            btrim(coalesce(g.value ->> 'count_wins_a', ''))
            || '-'
            || btrim(coalesce(g.value ->> 'count_wins_b', '')),
            ','
            order by g.ord asc
        ) filter (
            where not (
                btrim(coalesce(g.value ->> 'count_wins_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'count_wins_b', '')) in ('', '0')
                and (
                    jsonb_typeof(g.value -> 'sets') <> 'array'
                    or jsonb_array_length(g.value -> 'sets') = 0
                )
            )
        ) as mtg_score_seq_a_to_b,
        string_agg(
            btrim(coalesce(g.value ->> 'count_wins_b', ''))
            || '-'
            || btrim(coalesce(g.value ->> 'count_wins_a', '')),
            ','
            order by g.ord asc
        ) filter (
            where not (
                btrim(coalesce(g.value ->> 'count_wins_a', '')) in ('', '0')
                and btrim(coalesce(g.value ->> 'count_wins_b', '')) in ('', '0')
                and (
                    jsonb_typeof(g.value -> 'sets') <> 'array'
                    or jsonb_array_length(g.value -> 'sets') = 0
                )
            )
        ) as mtg_score_seq_b_to_a
    from mtg_team_series_raw as ms
    cross join
        lateral jsonb_array_elements(ms.games_json)
        with ordinality as g (value, ord)
    where jsonb_typeof(g.value) = 'object'
    group by
        ms.owner_player_id,
        ms.championship_id,
        ms.blk_ord,
        ms.ser_ord
),

mtg_series_enriched as (
    select
        ms.championship_id,
        least(ms.team_a_id, ms.team_b_id) as pair_lo,
        greatest(ms.team_a_id, ms.team_b_id) as pair_hi,
        ms.team_a_id,
        ms.team_b_id,
        ms.team_a_name,
        ms.team_b_name,
        ms.cw_a,
        ms.cw_b,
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
        coalesce(sq.mtg_played_rubbers, 0::smallint) as mtg_played_rubbers,
        sq.mtg_score_seq_a_to_b,
        sq.mtg_score_seq_b_to_a,
        case
            when ms.team_a_id <= ms.team_b_id then sq.mtg_score_seq_a_to_b
            else sq.mtg_score_seq_b_to_a
        end as canonical_score_seq,
        ms.games_json,
        ms.meetings_fetched_at
    from mtg_team_series_raw as ms
    left join mtg_series_seqs as sq
        on
            ms.owner_player_id = sq.owner_player_id
            and ms.championship_id = sq.championship_id
            and ms.blk_ord = sq.blk_ord
            and ms.ser_ord = sq.ser_ord
),

mtg_series_deduped as (
    select distinct on (
        championship_id,
        pair_lo,
        pair_hi,
        coalesce(mtg_date_local, date '1900-01-01'),
        coalesce(cw_a, -1),
        coalesce(cw_b, -1),
        coalesce(canonical_score_seq, '')
    )
        row_number() over (
            order by
                championship_id asc,
                pair_lo asc,
                pair_hi asc,
                mtg_date_local asc nulls last,
                canonical_score_seq asc nulls last
        ) as mtg_tie_row_id,
        *
    from mtg_series_enriched
    order by
        championship_id asc,
        pair_lo asc,
        pair_hi asc,
        coalesce(mtg_date_local, date '1900-01-01') asc,
        coalesce(cw_a, -1) asc,
        coalesce(cw_b, -1) asc,
        coalesce(canonical_score_seq, '') asc,
        mtg_played_rubbers desc,
        meetings_fetched_at desc
),

-- Explicitly anti-join stage=final KO team ties so group->KO team rematches
-- are never duplicated into group stage.
mtg_team_non_ko as (
    select ms.*
    from mtg_series_deduped as ms
    where
        not exists (
            select 1
            from ko_team_ties as ko
            where
                ko.championship_id = ms.championship_id
                and ko.pair_lo = ms.pair_lo
                and ko.pair_hi = ms.pair_hi
                and (
                    (
                        ms.canonical_score_seq is not null
                        and ko.ko_canonical_score_seq is not null
                        and ms.canonical_score_seq = ko.ko_canonical_score_seq
                        and (
                            ms.mtg_date_local is null
                            or ko.ko_date_local is null
                            or ms.mtg_date_local = ko.ko_date_local
                        )
                    )
                    or (
                        ms.mtg_date_local is not null
                        and ko.ko_date_local is not null
                        and ms.mtg_date_local = ko.ko_date_local
                        and coalesce(ms.canonical_score_seq, '')
                        = coalesce(ko.ko_canonical_score_seq, '')
                    )
                )
        )
),

matched_candidates as (
    select
        t.championship_id,
        t.discipline_id,
        t.group_serie_id,
        ms.mtg_tie_row_id,
        (ms.team_a_id <> t.team_a_id) as is_mtg_swapped,
        ms.team_a_name as mtg_team_a_name,
        ms.team_b_name as mtg_team_b_name,
        ms.table_name as mtg_table_name,
        ms.mtg_ts_local,
        ms.mtg_date_local,
        ms.mtg_played_rubbers,
        ms.games_json,
        ms.meetings_fetched_at,
        row_number() over (
            partition by t.championship_id, t.discipline_id, t.group_serie_id
            order by
                (
                    sq.sched_score_seq_a_to_b is not null
                    and (
                        (
                            ms.team_a_id = t.team_a_id
                            and ms.mtg_score_seq_a_to_b = sq.sched_score_seq_a_to_b
                        )
                        or (
                            ms.team_a_id = t.team_b_id
                            and ms.mtg_score_seq_b_to_a = sq.sched_score_seq_a_to_b
                        )
                    )
                ) desc,
                (
                    t.sched_date_local is not null
                    and ms.mtg_date_local = t.sched_date_local
                ) desc,
                abs(
                    coalesce(ms.mtg_date_local, t.sched_date_local)
                    - coalesce(t.sched_date_local, ms.mtg_date_local)
                ) asc nulls last,
                ms.mtg_played_rubbers desc,
                ms.mtg_tie_row_id asc
        ) as tie_rn
    from canonical_group_ties_base as t
    left join sched_rubber_seqs as sq
        on
            t.championship_id = sq.championship_id
            and t.discipline_id = sq.discipline_id
            and t.group_serie_id = sq.group_serie_id
    inner join mtg_team_non_ko as ms
        on
            t.championship_id = ms.championship_id
            and least(t.team_a_id, t.team_b_id) = ms.pair_lo
            and greatest(t.team_a_id, t.team_b_id) = ms.pair_hi
            and (
                (
                    t.team_a_id = ms.team_a_id
                    and coalesce(t.tie_score_a, -1) = coalesce(ms.cw_a, -1)
                    and coalesce(t.tie_score_b, -1) = coalesce(ms.cw_b, -1)
                )
                or (
                    t.team_b_id = ms.team_a_id
                    and coalesce(t.tie_score_a, -1) = coalesce(ms.cw_b, -1)
                    and coalesce(t.tie_score_b, -1) = coalesce(ms.cw_a, -1)
                )
            )
),

matched_unique as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by mtg_tie_row_id
                order by championship_id asc, discipline_id asc, group_serie_id asc
            ) as mtg_rn
        from matched_candidates
        where tie_rn = 1
    ) as sub
    where mtg_rn = 1
)

select
    'fntr-grp-tie:'
    || t.championship_id::text
    || ':'
    || t.discipline_id::text
    || ':'
    || t.group_serie_id::text as tie_id,
    t.championship_id,
    t.discipline_id,
    t.group_serie_id,
    t.group_order,
    t.discipline_kind,
    t.source_event_id,
    t.season,
    t.event_year,
    t.utc_diff,
    case t.discipline_kind
        when 'mens_team' then 'men'::text
        when 'womens_team' then 'women'::text
    end as gender_category,
    t.team_a_id,
    t.team_b_id,
    coalesce(
        tna.team_name,
        case when mu.is_mtg_swapped then mu.mtg_team_b_name else mu.mtg_team_a_name end
    ) as home_team_name,
    coalesce(
        tnb.team_name,
        case when mu.is_mtg_swapped then mu.mtg_team_a_name else mu.mtg_team_b_name end
    ) as away_team_name,
    t.tie_score_a as home_score,
    t.tie_score_b as away_score,
    coalesce(sq.sched_played_rubbers, 0::smallint) as sched_played_rubbers,
    (mu.mtg_tie_row_id is not null) as has_meetings_match,
    coalesce(mu.is_mtg_swapped, false) as is_mtg_swapped,
    mu.mtg_table_name as table_name,
    coalesce(mu.games_json, '[]'::jsonb) as matched_games_json,
    case
        when
            coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date)
            < t.event_start_date - interval '1 day'
            or coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date)
            > t.event_end_date + interval '1 day'
            then least(
                greatest(
                    coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date),
                    t.event_start_date
                ),
                t.event_end_date
            )
        else coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date)
    end as match_date_local,
    case
        when
            coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date)
            < t.event_start_date - interval '1 day'
            or coalesce(mu.mtg_date_local, t.sched_date_local, t.event_start_date)
            > t.event_end_date + interval '1 day'
            then (
                least(
                    greatest(
                        coalesce(
                            mu.mtg_date_local,
                            t.sched_date_local,
                            t.event_start_date
                        ),
                        t.event_start_date
                    ),
                    t.event_end_date
                )::timestamp
                + coalesce(mu.mtg_ts_local::time, time '12:00:00')
            )
        else coalesce(
            mu.mtg_ts_local,
            (
                coalesce(
                    mu.mtg_date_local,
                    t.sched_date_local,
                    t.event_start_date
                )::timestamp
                + interval '12 hours'
            )
        )
    end as start_date_local,
    greatest(
        t.schedule_fetched_at,
        coalesce(mu.meetings_fetched_at, t.schedule_fetched_at)
    ) as fetched_at
from canonical_group_ties_base as t
left join sched_rubber_seqs as sq
    on
        t.championship_id = sq.championship_id
        and t.discipline_id = sq.discipline_id
        and t.group_serie_id = sq.group_serie_id
left join team_names as tna
    on
        t.championship_id = tna.championship_id
        and t.discipline_id = tna.discipline_id
        and t.team_a_id = tna.team_id
left join team_names as tnb
    on
        t.championship_id = tnb.championship_id
        and t.discipline_id = tnb.discipline_id
        and t.team_b_id = tnb.team_id
left join matched_unique as mu
    on
        t.championship_id = mu.championship_id
        and t.discipline_id = mu.discipline_id
        and t.group_serie_id = mu.group_serie_id
