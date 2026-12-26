{{ config(severity='warn') }}

-- Surface any PLNT rubber carrying an unseen player_a_status_id or
-- player_b_status_id outside the known {1=played, 2=RET, 3=WO, 4=forfeit} set.
select
    rubber_id,
    tie_id,
    source_event_id,
    season,
    match_date_local,
    player_a_status_id,
    player_b_status_id,
    overall_score_raw
from {{ ref('stg_russia__rubbers') }}
where
    upstream_source = 'plnt'
    and (
        (
            player_a_status_id is not null
            and player_a_status_id not in (1, 2, 3, 4)
        )
        or (
            player_b_status_id is not null
            and player_b_status_id not in (1, 2, 3, 4)
        )
    )
