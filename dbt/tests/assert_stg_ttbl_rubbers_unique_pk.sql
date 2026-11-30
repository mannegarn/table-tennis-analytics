-- Ensure deduplication produces strictly 1 row per (match_id, rubber_index).
select
    match_id,
    rubber_index,
    count(*) as row_count
from {{ ref('stg_ttbl__rubbers') }}
group by
    match_id,
    rubber_index
having count(*) > 1
