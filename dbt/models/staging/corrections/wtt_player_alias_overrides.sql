-- Active canonical WTT/ITTF player-ID aliases from corrections.wtt_player_alias.
select
    alias_ittf_id,
    canonical_ittf_id,
    note as notes
from {{ source('corrections', 'wtt_player_alias') }}
where status = 'active'
