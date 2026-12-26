{{ config(severity='warn') }}

-- Surface any results.ittf.com event with end_date < start_date (intentionally
-- allowed in raw ingest_results_ittf.event_targets so an upstream date typo
-- never aborts discovery).
select
    champ_code,
    event_name,
    start_date,
    end_date
from {{ ref('stg_results_ittf__events') }}
where end_date < start_date
