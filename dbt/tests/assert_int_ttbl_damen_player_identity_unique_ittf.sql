-- Ensure no two distinct canonical TTBL Damen players reconcile to the same ITTF ID.
select
    ittf_id,
    count(*) as ttbl_damen_player_count
from {{ ref('int_ttbl_damen_player_identity') }}
where ittf_id is not null
group by ittf_id
having count(*) > 1
