{{ config(severity='warn') }}

-- Surface any Polish league schedule section_title that did not map to both
-- stage and round_code in stg_pl_superliga__ties so new play-off labels never
-- go unnoticed.
select
    tie_id,
    league_id,
    season,
    division,
    section_title,
    stage,
    round_code
from {{ ref('stg_pl_superliga__ties') }}
where
    section_title is not null
    and (
        stage is null
        or round_code is null
        or stage = 'playoff'
    )
