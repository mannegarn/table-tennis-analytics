{{ config(severity='warn') }}

-- Surface any Russian player whose fntr_players_raw bio gender disagrees with
-- their match division gender in stg_russia__players.
select
    player_id,
    player_name,
    name_ru,
    gender as division_gender,
    bio_gender,
    first_match_date,
    latest_match_date
from {{ ref('stg_russia__players') }}
where
    bio_gender is not null
    and bio_gender <> gender
