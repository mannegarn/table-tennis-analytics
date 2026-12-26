{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per discovered in-scope UTT season (Season 6 onward), enriched with
-- calendar date bounds and modal host city parsed cleanly from trimmed
-- fixtures_raw place/stadium labels (e.g. 'Ahmedabad' for S6 'EKA Arena:
-- Ahmedabad ', 'Goa' for S7 'Dr Shyama Prasad Mukherjee Indoor Stadium, Goa').
with fixture_items as (
    select
        f.season_number,
        f.fetched_at,
        nullif(btrim(item.value ->> 'slug'), '') as fixture_slug,
        {{ jsonb_safe_iso_timestamptz('item.value', 'date') }} as match_start_utc,
        {{ jsonb_safe_iso_date('item.value', 'date', allow_timestamp_prefix=true) }}
            as match_date_fallback,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'place', ''), '\s+', ' ', 'g')),
            ''
        ) as place_clean,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'stadium', ''), '\s+', ' ', 'g')),
            ''
        ) as stadium_clean
    from {{ source('utt', 'fixtures_raw') }} as f
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(f.payload -> 'data') = 'object'
                    and jsonb_typeof(f.payload -> 'data' -> 'fixturesAndResults') = 'array'
                    then f.payload -> 'data' -> 'fixturesAndResults'
                else '[]'::jsonb
            end
        ) as item (value)
    where
        f.season_number >= 6
        and jsonb_typeof(item.value) = 'object'
),

fixture_parsed as (
    select
        season_number,
        fetched_at,
        fixture_slug,
        coalesce(
            (match_start_utc at time zone 'Asia/Kolkata')::date,
            match_date_fallback
        ) as match_date_local,
        coalesce(
            nullif(btrim(split_part(place_clean, ',', 1)), ''),
            case
                when stadium_clean ~ '[:,]'
                    then nullif(
                        btrim(regexp_replace(stadium_clean, '^.*[:,]\s*', '')),
                        ''
                    )
            end
        ) as parsed_city
    from fixture_items
    where fixture_slug is not null
),

fixture_bounds as (
    select
        season_number,
        count(distinct fixture_slug)::integer as fixture_count,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date,
        max(fetched_at) as fixtures_fetched_at
    from fixture_parsed
    group by season_number
),

season_cities as (
    select distinct on (season_number)
        season_number,
        parsed_city as city
    from (
        select
            season_number,
            parsed_city,
            count(*) as tie_count
        from fixture_parsed
        where parsed_city is not null
        group by
            season_number,
            parsed_city
    ) as city_counts
    order by
        season_number asc,
        tie_count desc,
        parsed_city asc
)

select
    st.season_number,
    'season-' || st.season_number::text as source_event_id,
    nullif(btrim(st.season_document_id), '') as season_document_id,
    st.season_api_id,
    'UTT Season ' || st.season_number::text as event_name,
    coalesce(
        extract(year from fb.start_date),
        extract(year from st.published_at at time zone 'Asia/Kolkata'),
        extract(year from st.discovered_at at time zone 'Asia/Kolkata')
    )::smallint as event_year,
    coalesce(
        extract(year from fb.start_date)::integer::text,
        'season-' || st.season_number::text
    ) as season,
    fb.start_date,
    fb.end_date,
    'India'::text as country,
    sc.city,
    'asia'::text as continent_code,
    st.published_at,
    st.is_active_upstream,
    st.is_current_season,
    coalesce(fb.fixture_count, 0)::integer as fixture_count,
    fb.fixtures_fetched_at,
    st.discovered_at,
    st.updated_at
from {{ source('utt', 'season_targets') }} as st
left join fixture_bounds as fb
    on st.season_number = fb.season_number
left join season_cities as sc
    on st.season_number = sc.season_number
where st.season_number >= 6
