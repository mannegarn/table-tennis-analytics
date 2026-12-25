{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged All-Japan daily timetable schedule slots (1 row per fiscal_year, match_code).
-- Deduplicates across multiple timetable files deterministically, preferring
-- non-null dates and table-sourced slots (which carry exact JST start times and
-- court numbers) over list_range fallback slots. Conflicting dates across files
-- are surfaced by assert_stg_jtta_timetable_slots_no_conflicts.
with source_payloads as (
    select
        fiscal_year,
        timetable_file,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'slots') = 'array'
                then payload -> 'slots'
            else '[]'::jsonb
        end as slots_json
    from {{ source('jtta', 'timetables_raw') }}
),

raw_slots as (
    select
        sp.fiscal_year,
        sp.timetable_file,
        sp.fetched_at,
        slot.slot_ord,
        {{ jsonb_text('slot.value', 'match_code') }} as match_code,
        {{ jsonb_text('slot.value', 'category') }} as category,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local,
        case
            when
                {{ jsonb_text('slot.value', 'start_time_jst') }}
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then {{ jsonb_text('slot.value', 'start_time_jst') }}
        end as start_time_jst,
        {{ jsonb_safe_int(
            'slot.value',
            'table_number',
            sql_type='smallint',
            positive_only=true
        ) }} as table_number,
        {{ jsonb_text('slot.value', 'day_heading') }} as day_heading,
        {{ jsonb_text('slot.value', 'source') }} as slot_source
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.slots_json)
        with ordinality as slot (value, slot_ord)
    where jsonb_typeof(slot.value) = 'object'
),

deduped as (
    select distinct on (fiscal_year, match_code)
        fiscal_year,
        match_code,
        category,
        match_date_local,
        start_time_jst,
        table_number,
        day_heading,
        slot_source,
        timetable_file,
        fetched_at
    from raw_slots
    where match_code is not null
    order by
        fiscal_year asc,
        match_code asc,
        (match_date_local is not null) desc,
        (coalesce(slot_source, '') = 'table') desc,
        (start_time_jst is not null) desc,
        (table_number is not null) desc,
        timetable_file asc,
        slot_ord asc
)

select
    d.fiscal_year,
    coalesce(e.event_year, (d.fiscal_year + 1)::smallint) as event_year,
    d.match_code,
    d.category,
    d.match_date_local,
    d.start_time_jst,
    case
        when d.match_date_local is not null
            then (
                d.match_date_local::text
                || ' '
                || coalesce(d.start_time_jst, '00:00')
                || ':00'
            )::timestamp
    end as match_datetime_local,
    case
        when d.match_date_local is not null
            then (
                d.match_date_local::text
                || ' '
                || coalesce(d.start_time_jst, '00:00')
                || ':00'
            )::timestamp at time zone 'Asia/Tokyo'
    end as match_start_utc,
    d.table_number,
    d.day_heading,
    d.slot_source,
    d.timetable_file,
    d.fetched_at
from deduped as d
left join {{ ref('stg_jtta__editions') }} as e
    on d.fiscal_year = e.fiscal_year
