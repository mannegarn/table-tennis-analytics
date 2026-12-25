{{ config(severity='warn') }}

-- Surface any staged All-Japan match whose match_code was not found on any
-- linked timetable*.shtml page (falling back to edition start_date).
select
    rubber_id,
    fiscal_year,
    match_code,
    round_label_ja,
    match_date_local as match_date,
    home_player_1_name,
    away_player_1_name,
    overall_score_raw
from {{ ref('stg_jtta__rubbers') }}
where not has_timetable_slot
order by
    fiscal_year desc,
    match_number asc
