{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack discovered in-scope ETTU events from ingest_ettu.event_targets and
-- extract free-form venue/location/address labels from raw_event.extra_json.
with extra_fields as (
    select
        e.event_id,
        (
            array_agg(
                nullif(
                    btrim(regexp_replace(coalesce(f.value ->> 'field_value', ''), '\s+', ' ', 'g')),
                    ''
                )
                order by
                    case
                        when lower(btrim(coalesce(f.value ->> 'field_title', ''))) = 'venue'
                            then 1
                        else 2
                    end asc,
                    sec.ord asc,
                    f.ord asc
            ) filter (
                where lower(btrim(coalesce(f.value ->> 'field_title', ''))) in ('venue', 'location')
                and nullif(
                    btrim(regexp_replace(coalesce(f.value ->> 'field_value', ''), '\s+', ' ', 'g')),
                    ''
                ) is not null
            )
        )[1] as venue_label,
        (
            array_agg(
                nullif(
                    btrim(regexp_replace(coalesce(f.value ->> 'field_value', ''), '\s+', ' ', 'g')),
                    ''
                )
                order by sec.ord asc, f.ord asc
            ) filter (
                where lower(btrim(coalesce(f.value ->> 'field_title', ''))) = 'address'
                and nullif(
                    btrim(regexp_replace(coalesce(f.value ->> 'field_value', ''), '\s+', ' ', 'g')),
                    ''
                ) is not null
            )
        )[1] as address_label
    from {{ source('ettu', 'event_targets') }} as e
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(e.raw_event -> 'extra_json') = 'array'
                    then e.raw_event -> 'extra_json'
                else '[]'::jsonb
            end
        ) with ordinality as sec (value, ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(sec.value) = 'object'
                    and jsonb_typeof(sec.value -> 'section_json_with_values') = 'array'
                    then sec.value -> 'section_json_with_values'
                else '[]'::jsonb
            end
        ) with ordinality as f (value, ord)
    where jsonb_typeof(f.value) = 'object'
    group by e.event_id
)

select
    e.event_id,
    e.event_id::text as source_event_id,
    e.competition_family,
    btrim(regexp_replace(e.event_name, '\s+', ' ', 'g')) as event_name,
    nullif(btrim(e.event_type), '') as event_type,
    e.event_status,
    e.start_date,
    e.end_date,
    case
        when
            e.competition_family in (
                'champions_league_men',
                'champions_league_women',
                'europe_cup_men',
                'europe_cup_women'
            )
            then
                extract(year from e.start_date)::integer::text
                || '-'
                || (extract(year from e.start_date)::integer + 1)::text
        else extract(year from e.start_date)::integer::text
    end as season,
    ef.venue_label,
    ef.address_label,
    (
        e.competition_family in (
            'champions_league_men',
            'champions_league_women',
            'europe_cup_men',
            'europe_cup_women'
        )
    ) as is_club_competition,
    e.first_seen_at,
    e.last_seen_at
from {{ source('ettu', 'event_targets') }} as e
left join extra_fields as ef
    on e.event_id = ef.event_id
