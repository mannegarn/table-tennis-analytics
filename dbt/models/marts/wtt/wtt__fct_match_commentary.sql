{{ config(
    alias='fct_match_commentary',
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='match_sk',
    on_schema_change='fail',
    pre_hook="set local enable_memoize = off",
    post_hook=[
        "create unique index if not exists fct_match_commentary_match_sk_seq_uidx"
        ~ " on {{ this }} (match_sk, sequence_number)",
        "analyze {{ this }}",
    ],
) }}

-- Incremental at match grain (unique_key='match_sk' with delete+insert):
-- whenever a match payload is newly landed or updated in match_commentary_raw
-- (ingested_at > current watermark), all old rows for that match_sk are deleted
-- and replaced with the fresh unpacked sequence. Disabling Memoize prevents
-- PostgreSQL from caching unique JSONB payloads during full-refresh or large
-- batches. Note: edits to dbt/seeds/action_types.csv require --full-refresh.
select
    {{ surrogate_key("'wtt'", ['c.event_id', 'c.document_code']) }} as match_sk,
    c.event_id,
    c.document_code,
    c.sequence_number,
    c.commentary_id,
    c.action_type,
    a.action_name,
    a.action_category,
    c.commentary_text,
    (
        c.commentary_text is not null
        and c.commentary_text <> 'No commentary available for this action'
    ) as has_commentary_text,
    c.utc_time,
    c.source_ingested_at
from {{ ref('stg_match_commentary') }} as c
left join {{ ref('action_types') }} as a
    on c.action_type = a.action_type
{% if is_incremental() %}
    where c.source_ingested_at > (
        select coalesce(max(existing.source_ingested_at), '1970-01-01'::timestamptz)
        from {{ this }} as existing
    )
{% endif %}
