-- Assert no two compiled T.League players resolve to the same ITTF ID.
select
    ittf_id,
    count(*) as matched_count
from {{ ref('int_tleague_player_identity') }}
where ittf_id is not null
group by ittf_id
having count(*) > 1
