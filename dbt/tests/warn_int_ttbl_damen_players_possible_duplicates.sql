{{ config(severity='warn') }}

-- Surface any intra-source duplicate Click-TT person_ids by flagging distinct
-- canonical_ttbl_damen_player_ids that share the same folded sorted name tokens.
with normalized as (
    select
        canonical_ttbl_damen_player_id,
        full_name,
        nationality,
        latest_season,
        latest_team_name,
        {{ normalize_player_name_tokens('full_name') }} as sorted_name_tokens
    from {{ ref('int_ttbl_damen_players') }}
)

select
    p1.canonical_ttbl_damen_player_id as player_1_id,
    p1.full_name as player_1_name,
    p1.nationality as player_1_nationality,
    p1.latest_team_name as player_1_team,
    p2.canonical_ttbl_damen_player_id as player_2_id,
    p2.full_name as player_2_name,
    p2.nationality as player_2_nationality,
    p2.latest_team_name as player_2_team
from normalized as p1
inner join normalized as p2
    on p1.canonical_ttbl_damen_player_id < p2.canonical_ttbl_damen_player_id
where p1.sorted_name_tokens = p2.sorted_name_tokens
