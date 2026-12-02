{{ config(severity='warn') }}

-- Surface upstream umpire set-score typos (non-11pt-win-by-2) for Phase 3 cleaning.
select
    rubber_id,
    match_id,
    season,
    rubber_index,
    set_number,
    home_points,
    away_points
from {{ ref('stg_ttbl__sets') }}
where not is_standard_11pt_score
