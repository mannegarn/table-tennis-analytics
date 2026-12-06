-- Ensure strictly 1 row per (meeting_id, rubber_number) in int_ttbl_damen_senior_singles.
select
    meeting_id,
    rubber_number,
    count(*) as row_count
from {{ ref('int_ttbl_damen_senior_singles') }}
group by
    meeting_id,
    rubber_number
having count(*) > 1
