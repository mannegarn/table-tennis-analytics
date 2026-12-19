-- Active manual player identity overrides from corrections.player_identity.
select
    source_system,
    source_player_id,
    target_ittf_id,
    target_source_system,
    target_source_player_id,
    note as notes
from {{ source('corrections', 'player_identity') }}
where status = 'active'
