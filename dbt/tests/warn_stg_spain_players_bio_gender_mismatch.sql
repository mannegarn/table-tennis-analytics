{{ config(severity='warn') }}

-- Surface any Spanish Superdivisión player whose eqdat= CATEGORIA gender
-- suffix (bio_gender) disagrees with their match division gender in
-- stg_spain__players.
select
    player_id,
    player_name,
    raw_name,
    gender as division_gender,
    bio_gender,
    categoria_raw,
    latest_team_name,
    first_match_date,
    latest_match_date
from {{ ref('stg_spain__players') }}
where
    bio_gender is not null
    and bio_gender <> gender
