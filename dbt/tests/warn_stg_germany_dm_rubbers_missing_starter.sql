{{ config(severity='warn') }}

-- Surface any Finished non-bye Germany DM match where either player failed to
-- match a starters.html row and fell back to a name-derived player_id.
select
    rubber_id,
    event_year,
    category,
    round_code,
    match_date_local as match_date,
    home_player_1_id,
    home_player_1_name_raw,
    home_player_1_has_starter,
    away_player_1_id,
    away_player_1_name_raw,
    away_player_1_has_starter
from {{ ref('stg_germany_dm__rubbers') }}
where
    game_state = 'Finished'
    and not is_bye
    and (
        not home_player_1_has_starter
        or not away_player_1_has_starter
    )
order by
    event_year desc,
    rubber_id asc
