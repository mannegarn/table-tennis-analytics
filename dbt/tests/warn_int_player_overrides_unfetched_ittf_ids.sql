{{ config(severity='warn') }}

-- List active manual WTT/ITTF links whose target_ittf_id is not in
-- int_wtt_player_catalog yet. The review UI can save an ID before its player details
-- are fetched; ingest_wtt.player_details_pending queues it for the next
-- `make refresh-all`. Until then int_player_identity keeps the player
-- WTT-blocked, so the build keeps running. A row that stays here after a
-- refresh-all usually means a wrong ID: fix or undo it in `make review-ui`.
with overrides as (
    select
        nullif(btrim(source_system), '') as source_system,
        nullif(btrim(source_player_id), '') as source_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        nullif(btrim(target_source_system), '') as target_source_system,
        nullif(btrim(target_source_player_id), '') as target_source_id
    from {{ ref('player_identity_overrides') }}
)

select
    o.source_system,
    o.source_id,
    o.target_ittf_id,
    'unfetched_target_ittf_id'::text as violation
from overrides as o
where
    o.target_ittf_id is not null
    and upper(o.target_ittf_id) <> 'NONE'
    and o.target_source_system is null
    and o.target_source_id is null
    and not exists (
        select 1
        from {{ ref('int_wtt_player_catalog') }} as w
        where w.ittf_id = o.target_ittf_id
    )
