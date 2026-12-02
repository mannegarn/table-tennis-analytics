-- Ensure strictly 1 row per (match_id, rubber_number) in int_ttbl_senior_singles.
select
    match_id,
    rubber_number,
    count(*) as row_count
from {{ ref('int_ttbl_senior_singles') }}
group by
    match_id,
    rubber_number
having count(*) > 1
