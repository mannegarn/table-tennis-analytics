{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged ITTF-hosted tournament events from ingest_results_ittf.event_targets
-- and champs_raw. Derives host city, country, and continent_code strictly from
-- event metadata and seeds so dbt-results-ittf stays independent of WTT staging.
with base as (
    select
        et.champ_code,
        et.champ_code as source_event_id,
        et.upstream_source,
        et.wtt_event_id,
        et.event_year::smallint as event_year,
        et.event_year::text as season,
        btrim(regexp_replace(et.event_name, '\s+', ' ', 'g')) as event_name,
        et.competition_family,
        nullif(btrim(regexp_replace(coalesce(et.location, ''), '\s+', ' ', 'g')), '')
            as location_raw,
        upper(nullif(btrim(et.logo_country_code), '')) as logo_country_code,
        et.start_date,
        et.end_date,
        et.is_active,
        et.first_seen_at,
        et.last_seen_at,
        c.fetched_at as champ_fetched_at
    from {{ source('results_ittf', 'event_targets') }} as et
    left join {{ source('results_ittf', 'champs_raw') }} as c
        on et.champ_code = c.champ_code
    where et.is_active
),

parsed as (
    select
        b.*,
        case
            when b.location_raw is not null and position(',' in b.location_raw) > 0
                then string_to_array(b.location_raw, ',')
        end as loc_parts,
        iso.country_name as logo_iso_country_name
    from base as b
    left join {{ ref('iso3_to_ioc_country_codes') }} as iso
        on b.logo_country_code = iso.ioc_code
),

location_resolved as (
    select
        p.*,
        coalesce(
            case p.logo_country_code
                when 'ALG' then 'Algeria'::text
                when 'ANG' then 'Angola'::text
                when 'ARG' then 'Argentina'::text
                when 'AUS' then 'Australia'::text
                when 'BAR' then 'Barbados'::text
                when 'BOT' then 'Botswana'::text
                when 'BRA' then 'Brazil'::text
                when 'CAN' then 'Canada'::text
                when 'CGO' then 'Congo'::text
                when 'CHI' then 'Chile'::text
                when 'CHN' then 'China'::text
                when 'CMR' then 'Cameroon'::text
                when 'COD' then 'DR Congo'::text
                when 'COL' then 'Colombia'::text
                when 'CRC' then 'Costa Rica'::text
                when 'CUB' then 'Cuba'::text
                when 'DJI' then 'Djibouti'::text
                when 'DOM' then 'Dominican Republic'::text
                when 'ECU' then 'Ecuador'::text
                when 'EGY' then 'Egypt'::text
                when 'ESA' then 'El Salvador'::text
                when 'ETH' then 'Ethiopia'::text
                when 'GHA' then 'Ghana'::text
                when 'GUA' then 'Guatemala'::text
                when 'GUI' then 'Guinea'::text
                when 'GUY' then 'Guyana'::text
                when 'HKG' then 'Hong Kong, China'::text
                when 'IND' then 'India'::text
                when 'IRQ' then 'Iraq'::text
                when 'JOR' then 'Jordan'::text
                when 'JPN' then 'Japan'::text
                when 'KAZ' then 'Kazakhstan'::text
                when 'KEN' then 'Kenya'::text
                when 'KOR' then 'Korea Republic'::text
                when 'KSA' then 'Saudi Arabia'::text
                when 'LBA' then 'Libya'::text
                when 'MAC' then 'Macao, China'::text
                when 'MAD' then 'Madagascar'::text
                when 'MAR' then 'Morocco'::text
                when 'MEX' then 'Mexico'::text
                when 'NAM' then 'Namibia'::text
                when 'NCL' then 'New Caledonia'::text
                when 'NEP' then 'Nepal'::text
                when 'NGR' then 'Nigeria'::text
                when 'NZL' then 'New Zealand'::text
                when 'OMA' then 'Oman'::text
                when 'PAR' then 'Paraguay'::text
                when 'PER' then 'Peru'::text
                when 'PHI' then 'Philippines'::text
                when 'PNG' then 'Papua New Guinea'::text
                when 'QAT' then 'Qatar'::text
                when 'RSA' then 'South Africa'::text
                when 'RWA' then 'Rwanda'::text
                when 'SGP' then 'Singapore'::text
                when 'SOL' then 'Solomon Islands'::text
                when 'THA' then 'Thailand'::text
                when 'TOG' then 'Togo'::text
                when 'TUN' then 'Tunisia'::text
                when 'UGA' then 'Uganda'::text
                when 'USA' then 'USA'::text
                when 'UZB' then 'Uzbekistan'::text
                when 'VEN' then 'Venezuela'::text
                when 'ZIM' then 'Zimbabwe'::text
            end,
            p.logo_iso_country_name,
            case
                when p.loc_parts is not null
                    then initcap(
                        nullif(
                            btrim(p.loc_parts[array_length(p.loc_parts, 1)]),
                            ''
                        )
                    )
                when lower(coalesce(p.location_raw, '')) = 'kampala'
                    then 'Uganda'::text
                when lower(coalesce(p.location_raw, '')) = 'santo domingo'
                    then 'Dominican Republic'::text
            end
        ) as country,
        case
            when p.loc_parts is not null
                then nullif(
                    btrim(
                        array_to_string(
                            p.loc_parts[1:array_length(p.loc_parts, 1) - 1],
                            ', '
                        )
                    ),
                    ''
                )
            else p.location_raw
        end as city
    from parsed as p
)

select
    champ_code,
    source_event_id,
    upstream_source,
    wtt_event_id,
    event_year,
    season,
    event_name,
    competition_family,
    location_raw as location,
    logo_country_code,
    country,
    city,
    case
        when logo_country_code in (
            'ALG', 'ANG', 'BEN', 'BOT', 'BUR', 'BDI', 'CMR', 'CPV', 'CAF', 'CHA',
            'COM', 'CGO', 'COD', 'CIV', 'DJI', 'EGY', 'GEQ', 'ERI', 'SWZ', 'ETH',
            'GAB', 'GAM', 'GHA', 'GUI', 'GBS', 'KEN', 'LES', 'LBR', 'LBA', 'MAD',
            'MAW', 'MLI', 'MTN', 'MRI', 'MAR', 'MOZ', 'NAM', 'NIG', 'NGR', 'RWA',
            'STP', 'SEN', 'SEY', 'SLE', 'SOM', 'RSA', 'SSD', 'SUD', 'TAN', 'TOG',
            'TUN', 'UGA', 'ZAM', 'ZIM'
        ) then 'africa'::text
        when logo_country_code in (
            'ANT', 'ARG', 'ARU', 'BAH', 'BAR', 'BIZ', 'BER', 'BOL', 'BRA', 'IVB',
            'CAN', 'CAY', 'CHI', 'COL', 'CRC', 'CUB', 'DMA', 'DOM', 'ECU', 'ESA',
            'GRN', 'GUA', 'GUY', 'HAI', 'HON', 'JAM', 'MEX', 'NCA', 'PAN', 'PAR',
            'PER', 'PUR', 'SKN', 'LCA', 'VIN', 'SUR', 'TTO', 'USA', 'URU', 'VEN',
            'ISV'
        ) then 'americas'::text
        when logo_country_code in (
            'AFG', 'BRN', 'BAN', 'BHU', 'BRU', 'CAM', 'CHN', 'TPE', 'HKG', 'IND',
            'INA', 'IRI', 'IRQ', 'JPN', 'JOR', 'KAZ', 'PRK', 'KOR', 'KUW', 'KGZ',
            'LAO', 'LBN', 'MAC', 'MAS', 'MDV', 'MGL', 'MYA', 'NEP', 'OMA', 'PAK',
            'PLE', 'PHI', 'QAT', 'KSA', 'SGP', 'SRI', 'SYR', 'TJK', 'THA', 'TLS',
            'TKM', 'UAE', 'UZB', 'VIE', 'YEM'
        ) then 'asia'::text
        when logo_country_code in (
            'ALB', 'AND', 'ARM', 'AUT', 'AZE', 'BLR', 'BEL', 'BIH', 'BUL', 'CRO',
            'CYP', 'CZE', 'DEN', 'EST', 'FIN', 'FRA', 'GEO', 'GER', 'GBR', 'GRE',
            'HUN', 'ISL', 'IRL', 'ISR', 'ITA', 'KOS', 'LAT', 'LIE', 'LTU', 'LUX',
            'MLT', 'MDA', 'MON', 'MNE', 'NED', 'MKD', 'NOR', 'POL', 'POR', 'ROU',
            'RUS', 'SMR', 'SRB', 'SVK', 'SLO', 'ESP', 'SWE', 'SUI', 'TUR', 'UKR'
        ) then 'europe'::text
        when logo_country_code in (
            'ASA', 'AUS', 'COK', 'FIJ', 'GUM', 'KIR', 'MHL', 'FSM', 'NRU', 'NZL',
            'PLW', 'PNG', 'SAM', 'SOL', 'TGA', 'TUV', 'VAN', 'NCL', 'TAH', 'WLF'
        ) then 'oceania'::text
        when
            coalesce(country, '') ~* (
                '(algeria|cameroon|egypt|ethiopia|ghana|kenya|madagascar|'
                || 'mauritius|morocco|nigeria|rwanda|senegal|south africa|'
                || 'togo|tunisia|uganda)'
            )
            then 'africa'::text
        when
            coalesce(country, '') ~* (
                '(argentina|barbados|bolivia|brazil|canada|chile|colombia|'
                || 'costa rica|cuba|dominican|ecuador|el salvador|guatemala|'
                || 'guyana|jamaica|mexico|panama|paraguay|peru|puerto rico|'
                || 'trinidad|united states|usa|uruguay|venezuela)'
            )
            then 'americas'::text
        when
            coalesce(country, '') ~* (
                '(bahrain|bangladesh|china|chinese taipei|hong kong|india|'
                || 'indonesia|iran|iraq|japan|jordan|kazakhstan|korea|kuwait|'
                || 'kyrgyzstan|lebanon|macao|malaysia|maldives|mongolia|nepal|'
                || 'oman|pakistan|philippines|qatar|saudi|singapore|sri lanka|'
                || 'syria|thailand|uae|united arab emirates|uzbekistan|vietnam)'
            )
            then 'asia'::text
        when
            coalesce(country, '') ~* (
                '(austria|belgium|bosnia|bulgaria|croatia|czech|denmark|'
                || 'england|finland|france|germany|great britain|greece|'
                || 'hungary|italy|luxembourg|netherlands|norway|poland|'
                || 'portugal|romania|serbia|slovakia|slovenia|spain|sweden|'
                || 'switzerland|turkey|turkiye|ukraine)'
            )
            then 'europe'::text
        when
            coalesce(country, '') ~* (
                '(australia|cook islands|fiji|guam|new caledonia|new zealand|'
                || 'papua new guinea|samoa|solomon islands|tahiti|tonga|vanuatu)'
            )
            then 'oceania'::text
        when event_name ~* '(africa|african)' then 'africa'::text
        when
            event_name ~* (
                '(pan\s*am|americas|american|caribbean|latin|bolivarian|'
                || 'odesur|central\s+america|south\s+america|north\s+america)'
            )
            then 'americas'::text
        when event_name ~* '(asia|asian|southeast\s+asia|sea\s+games|arab)' then 'asia'::text
        when event_name ~* '(oceania|pacific)' then 'oceania'::text
        when event_name ~* '(europe|european)' then 'europe'::text
    end as continent_code,
    start_date,
    end_date,
    is_active,
    first_seen_at,
    last_seen_at,
    champ_fetched_at
from location_resolved
