-- Active manual player profile overrides from corrections.player_profile.
select
    ittf_id,
    source_system,
    source_player_id,
    null::text as player_name,
    null::text as country_code,
    dob,
    hand,
    grip,
    style,
    note as notes
from {{ source('corrections', 'player_profile') }}
where status = 'active'
