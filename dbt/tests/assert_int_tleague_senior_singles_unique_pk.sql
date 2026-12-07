-- Ensure strictly 1 row per (tie_id, rubber_number) in int_tleague_senior_singles.
select
    tie_id,
    rubber_number,
    count(*) as row_count
from {{ ref('int_tleague_senior_singles') }}
group by
    tie_id,
    rubber_number
having count(*) > 1
