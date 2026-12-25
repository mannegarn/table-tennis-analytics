{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An All-Japan match code appeared on multiple timetable pages with conflicting dates. Check ingest_jtta.timetables_raw for that fiscal_year and match_code.'
}}) }}

-- Verify no (fiscal_year, match_code) appears across multiple timetable files
-- with conflicting match_date values.
with source_payloads as (
    select
        fiscal_year,
        timetable_file,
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
        {{ jsonb_text('slot.value', 'match_code') }} as match_code,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.slots_json) as slot (value)
    where jsonb_typeof(slot.value) = 'object'
)

select
    fiscal_year,
    match_code,
    count(distinct match_date_local) as distinct_dates,
    array_agg(distinct match_date_local order by match_date_local) as dates,
    array_agg(distinct timetable_file order by timetable_file) as timetable_files
from raw_slots
where match_code is not null
group by
    fiscal_year,
    match_code
having count(distinct match_date_local) > 1
