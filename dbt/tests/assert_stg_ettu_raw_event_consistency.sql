{{ config(meta={'review_ui_fix': {
    'kind': 'download',
    'command': 'make collect-ettu',
    'hint': 'Raw ETTU payloads reference an event or category missing from discovery targets. Re-run ETTU discovery and collection to sync target tables.',
}}) }}

-- Verify category_matches_raw.event_id matches category_targets.event_id and
-- every landed event_participants_raw row exists in event_targets.
select
    'category_matches_raw'::text as raw_table,
    cmr.event_category_id::text as entity_key,
    cmr.event_id as raw_event_id,
    ct.event_id as target_event_id
from {{ source('ettu', 'category_matches_raw') }} as cmr
left join {{ source('ettu', 'category_targets') }} as ct
    on cmr.event_category_id = ct.event_category_id
where
    ct.event_category_id is null
    or cmr.event_id is distinct from ct.event_id

union all

select
    'event_participants_raw'::text as raw_table,
    ep.event_id::text as entity_key,
    ep.event_id as raw_event_id,
    et.event_id as target_event_id
from {{ source('ettu', 'event_participants_raw') }} as ep
left join {{ source('ettu', 'event_targets') }} as et
    on ep.event_id = et.event_id
where et.event_id is null
