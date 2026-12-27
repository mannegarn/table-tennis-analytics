{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A player_reconstruct rubber failed to match exactly 1 listapar tie '
        '(missing team mapping, unmatched tie, tie fan-out, or missing staged '
        'rubber). Check stg_spain__rubbers.sql and ingest_spain raw tables.'
    )
}}) }}

-- Assert 0 unmatched rubbers and 0 tie fan-out on player_reconstruct seasons:
-- every distinct Superdivisión rubber in player_histories_raw must resolve both
-- teams uniquely, map to a valid 1..6 slot pair, match exactly 1 tie in
-- stg_spain__ties, and appear in stg_spain__rubbers.
with reconstruct_division_targets as (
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

standings_teams as materialized (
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

rankings_raw as materialized (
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

rankings_player_team as (
    select
        r.season,
        r.liga_id,
        r.grupo,
        r.sexo,
        r.lic,
        min(st.team_id) as team_id
    from rankings_raw as r
    inner join standings_teams as st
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

roster_raw as materialized (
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
    inner join standings_teams as st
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

roster_player_team as (
    select
        season,
        liga_id,
        grupo,
        sexo,
        lic,
        min(team_id) as team_id
    from roster_raw
    where lic is not null
    group by
        season,
        liga_id,
        grupo,
        sexo,
        lic
    having count(distinct team_id) = 1
),

player_team as materialized (
    select
        coalesce(rk.season, rs.season) as season,
        coalesce(rk.liga_id, rs.liga_id) as liga_id,
        coalesce(rk.grupo, rs.grupo) as grupo,
        coalesce(rk.sexo, rs.sexo) as sexo,
        coalesce(rk.lic, rs.lic) as lic,
        coalesce(rk.team_id, rs.team_id) as team_id
    from rankings_player_team as rk
    full outer join roster_player_team as rs
        on
            rk.season = rs.season
            and rk.liga_id = rs.liga_id
            and rk.grupo = rs.grupo
            and rk.sexo = rs.sexo
            and rk.lic = rs.lic
),

distinct_rubbers as materialized (
    select distinct
        ph.season,
        rd.liga_id,
        rd.grupo,
        rd.sexo,
        {{ jsonb_safe_int('r.value', 'jornada', 'smallint', positive_only=true) }}
            as jornada,
        nullif(upper(btrim(r.value ->> 'slot_abc')), '') as slot_abc,
        nullif(upper(btrim(r.value ->> 'slot_xyz')), '') as slot_xyz,
        case
            when btrim(coalesce(r.value ->> 'abc_lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'abc_lic')
        end as abc_lic,
        case
            when btrim(coalesce(r.value ->> 'xyz_lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(r.value ->> 'xyz_lic')
        end as xyz_lic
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

rubbers_with_teams as materialized (
    select
        dr.season,
        dr.liga_id,
        dr.grupo,
        dr.sexo,
        dr.jornada,
        dr.abc_lic,
        dr.xyz_lic,
        dr.slot_abc,
        dr.slot_xyz,
        ta.team_id as team_abc_id,
        tx.team_id as team_xyz_id,
        case
            when ta.team_id is not null and tx.team_id is not null
                then least(ta.team_id, tx.team_id)
        end as team_low_id,
        case
            when ta.team_id is not null and tx.team_id is not null
                then greatest(ta.team_id, tx.team_id)
        end as team_high_id,
        case
            when dr.slot_abc = 'A' and dr.slot_xyz = 'Y' then 1::smallint
            when dr.slot_abc = 'B' and dr.slot_xyz = 'X' then 2::smallint
            when dr.slot_abc = 'C' and dr.slot_xyz = 'Z' then 3::smallint
            when dr.slot_abc = 'A' and dr.slot_xyz = 'X' then 4::smallint
            when dr.slot_abc = 'C' and dr.slot_xyz = 'Y' then 5::smallint
            when dr.slot_abc = 'B' and dr.slot_xyz = 'Z' then 6::smallint
        end as rubber_number
    from distinct_rubbers as dr
    left join player_team as ta
        on
            dr.season = ta.season
            and dr.liga_id = ta.liga_id
            and dr.grupo = ta.grupo
            and dr.sexo = ta.sexo
            and dr.abc_lic = ta.lic
    left join player_team as tx
        on
            dr.season = tx.season
            and dr.liga_id = tx.liga_id
            and dr.grupo = tx.grupo
            and dr.sexo = tx.sexo
            and dr.xyz_lic = tx.lic
),

reconstruct_ties as materialized (
    select
        tie_id,
        season,
        liga_id,
        grupo,
        sexo,
        jornada,
        least(home_team_id, away_team_id) as team_low_id,
        greatest(home_team_id, away_team_id) as team_high_id
    from {{ ref('stg_spain__ties') }}
    where collection_mode = 'player_reconstruct'
),

matched as (
    select
        rwt.season,
        rwt.liga_id,
        rwt.grupo,
        rwt.sexo,
        rwt.jornada,
        rwt.abc_lic,
        rwt.xyz_lic,
        rwt.slot_abc,
        rwt.slot_xyz,
        rwt.team_abc_id,
        rwt.team_xyz_id,
        rwt.rubber_number,
        count(t.tie_id)::integer as matched_tie_count,
        min(t.tie_id) as matched_tie_id
    from rubbers_with_teams as rwt
    left join reconstruct_ties as t
        on
            rwt.season = t.season
            and rwt.liga_id = t.liga_id
            and rwt.grupo = t.grupo
            and rwt.sexo = t.sexo
            and rwt.jornada = t.jornada
            and rwt.team_low_id = t.team_low_id
            and rwt.team_high_id = t.team_high_id
    group by
        rwt.season,
        rwt.liga_id,
        rwt.grupo,
        rwt.sexo,
        rwt.jornada,
        rwt.abc_lic,
        rwt.xyz_lic,
        rwt.slot_abc,
        rwt.slot_xyz,
        rwt.team_abc_id,
        rwt.team_xyz_id,
        rwt.rubber_number
),

checked as (
    select
        m.*,
        case
            when m.team_abc_id is null or m.team_xyz_id is null
                then 'unmapped_player_team'
            when m.rubber_number is null
                then 'invalid_slot_pair'
            when m.matched_tie_count = 0
                then 'unmatched_tie'
            when m.matched_tie_count > 1
                then 'tie_fan_out'
            when sr.rubber_id is null
                then 'missing_from_stg_rubbers'
            when sr.game_state is distinct from 'Finished'
                then 'non_finished_in_stg_rubbers'
        end as violation
    from matched as m
    left join {{ ref('stg_spain__rubbers') }} as sr
        on
            m.matched_tie_count = 1
            and m.rubber_number is not null
            and (m.matched_tie_id || ':r' || m.rubber_number::text) = sr.rubber_id
)

select
    season,
    liga_id,
    grupo,
    sexo,
    jornada,
    abc_lic,
    xyz_lic,
    slot_abc,
    slot_xyz,
    team_abc_id,
    team_xyz_id,
    matched_tie_count,
    matched_tie_id,
    violation
from checked
where violation is not null
