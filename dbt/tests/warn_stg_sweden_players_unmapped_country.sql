{{ config(
    severity='warn',
    meta={'review_ui_fix': {
        'kind': 'code',
        'hint': 'A ttstat.se Land country code is not recognized as a valid WTT/IOC code. Add its mapping in stg_sweden__players.sql.',
    }},
) }}

-- Warn whenever a ttstat.se player bio has a non-null country_raw whose mapped
-- country_code is NULL or absent from known WTT/IOC codes.
with known_ioc as (
    select distinct country_code as ioc_code
    from {{ ref('int_wtt_player_catalog') }}
    where country_code is not null
    union
    select distinct organization_code as ioc_code
    from {{ ref('int_wtt_player_catalog') }}
    where organization_code is not null
    union
    select distinct ioc_code
    from {{ ref('iso3_to_ioc_country_codes') }}
    where ioc_code is not null
)

select
    p.source_player_id,
    p.player_name,
    p.country_raw,
    p.country_code
from {{ ref('stg_sweden__players') }} as p
left join known_ioc as k
    on p.country_code = k.ioc_code
where
    p.country_raw is not null
    and (p.country_code is null or k.ioc_code is null)
