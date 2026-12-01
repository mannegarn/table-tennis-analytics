-- Verify 100% of Finished singles rubbers from stg_ttbl__rubbers are retained
-- in int_ttbl_senior_singles (catches silent inner-join drops).
select
    r.rubber_id,
    r.match_id,
    r.season,
    r.rubber_index
from {{ ref('stg_ttbl__rubbers') }} as r
left join {{ ref('int_ttbl_senior_singles') }} as s
    on r.rubber_id = s.rubber_id
where
    r.discipline = 'singles'
    and r.game_state = 'Finished'
    and s.rubber_id is null
