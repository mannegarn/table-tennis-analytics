{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook=[
        "create unique index on {{ this }} (tie_id)",
        "analyze {{ this }}",
    ],
) }}

-- One row per Spanish Superdivisión team tie combining:
--   Branch A (collection_mode = 'jornada'): match-sheet ties from jornadas_raw
--   Branch B (collection_mode = 'player_reconstruct'): deduplicated weekly
--     fixtures from listapar_weeks_raw (e.g. 2025-2026)
-- Deterministic tie_id uses decoded integer liga_id (1, 11, or 12).
-- Europe/Madrid timestamps convert cleanly to UTC; date-only fallbacks anchor
-- at midday (+ interval '12 hours') before AT TIME ZONE 'Europe/Madrid'.
with jornada_ties_unpacked as materialized (
    select
        jr.season,
        coalesce(
            dt.season_start_year::smallint,
            case
                when left(jr.season, 4) ~ '^[0-9]{4}$'
                    then left(jr.season, 4)::smallint
            end
        ) as season_start_year,
        jr.liga_id::smallint as liga_id,
        coalesce(dt.liga_code, nullif(btrim(jr.payload ->> 'liga_code'), ''))
            as liga_code,
        jr.grupo::smallint as grupo,
        jr.subgrupo,
        jr.sexo,
        jr.jornada::smallint as jornada,
        'jornada'::text as collection_mode,
        t.ord as tie_ord,
        {{ jsonb_safe_int('t.value', 'home_team_id', 'integer', positive_only=true) }}
            as home_team_id,
        nullif(btrim(t.value ->> 'home_team_name'), '') as home_team_name,
        {{ jsonb_safe_int('t.value', 'away_team_id', 'integer', positive_only=true) }}
            as away_team_id,
        nullif(btrim(t.value ->> 'away_team_name'), '') as away_team_name,
        {{ jsonb_safe_int('t.value', 'home_tie_score', 'smallint') }}
            as home_tie_score,
        {{ jsonb_safe_int('t.value', 'away_tie_score', 'smallint') }}
            as away_tie_score,
        nullif(btrim(t.value ->> 'tie_state'), '') as raw_tie_state,
        {{ jsonb_safe_bool('t.value', 'is_admin_override', 'false') }}
            as is_admin_override,
        nullif(btrim(t.value ->> 'tie_datetime_raw'), '') as tie_datetime_raw,
        {{ jsonb_safe_iso_date('t.value', 'tie_date_local') }} as tie_date_local,
        case
            when jsonb_typeof(t.value -> 'tie_time_local') <> 'string'
                then null::text
            when btrim(t.value ->> 'tie_time_local') in ('00:00', '00:00:00')
                then null::text
            when
                btrim(t.value ->> 'tie_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then btrim(t.value ->> 'tie_time_local') || ':00'
            when
                btrim(t.value ->> 'tie_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$'
                then btrim(t.value ->> 'tie_time_local')
        end as tie_time_local,
        null::text as ffaa,
        nullif(btrim(t.value ->> 'upstream_acta_ref'), '') as upstream_acta_ref,
        {{ jsonb_safe_int('t.value', 'upstream_partido_id', 'integer', positive_only=true) }}
            as upstream_partido_id,
        nullif(btrim(t.value ->> 'venue_raw'), '') as venue_raw,
        nullif(btrim(t.value ->> 'umpire_raw'), '') as umpire_raw,
        nullif(btrim(t.value ->> 'notes_raw'), '') as notes_raw,
        {{ jsonb_safe_bool('t.value', 'inner_sides_swapped', 'null::boolean') }}
            as inner_sides_swapped,
        {{ jsonb_safe_bool('t.value', 'abc_is_home', 'null::boolean') }}
            as abc_is_home,
        case
            when jsonb_typeof(t.value -> 'rubbers') = 'array'
                then jsonb_array_length(t.value -> 'rubbers')
            else 0
        end::smallint as raw_rubber_count,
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
    where
        dt.is_active is distinct from false
        and coalesce(dt.collection_mode, 'jornada') = 'jornada'
        and jsonb_typeof(t.value) = 'object'
),

jornada_ties_ranked as (
    select
        jt.*,
        row_number() over (
            partition by
                jt.season,
                jt.liga_id,
                jt.grupo,
                jt.sexo,
                jt.jornada,
                jt.home_team_id,
                jt.away_team_id
            order by
                jt.fetched_at desc,
                jt.tie_ord asc
        ) as rn
    from jornada_ties_unpacked as jt
    where
        jt.home_team_id is not null
        and jt.away_team_id is not null
),

jornada_ties as (
    select
        season,
        season_start_year,
        liga_id,
        liga_code,
        grupo,
        subgrupo,
        sexo,
        jornada,
        collection_mode,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,
        home_tie_score,
        away_tie_score,
        case
            when raw_tie_state in ('Finished', 'Walkover', 'Cancelled', 'Scheduled')
                then raw_tie_state
            when
                home_tie_score is not null
                and away_tie_score is not null
                and raw_rubber_count > 0
                then 'Finished'::text
            when
                home_tie_score is not null
                and away_tie_score is not null
                and raw_rubber_count = 0
                then 'Walkover'::text
            else 'Scheduled'::text
        end as tie_state,
        is_admin_override,
        tie_datetime_raw,
        tie_date_local,
        tie_time_local,
        ffaa,
        upstream_acta_ref,
        upstream_partido_id,
        venue_raw,
        umpire_raw,
        notes_raw,
        inner_sides_swapped,
        abc_is_home,
        fetched_at
    from jornada_ties_ranked
    where rn = 1
),

reconstruct_divisions_ranked as (
    select
        season,
        season_start_year::smallint as season_start_year,
        liga_id::smallint as liga_id,
        liga_code,
        grupo::smallint as grupo,
        subgrupo,
        sexo,
        is_current_season,
        row_number() over (
            partition by
                season,
                liga_id,
                sexo
            order by
                grupo asc,
                subgrupo asc
        ) as rn
    from {{ source('spain', 'division_targets') }}
    where
        is_active
        and collection_mode = 'player_reconstruct'
),

reconstruct_divisions as (
    select
        season,
        season_start_year,
        liga_id,
        liga_code,
        grupo,
        subgrupo,
        sexo,
        is_current_season
    from reconstruct_divisions_ranked
    where rn = 1
),

listapar_ties_unpacked as materialized (
    select
        lw.season,
        rd.season_start_year,
        rd.liga_id,
        rd.liga_code,
        rd.grupo,
        rd.subgrupo,
        rd.sexo,
        rd.is_current_season,
        lw.lunes_semana,
        t.ord as tie_ord,
        {{ jsonb_safe_int('t.value', 'jornada', 'smallint', positive_only=true) }}
            as jornada,
        {{ jsonb_safe_int('t.value', 'home_team_id', 'integer', positive_only=true) }}
            as home_team_id,
        nullif(btrim(t.value ->> 'home_team_name'), '') as home_team_name,
        {{ jsonb_safe_int('t.value', 'away_team_id', 'integer', positive_only=true) }}
            as away_team_id,
        nullif(btrim(t.value ->> 'away_team_name'), '') as away_team_name,
        {{ jsonb_safe_int('t.value', 'home_tie_score', 'smallint') }}
            as home_tie_score,
        {{ jsonb_safe_int('t.value', 'away_tie_score', 'smallint') }}
            as away_tie_score,
        nullif(btrim(t.value ->> 'tie_datetime_raw'), '') as tie_datetime_raw,
        {{ jsonb_safe_iso_date('t.value', 'tie_date_local') }} as tie_date_local,
        case
            when jsonb_typeof(t.value -> 'tie_time_local') <> 'string'
                then null::text
            when btrim(t.value ->> 'tie_time_local') in ('00:00', '00:00:00')
                then null::text
            when
                btrim(t.value ->> 'tie_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then btrim(t.value ->> 'tie_time_local') || ':00'
            when
                btrim(t.value ->> 'tie_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$'
                then btrim(t.value ->> 'tie_time_local')
        end as tie_time_local,
        nullif(btrim(t.value ->> 'ffaa'), '') as ffaa,
        lw.fetched_at
    from {{ source('spain', 'listapar_weeks_raw') }} as lw
    left join {{ source('spain', 'listapar_week_targets') }} as lwt
        on
            lw.season = lwt.season
            and lw.lunes_semana = lwt.lunes_semana
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(lw.payload -> 'ties') = 'array'
                    then lw.payload -> 'ties'
                else '[]'::jsonb
            end
        ) with ordinality as t (value, ord)
    inner join reconstruct_divisions as rd
        on
            lw.season = rd.season
            and ({{ jsonb_safe_int('t.value', 'liga_id', 'smallint') }}) = rd.liga_id
            and upper(btrim(coalesce(t.value ->> 'sexo', ''))) = rd.sexo
    where
        lwt.is_active is distinct from false
        and jsonb_typeof(t.value) = 'object'
),

listapar_ties_ranked as (
    select
        lt.*,
        row_number() over (
            partition by
                lt.season,
                lt.sexo,
                lt.jornada,
                lt.home_team_id,
                lt.away_team_id
            order by
                (lt.home_tie_score is not null and lt.away_tie_score is not null) desc,
                lt.lunes_semana desc,
                lt.fetched_at desc,
                lt.tie_ord asc
        ) as rn
    from listapar_ties_unpacked as lt
    where
        lt.jornada is not null
        and lt.home_team_id is not null
        and lt.away_team_id is not null
),

listapar_ties as (
    select
        season,
        season_start_year,
        liga_id,
        liga_code,
        grupo,
        subgrupo,
        sexo,
        jornada,
        'player_reconstruct'::text as collection_mode,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,
        home_tie_score,
        away_tie_score,
        -- Blank-score historical listapar ties have 0 played rubbers (admin
        -- forfeits) and must classify as Walkover rather than Finished.
        case
            when home_tie_score is not null and away_tie_score is not null
                then 'Finished'::text
            when not is_current_season then 'Walkover'::text
            else 'Scheduled'::text
        end as tie_state,
        false as is_admin_override,
        tie_datetime_raw,
        tie_date_local,
        tie_time_local,
        ffaa,
        null::text as upstream_acta_ref,
        null::integer as upstream_partido_id,
        null::text as venue_raw,
        null::text as umpire_raw,
        null::text as notes_raw,
        null::boolean as inner_sides_swapped,
        null::boolean as abc_is_home,
        fetched_at
    from listapar_ties_ranked
    where rn = 1
),

combined as (
    select * from jornada_ties
    union all
    select * from listapar_ties
),

timed as (
    select
        c.*,
        c.season
        || ':'
        || c.liga_id::text
        || ':'
        || c.grupo::text
        || ':'
        || c.sexo
        || ':j'
        || c.jornada::text
        || ':'
        || c.home_team_id::text
        || '-'
        || c.away_team_id::text as tie_id,
        case
            when c.tie_date_local is not null and c.tie_time_local is not null
                then (c.tie_date_local::text || ' ' || c.tie_time_local)::timestamp
            when c.tie_date_local is not null
                then c.tie_date_local::timestamp + interval '12 hours'
        end as match_datetime_local
    from combined as c
)

select
    t.tie_id,
    case t.sexo
        when 'M' then 'superdivision-men-' || t.season
        when 'F' then 'superdivision-women-' || t.season
    end as source_event_id,
    t.season,
    t.season_start_year,
    t.liga_id,
    t.liga_code,
    t.grupo,
    t.subgrupo,
    t.sexo,
    case t.sexo
        when 'M' then 'men'::text
        when 'F' then 'women'::text
    end as gender_category,
    t.collection_mode,
    t.jornada,
    case t.liga_id
        when 1 then 'J' || t.jornada::text
        when 11 then 'PLAYOFF_J' || t.jornada::text
        when 12 then 'DESCENSO_J' || t.jornada::text
    end as raw_round_token,
    case t.liga_id
        when 1 then 'LEAGUE'::text
        when 11 then 'PLAYOFF'::text
        when 12 then 'PLACEMENT'::text
    end as round_code,
    case t.liga_id
        when 1 then 'Jornada ' || t.jornada::text
        when 11 then 'Play-Off Título - Jornada ' || t.jornada::text
        when 12 then 'Play-Off Descenso - Jornada ' || t.jornada::text
    end as round_name,
    case t.liga_id
        when 1 then 'league'::text
        when 11 then 'knockout'::text
        when 12 then 'placement'::text
    end as round_stage,
    case t.liga_id
        when 1 then 20::smallint
        when 11 then 70::smallint
        when 12 then 110::smallint
    end as round_order,
    t.tie_datetime_raw,
    t.tie_date_local as match_date_local,
    t.tie_time_local as match_time_local,
    t.match_datetime_local,
    (t.match_datetime_local at time zone 'Europe/Madrid') as match_start_utc,
    t.home_team_id,
    coalesce(t.home_team_name, ht.team_name) as home_team_name,
    t.away_team_id,
    coalesce(t.away_team_name, awt.team_name) as away_team_name,
    t.home_tie_score,
    t.away_tie_score,
    case
        when
            t.tie_state in ('Finished', 'Walkover')
            and t.home_tie_score is not null
            and t.away_tie_score is not null
            then
                case
                    when t.home_tie_score > t.away_tie_score then 'Home'::text
                    when t.away_tie_score > t.home_tie_score then 'Away'::text
                    else 'Draw'::text
                end
    end as winner_side,
    t.tie_state,
    t.is_admin_override,
    t.ffaa,
    t.upstream_acta_ref,
    t.upstream_partido_id,
    t.venue_raw,
    t.umpire_raw,
    t.notes_raw,
    t.inner_sides_swapped,
    t.abc_is_home,
    ht.table_model as home_table_model,
    ht.ball_model as home_ball_model,
    ht.venue_name,
    ht.venue_address,
    ht.venue_city,
    ht.venue_province,
    t.fetched_at
from timed as t
left join {{ ref('stg_spain__teams') }} as ht
    on
        t.season = ht.season
        and t.home_team_id = ht.team_id
left join {{ ref('stg_spain__teams') }} as awt
    on
        t.season = awt.season
        and t.away_team_id = awt.team_id
