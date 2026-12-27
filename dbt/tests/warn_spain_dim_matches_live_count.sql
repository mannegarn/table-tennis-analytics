{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream) rubbers in marts_spain.dim_matches so
-- active matchdays are immediately visible without blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('spain__dim_matches') }}
where is_live
