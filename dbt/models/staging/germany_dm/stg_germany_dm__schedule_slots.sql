{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged German National Championships senior singles schedule slots
-- (1 row per event_year, category, round_code, group_label_key, player_pair_key).
-- Combines zeitplan.html with embedded group-page Zeitplan tables, preferring
-- zeitplan.html and normalizing midnight sentinels to midday Europe/Berlin.
with zeitplan_payloads as (
    select
        event_year,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'slots') = 'array'
                then payload -> 'slots'
            else '[]'::jsonb
        end as slots_json
    from {{ source('germany_dm', 'schedules_raw') }}
),

group_schedule_payloads as (
    select
        event_year,
        fetched_at,
        case
            when jsonb_typeof(payload -> 'schedule_slots') = 'array'
                then payload -> 'schedule_slots'
            else '[]'::jsonb
        end as slots_json
    from {{ source('germany_dm', 'draws_raw') }}
    where stage = 'group'
),

all_raw_slots as materialized (
    select
        zp.event_year,
        zp.fetched_at,
        1::smallint as source_priority,
        slot.slot_ord,
        {{ jsonb_text('slot.value', 'category') }} as category,
        {{ jsonb_text('slot.value', 'stage') }} as stage,
        coalesce(upper({{ jsonb_text('slot.value', 'group_label') }}), '')
            as group_label_key,
        upper({{ jsonb_text('slot.value', 'round_code') }}) as round_code,
        {{ jsonb_text('slot.value', 'round_label_de') }} as round_label_de,
        {{ jsonb_text('slot.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('slot.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local,
        case
            when
                {{ jsonb_text('slot.value', 'start_time_local') }}
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                and {{ jsonb_text('slot.value', 'start_time_local') }} <> '00:00'
                then {{ jsonb_text('slot.value', 'start_time_local') }}
        end as start_time_local,
        {{ jsonb_safe_int(
            'slot.value',
            'table_number',
            sql_type='smallint',
            positive_only=true
        ) }} as table_number,
        'zeitplan'::text as slot_source
    from zeitplan_payloads as zp
    cross join
        lateral jsonb_array_elements(zp.slots_json)
        with ordinality as slot (value, slot_ord)
    where jsonb_typeof(slot.value) = 'object'

    union all

    select
        gp.event_year,
        gp.fetched_at,
        2::smallint as source_priority,
        slot.slot_ord,
        {{ jsonb_text('slot.value', 'category') }} as category,
        {{ jsonb_text('slot.value', 'stage') }} as stage,
        coalesce(upper({{ jsonb_text('slot.value', 'group_label') }}), '')
            as group_label_key,
        upper({{ jsonb_text('slot.value', 'round_code') }}) as round_code,
        {{ jsonb_text('slot.value', 'round_label_de') }} as round_label_de,
        {{ jsonb_text('slot.value', 'p1_name_raw') }} as p1_name_raw,
        {{ jsonb_text('slot.value', 'p2_name_raw') }} as p2_name_raw,
        {{ jsonb_safe_iso_date('slot.value', 'match_date') }} as match_date_local,
        case
            when
                {{ jsonb_text('slot.value', 'start_time_local') }}
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                and {{ jsonb_text('slot.value', 'start_time_local') }} <> '00:00'
                then {{ jsonb_text('slot.value', 'start_time_local') }}
        end as start_time_local,
        {{ jsonb_safe_int(
            'slot.value',
            'table_number',
            sql_type='smallint',
            positive_only=true
        ) }} as table_number,
        'group_page'::text as slot_source
    from group_schedule_payloads as gp
    cross join
        lateral jsonb_array_elements(gp.slots_json)
        with ordinality as slot (value, slot_ord)
    where jsonb_typeof(slot.value) = 'object'
),

keyed as (
    select
        event_year,
        category,
        stage,
        group_label_key,
        nullif(group_label_key, '') as group_label,
        round_code,
        round_label_de,
        p1_name_raw,
        p2_name_raw,
        least(
            lower(regexp_replace(btrim(p1_name_raw), '\s+', ' ', 'g')),
            lower(regexp_replace(btrim(p2_name_raw), '\s+', ' ', 'g'))
        )
        || '|'
        || greatest(
            lower(regexp_replace(btrim(p1_name_raw), '\s+', ' ', 'g')),
            lower(regexp_replace(btrim(p2_name_raw), '\s+', ' ', 'g'))
        ) as player_pair_key,
        match_date_local,
        start_time_local,
        table_number,
        slot_source,
        source_priority,
        slot_ord,
        fetched_at
    from all_raw_slots
    where
        category in ('MS', 'WS')
        and round_code in ('GROUP', 'R64', 'R32', 'R16', 'QF', 'SF', 'BRONZE', 'F')
        and p1_name_raw is not null
        and p2_name_raw is not null
        and match_date_local is not null
),

ranked as (
    select
        *,
        row_number() over (
            partition by
                event_year,
                category,
                round_code,
                group_label_key,
                player_pair_key
            order by
                source_priority asc,
                (start_time_local is not null) desc,
                (table_number is not null) desc,
                match_date_local asc,
                slot_ord asc
        ) as rn
    from keyed
)

select
    event_year,
    category,
    stage,
    group_label_key,
    group_label,
    round_code,
    round_label_de,
    player_pair_key,
    p1_name_raw,
    p2_name_raw,
    match_date_local,
    start_time_local,
    (
        match_date_local::text
        || ' '
        || coalesce(start_time_local, '12:00')
        || ':00'
    )::timestamp as match_datetime_local,
    (
        match_date_local::text
        || ' '
        || coalesce(start_time_local, '12:00')
        || ':00'
    )::timestamp at time zone 'Europe/Berlin' as match_start_utc,
    table_number,
    slot_source,
    fetched_at
from ranked
where rn = 1
