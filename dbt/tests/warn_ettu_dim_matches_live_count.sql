{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream) matches in marts_ettu.dim_matches so stale
-- IN_PROGRESS rubbers or active tournaments are immediately visible without
-- blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('ettu__dim_matches') }}
where is_live
