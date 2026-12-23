{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream) rubbers in marts_pl_superliga.dim_matches
-- so active matchdays or stuck unverified ties are immediately visible without
-- blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('pl_superliga__dim_matches') }}
where is_live
