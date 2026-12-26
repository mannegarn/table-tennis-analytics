{{ config(severity='warn') }}

-- Surface LIVE (unfinished upstream) rubbers in marts_utt.dim_matches so
-- active UTT ties or stuck partial payloads are immediately visible without
-- blocking dbt build.
select
    match_sk,
    source_event_id,
    document_code,
    discipline,
    result_status
from {{ ref('utt__dim_matches') }}
where is_live
