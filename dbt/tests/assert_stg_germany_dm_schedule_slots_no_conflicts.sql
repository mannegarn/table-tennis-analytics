{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Germany DM match appeared in zeitplan.html and an embedded group schedule with conflicting dates. Check schedules_raw and draws_raw.',
}}) }}

-- Verify no Germany DM match appears across zeitplan.html and group-page
-- schedules with conflicting match_date values.
with zeitplan_slots as (
    select
        sp.event_year,
        {{ jsonb_text('slot.value', 'category') }} as category,
        coalesce(upper({{ jsonb_text('slot.value', 'group_label') }}), '')
            as group_label_key,
        upper({{ jsonb_text('slot.value', 'round_code') }}) as round_code,
        {{ jsonb_text('slot.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('slot.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local
    from {{ source('germany_dm', 'schedules_raw') }} as sp
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sp.payload -> 'slots') = 'array'
                    then sp.payload -> 'slots'
                else '[]'::jsonb
            end
        ) as slot (value)
    where jsonb_typeof(slot.value) = 'object'
),

group_slots as (
    select
        dp.event_year,
        {{ jsonb_text('slot.value', 'category') }} as category,
        coalesce(upper({{ jsonb_text('slot.value', 'group_label') }}), '')
            as group_label_key,
        upper({{ jsonb_text('slot.value', 'round_code') }}) as round_code,
        {{ jsonb_text('slot.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('slot.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local
    from {{ source('germany_dm', 'draws_raw') }} as dp
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(dp.payload -> 'schedule_slots') = 'array'
                    then dp.payload -> 'schedule_slots'
                else '[]'::jsonb
            end
        ) as slot (value)
    where
        dp.stage = 'group'
        and jsonb_typeof(slot.value) = 'object'
),

combined as (
    select * from zeitplan_slots
    union all
    select * from group_slots
),

keyed as (
    select
        event_year,
        category,
        group_label_key,
        round_code,
        least(
            lower(regexp_replace(btrim(p1_name_raw), '\s+', ' ', 'g')),
            lower(regexp_replace(btrim(p2_name_raw), '\s+', ' ', 'g'))
        )
        || '|'
        || greatest(
            lower(regexp_replace(btrim(p1_name_raw), '\s+', ' ', 'g')),
            lower(regexp_replace(btrim(p2_name_raw), '\s+', ' ', 'g'))
        ) as player_pair_key,
        match_date_local
    from combined
    where
        p1_name_raw is not null
        and p2_name_raw is not null
        and match_date_local is not null
)

select
    event_year,
    category,
    round_code,
    group_label_key,
    player_pair_key,
    count(distinct match_date_local) as distinct_dates,
    array_agg(distinct match_date_local order by match_date_local) as dates
from keyed
group by
    event_year,
    category,
    round_code,
    group_label_key,
    player_pair_key
having count(distinct match_date_local) > 1
