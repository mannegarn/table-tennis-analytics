{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- One row per Spanish Superdivisión singles player license ID (player_id = lic),
-- strictly scoped to Finished singles rubbers in stg_spain__rubbers and
-- enriched with eqdat= roster metadata (NACIONALIDAD -> IOC country_code,
-- CATEGORIA -> bio_gender) from teams_raw.
-- Cleans both 2021-2023 (GIVEN SURNAME) and 2023-2027 (SURNAME1 SURNAME2, GIVEN)
-- formats: splits on first comma only, replaces remaining commas with spaces,
-- strips standalone XXX and trailing/standalone dots, collapses whitespace, and
-- applies locale-independent smart title-case preserving Spanish accents.
with singles_appearances as materialized (
    select
        r.home_player_1_id as player_id,
        r.home_player_1_raw_name as raw_name,
        r.sexo as gender,
        r.season,
        r.season_start_year,
        r.match_date_local,
        r.home_team_id as team_id,
        r.home_team_name as team_name,
        r.rubber_id,
        r.fetched_at
    from {{ ref('stg_spain__rubbers') }} as r
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null

    union all

    select
        r.away_player_1_id as player_id,
        r.away_player_1_raw_name as raw_name,
        r.sexo as gender,
        r.season,
        r.season_start_year,
        r.match_date_local,
        r.away_team_id as team_id,
        r.away_team_name as team_name,
        r.rubber_id,
        r.fetched_at
    from {{ ref('stg_spain__rubbers') }} as r
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.away_player_1_id is not null
),

singles_player_ids as (
    select distinct player_id
    from singles_appearances
),

ranked_identity as (
    select
        player_id,
        raw_name,
        gender,
        row_number() over (
            partition by player_id
            order by
                (raw_name is not null) desc,
                season_start_year desc nulls last,
                (position(',' in coalesce(raw_name, '')) > 0) desc,
                match_date_local desc nulls last,
                rubber_id desc
        ) as rn
    from singles_appearances
),

best_identity as materialized (
    select
        player_id,
        raw_name,
        gender
    from ranked_identity
    where rn = 1
),

ranked_team as (
    select
        player_id,
        team_id,
        team_name,
        row_number() over (
            partition by player_id
            order by
                (team_name is not null) desc,
                season_start_year desc nulls last,
                match_date_local desc nulls last,
                rubber_id desc
        ) as rn
    from singles_appearances
),

best_team as materialized (
    select
        player_id,
        team_id as latest_team_id,
        team_name as latest_team_name
    from ranked_team
    where rn = 1
),

appearance_stats as materialized (
    select
        player_id,
        min(season_start_year)::smallint as first_season_start_year,
        max(season_start_year)::smallint as latest_season_start_year,
        min(match_date_local) as first_match_date,
        max(match_date_local) as latest_match_date,
        count(*)::integer as singles_rubbers_played,
        max(fetched_at) as fetched_at
    from singles_appearances
    group by player_id
),

roster_unpacked as materialized (
    select
        tr.season,
        case
            when left(tr.season, 4) ~ '^[0-9]{4}$'
                then left(tr.season, 4)::smallint
        end as season_start_year,
        tr.team_id,
        case
            when btrim(coalesce(rp.value ->> 'lic', '')) ~ '^[0-9]{1,12}$'
                then btrim(rp.value ->> 'lic')
        end as player_id,
        nullif(btrim(rp.value ->> 'raw_name'), '') as roster_raw_name,
        nullif(btrim(rp.value ->> 'tipo'), '') as tipo_raw,
        nullif(btrim(rp.value ->> 'categoria'), '') as categoria_raw,
        nullif(btrim(rp.value ->> 'nacionalidad_raw'), '') as nacionalidad_raw,
        tr.fetched_at
    from {{ source('spain', 'teams_raw') }} as tr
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

roster_scoped as materialized (
    select
        ru.player_id,
        ru.season,
        ru.season_start_year,
        ru.team_id,
        ru.roster_raw_name,
        ru.tipo_raw,
        ru.categoria_raw,
        ru.nacionalidad_raw,
        btrim(
            regexp_replace(
                replace(
                    translate(
                        lower(coalesce(ru.nacionalidad_raw, '')),
                        'áàâãäéèêëíìîïñóòôõöúùûüýÁÀÂÃÄÉÈÊËÍÌÎÏÑÓÒÔÕÖÚÙÛÜÝ',
                        'aaaaaeeeeiiiinooooouuuuyaaaaaeeeeiiiinooooouuuuy'
                    ),
                    '.',
                    ''
                ),
                '\s+',
                ' ',
                'g'
            )
        ) as nacionalidad_key,
        case
            when upper(btrim(coalesce(ru.categoria_raw, ''))) ~ '[- ]M$' then 'M'::text
            when upper(btrim(coalesce(ru.categoria_raw, ''))) ~ '[- ]F$' then 'F'::text
        end as bio_gender,
        ru.fetched_at
    from roster_unpacked as ru
    inner join singles_player_ids as sp
        on ru.player_id = sp.player_id
),

ranked_nationality as (
    select
        player_id,
        nacionalidad_raw,
        nacionalidad_key,
        (
            nacionalidad_key in (
                'otro pais ettu',
                'otro pais ext',
                'extranjera',
                'extranjero',
                'comunitaria',
                'comunitario'
            )
        ) as is_generic_foreign_nationality,
        row_number() over (
            partition by player_id
            order by
                (
                    nacionalidad_key not in (
                        'otro pais ettu',
                        'otro pais ext',
                        'extranjera',
                        'extranjero',
                        'comunitaria',
                        'comunitario'
                    )
                ) desc,
                season_start_year desc nulls last,
                fetched_at desc,
                team_id desc
        ) as rn
    from roster_scoped
    where nacionalidad_raw is not null
),

best_nationality as materialized (
    select
        player_id,
        nacionalidad_raw,
        nacionalidad_key,
        is_generic_foreign_nationality
    from ranked_nationality
    where rn = 1
),

ranked_categoria as (
    select
        player_id,
        categoria_raw,
        bio_gender,
        tipo_raw,
        row_number() over (
            partition by player_id
            order by
                season_start_year desc nulls last,
                (bio_gender is not null) desc,
                fetched_at desc,
                team_id desc
        ) as rn
    from roster_scoped
    where categoria_raw is not null
),

best_categoria as materialized (
    select
        player_id,
        categoria_raw,
        bio_gender,
        tipo_raw
    from ranked_categoria
    where rn = 1
),

-- Clean and smart title-case distinct raw names once (~600 names).
distinct_raw_names as (
    select distinct raw_name
    from best_identity
    where raw_name is not null
),

cleaned_lowered as (
    select
        raw_name,
        translate(
            lower(
                btrim(
                    regexp_replace(
                        regexp_replace(
                            regexp_replace(
                                regexp_replace(
                                    replace(
                                        replace(
                                            case
                                                when position(',' in raw_name) > 0
                                                    then
                                                        btrim(
                                                            replace(
                                                                substring(
                                                                    raw_name
                                                                    from
                                                                    position(',' in raw_name) + 1
                                                                ),
                                                                ',',
                                                                ' '
                                                            )
                                                        )
                                                        || ' '
                                                        || btrim(
                                                            left(
                                                                raw_name,
                                                                position(',' in raw_name) - 1
                                                            )
                                                        )
                                                else raw_name
                                            end,
                                            chr(160),
                                            ' '
                                        ),
                                        '´',
                                        ''''
                                    ),
                                    '\yxxx\y',
                                    ' ',
                                    'gi'
                                ),
                                '(^|\s)\.+(\s|$)',
                                ' ',
                                'g'
                            ),
                            '([^[:space:][:digit:][:punct:]]{2})\.+(\s|$)',
                            '\1\2',
                            'g'
                        ),
                        '\s+',
                        ' ',
                        'g'
                    )
                )
            ),
            'ÁÀÂÃÄÅÇĆČĎĐÉÈÊËĘÍÌÎÏŁÑŃÓÒÔÕÖŐŘŚŠŤÚÙÛÜŰÝŹŻŽ',
            'áàâãäåçćčďđéèêëęíìîïłñńóòôõöőřśšťúùûüűýźżž'
        ) as lowered_name
    from distinct_raw_names
),

name_words as (
    select
        cl.raw_name,
        w.word_ord,
        h.hyph_ord,
        h.seg
    from cleaned_lowered as cl
    cross join
        lateral unnest(string_to_array(cl.lowered_name, ' '))
        with ordinality as w (word, word_ord)
    cross join
        lateral unnest(string_to_array(w.word, '-'))
        with ordinality as h (seg, hyph_ord)
    where cl.lowered_name <> ''
),

name_words_cased as (
    select
        raw_name,
        word_ord,
        string_agg(
            case
                when
                    word_ord > 1
                    and hyph_ord = 1
                    and seg in (
                        'de', 'del', 'la', 'las', 'los', 'y',
                        'da', 'do', 'dos', 'das', 'van', 'von'
                    )
                    then seg
                when seg = '' then ''
                else
                    translate(
                        upper(left(seg, 1)),
                        'áàâãäåçćčďđéèêëęíìîïłñńóòôõöőřśšťúùûüűýźżž',
                        'ÁÀÂÃÄÅÇĆČĎĐÉÈÊËĘÍÌÎÏŁÑŃÓÒÔÕÖŐŘŚŠŤÚÙÛÜŰÝŹŻŽ'
                    )
                    || substring(seg from 2)
            end,
            '-'
            order by hyph_ord asc
        ) as cased_word
    from name_words
    group by
        raw_name,
        word_ord
),

cleaned_names as materialized (
    select
        raw_name,
        string_agg(cased_word, ' ' order by word_ord asc) as player_name
    from name_words_cased
    group by raw_name
)

select
    bi.player_id,
    coalesce(cn.player_name, bi.raw_name, 'Player ' || bi.player_id) as player_name,
    bi.raw_name,
    bi.gender,
    bc.categoria_raw,
    bc.bio_gender,
    bc.tipo_raw,
    bn.nacionalidad_raw,
    coalesce(bn.is_generic_foreign_nationality, false) as is_generic_foreign_nationality,
    case bn.nacionalidad_key
        when 'espanola' then 'ESP'
        when 'espanol' then 'ESP'
        when 'espana' then 'ESP'
        when 'albanesa' then 'ALB'
        when 'albanes' then 'ALB'
        when 'alemana' then 'GER'
        when 'aleman' then 'GER'
        when 'andorrana' then 'AND'
        when 'andorrano' then 'AND'
        when 'argelina' then 'ALG'
        when 'argelino' then 'ALG'
        when 'argentina' then 'ARG'
        when 'argentino' then 'ARG'
        when 'armenia' then 'ARM'
        when 'armenio' then 'ARM'
        when 'australiana' then 'AUS'
        when 'australiano' then 'AUS'
        when 'austriaca' then 'AUT'
        when 'austriaco' then 'AUT'
        when 'azerbaiyana' then 'AZE'
        when 'azerbaiyano' then 'AZE'
        when 'belga' then 'BEL'
        when 'bielorrusa' then 'BLR'
        when 'bielorruso' then 'BLR'
        when 'boliviana' then 'BOL'
        when 'boliviano' then 'BOL'
        when 'bosnia' then 'BIH'
        when 'bosnio' then 'BIH'
        when 'brasilena' then 'BRA'
        when 'brasileno' then 'BRA'
        when 'britanica' then 'GBR'
        when 'britanico' then 'GBR'
        when 'bulgara' then 'BUL'
        when 'bulgaro' then 'BUL'
        when 'camerunesa' then 'CMR'
        when 'camerunes' then 'CMR'
        when 'canadiense' then 'CAN'
        when 'checa' then 'CZE'
        when 'checo' then 'CZE'
        when 'chilena' then 'CHI'
        when 'chileno' then 'CHI'
        when 'china' then 'CHN'
        when 'chino' then 'CHN'
        when 'chipriota' then 'CYP'
        when 'colombiana' then 'COL'
        when 'colombiano' then 'COL'
        when 'coreana' then 'KOR'
        when 'coreano' then 'KOR'
        when 'costarricense' then 'CRC'
        when 'croata' then 'CRO'
        when 'cubana' then 'CUB'
        when 'cubano' then 'CUB'
        when 'danesa' then 'DEN'
        when 'danes' then 'DEN'
        when 'dominicana' then 'DOM'
        when 'dominicano' then 'DOM'
        when 'ecuatoriana' then 'ECU'
        when 'ecuatoriano' then 'ECU'
        when 'egipcia' then 'EGY'
        when 'egipcio' then 'EGY'
        when 'escocesa' then 'SCO'
        when 'escoces' then 'SCO'
        when 'eslovaca' then 'SVK'
        when 'eslovaco' then 'SVK'
        when 'eslovena' then 'SLO'
        when 'esloveno' then 'SLO'
        when 'estadounidense' then 'USA'
        when 'estona' then 'EST'
        when 'estonia' then 'EST'
        when 'estonio' then 'EST'
        when 'filipina' then 'PHI'
        when 'filipino' then 'PHI'
        when 'finlandesa' then 'FIN'
        when 'finlandes' then 'FIN'
        when 'francesa' then 'FRA'
        when 'frances' then 'FRA'
        when 'galesa' then 'WAL'
        when 'gales' then 'WAL'
        when 'georgiana' then 'GEO'
        when 'georgiano' then 'GEO'
        when 'griega' then 'GRE'
        when 'griego' then 'GRE'
        when 'guatemalteca' then 'GUA'
        when 'guatemalteco' then 'GUA'
        when 'holandesa' then 'NED'
        when 'holandes' then 'NED'
        when 'hondurena' then 'HON'
        when 'hondureno' then 'HON'
        when 'hongkonesa' then 'HKG'
        when 'hongkones' then 'HKG'
        when 'hungara' then 'HUN'
        when 'hungaro' then 'HUN'
        when 'india' then 'IND'
        when 'indio' then 'IND'
        when 'indu' then 'IND'
        when 'indonesia' then 'INA'
        when 'indonesio' then 'INA'
        when 'inglesa' then 'ENG'
        when 'ingles' then 'ENG'
        when 'irani' then 'IRI'
        when 'irlandesa' then 'IRL'
        when 'irlandes' then 'IRL'
        when 'islandesa' then 'ISL'
        when 'islandes' then 'ISL'
        when 'israeli' then 'ISR'
        when 'italiana' then 'ITA'
        when 'italiano' then 'ITA'
        when 'japonesa' then 'JPN'
        when 'japones' then 'JPN'
        when 'kazaja' then 'KAZ'
        when 'kazajo' then 'KAZ'
        when 'letona' then 'LAT'
        when 'letonia' then 'LAT'
        when 'leton' then 'LAT'
        when 'lituana' then 'LTU'
        when 'lituano' then 'LTU'
        when 'luxemburguesa' then 'LUX'
        when 'luxemburgues' then 'LUX'
        when 'macedonia' then 'MKD'
        when 'macedonio' then 'MKD'
        when 'malasia' then 'MAS'
        when 'malasio' then 'MAS'
        when 'malaya' then 'MAS'
        when 'malayo' then 'MAS'
        when 'maltesa' then 'MLT'
        when 'maltes' then 'MLT'
        when 'marroqui' then 'MAR'
        when 'mejicana' then 'MEX'
        when 'mejicano' then 'MEX'
        when 'mexicana' then 'MEX'
        when 'mexicano' then 'MEX'
        when 'moldava' then 'MDA'
        when 'moldavo' then 'MDA'
        when 'monegasca' then 'MON'
        when 'monegasco' then 'MON'
        when 'montenegrina' then 'MNE'
        when 'montenegrino' then 'MNE'
        when 'neerlandesa' then 'NED'
        when 'neerlandes' then 'NED'
        when 'neozelandesa' then 'NZL'
        when 'neozelandes' then 'NZL'
        when 'nigeriana' then 'NGR'
        when 'nigeriano' then 'NGR'
        when 'norcoreana' then 'PRK'
        when 'norcoreano' then 'PRK'
        when 'norteamericana' then 'USA'
        when 'norteamericano' then 'USA'
        when 'noruega' then 'NOR'
        when 'noruego' then 'NOR'
        when 'panamena' then 'PAN'
        when 'panameno' then 'PAN'
        when 'paraguaya' then 'PAR'
        when 'paraguayo' then 'PAR'
        when 'peruana' then 'PER'
        when 'peruano' then 'PER'
        when 'polaca' then 'POL'
        when 'polaco' then 'POL'
        when 'portuguesa' then 'POR'
        when 'portugues' then 'POR'
        when 'puertoriquena' then 'PUR'
        when 'puertoriqueno' then 'PUR'
        when 'puertorriquena' then 'PUR'
        when 'puertorriqueno' then 'PUR'
        when 'rumana' then 'ROU'
        when 'rumano' then 'ROU'
        when 'rusa' then 'RUS'
        when 'ruso' then 'RUS'
        when 'salvadorena' then 'ESA'
        when 'salvadoreno' then 'ESA'
        when 'senegalesa' then 'SEN'
        when 'senegales' then 'SEN'
        when 'serbia' then 'SRB'
        when 'serbio' then 'SRB'
        when 'singapurense' then 'SGP'
        when 'sudafricana' then 'RSA'
        when 'sudafricano' then 'RSA'
        when 'sueca' then 'SWE'
        when 'sueco' then 'SWE'
        when 'suiza' then 'SUI'
        when 'suizo' then 'SUI'
        when 'surcoreana' then 'KOR'
        when 'surcoreano' then 'KOR'
        when 'tailandesa' then 'THA'
        when 'tailandes' then 'THA'
        when 'taiwanesa' then 'TPE'
        when 'taiwanes' then 'TPE'
        when 'tunecina' then 'TUN'
        when 'tunecino' then 'TUN'
        when 'turca' then 'TUR'
        when 'turco' then 'TUR'
        when 'ucraniana' then 'UKR'
        when 'ucraniano' then 'UKR'
        when 'uruguaya' then 'URU'
        when 'uruguayo' then 'URU'
        when 'uzbeka' then 'UZB'
        when 'uzbeko' then 'UZB'
        when 'venezolana' then 'VEN'
        when 'venezolano' then 'VEN'
        when 'vietnamita' then 'VIE'
    end as country_code,
    bt.latest_team_id,
    bt.latest_team_name,
    ast.first_season_start_year,
    ast.latest_season_start_year,
    ast.first_match_date,
    ast.latest_match_date,
    ast.singles_rubbers_played,
    ast.fetched_at
from best_identity as bi
inner join appearance_stats as ast
    on bi.player_id = ast.player_id
left join best_team as bt
    on bi.player_id = bt.player_id
left join best_nationality as bn
    on bi.player_id = bn.player_id
left join best_categoria as bc
    on bi.player_id = bc.player_id
left join cleaned_names as cn
    on bi.raw_name = cn.raw_name
