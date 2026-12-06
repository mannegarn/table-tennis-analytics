-- Verify 100% of Finished 2-player singles rubbers from stg_ttbl_damen__rubbers
-- are retained in int_ttbl_damen_senior_singles (catches silent inner-join drops;
-- unassigned-slot walkovers with NULL person_id are intentionally excluded).
select
    r.rubber_id,
    r.meeting_id,
    r.season,
    r.rubber_index
from {{ ref('stg_ttbl_damen__rubbers') }} as r
left join {{ ref('int_ttbl_damen_senior_singles') }} as s
    on r.rubber_id = s.rubber_id
where
    r.discipline = 'singles'
    and r.game_state = 'Finished'
    and r.home_player_1_id is not null
    and r.away_player_1_id is not null
    and s.rubber_id is null
