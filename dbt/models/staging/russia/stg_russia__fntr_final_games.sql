{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged FNTR stage=final knockout singles matches and M/F team rubbers.
-- Reads strictly from fntr_schedules_raw (stage_type='final') joined to
-- fntr_game_pages_raw, fntr_discipline_targets (active M/F singles & team),
-- fntr_event_targets (active), and fntr_participants_raw (for team rosters and
-- player-to-team side alignment).
--
-- Key invariants:
--   1. table.sections[].rounds[] is guarded with jsonb_typeof(rnd) = 'object'
--      because section 2 (bronze) pads non-applicable rounds with empty [].
--   2. Consolation / placement brackets (place_from > 1, "Утешительный", or
--      section_ord >= 3) NEVER map to F/SF/QF/BRONZE.
--   3. v2/game-page score.sets[] is NEVER filtered on finished=true; trailing
--      0-0 padding sets are stripped cleanly without hiding malformed nulls.
--   4. Exposes per_event_player_a_id / per_event_player_b_id and canonical
--      set signatures so stg_russia__fntr_group_singles can reuse Tier-1 ID
--      bindings and anti-join KO rematches without re-scanning raw tables.
with team_rosters as (
    select
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        nullif(btrim(tm.value ->> 'name'), '') as team_name,
        {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}::text
            as global_player_id
    from {{ source('russia', 'fntr_participants_raw') }} as p
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            p.championship_id = dt.championship_id
            and p.discipline_id = dt.discipline_id
    inner join {{ source('russia', 'fntr_event_targets') }} as et
        on dt.championship_id = et.championship_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.payload) = 'array' then p.payload
                else '[]'::jsonb
            end
        ) as tm (value)
    left join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(tm.value) = 'object'
                    and jsonb_typeof(tm.value -> 'competitors') = 'array'
                    then tm.value -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
        on true
    where
        et.is_active
        and dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(tm.value) = 'object'
),

team_names as (
    select distinct on (championship_id, discipline_id, team_id)
        championship_id,
        discipline_id,
        team_id,
        team_name
    from team_rosters
    where team_id is not null
    order by
        championship_id asc,
        discipline_id asc,
        team_id asc,
        (team_name is not null) desc
),

final_stage_objs as (
    select
        sr.championship_id,
        sr.discipline_id,
        sr.stage_id,
        dt.discipline_kind,
        dt.discipline_name,
        ev.source_event_id,
        ev.season,
        ev.event_year,
        ev.start_date as event_start_date,
        ev.end_date as event_end_date,
        ev.utc_diff,
        nullif(btrim(st.value ->> 'name'), '') as stage_label,
        {{ jsonb_safe_int('st.value', 'place_from', sql_type='integer') }} as place_from,
        {{ jsonb_safe_int('st.value', 'place_to', sql_type='integer') }} as place_to,
        st.value -> 'table' -> 'sections' as sections_json,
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
    where
        sr.stage_type = 'final'
        and dt.is_active
        and dt.discipline_kind in (
            'mens_singles',
            'womens_singles',
            'mens_team',
            'womens_team'
        )
        and jsonb_typeof(st.value) = 'object'
        and jsonb_typeof(st.value -> 'table') = 'object'
        and jsonb_typeof(st.value -> 'table' -> 'sections') = 'array'
),

final_rounds as (
    select
        fs.championship_id,
        fs.discipline_id,
        fs.stage_id,
        fs.discipline_kind,
        fs.discipline_name,
        fs.source_event_id,
        fs.season,
        fs.event_year,
        fs.event_start_date,
        fs.event_end_date,
        fs.utc_diff,
        fs.stage_label,
        fs.place_from,
        fs.place_to,
        sec.ord::integer as section_ord,
        rnd.ord::integer as raw_round_ord,
        row_number() over (
            partition by fs.championship_id, fs.discipline_id, fs.stage_id, sec.ord
            order by rnd.ord asc
        )::integer as valid_round_seq,
        count(*) over (
            partition by fs.championship_id, fs.discipline_id, fs.stage_id, sec.ord
        )::integer as total_valid_rounds,
        rnd.value as round_obj,
        fs.schedule_fetched_at
    from final_stage_objs as fs
    cross join
        lateral jsonb_array_elements(fs.sections_json)
        with ordinality as sec (value, ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(sec.value) = 'object'
                    and jsonb_typeof(sec.value -> 'rounds') = 'array'
                    then sec.value -> 'rounds'
                else '[]'::jsonb
            end
        ) with ordinality as rnd (value, ord)
    where
        jsonb_typeof(sec.value) = 'object'
        and jsonb_typeof(rnd.value) = 'object'
),

singles_sched as (
    select
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.source_event_id,
        fr.season,
        fr.event_year,
        fr.event_start_date,
        fr.event_end_date,
        fr.utc_diff,
        fr.stage_label,
        fr.place_from,
        fr.place_to,
        fr.section_ord,
        fr.total_valid_rounds,
        (fr.total_valid_rounds - fr.valid_round_seq)::integer as rounds_from_end,
        false as is_team_rubber,
        null::bigint as serie_id,
        1::smallint as rubber_number,
        null::bigint as team_a_id,
        null::bigint as team_b_id,
        {{ jsonb_safe_int('g.value', 'id', sql_type='integer', positive_only=true) }}
            as game_id,
        {{ jsonb_safe_int('g.value', 'player_a_id', sql_type='bigint', positive_only=true) }}
            as per_event_player_a_id,
        {{ jsonb_safe_int('g.value', 'player_b_id', sql_type='bigint', positive_only=true) }}
            as per_event_player_b_id,
        {{ jsonb_safe_int('g.value', 'score_a', sql_type='smallint') }} as sched_score_a,
        {{ jsonb_safe_int('g.value', 'score_b', sql_type='smallint') }} as sched_score_b,
        nullif(btrim(g.value ->> 'score_a'), '') as sched_score_a_raw,
        nullif(btrim(g.value ->> 'score_b'), '') as sched_score_b_raw,
        {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}
            as sched_winner_id,
        fr.schedule_fetched_at
    from final_rounds as fr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(fr.round_obj -> 'games') = 'array'
                    then fr.round_obj -> 'games'
                else '[]'::jsonb
            end
        ) as g (value)
    where
        fr.discipline_kind in ('mens_singles', 'womens_singles')
        and jsonb_typeof(g.value) = 'object'
        and not {{ jsonb_safe_bool('g.value', 'tour_skipped', 'false') }}
        and {{ jsonb_safe_int('g.value', 'id', sql_type='integer', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'player_a_id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'player_b_id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('g.value', 'winner_id', sql_type='bigint', positive_only=true) }}
        is not null
),

team_sched as (
    select
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.source_event_id,
        fr.season,
        fr.event_year,
        fr.event_start_date,
        fr.event_end_date,
        fr.utc_diff,
        fr.stage_label,
        fr.place_from,
        fr.place_to,
        fr.section_ord,
        fr.total_valid_rounds,
        (fr.total_valid_rounds - fr.valid_round_seq)::integer as rounds_from_end,
        true as is_team_rubber,
        {{ jsonb_safe_int('s.value', 'id', sql_type='bigint', positive_only=true) }}
            as serie_id,
        g.ord::smallint as rubber_number,
        {{ jsonb_safe_int('s.value', 'team_a_id', sql_type='bigint', positive_only=true) }}
            as team_a_id,
        {{ jsonb_safe_int('s.value', 'team_b_id', sql_type='bigint', positive_only=true) }}
            as team_b_id,
        {{ jsonb_safe_int('g.value', 'id', sql_type='integer', positive_only=true) }}
            as game_id,
        null::bigint as per_event_player_a_id,
        null::bigint as per_event_player_b_id,
        {{ jsonb_safe_int('g.value', 'score_a', sql_type='smallint') }} as sched_score_a,
        {{ jsonb_safe_int('g.value', 'score_b', sql_type='smallint') }} as sched_score_b,
        nullif(btrim(g.value ->> 'score_a'), '') as sched_score_a_raw,
        nullif(btrim(g.value ->> 'score_b'), '') as sched_score_b_raw,
        null::bigint as sched_winner_id,
        fr.schedule_fetched_at
    from final_rounds as fr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(fr.round_obj -> 'series') = 'array'
                    then fr.round_obj -> 'series'
                else '[]'::jsonb
            end
        ) as s (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(s.value) = 'object'
                    and jsonb_typeof(s.value -> 'games') = 'array'
                    then s.value -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, ord)
    where
        fr.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(s.value) = 'object'
        and not {{ jsonb_safe_bool('s.value', 'tour_skipped', 'false') }}
        and coalesce(
            {{ normalize_cyrillic_match_key("s.value ->> 'score_a'") }},
            ''
        ) not in ('в', 'п', 'wo', 'н/я', 'т.п.')
        and coalesce(
            {{ normalize_cyrillic_match_key("s.value ->> 'score_b'") }},
            ''
        ) not in ('в', 'п', 'wo', 'н/я', 'т.п.')
        and jsonb_typeof(g.value) = 'object'
        and {{ jsonb_safe_int('g.value', 'id', sql_type='integer', positive_only=true) }}
        is not null
        and not (
            btrim(coalesce(g.value ->> 'score_a', '')) in ('', '0')
            and btrim(coalesce(g.value ->> 'score_b', '')) in ('', '0')
        )
),

all_sched_ranked as (
    select
        u.*,
        row_number() over (
            partition by u.game_id
            order by u.section_ord asc, u.rounds_from_end asc
        ) as rn
    from (
        select * from singles_sched
        union all
        select * from team_sched
    ) as u
),

all_sched as (
    select *
    from all_sched_ranked
    where rn = 1
),

gp_joined as materialized (
    select
        s.*,
        gp.fetched_at as gp_fetched_at,
        nullif(btrim(gp.payload -> 'meta' ->> 'stage_name'), '') as meta_stage_name,
        nullif(btrim(gp.payload -> 'meta' ->> 'table_name'), '') as table_name,
        nullif(btrim(gp.payload -> 'meta' ->> 'date_time'), '') as raw_date_time,
        lower(coalesce(nullif(btrim(gp.payload -> 'meta' ->> 'online_status'), ''), ''))
            as online_status,
        coalesce({{ jsonb_safe_bool("gp.payload -> 'meta'", 'is_live', 'false') }}, false)
            as is_live,
        case
            when jsonb_typeof(gp.payload -> 'players' -> 'side_a') = 'array'
                then jsonb_array_length(gp.payload -> 'players' -> 'side_a')
            else 0
        end as side_a_len,
        case
            when jsonb_typeof(gp.payload -> 'players' -> 'side_b') = 'array'
                then jsonb_array_length(gp.payload -> 'players' -> 'side_b')
            else 0
        end as side_b_len,
        {{ jsonb_safe_int(
            "gp.payload -> 'players' -> 'side_a' -> 0",
            'id',
            sql_type='bigint',
            positive_only=true
        ) }}::text
            as raw_side_a_player_1_id,
        nullif(btrim(gp.payload -> 'players' -> 'side_a' -> 0 ->> 'name'), '')
            as raw_side_a_given,
        nullif(btrim(gp.payload -> 'players' -> 'side_a' -> 0 ->> 'surname'), '')
            as raw_side_a_family,
        {{ jsonb_safe_int(
            "gp.payload -> 'players' -> 'side_b' -> 0",
            'id',
            sql_type='bigint',
            positive_only=true
        ) }}::text
            as raw_side_b_player_1_id,
        nullif(btrim(gp.payload -> 'players' -> 'side_b' -> 0 ->> 'name'), '')
            as raw_side_b_given,
        nullif(btrim(gp.payload -> 'players' -> 'side_b' -> 0 ->> 'surname'), '')
            as raw_side_b_family,
        {{ jsonb_safe_int("gp.payload -> 'score'", 'score_a', sql_type='smallint') }}
            as gp_score_a,
        {{ jsonb_safe_int("gp.payload -> 'score'", 'score_b', sql_type='smallint') }}
            as gp_score_b,
        nullif(btrim(gp.payload -> 'score' ->> 'score_a'), '') as gp_score_a_raw,
        nullif(btrim(gp.payload -> 'score' ->> 'score_b'), '') as gp_score_b_raw,
        coalesce(
            tn_a.team_name,
            nullif(btrim(gp.payload -> 'serie_context' -> 'side_a' ->> 'team_name'), '')
        ) as team_a_name,
        coalesce(
            tn_b.team_name,
            nullif(btrim(gp.payload -> 'serie_context' -> 'side_b' ->> 'team_name'), '')
        ) as team_b_name
    from all_sched as s
    inner join {{ source('russia', 'fntr_game_pages_raw') }} as gp
        on
            s.game_id = gp.game_id
            and s.championship_id = gp.championship_id
            and s.discipline_id = gp.discipline_id
            and s.stage_id = gp.stage_id
    left join team_names as tn_a
        on
            s.is_team_rubber
            and s.championship_id = tn_a.championship_id
            and s.discipline_id = tn_a.discipline_id
            and s.team_a_id = tn_a.team_id
    left join team_names as tn_b
        on
            s.is_team_rubber
            and s.championship_id = tn_b.championship_id
            and s.discipline_id = tn_b.discipline_id
            and s.team_b_id = tn_b.team_id
),

team_roster_pairs as (
    select distinct
        championship_id,
        discipline_id,
        team_id,
        global_player_id
    from team_rosters
    where global_player_id is not null
),

-- Check team-rubber side alignment against fntr_participants_raw team rosters
-- so home_player_1_id always aligns with team_a_id (side 1 of the tie).
gp_aligned as materialized (
    select
        g.*,
        (
            g.is_team_rubber
            and g.team_a_id is not null
            and g.team_b_id is not null
            and g.raw_side_a_player_1_id is not null
            and g.raw_side_b_player_1_id is not null
            and ra.global_player_id is not null
            and rb.global_player_id is not null
            and rsame.global_player_id is null
        ) as is_side_swapped,
        case
            when
                g.raw_date_time ~ (
                    '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])'
                    || '[Tt ]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?$'
                )
                and not (
                    substring(g.raw_date_time from 6 for 2) in ('04', '06', '09', '11')
                    and substring(g.raw_date_time from 9 for 2)::integer > 30
                )
                and not (
                    substring(g.raw_date_time from 6 for 2) = '02'
                    and substring(g.raw_date_time from 9 for 2)::integer > 29
                )
                and not (
                    substring(g.raw_date_time from 6 for 2) = '02'
                    and substring(g.raw_date_time from 9 for 2) = '29'
                    and not (
                        (
                            substring(g.raw_date_time from 1 for 4)::integer % 4 = 0
                            and substring(g.raw_date_time from 1 for 4)::integer % 100 <> 0
                        )
                        or substring(g.raw_date_time from 1 for 4)::integer % 400 = 0
                    )
                )
                then g.raw_date_time::timestamp
        end as parsed_ts_local
    from gp_joined as g
    left join team_roster_pairs as ra
        on
            g.is_team_rubber
            and g.championship_id = ra.championship_id
            and g.discipline_id = ra.discipline_id
            and g.team_b_id = ra.team_id
            and g.raw_side_a_player_1_id = ra.global_player_id
    left join team_roster_pairs as rb
        on
            g.is_team_rubber
            and g.championship_id = rb.championship_id
            and g.discipline_id = rb.discipline_id
            and g.team_a_id = rb.team_id
            and g.raw_side_b_player_1_id = rb.global_player_id
    left join team_roster_pairs as rsame
        on
            g.is_team_rubber
            and g.championship_id = rsame.championship_id
            and g.discipline_id = rsame.discipline_id
            and g.team_a_id = rsame.team_id
            and g.raw_side_a_player_1_id = rsame.global_player_id
),

-- Unpack score.sets[] directly from fntr_game_pages_raw (so Postgres uses
-- base-table stats instead of self-joining gp_aligned) without filtering on
-- finished=true; strip only trailing 0-0 padding sets and flag null points.
raw_sets as (
    select
        gp.game_id,
        coalesce(
            {{ jsonb_safe_int('st.value', 'number', sql_type='smallint', positive_only=true) }},
            st.ord::smallint
        ) as set_ord,
        {{ jsonb_safe_int('st.value', 'score_a', sql_type='smallint') }} as raw_pa,
        {{ jsonb_safe_int('st.value', 'score_b', sql_type='smallint') }} as raw_pb
    from {{ source('russia', 'fntr_game_pages_raw') }} as gp
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(gp.payload -> 'score' -> 'sets') = 'array'
                    then gp.payload -> 'score' -> 'sets'
                else '[]'::jsonb
            end
        ) with ordinality as st (value, ord)
    where jsonb_typeof(st.value) = 'object'
),

sets_with_bounds as (
    select
        game_id,
        set_ord,
        raw_pa,
        raw_pb,
        max(set_ord) filter (
            where raw_pa is null or raw_pb is null or raw_pa > 0 or raw_pb > 0
        ) over (partition by game_id) as last_non_pad_ord
    from raw_sets
),

sets_trimmed as (
    select
        game_id,
        set_ord,
        raw_pa,
        raw_pb
    from sets_with_bounds
    where
        last_non_pad_ord is not null
        and set_ord <= last_non_pad_ord
),

set_agg as (
    select
        game_id,
        count(*) filter (where raw_pa is not null and raw_pb is not null)::smallint
            as games_count,
        count(*) filter (
            where raw_pa is not null and raw_pb is not null and raw_pa > raw_pb
        )::smallint as derived_a_games_won,
        count(*) filter (
            where raw_pa is not null and raw_pb is not null and raw_pb > raw_pa
        )::smallint as derived_b_games_won,
        bool_or(raw_pa is null or raw_pb is null) as has_malformed_game_score,
        string_agg(
            raw_pa::text || '-' || raw_pb::text,
            ','
            order by set_ord asc
        ) filter (where raw_pa is not null and raw_pb is not null)
            as a_to_b_game_scores_raw,
        string_agg(
            raw_pb::text || '-' || raw_pa::text,
            ','
            order by set_ord asc
        ) filter (where raw_pa is not null and raw_pb is not null)
            as b_to_a_game_scores_raw
    from sets_trimmed
    group by game_id
),

classified as (
    select
        g.game_id,
        g.championship_id,
        g.discipline_id,
        g.stage_id,
        g.discipline_kind,
        g.source_event_id,
        g.season,
        g.event_year,
        g.event_start_date,
        g.event_end_date,
        g.utc_diff,
        g.is_team_rubber,
        g.serie_id,
        g.rubber_number,
        g.team_a_id,
        g.team_b_id,
        g.team_a_name,
        g.team_b_name,
        g.per_event_player_a_id,
        g.per_event_player_b_id,
        g.sched_winner_id,
        g.stage_label,
        g.meta_stage_name,
        g.table_name,
        g.place_from,
        g.place_to,
        g.section_ord,
        g.total_valid_rounds,
        g.rounds_from_end,
        g.is_live,
        case
            when g.side_a_len = 1 and g.side_b_len = 1 then 'singles'::text
            when g.side_a_len = 2 or g.side_b_len = 2 then 'doubles'::text
        end as discipline,
        case
            when g.discipline_kind in ('mens_singles', 'mens_team') then 'M'::text
            when g.discipline_kind in ('womens_singles', 'womens_team') then 'F'::text
        end as gender,
        case
            when g.discipline_kind in ('mens_singles', 'mens_team') then 'men'::text
            when g.discipline_kind in ('womens_singles', 'womens_team') then 'women'::text
        end as gender_category,
        case
            when g.is_side_swapped then g.raw_side_b_player_1_id
            else g.raw_side_a_player_1_id
        end as home_player_1_id,
        case
            when g.is_side_swapped then g.raw_side_b_given
            else g.raw_side_a_given
        end as home_player_1_given_raw,
        case
            when g.is_side_swapped then g.raw_side_b_family
            else g.raw_side_a_family
        end as home_player_1_family_raw,
        case
            when g.is_side_swapped then g.raw_side_a_player_1_id
            else g.raw_side_b_player_1_id
        end as away_player_1_id,
        case
            when g.is_side_swapped then g.raw_side_a_given
            else g.raw_side_b_given
        end as away_player_1_given_raw,
        case
            when g.is_side_swapped then g.raw_side_a_family
            else g.raw_side_b_family
        end as away_player_1_family_raw,
        case
            when g.is_side_swapped then coalesce(g.gp_score_b, g.sched_score_b)
            else coalesce(g.gp_score_a, g.sched_score_a)
        end as home_games_won,
        case
            when g.is_side_swapped then coalesce(g.gp_score_a, g.sched_score_a)
            else coalesce(g.gp_score_b, g.sched_score_b)
        end as away_games_won,
        coalesce(sa.games_count, 0::smallint) as games_count,
        case
            when g.is_side_swapped then sa.derived_b_games_won
            else sa.derived_a_games_won
        end as derived_home_games_won,
        case
            when g.is_side_swapped then sa.derived_a_games_won
            else sa.derived_b_games_won
        end as derived_away_games_won,
        coalesce(sa.has_malformed_game_score, false) as has_malformed_game_score,
        case
            when g.is_side_swapped then sa.b_to_a_game_scores_raw
            else sa.a_to_b_game_scores_raw
        end as results_game_scores_raw,
        case
            when g.is_side_swapped then sa.a_to_b_game_scores_raw
            else sa.b_to_a_game_scores_raw
        end as swapped_game_scores_raw,
        case
            when g.is_side_swapped
                then
                    {{ normalize_cyrillic_match_key(
                        'coalesce(g.gp_score_b_raw, g.sched_score_b_raw)'
                    ) }}
            else
                {{ normalize_cyrillic_match_key(
                    'coalesce(g.gp_score_a_raw, g.sched_score_a_raw)'
                ) }}
        end as home_score_raw_norm,
        case
            when g.is_side_swapped
                then
                    {{ normalize_cyrillic_match_key(
                        'coalesce(g.gp_score_a_raw, g.sched_score_a_raw)'
                    ) }}
            else
                {{ normalize_cyrillic_match_key(
                    'coalesce(g.gp_score_b_raw, g.sched_score_b_raw)'
                ) }}
        end as away_score_raw_norm,
        (
            coalesce(sa.games_count, 0) = 0
            or coalesce(
                {{ normalize_cyrillic_match_key(
                    'coalesce(g.gp_score_a_raw, g.sched_score_a_raw)'
                ) }},
                ''
            ) in ('wo', 'н/я', 'т.п.', 'п', 'в')
            or coalesce(
                {{ normalize_cyrillic_match_key(
                    'coalesce(g.gp_score_b_raw, g.sched_score_b_raw)'
                ) }},
                ''
            ) in ('wo', 'н/я', 'т.п.', 'п', 'в')
        ) as is_default_upstream,
        coalesce(
            {{ normalize_cyrillic_match_key('g.stage_label') }},
            ''
        ) as stage_label_norm,
        coalesce(
            {{ normalize_cyrillic_match_key('g.meta_stage_name') }},
            ''
        ) as meta_stage_norm,
        case
            when
                g.parsed_ts_local is not null
                and g.event_start_date is not null
                and g.event_end_date is not null
                and (
                    g.parsed_ts_local::date < g.event_start_date - interval '1 day'
                    or g.parsed_ts_local::date > g.event_end_date + interval '1 day'
                )
                then (
                    least(
                        greatest(g.parsed_ts_local::date, g.event_start_date),
                        g.event_end_date
                    )::timestamp
                    + g.parsed_ts_local::time
                )
            else g.parsed_ts_local
        end as parsed_ts_local,
        case
            when
                g.parsed_ts_local is not null
                and g.event_start_date is not null
                and g.event_end_date is not null
                and (
                    g.parsed_ts_local::date < g.event_start_date - interval '1 day'
                    or g.parsed_ts_local::date > g.event_end_date + interval '1 day'
                )
                then least(
                    greatest(g.parsed_ts_local::date, g.event_start_date),
                    g.event_end_date
                )
            else coalesce(g.parsed_ts_local::date, g.event_end_date, g.event_start_date)
        end as match_date_local,
        greatest(g.gp_fetched_at, g.schedule_fetched_at) as fetched_at
    from gp_aligned as g
    left join set_agg as sa
        on g.game_id = sa.game_id
),

with_rounds as (
    select
        c.*,
        case
            when
                coalesce(c.place_from, 1) > 1
                or c.stage_label_norm like '%утешительн%'
                or c.meta_stage_norm like '%утешительн%'
                then
                    case
                        when
                            c.stage_label_norm like '%утешительн%'
                            or c.meta_stage_norm like '%утешительн%'
                            then 'CONSOLATION'::text
                        else 'PLACEMENT'::text
                    end
            when c.meta_stage_norm ~ '[0-9]+\s*-\s*[0-9]+\s*мест'
                then 'PLACEMENT'::text
            when c.meta_stage_norm ~ 'за\s*([5-9]|[1-9][0-9])'
                then 'PLACEMENT'::text
            when c.meta_stage_norm ~ 'за\s*3([^0-9]|$)'
                then 'BRONZE'::text
            when c.meta_stage_norm ~ 'за\s*1([^0-9]|$)'
                then 'F'::text
            when c.section_ord >= 3 then 'PLACEMENT'::text
            when c.section_ord = 2
                then
                    case
                        when c.total_valid_rounds = 1 then 'BRONZE'::text
                        else 'PLACEMENT'::text
                    end
            when c.meta_stage_norm ~ '(^|[^0-9])1/64([^0-9]|$)' then 'R128'::text
            when c.meta_stage_norm ~ '(^|[^0-9])1/32([^0-9]|$)' then 'R64'::text
            when c.meta_stage_norm ~ '(^|[^0-9])1/16([^0-9]|$)' then 'R32'::text
            when c.meta_stage_norm ~ '(^|[^0-9])1/8([^0-9]|$)' then 'R16'::text
            when
                c.meta_stage_norm ~ '(^|[^0-9])1/4([^0-9]|$)'
                or c.meta_stage_norm like '%четвертьфинал%'
                then 'QF'::text
            when
                c.meta_stage_norm ~ '(^|[^0-9])1/2([^0-9]|$)'
                or c.meta_stage_norm like '%полуфинал%'
                then 'SF'::text
            when c.rounds_from_end = 0 then 'F'::text
            when c.rounds_from_end = 1 then 'SF'::text
            when c.rounds_from_end = 2 then 'QF'::text
            when c.rounds_from_end = 3 then 'R16'::text
            when c.rounds_from_end = 4 then 'R32'::text
            when c.rounds_from_end = 5 then 'R64'::text
            when c.rounds_from_end = 6 then 'R128'::text
            else 'PLAYOFF'::text
        end as round_code
    from classified as c
)

select
    game_id,
    'fntr-ko:' || game_id::text as rubber_id,
    case
        when is_team_rubber then 'fntr-ko-tie:' || serie_id::text
        else 'fntr-ko:' || game_id::text
    end as tie_id,
    case
        when is_team_rubber then 'fntr-ko-tie:' || serie_id::text
    end as parent_tie_id,
    rubber_number,
    is_team_rubber,
    championship_id,
    discipline_id,
    stage_id,
    discipline_kind,
    source_event_id,
    season,
    event_year,
    discipline,
    gender,
    gender_category,
    serie_id,
    team_a_id,
    team_b_id,
    team_a_name,
    team_b_name,
    per_event_player_a_id,
    per_event_player_b_id,
    home_player_1_id,
    home_player_1_given_raw,
    home_player_1_family_raw,
    away_player_1_id,
    away_player_1_given_raw,
    away_player_1_family_raw,
    round_code,
    coalesce(meta_stage_name, stage_label, round_code) as round_label,
    case
        when round_code in ('CONSOLATION', 'PLACEMENT') then 'placement'::text
        else 'knockout'::text
    end as round_stage,
    case round_code
        when 'R128' then 30::smallint
        when 'CONSOLATION' then 35::smallint
        when 'PLACEMENT' then 38::smallint
        when 'R64' then 40::smallint
        when 'R32' then 50::smallint
        when 'R16' then 60::smallint
        when 'QF' then 70::smallint
        when 'PLAYOFF' then 75::smallint
        when 'SF' then 80::smallint
        when 'BRONZE' then 85::smallint
        when 'F' then 90::smallint
        else 75::smallint
    end as round_order,
    table_name,
    case when is_live then 'Live'::text else 'Finished'::text end as game_state,
    is_live,
    is_default_upstream,
    case when is_default_upstream then 'WO'::text else 'PLAYED'::text end
        as result_code_upstream,
    home_games_won,
    away_games_won,
    games_count,
    derived_home_games_won,
    derived_away_games_won,
    has_malformed_game_score,
    results_game_scores_raw,
    -- Canonical orientation-invariant signature (least per-event ID -> greatest)
    -- used by stg_russia__fntr_group_singles to anti-join KO rematches.
    case
        when
            per_event_player_a_id is not null
            and per_event_player_b_id is not null
            and per_event_player_a_id > per_event_player_b_id
            then swapped_game_scores_raw
        else results_game_scores_raw
    end as canonical_set_sig,
    case
        when
            per_event_player_a_id is not null
            and per_event_player_b_id is not null
            and per_event_player_a_id > per_event_player_b_id
            then away_games_won
        else home_games_won
    end as canonical_score_a,
    case
        when
            per_event_player_a_id is not null
            and per_event_player_b_id is not null
            and per_event_player_a_id > per_event_player_b_id
            then home_games_won
        else away_games_won
    end as canonical_score_b,
    case
        when not is_default_upstream and home_games_won > away_games_won then 1::smallint
        when not is_default_upstream and away_games_won > home_games_won then 2::smallint
        when
            is_default_upstream
            and per_event_player_a_id is not null
            and sched_winner_id = per_event_player_a_id
            then 1::smallint
        when
            is_default_upstream
            and per_event_player_b_id is not null
            and sched_winner_id = per_event_player_b_id
            then 2::smallint
        when
            coalesce(home_score_raw_norm, '') = 'в'
            and coalesce(away_score_raw_norm, '') <> 'в'
            then 1::smallint
        when
            coalesce(away_score_raw_norm, '') = 'в'
            and coalesce(home_score_raw_norm, '') <> 'в'
            then 2::smallint
        when
            coalesce(away_score_raw_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
            and coalesce(home_score_raw_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
            and (
                home_games_won is not null
                or coalesce(home_score_raw_norm, '') <> ''
            )
            then 1::smallint
        when
            coalesce(home_score_raw_norm, '') in ('wo', 'п', 'н/я', 'т.п.')
            and coalesce(away_score_raw_norm, '') not in ('wo', 'п', 'н/я', 'т.п.')
            and (
                away_games_won is not null
                or coalesce(away_score_raw_norm, '') <> ''
            )
            then 2::smallint
        when home_games_won > away_games_won then 1::smallint
        when away_games_won > home_games_won then 2::smallint
    end as winner_side,
    match_date_local,
    coalesce(
        parsed_ts_local,
        (match_date_local::timestamp + interval '12 hours')
    ) as start_date_local,
    (
        (
            coalesce(
                parsed_ts_local,
                (match_date_local::timestamp + interval '12 hours')
            ) at time zone 'UTC'
        ) - make_interval(hours => utc_diff)
    ) as start_date_utc,
    fetched_at
from with_rounds
