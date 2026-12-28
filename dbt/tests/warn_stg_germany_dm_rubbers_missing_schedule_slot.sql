{{ config(severity='warn') }}

-- Surface any Finished non-bye Germany DM match that did not match a schedule
-- slot from zeitplan.html or its group page (falling back to edition start_date).
select
    rubber_id,
    event_year,
    category,
    round_code,
    group_label,
    match_date_local as match_date,
    home_player_1_name,
    away_player_1_name,
    overall_score_raw
from {{ ref('stg_germany_dm__rubbers') }}
where
    game_state = 'Finished'
    and not is_bye
    and not has_schedule_slot
order by
    event_year desc,
    rubber_id asc
