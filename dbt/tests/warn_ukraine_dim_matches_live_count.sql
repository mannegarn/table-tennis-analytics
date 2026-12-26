{{ config(severity='warn') }}

select
    match_sk,
    source_event_id,
    document_code,
    start_date_local,
    result_status
from {{ ref('ukraine__dim_matches') }}
where is_live
