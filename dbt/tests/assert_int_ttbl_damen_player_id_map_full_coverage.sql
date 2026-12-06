-- Verify int_ttbl_damen_player_id_map has 100% 1:1 coverage of distinct
-- person_id values from stg_ttbl_damen__players.
with staging_persons as (
    select distinct person_id
    from {{ ref('stg_ttbl_damen__players') }}
)

select
    coalesce(s.person_id, m.person_id) as person_id,
    (s.person_id is null) as missing_from_staging,
    (m.person_id is null) as missing_from_map
from staging_persons as s
full outer join {{ ref('int_ttbl_damen_player_id_map') }} as m
    on s.person_id = m.person_id
where
    s.person_id is null
    or m.person_id is null
