-- Ensure strictly 1 rubber row per (meeting_id, rubber_index).
select
    meeting_id,
    rubber_index,
    count(*) as row_count
from {{ ref('stg_ttbl_damen__rubbers') }}
group by
    meeting_id,
    rubber_index
having count(*) > 1
