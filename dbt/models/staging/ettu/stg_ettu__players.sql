{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack distinct ETTU players appearing in matches/rubbers (excluding the
-- dummy 'Bye' slot), enriched with event_participants_raw metadata fallback.
-- Separates real ITTF IDs (90000..599999) from ETTU internal club license IDs
-- (600000+) and maps the selected country_name to 3-letter IOC country_code
-- in the outer query so country_name and country_code stay coupled.
with rubber_player_ids as (
    select home_player_1_id as player_id from {{ ref('stg_ettu__rubbers') }}
    where home_player_1_id is not null
    union
    select home_player_2_id as player_id from {{ ref('stg_ettu__rubbers') }}
    where home_player_2_id is not null
    union
    select away_player_1_id as player_id from {{ ref('stg_ettu__rubbers') }}
    where away_player_1_id is not null
    union
    select away_player_2_id as player_id from {{ ref('stg_ettu__rubbers') }}
    where away_player_2_id is not null
),

match_appearances as (
    -- Sub-match player appearances
    select
        btrim(pd.value ->> 'user_role_id') as player_id,
        1::smallint as source_rank,
        e.start_date as event_start_date,
        c.event_id,
        c.gender_category as category_gender,
        nullif(
            btrim(regexp_replace(coalesce(pd.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as raw_name,
        nullif(btrim(pd.value -> 'meta_data' ->> 'license_id'), '') as license_id,
        case
            when
                btrim(coalesce(pd.value -> 'detail_data' ->> 'european_rank', ''))
                ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'european_rank'))::integer
        end as european_rank,
        case
            when btrim(coalesce(pd.value -> 'detail_data' ->> 'world_rank', '')) ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'world_rank'))::integer
        end as world_rank,
        (
            select
                nullif(
                    btrim(
                        regexp_replace(coalesce(par.value ->> 'parent_name', ''), '\s+', ' ', 'g')
                    ),
                    ''
                )
            from
                jsonb_array_elements(
                    case
                        when jsonb_typeof(pd.value -> 'parent_details') = 'array'
                            then pd.value -> 'parent_details'
                        else '[]'::jsonb
                    end
                ) with ordinality as par (value, ord)
            where
                jsonb_typeof(par.value) = 'object'
                and lower(btrim(coalesce(par.value ->> 'role_name', ''))) = 'club'
                and nullif(btrim(coalesce(par.value ->> 'parent_name', '')), '') is not null
            order by par.ord asc
            limit 1
        ) as club_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(pd.value -> 'meta_data' ->> 'country', ''),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as country_name,
        coalesce(
            nullif(btrim(pd.value ->> 'gender'), ''),
            nullif(btrim(pd.value -> 'meta_data' ->> 'gender'), ''),
            nullif(btrim(pd.value ->> 'gender_id'), '')
        ) as raw_gender,
        r.fetched_at
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
    inner join {{ ref('stg_ettu__events') }} as e
        on c.event_id = e.event_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.value -> 'sub_matches') = 'array'
                    then m.value -> 'sub_matches'
                else '[]'::jsonb
            end
        ) as sm (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sm.value -> 'participants') = 'array'
                    then sm.value -> 'participants'
                else '[]'::jsonb
            end
        ) as side (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(side.value -> 'participant_details') = 'array'
                    then side.value -> 'participant_details'
                else '[]'::jsonb
            end
        ) as pd (value)
    where
        jsonb_typeof(m.value) = 'object'
        and jsonb_typeof(sm.value) = 'object'
        and jsonb_typeof(side.value) = 'object'
        and jsonb_typeof(pd.value) = 'object'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
        and (
            sm.value -> 'is_deleted' is null
            or jsonb_typeof(sm.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(sm.value -> 'is_deleted') = 'boolean'
                and not (sm.value ->> 'is_deleted')::boolean
            )
        )
        and btrim(coalesce(pd.value ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'

    union all

    -- Standalone non-team match player appearances
    select
        btrim(pd.value ->> 'user_role_id') as player_id,
        1::smallint as source_rank,
        e.start_date as event_start_date,
        c.event_id,
        c.gender_category as category_gender,
        nullif(
            btrim(regexp_replace(coalesce(pd.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as raw_name,
        nullif(btrim(pd.value -> 'meta_data' ->> 'license_id'), '') as license_id,
        case
            when
                btrim(coalesce(pd.value -> 'detail_data' ->> 'european_rank', ''))
                ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'european_rank'))::integer
        end as european_rank,
        case
            when btrim(coalesce(pd.value -> 'detail_data' ->> 'world_rank', '')) ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'world_rank'))::integer
        end as world_rank,
        (
            select
                nullif(
                    btrim(
                        regexp_replace(coalesce(par.value ->> 'parent_name', ''), '\s+', ' ', 'g')
                    ),
                    ''
                )
            from
                jsonb_array_elements(
                    case
                        when jsonb_typeof(pd.value -> 'parent_details') = 'array'
                            then pd.value -> 'parent_details'
                        else '[]'::jsonb
                    end
                ) with ordinality as par (value, ord)
            where
                jsonb_typeof(par.value) = 'object'
                and lower(btrim(coalesce(par.value ->> 'role_name', ''))) = 'club'
                and nullif(btrim(coalesce(par.value ->> 'parent_name', '')), '') is not null
            order by par.ord asc
            limit 1
        ) as club_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(pd.value -> 'meta_data' ->> 'country', ''),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as country_name,
        coalesce(
            nullif(btrim(pd.value ->> 'gender'), ''),
            nullif(btrim(pd.value -> 'meta_data' ->> 'gender'), ''),
            nullif(btrim(pd.value ->> 'gender_id'), '')
        ) as raw_gender,
        r.fetched_at
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
    inner join {{ ref('stg_ettu__events') }} as e
        on c.event_id = e.event_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.value -> 'participants') = 'array'
                    then m.value -> 'participants'
                else '[]'::jsonb
            end
        ) as side (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(side.value -> 'participant_details') = 'array'
                    then side.value -> 'participant_details'
                else '[]'::jsonb
            end
        ) as pd (value)
    where
        c.discipline <> 'team'
        and jsonb_typeof(m.value) = 'object'
        and jsonb_typeof(side.value) = 'object'
        and jsonb_typeof(pd.value) = 'object'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
        and (
            jsonb_typeof(m.value -> 'sub_matches') <> 'array'
            or jsonb_array_length(m.value -> 'sub_matches') = 0
        )
        and btrim(coalesce(pd.value ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
),

roster_fallback as (
    select
        btrim(pd.value ->> 'user_role_id') as player_id,
        2::smallint as source_rank,
        e.start_date as event_start_date,
        ep.event_id,
        null::text as category_gender,
        nullif(
            btrim(regexp_replace(coalesce(pd.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as raw_name,
        nullif(btrim(pd.value -> 'meta_data' ->> 'license_id'), '') as license_id,
        case
            when
                btrim(coalesce(pd.value -> 'detail_data' ->> 'european_rank', ''))
                ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'european_rank'))::integer
        end as european_rank,
        case
            when btrim(coalesce(pd.value -> 'detail_data' ->> 'world_rank', '')) ~ '^[1-9][0-9]*$'
                then (btrim(pd.value -> 'detail_data' ->> 'world_rank'))::integer
        end as world_rank,
        (
            select
                nullif(
                    btrim(
                        regexp_replace(coalesce(par.value ->> 'parent_name', ''), '\s+', ' ', 'g')
                    ),
                    ''
                )
            from
                jsonb_array_elements(
                    case
                        when jsonb_typeof(pd.value -> 'parent_details') = 'array'
                            then pd.value -> 'parent_details'
                        else '[]'::jsonb
                    end
                ) with ordinality as par (value, ord)
            where
                jsonb_typeof(par.value) = 'object'
                and lower(btrim(coalesce(par.value ->> 'role_name', ''))) = 'club'
                and nullif(btrim(coalesce(par.value ->> 'parent_name', '')), '') is not null
            order by par.ord asc
            limit 1
        ) as club_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(pd.value -> 'meta_data' ->> 'country', ''),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as country_name,
        coalesce(
            nullif(btrim(pd.value ->> 'gender'), ''),
            nullif(btrim(pd.value -> 'meta_data' ->> 'gender'), ''),
            nullif(btrim(pd.value ->> 'gender_id'), '')
        ) as raw_gender,
        ep.fetched_at
    from {{ source('ettu', 'event_participants_raw') }} as ep
    inner join {{ ref('stg_ettu__events') }} as e
        on ep.event_id = e.event_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ep.payload -> 'data' -> 'participants') = 'array'
                    then ep.payload -> 'data' -> 'participants'
                else '[]'::jsonb
            end
        ) as item (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(item.value -> 'event_participant_details') = 'array'
                    then item.value -> 'event_participant_details'
                else '[]'::jsonb
            end
        ) as pd (value)
    where
        jsonb_typeof(item.value) = 'object'
        and jsonb_typeof(pd.value) = 'object'
        and btrim(coalesce(pd.value ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
),

all_observations as (
    select * from match_appearances
    union all
    select * from roster_fallback
),

scoped_observations as (
    select
        o.player_id,
        o.source_rank,
        o.event_start_date,
        o.event_id,
        o.raw_name,
        nullif(
            btrim(regexp_replace(coalesce(o.raw_name, ''), '\s+\^$', '')),
            ''
        ) as clean_name,
        o.license_id,
        o.european_rank,
        o.world_rank,
        o.club_name,
        o.country_name,
        case
            when lower(coalesce(o.raw_gender, '')) in ('male', 'm', '1') then 'M'
            when lower(coalesce(o.raw_gender, '')) in ('female', 'f', '2') then 'F'
            when o.category_gender = 'men' then 'M'
            when o.category_gender = 'women' then 'F'
        end as gender,
        o.fetched_at
    from all_observations as o
    inner join rubber_player_ids as rpi
        on o.player_id = rpi.player_id
),

compiled as (
    select
        so.player_id,
        so.player_id::bigint as player_id_num,
        (
            array_agg(
                so.clean_name
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.clean_name asc
            ) filter (where so.clean_name is not null)
        )[1] as player_name,
        (
            array_agg(
                so.raw_name
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.raw_name asc
            ) filter (where so.raw_name is not null)
        )[1] as raw_name,
        (
            array_agg(
                so.gender
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.gender asc
            ) filter (where so.gender is not null)
        )[1] as gender,
        (
            array_agg(
                so.license_id
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.license_id asc
            ) filter (
                where so.license_id ~ '^[0-9]{5,6}$'
                and so.license_id::bigint between 90000 and 599999
            )
        )[1] as ittf_id,
        count(distinct so.license_id) filter (
            where so.license_id ~ '^[0-9]{5,6}$'
            and so.license_id::bigint between 90000 and 599999
        )::integer as ittf_id_count,
        (
            array_agg(
                so.license_id
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.license_id asc
            ) filter (
                where so.license_id ~ '^[0-9]+$'
                and so.license_id::bigint >= 600000
            )
        )[1] as ettu_license_id,
        coalesce(
            bool_or(
                so.license_id is not null
                and not (
                    so.license_id ~ '^[0-9]{5,6}$'
                    and so.license_id::bigint between 90000 and 599999
                )
                and not (
                    so.license_id ~ '^[0-9]+$'
                    and so.license_id::bigint >= 600000
                )
            ),
            false
        ) as has_unclassified_license_id,
        string_agg(
            distinct so.license_id,
            ','
            order by so.license_id asc
        ) filter (where so.license_id is not null) as raw_license_ids,
        (
            array_agg(
                so.country_name
                order by
                    so.source_rank asc,
                    so.event_start_date desc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.country_name asc
            ) filter (where so.country_name is not null)
        )[1] as country_name,
        (
            array_agg(
                so.european_rank
                order by
                    so.event_start_date desc,
                    so.source_rank asc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.european_rank asc
            ) filter (where so.european_rank is not null)
        )[1] as latest_european_rank,
        (
            array_agg(
                so.world_rank
                order by
                    so.event_start_date desc,
                    so.source_rank asc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.world_rank asc
            ) filter (where so.world_rank is not null)
        )[1] as latest_world_rank,
        (
            array_agg(
                so.club_name
                order by
                    so.event_start_date desc,
                    so.source_rank asc,
                    so.event_id desc,
                    so.fetched_at desc,
                    so.club_name asc
            ) filter (where so.club_name is not null)
        )[1] as latest_club_name,
        coalesce(
            max(so.event_start_date) filter (where so.source_rank = 1),
            max(so.event_start_date)
        ) as latest_event_start_date,
        count(distinct so.event_id) filter (where so.source_rank = 1)::integer
            as match_event_count,
        max(so.fetched_at) as latest_fetched_at
    from scoped_observations as so
    group by so.player_id
)

select
    c.player_id,
    c.player_id_num,
    c.player_name,
    c.raw_name,
    c.gender,
    c.ittf_id,
    c.ittf_id_count,
    c.ettu_license_id,
    c.has_unclassified_license_id,
    c.raw_license_ids,
    c.country_name,
    case lower(c.country_name)
        when 'albania' then 'ALB'
        when 'algeria' then 'ALG'
        when 'andorra' then 'AND'
        when 'argentina' then 'ARG'
        when 'armenia' then 'ARM'
        when 'australia' then 'AUS'
        when 'austria' then 'AUT'
        when 'azerbaijan' then 'AZE'
        when 'belarus' then 'BLR'
        when 'belgium' then 'BEL'
        when 'bosnia and herzegovina' then 'BIH'
        when 'brazil' then 'BRA'
        when 'bulgaria' then 'BUL'
        when 'canada' then 'CAN'
        when 'chile' then 'CHI'
        when 'china' then 'CHN'
        when 'chinese taipei' then 'TPE'
        when 'colombia' then 'COL'
        when 'croatia' then 'CRO'
        when 'cuba' then 'CUB'
        when 'cyprus' then 'CYP'
        when 'czech republic' then 'CZE'
        when 'czechia' then 'CZE'
        when 'denmark' then 'DEN'
        when 'dominican republic' then 'DOM'
        when 'ecuador' then 'ECU'
        when 'egypt' then 'EGY'
        when 'england' then 'ENG'
        when 'estonia' then 'EST'
        when 'faroe islands' then 'FRO'
        when 'finland' then 'FIN'
        when 'france' then 'FRA'
        when 'georgia' then 'GEO'
        when 'germany' then 'GER'
        when 'gibraltar' then 'GIB'
        when 'great britain' then 'GBR'
        when 'greece' then 'GRE'
        when 'greenland' then 'GRL'
        when 'guernsey' then 'GGY'
        when 'hong kong' then 'HKG'
        when 'hong kong, china' then 'HKG'
        when 'hungary' then 'HUN'
        when 'iceland' then 'ISL'
        when 'india' then 'IND'
        when 'indonesia' then 'INA'
        when 'iran' then 'IRI'
        when 'iran, islamic republic of' then 'IRI'
        when 'ireland' then 'IRL'
        when 'isle of man' then 'IMN'
        when 'israel' then 'ISR'
        when 'italy' then 'ITA'
        when 'japan' then 'JPN'
        when 'jersey' then 'JEY'
        when 'kazakhstan' then 'KAZ'
        when 'korea, republic of' then 'KOR'
        when 'kosovo' then 'KOS'
        when 'latvia' then 'LAT'
        when 'liechtenstein' then 'LIE'
        when 'lithuania' then 'LTU'
        when 'luxembourg' then 'LUX'
        when 'macao' then 'MAC'
        when 'macau' then 'MAC'
        when 'madagascar' then 'MAD'
        when 'malaysia' then 'MAS'
        when 'malta' then 'MLT'
        when 'mexico' then 'MEX'
        when 'moldova' then 'MDA'
        when 'moldova, republic of' then 'MDA'
        when 'monaco' then 'MON'
        when 'montenegro' then 'MNE'
        when 'morocco' then 'MAR'
        when 'netherlands' then 'NED'
        when 'new zealand' then 'NZL'
        when 'nigeria' then 'NGR'
        when 'north macedonia' then 'MKD'
        when 'northern ireland' then 'NIR'
        when 'norway' then 'NOR'
        when 'poland' then 'POL'
        when 'portugal' then 'POR'
        when 'puerto rico' then 'PUR'
        when 'republic of korea' then 'KOR'
        when 'republic of moldova' then 'MDA'
        when 'romania' then 'ROU'
        when 'russia' then 'RUS'
        when 'russian federation' then 'RUS'
        when 'san marino' then 'SMR'
        when 'saudi arabia' then 'KSA'
        when 'scotland' then 'SCO'
        when 'serbia' then 'SRB'
        when 'singapore' then 'SGP'
        when 'slovak republic' then 'SVK'
        when 'slovakia' then 'SVK'
        when 'slovenia' then 'SLO'
        when 'south africa' then 'RSA'
        when 'south korea' then 'KOR'
        when 'spain' then 'ESP'
        when 'sweden' then 'SWE'
        when 'switzerland' then 'SUI'
        when 'taiwan' then 'TPE'
        when 'taiwan, province of china' then 'TPE'
        when 'thailand' then 'THA'
        when 'tunisia' then 'TUN'
        when 'turkey' then 'TUR'
        when 'turkiye' then 'TUR'
        when 'türkiye' then 'TUR'
        when 'ukraine' then 'UKR'
        when 'united arab emirates' then 'UAE'
        when 'united kingdom' then 'GBR'
        when 'united states' then 'USA'
        when 'usa' then 'USA'
        when 'uzbekistan' then 'UZB'
        when 'vietnam' then 'VIE'
        when 'wales' then 'WAL'
    end as country_code,
    c.latest_european_rank,
    c.latest_world_rank,
    c.latest_club_name,
    c.latest_event_start_date,
    c.match_event_count,
    c.latest_fetched_at
from compiled as c
