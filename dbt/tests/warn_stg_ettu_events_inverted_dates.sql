{{ config(severity='warn') }}

-- Surface any ETTU event with end_date < start_date (intentionally allowed in
-- raw ingest_ettu.event_targets so one upstream date typo never aborts discovery).
select
    event_id,
    event_name,
    start_date,
    end_date
from {{ ref('stg_ettu__events') }}
where end_date < start_date
