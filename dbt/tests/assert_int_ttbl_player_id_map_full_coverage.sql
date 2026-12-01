-- Verify int_ttbl_player_id_map has 100% 1:1 coverage of stg_ttbl__players.league_player_id.
select
    coalesce(s.league_player_id, m.league_player_id) as league_player_id,
    (s.league_player_id is null) as missing_from_staging,
    (m.league_player_id is null) as missing_from_map
from {{ ref('stg_ttbl__players') }} as s
full outer join {{ ref('int_ttbl_player_id_map') }} as m
    on s.league_player_id = m.league_player_id
where
    s.league_player_id is null
    or m.league_player_id is null
