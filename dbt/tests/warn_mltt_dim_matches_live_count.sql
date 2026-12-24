{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream) rubbers in marts_mltt.dim_matches so
-- active MLTT weekend ties or stuck partial payloads are immediately visible
-- without blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('mltt__dim_matches') }}
where is_live
