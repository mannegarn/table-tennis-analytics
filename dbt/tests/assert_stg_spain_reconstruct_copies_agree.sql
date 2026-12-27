{{ config(meta={'review_ui_fix': {
    'kind': 'download',
    'command': 'make collect-spain',
    'hint': (
        'A player_reconstruct rubber is missing one player copy or the two '
        'players'' jugador= pages disagree on set/game scores. Re-run '
        'make collect-spain or inspect ingest_spain.player_histories_raw.'
    )
}}) }}

-- Assert that every Superdivisión rubber in player_reconstruct seasons appears
-- on BOTH players' jugador= history pages (copy_count = 2) AND both copies
-- agree identically on set scores and every per-game score pair.
with reconstruct_divisions as (
    select distinct
        season,
        liga_id::smallint as liga_id,
        grupo::smallint as grupo,
        sexo
    from {{ source('spain', 'division_targets') }}
    where
        is_active
        and collection_mode = 'player_reconstruct'
),

raw_copies as materialized (
    select
        ph.season,
        ph.lic as source_page_lic,
        r.ord as row_ord,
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
        end as xyz_lic,
        {{ jsonb_safe_int('r.value', 'abc_sets_won', 'smallint') }} as abc_sets_won,
        {{ jsonb_safe_int('r.value', 'xyz_sets_won', 'smallint') }} as xyz_sets_won,
        case
            when jsonb_typeof(r.value -> 'games') = 'array'
                then r.value -> 'games'
            else '[]'::jsonb
        end as games_json
    from {{ source('spain', 'player_histories_raw') }} as ph
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ph.payload -> 'rubbers') = 'array'
                    then ph.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) with ordinality as r (value, ord)
    inner join reconstruct_divisions as rd
        on
            ph.season = rd.season
            and ({{ jsonb_safe_int('r.value', 'liga_id', 'smallint') }}) = rd.liga_id
            and ({{ jsonb_safe_int('r.value', 'grupo', 'smallint') }}) = rd.grupo
            and upper(btrim(coalesce(r.value ->> 'sexo', ''))) = rd.sexo
    where jsonb_typeof(r.value) = 'object'
),

copies_with_sig as (
    select
        rc.season,
        rc.liga_id,
        rc.grupo,
        rc.sexo,
        rc.jornada,
        rc.abc_lic,
        rc.xyz_lic,
        rc.slot_abc,
        rc.slot_xyz,
        rc.source_page_lic,
        coalesce(rc.abc_sets_won::text, '?')
        || '-'
        || coalesce(rc.xyz_sets_won::text, '?')
        || '|'
        || coalesce(cg.games_sig, '') as score_sig
    from raw_copies as rc
    left join
        lateral (
            select
                string_agg(
                    case
                        when jsonb_typeof(g.value) <> 'array' then 'MALFORMED'
                        when jsonb_array_length(g.value) <> 2 then 'MALFORMED'
                        else
                            btrim(coalesce(g.value ->> 0, '?'))
                            || '-'
                            || btrim(coalesce(g.value ->> 1, '?'))
                    end,
                    ','
                    order by g.ord asc
                ) as games_sig
            from jsonb_array_elements(rc.games_json) with ordinality as g (value, ord)
        ) as cg
        on true
),

grouped as (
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
        count(*)::integer as row_count,
        count(distinct source_page_lic)::integer as copy_count,
        count(distinct score_sig)::integer as distinct_score_sigs,
        string_agg(distinct score_sig, ' ; ' order by score_sig) as score_sigs
    from copies_with_sig
    group by
        season,
        liga_id,
        grupo,
        sexo,
        jornada,
        abc_lic,
        xyz_lic,
        slot_abc,
        slot_xyz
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
    row_count,
    copy_count,
    distinct_score_sigs,
    score_sigs
from grouped
where
    row_count <> 2
    or copy_count <> 2
    or distinct_score_sigs <> 1
