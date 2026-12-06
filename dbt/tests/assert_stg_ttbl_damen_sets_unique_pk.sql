-- Ensure strictly 1 unpacked set row per (rubber_id, set_number).
select
    rubber_id,
    set_number,
    count(*) as row_count
from {{ ref('stg_ttbl_damen__sets') }}
group by
    rubber_id,
    set_number
having count(*) > 1
