{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook=[
        "create unique index on {{ this }} (rubber_id)",
        "analyze {{ this }}",
    ],
) }}

-- One row per individual rubber (singles or doubles) inside a Spanish
-- Superdivisión team tie, combining:
--   Branch A (collection_mode = 'jornada'): match-sheet rubbers from
--     jornadas_raw, already oriented (home, away) with 1-based row
--     rubber_number (1..6, or 1..7 for 2021-2023 Women with Doubles #4).
--   Branch B (collection_mode = 'player_reconstruct'): deduplicated dual-player
--     histories from player_histories_raw (already canonicalized abc vs xyz),
--     mapped to clubs via rankings_raw -> standings_raw (fallback division-
--     scoped unique teams_raw roster), equi-joined to stg_spain__ties via
--     (team_low_id, team_high_id), oriented (home, away) via abc_is_home, and
--     assigned rubber_number 1..6 from (A-Y=1, B-X=2, C-Z=3, A-X=4, C-Y=5,
--     B-Z=6).
-- Per-rubber game rollups expand and aggregate in a single O(N) pass over
-- each deduplicated rubber stream (zero self-join Nested Loops).
with jornada_rubbers_unpacked as materialized (
    select
        jr.season
        || ':'
        || jr.liga_id::text
        || ':'
        || jr.grupo::text
        || ':'
        || jr.sexo
        || ':j'
        || jr.jornada::text
        || ':'
        || ({{ jsonb_safe_int('t.value', 'home_team_id', 'integer', positive_only=true) }})::text
        || '-'
        || ({{ jsonb_safe_int('t.value', 'away_team_id', 'integer', positive_only=true) }})::text
            as tie_id,
        t.ord as tie_ord,
        r.ord as rubber_ord,
        {{ jsonb_safe_int('r.value', 'rubber_number', 'smallint', positive_only=true) }}
            as rubber_number,
        case
            when lower(btrim(coalesce(r.value ->> 'discipline', ''))) in ('singles', 'doubles')
                then lower(btrim(r.value ->> 'discipline'))
        end as discipline,
        nullif(upper(btrim(r.value ->> 'slot_home')), '') as slot_home,
        nullif(upper(btrim(r.value ->> 'slot_away')), '') as slot_away,
        case
            when btrim(coalesce(r.value ->> 'home_player_1_id', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'home_player_1_id')
        end as home_player_1_id,
        nullif(btrim(r.value ->> 'home_player_1_raw_name'), '') as home_player_1_raw_name,
        case
            when btrim(coalesce(r.value ->> 'home_player_2_id', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'home_player_2_id')
        end as home_player_2_id,
        nullif(btrim(r.value ->> 'home_player_2_raw_name'), '') as home_player_2_raw_name,
        case
            when btrim(coalesce(r.value ->> 'away_player_1_id', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'away_player_1_id')
        end as away_player_1_id,
        nullif(btrim(r.value ->> 'away_player_1_raw_name'), '') as away_player_1_raw_name,
        case
            when btrim(coalesce(r.value ->> 'away_player_2_id', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'away_player_2_id')
        end as away_player_2_id,
        nullif(btrim(r.value ->> 'away_player_2_raw_name'), '') as away_player_2_raw_name,
        {{ jsonb_safe_int('r.value', 'home_sets_won', 'smallint') }} as home_games_won,
        {{ jsonb_safe_int('r.value', 'away_sets_won', 'smallint') }} as away_games_won,
        case
            when jsonb_typeof(r.value -> 'games') = 'array'
                then r.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        jr.fetched_at
    from {{ source('spain', 'jornadas_raw') }} as jr
    left join {{ source('spain', 'division_targets') }} as dt
        on
            jr.season = dt.season
            and jr.liga_id = dt.liga_id
            and jr.grupo = dt.grupo
            and jr.subgrupo = dt.subgrupo
            and jr.sexo = dt.sexo
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(jr.payload -> 'ties') = 'array'
                    then jr.payload -> 'ties'
                else '[]'::jsonb
            end
        ) with ordinality as t (value, ord)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(t.value -> 'rubbers') = 'array'
                    then t.value -> 'rubbers'
                else '[]'::jsonb
            end
        ) with ordinality as r (value, ord)
    where
        dt.is_active is distinct from false
        and coalesce(dt.collection_mode, 'jornada') = 'jornada'
        and jsonb_typeof(t.value) = 'object'
        and jsonb_typeof(r.value) = 'object'
),

jornada_rubbers_ranked as (
    select
        j.*,
        j.tie_id || ':r' || j.rubber_number::text as rubber_id,
        row_number() over (
            partition by
                j.tie_id,
                j.rubber_number
            order by
                j.fetched_at desc,
                j.tie_ord asc,
                j.rubber_ord asc
        ) as rn
    from jornada_rubbers_unpacked as j
    where
        j.tie_id is not null
        and j.rubber_number is not null
),

jornada_games_expanded as (
    select
        r.rubber_id,
        r.tie_id,
        r.rubber_number,
        r.discipline,
        r.slot_home,
        r.slot_away,
        r.home_player_1_id,
        r.home_player_1_raw_name,
        r.home_player_2_id,
        r.home_player_2_raw_name,
        r.away_player_1_id,
        r.away_player_1_raw_name,
        r.away_player_2_id,
        r.away_player_2_raw_name,
        r.home_games_won,
        r.away_games_won,
        r.fetched_at,
        g.ord::smallint as game_ord,
        (g.ord is not null) as has_game_elem,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.value) <> 'array' then null::smallint
            when jsonb_array_length(g.value) <> 2 then null::smallint
            when jsonb_typeof(g.value -> 0) not in ('number', 'string')
                then null::smallint
            when btrim(coalesce(g.value ->> 0, '')) !~ '^[0-9]{1,4}$'
                then null::smallint
            else btrim(g.value ->> 0)::smallint
        end as home_points,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.value) <> 'array' then null::smallint
            when jsonb_array_length(g.value) <> 2 then null::smallint
            when jsonb_typeof(g.value -> 1) not in ('number', 'string')
                then null::smallint
            when btrim(coalesce(g.value ->> 1, '')) !~ '^[0-9]{1,4}$'
                then null::smallint
            else btrim(g.value ->> 1)::smallint
        end as away_points
    from jornada_rubbers_ranked as r
    left join
        lateral jsonb_array_elements(r.games_json) with ordinality as g (value, ord)
        on true
    where r.rn = 1
),

jornada_rubbers_rolled as materialized (
    select
        rubber_id,
        tie_id,
        rubber_number,
        discipline,
        slot_home,
        slot_away,
        home_player_1_id,
        home_player_1_raw_name,
        home_player_2_id,
        home_player_2_raw_name,
        away_player_1_id,
        away_player_1_raw_name,
        away_player_2_id,
        away_player_2_raw_name,
        home_games_won,
        away_games_won,
        fetched_at,
        count(*) filter (
            where has_game_elem and home_points is not null and away_points is not null
        )::smallint as games_count,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and home_points > away_points
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and away_points > home_points
        )::smallint as derived_away_games_won,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and home_points = away_points
        )::smallint as tied_games_count,
        coalesce(
            bool_or(has_game_elem and (home_points is null or away_points is null)),
            false
        ) as has_malformed_game_score,
        string_agg(
            home_points::text || '-' || away_points::text,
            ','
            order by game_ord asc
        ) filter (
            where has_game_elem and home_points is not null and away_points is not null
        ) as results_game_scores
    from jornada_games_expanded
    group by
        rubber_id,
        tie_id,
        rubber_number,
        discipline,
        slot_home,
        slot_away,
        home_player_1_id,
        home_player_1_raw_name,
        home_player_2_id,
        home_player_2_raw_name,
        away_player_1_id,
        away_player_1_raw_name,
        away_player_2_id,
        away_player_2_raw_name,
        home_games_won,
        away_games_won,
        fetched_at
),

jornada_branch as (
    select
        r.rubber_id,
        t.tie_id,
        t.source_event_id,
        t.season,
        t.season_start_year,
        t.liga_id,
        t.grupo,
        t.sexo,
        t.gender_category,
        t.collection_mode,
        t.jornada,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        t.match_date_local,
        t.match_time_local,
        t.match_datetime_local,
        t.match_start_utc,
        t.home_team_id,
        t.home_team_name,
        t.away_team_id,
        t.away_team_name,
        t.is_admin_override,
        t.abc_is_home,
        r.rubber_number,
        r.discipline,
        r.slot_home,
        r.slot_away,
        case
            when
                t.tie_state <> 'Cancelled'
                and r.home_games_won is not null
                and r.away_games_won is not null
                and (r.home_games_won > 0 or r.away_games_won > 0)
                then 'Finished'::text
            else 'Inactive'::text
        end as game_state,
        r.home_player_1_id,
        r.home_player_1_raw_name,
        r.home_player_2_id,
        r.home_player_2_raw_name,
        r.away_player_1_id,
        r.away_player_1_raw_name,
        r.away_player_2_id,
        r.away_player_2_raw_name,
        r.home_games_won,
        r.away_games_won,
        r.results_game_scores,
        r.games_count,
        r.derived_home_games_won,
        r.derived_away_games_won,
        r.tied_games_count,
        r.has_malformed_game_score,
        t.upstream_acta_ref,
        t.upstream_partido_id,
        t.venue_raw,
        t.umpire_raw,
        t.notes_raw,
        t.home_table_model,
        t.home_ball_model,
        t.venue_name,
        t.venue_address,
        t.venue_city,
        t.venue_province,
        r.fetched_at
    from jornada_rubbers_rolled as r
    inner join {{ ref('stg_spain__ties') }} as t
        on
            r.tie_id = t.tie_id
            and t.collection_mode = 'jornada'
),

-- Branch B: player_reconstruct seasons (e.g. 2025-2026)
reconstruct_division_targets as (
    select
        season,
        liga_id::smallint as liga_id,
        grupo::smallint as grupo,
        subgrupo,
        sexo
    from {{ source('spain', 'division_targets') }}
    where
        is_active
        and collection_mode = 'player_reconstruct'
),

reconstruct_divisions as (
    select distinct
        season,
        liga_id,
        grupo,
        sexo
    from reconstruct_division_targets
),

reconstruct_standings_teams as materialized (
    select distinct
        sr.season,
        sr.liga_id::smallint as liga_id,
        sr.grupo::smallint as grupo,
        sr.sexo,
        {{ jsonb_safe_int('tm.value', 'team_id', 'integer', positive_only=true) }}
            as team_id,
        upper(
            btrim(
                regexp_replace(coalesce(tm.value ->> 'team_name', ''), '\s+', ' ', 'g')
            )
        ) as team_name_norm
    from {{ source('spain', 'standings_raw') }} as sr
    inner join reconstruct_division_targets as rd
        on
            sr.season = rd.season
            and sr.liga_id = rd.liga_id
            and sr.grupo = rd.grupo
            and sr.subgrupo = rd.subgrupo
            and sr.sexo = rd.sexo
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.payload -> 'teams') = 'array'
                    then sr.payload -> 'teams'
                else '[]'::jsonb
            end
        ) as tm (value)
    where jsonb_typeof(tm.value) = 'object'
),

reconstruct_rankings_raw as materialized (
    select
        rk.season,
        rk.liga_id::smallint as liga_id,
        rk.grupo::smallint as grupo,
        rk.sexo,
        case
            when btrim(coalesce(pl.value ->> 'lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(pl.value ->> 'lic')
        end as lic,
        upper(
            btrim(
                regexp_replace(coalesce(pl.value ->> 'team_name', ''), '\s+', ' ', 'g')
            )
        ) as team_name_norm
    from {{ source('spain', 'rankings_raw') }} as rk
    inner join reconstruct_division_targets as rd
        on
            rk.season = rd.season
            and rk.liga_id = rd.liga_id
            and rk.grupo = rd.grupo
            and rk.subgrupo = rd.subgrupo
            and rk.sexo = rd.sexo
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rk.payload -> 'players') = 'array'
                    then rk.payload -> 'players'
                else '[]'::jsonb
            end
        ) as pl (value)
    where jsonb_typeof(pl.value) = 'object'
),

reconstruct_rankings_player_team as (
    select
        r.season,
        r.liga_id,
        r.grupo,
        r.sexo,
        r.lic,
        min(st.team_id) as team_id
    from reconstruct_rankings_raw as r
    inner join reconstruct_standings_teams as st
        on
            r.season = st.season
            and r.liga_id = st.liga_id
            and r.grupo = st.grupo
            and r.sexo = st.sexo
            and r.team_name_norm = st.team_name_norm
    where
        r.lic is not null
        and st.team_id is not null
    group by
        r.season,
        r.liga_id,
        r.grupo,
        r.sexo,
        r.lic
    having count(distinct st.team_id) = 1
),

reconstruct_roster_raw as materialized (
    select
        st.season,
        st.liga_id,
        st.grupo,
        st.sexo,
        st.team_id,
        case
            when btrim(coalesce(rp.value ->> 'lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(rp.value ->> 'lic')
        end as lic
    from {{ source('spain', 'teams_raw') }} as tr
    inner join reconstruct_standings_teams as st
        on
            tr.season = st.season
            and tr.team_id = st.team_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tr.payload -> 'roster') = 'array'
                    then tr.payload -> 'roster'
                else '[]'::jsonb
            end
        ) as rp (value)
    where jsonb_typeof(rp.value) = 'object'
),

reconstruct_roster_player_team as (
    select
        season,
        liga_id,
        grupo,
        sexo,
        lic,
        min(team_id) as team_id
    from reconstruct_roster_raw
    where lic is not null
    group by
        season,
        liga_id,
        grupo,
        sexo,
        lic
    having count(distinct team_id) = 1
),

reconstruct_player_team as materialized (
    select
        coalesce(rk.season, rs.season) as season,
        coalesce(rk.liga_id, rs.liga_id) as liga_id,
        coalesce(rk.grupo, rs.grupo) as grupo,
        coalesce(rk.sexo, rs.sexo) as sexo,
        coalesce(rk.lic, rs.lic) as lic,
        coalesce(rk.team_id, rs.team_id) as team_id
    from reconstruct_rankings_player_team as rk
    full outer join reconstruct_roster_player_team as rs
        on
            rk.season = rs.season
            and rk.liga_id = rs.liga_id
            and rk.grupo = rs.grupo
            and rk.sexo = rs.sexo
            and rk.lic = rs.lic
),

reconstruct_copies_unpacked as materialized (
    select
        ph.season,
        ph.lic as source_page_lic,
        rd.liga_id,
        rd.grupo,
        rd.sexo,
        {{ jsonb_safe_int('r.value', 'jornada', 'smallint', positive_only=true) }}
            as jornada,
        {{ jsonb_safe_iso_date('r.value', 'match_date_local') }}
            as history_match_date_local,
        nullif(upper(btrim(r.value ->> 'slot_abc')), '') as slot_abc,
        nullif(upper(btrim(r.value ->> 'slot_xyz')), '') as slot_xyz,
        case
            when btrim(coalesce(r.value ->> 'abc_lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'abc_lic')
        end as abc_lic,
        nullif(btrim(r.value ->> 'abc_raw_name'), '') as abc_raw_name,
        case
            when btrim(coalesce(r.value ->> 'xyz_lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'xyz_lic')
        end as xyz_lic,
        nullif(btrim(r.value ->> 'xyz_raw_name'), '') as xyz_raw_name,
        {{ jsonb_safe_int('r.value', 'abc_sets_won', 'smallint') }} as abc_sets_won,
        {{ jsonb_safe_int('r.value', 'xyz_sets_won', 'smallint') }} as xyz_sets_won,
        case
            when jsonb_typeof(r.value -> 'games') = 'array'
                then r.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        ph.fetched_at
    from {{ source('spain', 'player_histories_raw') }} as ph
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ph.payload -> 'rubbers') = 'array'
                    then ph.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    inner join reconstruct_divisions as rd
        on
            ph.season = rd.season
            and ({{ jsonb_safe_int('r.value', 'liga_id', 'smallint') }}) = rd.liga_id
            and ({{ jsonb_safe_int('r.value', 'grupo', 'smallint') }}) = rd.grupo
            and upper(btrim(coalesce(r.value ->> 'sexo', ''))) = rd.sexo
    where jsonb_typeof(r.value) = 'object'
),

reconstruct_copies_ranked as (
    select
        rc.*,
        max(rc.fetched_at) over (
            partition by
                rc.season,
                rc.liga_id,
                rc.grupo,
                rc.sexo,
                rc.jornada,
                rc.abc_lic,
                rc.xyz_lic,
                rc.slot_abc,
                rc.slot_xyz
        ) as max_copy_fetched_at,
        row_number() over (
            partition by
                rc.season,
                rc.liga_id,
                rc.grupo,
                rc.sexo,
                rc.jornada,
                rc.abc_lic,
                rc.xyz_lic,
                rc.slot_abc,
                rc.slot_xyz
            order by
                rc.fetched_at desc,
                rc.source_page_lic asc
        ) as rn
    from reconstruct_copies_unpacked as rc
    where
        rc.jornada is not null
        and rc.abc_lic is not null
        and rc.xyz_lic is not null
        and rc.slot_abc is not null
        and rc.slot_xyz is not null
),

reconstruct_copies_with_teams as materialized (
    select
        rc.season,
        rc.liga_id,
        rc.grupo,
        rc.sexo,
        rc.jornada,
        rc.history_match_date_local,
        rc.slot_abc,
        rc.slot_xyz,
        rc.abc_lic,
        rc.abc_raw_name,
        rc.xyz_lic,
        rc.xyz_raw_name,
        rc.abc_sets_won,
        rc.xyz_sets_won,
        rc.games_json,
        rc.max_copy_fetched_at,
        ta.team_id as team_abc_id,
        tx.team_id as team_xyz_id,
        least(ta.team_id, tx.team_id) as team_low_id,
        greatest(ta.team_id, tx.team_id) as team_high_id
    from reconstruct_copies_ranked as rc
    inner join reconstruct_player_team as ta
        on
            rc.season = ta.season
            and rc.liga_id = ta.liga_id
            and rc.grupo = ta.grupo
            and rc.sexo = ta.sexo
            and rc.abc_lic = ta.lic
    inner join reconstruct_player_team as tx
        on
            rc.season = tx.season
            and rc.liga_id = tx.liga_id
            and rc.grupo = tx.grupo
            and rc.sexo = tx.sexo
            and rc.xyz_lic = tx.lic
    where rc.rn = 1
),

reconstruct_ties as materialized (
    select
        t.*,
        least(t.home_team_id, t.away_team_id) as team_low_id,
        greatest(t.home_team_id, t.away_team_id) as team_high_id
    from {{ ref('stg_spain__ties') }} as t
    where t.collection_mode = 'player_reconstruct'
),

reconstruct_matched_ties as (
    select
        t.tie_id,
        t.source_event_id,
        t.season,
        t.season_start_year,
        t.liga_id,
        t.grupo,
        t.sexo,
        t.gender_category,
        t.collection_mode,
        t.jornada,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        coalesce(t.match_date_local, rc.history_match_date_local) as match_date_local,
        t.match_time_local,
        coalesce(
            t.match_datetime_local,
            case
                when rc.history_match_date_local is not null
                    then rc.history_match_date_local::timestamp + interval '12 hours'
            end
        ) as match_datetime_local,
        coalesce(
            t.match_start_utc,
            case
                when rc.history_match_date_local is not null
                    then
                        (rc.history_match_date_local::timestamp + interval '12 hours')
                        at time zone 'Europe/Madrid'
            end
        ) as match_start_utc,
        t.home_team_id,
        t.home_team_name,
        t.away_team_id,
        t.away_team_name,
        t.tie_state,
        t.is_admin_override,
        (rc.team_abc_id = t.home_team_id) as abc_is_home,
        case
            when rc.slot_abc = 'A' and rc.slot_xyz = 'Y' then 1::smallint
            when rc.slot_abc = 'B' and rc.slot_xyz = 'X' then 2::smallint
            when rc.slot_abc = 'C' and rc.slot_xyz = 'Z' then 3::smallint
            when rc.slot_abc = 'A' and rc.slot_xyz = 'X' then 4::smallint
            when rc.slot_abc = 'C' and rc.slot_xyz = 'Y' then 5::smallint
            when rc.slot_abc = 'B' and rc.slot_xyz = 'Z' then 6::smallint
        end as rubber_number,
        rc.slot_abc,
        rc.slot_xyz,
        rc.abc_lic,
        rc.abc_raw_name,
        rc.xyz_lic,
        rc.xyz_raw_name,
        rc.abc_sets_won,
        rc.xyz_sets_won,
        rc.games_json,
        t.upstream_acta_ref,
        t.upstream_partido_id,
        t.venue_raw,
        t.umpire_raw,
        t.notes_raw,
        t.home_table_model,
        t.home_ball_model,
        t.venue_name,
        t.venue_address,
        t.venue_city,
        t.venue_province,
        greatest(t.fetched_at, rc.max_copy_fetched_at) as fetched_at
    from reconstruct_copies_with_teams as rc
    inner join reconstruct_ties as t
        on
            rc.season = t.season
            and rc.liga_id = t.liga_id
            and rc.grupo = t.grupo
            and rc.sexo = t.sexo
            and rc.jornada = t.jornada
            and rc.team_low_id = t.team_low_id
            and rc.team_high_id = t.team_high_id
),

reconstruct_games_expanded as (
    select
        r.tie_id || ':r' || r.rubber_number::text as rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.liga_id,
        r.grupo,
        r.sexo,
        r.gender_category,
        r.collection_mode,
        r.jornada,
        r.raw_round_token,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        r.match_date_local,
        r.match_time_local,
        r.match_datetime_local,
        r.match_start_utc,
        r.home_team_id,
        r.home_team_name,
        r.away_team_id,
        r.away_team_name,
        r.is_admin_override,
        r.abc_is_home,
        r.rubber_number,
        'singles'::text as discipline,
        case when r.abc_is_home then r.slot_abc else r.slot_xyz end as slot_home,
        case when r.abc_is_home then r.slot_xyz else r.slot_abc end as slot_away,
        case
            when
                r.tie_state <> 'Cancelled'
                and r.abc_sets_won is not null
                and r.xyz_sets_won is not null
                and (r.abc_sets_won > 0 or r.xyz_sets_won > 0)
                then 'Finished'::text
            else 'Inactive'::text
        end as game_state,
        case when r.abc_is_home then r.abc_lic else r.xyz_lic end as home_player_1_id,
        case when r.abc_is_home then r.abc_raw_name else r.xyz_raw_name end
            as home_player_1_raw_name,
        null::text as home_player_2_id,
        null::text as home_player_2_raw_name,
        case when r.abc_is_home then r.xyz_lic else r.abc_lic end as away_player_1_id,
        case when r.abc_is_home then r.xyz_raw_name else r.abc_raw_name end
            as away_player_1_raw_name,
        null::text as away_player_2_id,
        null::text as away_player_2_raw_name,
        case when r.abc_is_home then r.abc_sets_won else r.xyz_sets_won end
            as home_games_won,
        case when r.abc_is_home then r.xyz_sets_won else r.abc_sets_won end
            as away_games_won,
        r.upstream_acta_ref,
        r.upstream_partido_id,
        r.venue_raw,
        r.umpire_raw,
        r.notes_raw,
        r.home_table_model,
        r.home_ball_model,
        r.venue_name,
        r.venue_address,
        r.venue_city,
        r.venue_province,
        r.fetched_at,
        g.ord::smallint as game_ord,
        (g.ord is not null) as has_game_elem,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.value) <> 'array' then null::smallint
            when jsonb_array_length(g.value) <> 2 then null::smallint
            when
                jsonb_typeof(g.value -> (case when r.abc_is_home then 0 else 1 end))
                not in ('number', 'string')
                then null::smallint
            when
                btrim(coalesce(g.value ->> (case when r.abc_is_home then 0 else 1 end), ''))
                !~ '^[0-9]{1,4}$'
                then null::smallint
            else
                btrim(g.value ->> (case when r.abc_is_home then 0 else 1 end))::smallint
        end as home_points,
        case
            when g.ord is null then null::smallint
            when jsonb_typeof(g.value) <> 'array' then null::smallint
            when jsonb_array_length(g.value) <> 2 then null::smallint
            when
                jsonb_typeof(g.value -> (case when r.abc_is_home then 1 else 0 end))
                not in ('number', 'string')
                then null::smallint
            when
                btrim(coalesce(g.value ->> (case when r.abc_is_home then 1 else 0 end), ''))
                !~ '^[0-9]{1,4}$'
                then null::smallint
            else
                btrim(g.value ->> (case when r.abc_is_home then 1 else 0 end))::smallint
        end as away_points
    from reconstruct_matched_ties as r
    left join
        lateral jsonb_array_elements(r.games_json) with ordinality as g (value, ord)
        on true
    where r.rubber_number is not null
),

reconstruct_branch as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season,
        season_start_year,
        liga_id,
        grupo,
        sexo,
        gender_category,
        collection_mode,
        jornada,
        raw_round_token,
        round_code,
        round_name,
        round_stage,
        round_order,
        match_date_local,
        match_time_local,
        match_datetime_local,
        match_start_utc,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,
        is_admin_override,
        abc_is_home,
        rubber_number,
        discipline,
        slot_home,
        slot_away,
        game_state,
        home_player_1_id,
        home_player_1_raw_name,
        home_player_2_id,
        home_player_2_raw_name,
        away_player_1_id,
        away_player_1_raw_name,
        away_player_2_id,
        away_player_2_raw_name,
        home_games_won,
        away_games_won,
        string_agg(
            home_points::text || '-' || away_points::text,
            ','
            order by game_ord asc
        ) filter (
            where has_game_elem and home_points is not null and away_points is not null
        ) as results_game_scores,
        count(*) filter (
            where has_game_elem and home_points is not null and away_points is not null
        )::smallint as games_count,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and home_points > away_points
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and away_points > home_points
        )::smallint as derived_away_games_won,
        count(*) filter (
            where
            has_game_elem
            and home_points is not null
            and away_points is not null
            and home_points = away_points
        )::smallint as tied_games_count,
        coalesce(
            bool_or(has_game_elem and (home_points is null or away_points is null)),
            false
        ) as has_malformed_game_score,
        upstream_acta_ref,
        upstream_partido_id,
        venue_raw,
        umpire_raw,
        notes_raw,
        home_table_model,
        home_ball_model,
        venue_name,
        venue_address,
        venue_city,
        venue_province,
        fetched_at
    from reconstruct_games_expanded
    group by
        rubber_id,
        tie_id,
        source_event_id,
        season,
        season_start_year,
        liga_id,
        grupo,
        sexo,
        gender_category,
        collection_mode,
        jornada,
        raw_round_token,
        round_code,
        round_name,
        round_stage,
        round_order,
        match_date_local,
        match_time_local,
        match_datetime_local,
        match_start_utc,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,
        is_admin_override,
        abc_is_home,
        rubber_number,
        discipline,
        slot_home,
        slot_away,
        game_state,
        home_player_1_id,
        home_player_1_raw_name,
        home_player_2_id,
        home_player_2_raw_name,
        away_player_1_id,
        away_player_1_raw_name,
        away_player_2_id,
        away_player_2_raw_name,
        home_games_won,
        away_games_won,
        upstream_acta_ref,
        upstream_partido_id,
        venue_raw,
        umpire_raw,
        notes_raw,
        home_table_model,
        home_ball_model,
        venue_name,
        venue_address,
        venue_city,
        venue_province,
        fetched_at
),

combined as (
    select * from jornada_branch
    union all
    select * from reconstruct_branch
)

select
    c.rubber_id,
    c.tie_id,
    c.source_event_id,
    c.season,
    c.season_start_year,
    c.liga_id,
    c.grupo,
    c.sexo,
    c.gender_category,
    c.collection_mode,
    c.jornada,
    c.raw_round_token,
    c.round_code,
    c.round_name,
    c.round_stage,
    c.round_order,
    c.match_date_local,
    c.match_time_local,
    c.match_datetime_local,
    c.match_start_utc,
    c.home_team_id,
    c.home_team_name,
    c.away_team_id,
    c.away_team_name,
    c.is_admin_override,
    c.abc_is_home,
    c.rubber_number,
    c.discipline,
    c.slot_home,
    c.slot_away,
    'best_of_5'::text as match_format,
    5::smallint as best_of,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    99::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    c.game_state,
    case
        when c.game_state <> 'Finished' then null::text
        when c.home_games_won > c.away_games_won then 'Home'::text
        when c.away_games_won > c.home_games_won then 'Away'::text
    end as winner_side,
    c.home_player_1_id,
    c.home_player_1_raw_name,
    c.home_player_2_id,
    c.home_player_2_raw_name,
    c.away_player_1_id,
    c.away_player_1_raw_name,
    c.away_player_2_id,
    c.away_player_2_raw_name,
    c.home_games_won,
    c.away_games_won,
    case
        when c.home_games_won is not null and c.away_games_won is not null
            then c.home_games_won::text || '-' || c.away_games_won::text
    end as overall_score_raw,
    c.results_game_scores,
    c.games_count,
    c.derived_home_games_won,
    c.derived_away_games_won,
    c.tied_games_count,
    c.has_malformed_game_score,
    c.upstream_acta_ref,
    c.upstream_partido_id,
    c.venue_raw,
    c.umpire_raw,
    c.notes_raw,
    c.home_table_model,
    c.home_ball_model,
    c.venue_name,
    c.venue_address,
    c.venue_city,
    c.venue_province,
    c.fetched_at
from combined as c
