{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream Status = 2) matches in
-- marts_results_ittf.dim_matches so active tournaments or stale live flags
-- are visible without blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('results_ittf__dim_matches') }}
where is_live
