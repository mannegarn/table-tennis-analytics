{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged Multi-Sport Games and European majors singles players unpacked from
-- ingest_multisport.pages_raw.parsed_payload -> 'players' across active
-- non-superseded target pages (1 row per player_id; strictly singles players).
-- Normalizes known Wikipedia ISO3/typo country aliases via an explicit CASE map
-- (never seeds.iso3_to_ioc_country_codes, because BRN in IOC is Bahrain while
-- ISO3 BRN maps to Brunei BRU). When a player appears on multiple pages with
-- different country codes (e.g. ENG on CWG/Euros vs GBR on 2023 European
-- Games), ranks specific home-nation / non-GBR / more-frequent codes
-- deterministically via row_number().
with active_pages as (
    select
        r.page_key,
        t.event_key,
        r.lang,
        r.parsed_payload,
        r.fetched_at,
        e.event_start_date,
        e.event_year
    from {{ source('multisport', 'pages_raw') }} as r
    inner join {{ source('multisport', 'event_targets') }} as t
        on r.page_key = t.page_key
    inner join {{ ref('stg_multisport__events') }} as e
        on t.event_key = e.event_key
    where
        t.is_active
        and t.superseded_by is null
),

players_unpacked as materialized (
    select
        p.page_key,
        p.event_key,
        p.lang,
        p.event_start_date,
        p.event_year,
        p.fetched_at,
        pl.ord as player_ord,
        {{ jsonb_text('pl.value', 'player_id') }} as player_id,
        {{ jsonb_text('pl.value', 'full_name') }} as full_name,
        {{ jsonb_text('pl.value', 'wiki_title') }} as wiki_title,
        upper({{ jsonb_text('pl.value', 'gender') }}) as gender,
        upper({{ jsonb_text('pl.value', 'country_code_raw') }})
            as country_code_raw,
        {{ jsonb_safe_bool('pl.value', 'is_wikilinked', 'false') }}
            as is_wikilinked,
        {{ jsonb_safe_bool('pl.value', 'is_disambiguation_fallback', 'false') }}
            as is_disambiguation_fallback
    from active_pages as p
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.parsed_payload -> 'players') = 'array'
                    then p.parsed_payload -> 'players'
                else '[]'::jsonb
            end
        ) with ordinality as pl (value, ord)
    where jsonb_typeof(pl.value) = 'object'
),

players_normalized as materialized (
    select
        page_key,
        event_key,
        lang,
        event_start_date,
        event_year,
        fetched_at,
        player_ord,
        player_id,
        full_name,
        wiki_title,
        gender,
        country_code_raw,
        case country_code_raw
            when 'BHR' then 'BRN'
            when 'IRN' then 'IRI'
            when 'SVN' then 'SLO'
            when 'SVG' then 'VIN'
            when 'DEU' then 'GER'
            when 'HRV' then 'CRO'
            when 'GRC' then 'GRE'
            when 'DNK' then 'DEN'
            when 'MCO' then 'MON'
            when 'NLD' then 'NED'
            when 'PRT' then 'POR'
            when 'UNK' then null::text
            else country_code_raw
        end as country_code,
        is_wikilinked,
        is_disambiguation_fallback
    from players_unpacked
    where player_id is not null
),

identity_ranked as (
    select
        player_id,
        full_name,
        wiki_title,
        lang,
        gender,
        is_wikilinked,
        is_disambiguation_fallback,
        row_number() over (
            partition by player_id
            order by
                (lang = 'en') desc,
                is_wikilinked desc,
                (not is_disambiguation_fallback) desc,
                event_start_date desc nulls last,
                fetched_at desc,
                page_key asc,
                player_ord asc
        ) as rn
    from players_normalized
),

best_identity as (
    select
        player_id,
        full_name,
        wiki_title,
        lang,
        gender,
        is_wikilinked,
        is_disambiguation_fallback
    from identity_ranked
    where rn = 1
),

country_counts as (
    select
        player_id,
        country_code,
        min(country_code_raw) as country_code_raw,
        count(*)::integer as code_page_count,
        max(event_start_date) as latest_event_date
    from players_normalized
    where country_code is not null
    group by
        player_id,
        country_code
),

country_ranked as (
    select
        player_id,
        country_code,
        country_code_raw,
        row_number() over (
            partition by player_id
            order by
                (
                    country_code in ('ENG', 'SCO', 'WAL', 'NIR', 'GGY', 'JEY', 'IMN')
                ) desc,
                (country_code <> 'GBR') desc,
                code_page_count desc,
                latest_event_date desc nulls last,
                country_code asc
        ) as rn
    from country_counts
),

best_country as (
    select
        player_id,
        country_code,
        country_code_raw
    from country_ranked
    where rn = 1
),

player_stats as (
    select
        player_id,
        count(distinct page_key)::integer as page_count,
        min(event_year)::smallint as first_event_year,
        max(event_year)::smallint as latest_event_year,
        max(fetched_at) as fetched_at
    from players_normalized
    group by player_id
)

select
    bi.player_id,
    bi.full_name,
    bi.wiki_title,
    bi.lang,
    bi.gender,
    bc.country_code_raw,
    bc.country_code,
    bi.is_wikilinked,
    bi.is_disambiguation_fallback,
    ps.page_count,
    ps.first_event_year,
    ps.latest_event_year,
    ps.fetched_at
from best_identity as bi
inner join player_stats as ps
    on bi.player_id = ps.player_id
left join best_country as bc
    on bi.player_id = bc.player_id
