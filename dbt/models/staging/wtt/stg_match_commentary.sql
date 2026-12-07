{{ config(
    materialized='view',
) }}

-- match_commentary_raw is keyed by (event_id, document_code), so duplicate
-- sequence_number entries can only occur within a single match's payload array.
-- Deduplicating inside the LATERAL subquery sorts ~150 items per match in
-- memory instead of sorting all 6.9M+ rows globally. Materialized as a view so
-- raw commentary is not stored twice; downstream wtt__fct_match_commentary sets
-- enable_memoize = off and pushes its source_ingested_at filter down before
-- jsonb_array_elements.
select
    r.event_id,
    r.document_code,
    c.sequence_number,
    c.commentary_id,
    c.action_type,
    c.commentary_text,
    c.utc_time,
    r.ingested_at as source_ingested_at
from {{ source('wtt', 'match_commentary_raw') }} as r
cross join
    lateral (
        select distinct on ((e.value -> 'data' ->> 'SEQUENCENUMBER')::integer)
            (e.value -> 'data' ->> 'SEQUENCENUMBER')::integer as sequence_number,
            nullif(btrim(e.value ->> 'id'), '') as commentary_id,
            nullif(btrim(e.value -> 'data' ->> 'ACTIONTYPE'), '') as action_type,
            nullif(btrim(e.value -> 'data' ->> 'COMMENTARYTEXT'), '') as commentary_text,
            nullif(btrim(e.value -> 'data' ->> 'UTCTIME'), '') as utc_time
        from jsonb_array_elements(r.payload) with ordinality as e (value, ord)
        where e.value -> 'data' ->> 'SEQUENCENUMBER' ~ '^[0-9]+$'
        order by
            (e.value -> 'data' ->> 'SEQUENCENUMBER')::integer,
            e.ord
    ) as c
where r.received_count > 0
