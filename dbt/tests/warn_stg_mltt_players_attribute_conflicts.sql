{{ config(severity='warn') }}

-- Surface any MLTT player UUID whose upstream appearances disagree on gender
-- or spindexId so upstream data corruption is noticed immediately.
select
    player_id,
    player_name,
    gender,
    spindex_id,
    has_gender_conflict,
    has_spindex_conflict
from {{ ref('stg_mltt__players') }}
where
    has_gender_conflict
    or has_spindex_conflict
