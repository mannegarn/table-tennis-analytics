{{ config(severity='warn') }}

-- Surface any All-Japan per-edition draw slot (fiscal_year:category:draw_number)
-- that rendered more than one player name or affiliation across rounds.
select
    player_id,
    fiscal_year,
    category,
    draw_number,
    name_ja,
    affiliation_raw,
    appearance_count
from {{ ref('stg_jtta__players') }}
where has_slot_conflict
order by
    fiscal_year desc,
    category asc,
    draw_number asc
