{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged German National Championships per-edition singles players
-- (1 row per event_year:gender:starter_no, or fallback name key if absent from
-- starters.html). Scoped strictly to match participants so unplayed entries do
-- not pollute dim_players; carries club and QTTR from starters.html.
with appearances as (
    select
        home_player_1_id as player_id,
        rubber_id,
        event_year,
        category,
        gender,
        home_player_1_starter_no as starter_no,
        home_player_1_name as full_name,
        home_player_1_name_raw as display_name_comma,
        home_player_1_club as club_name,
        home_player_1_qttr as qttr_value,
        home_player_1_has_starter as has_starter_record,
        fetched_at
    from {{ ref('stg_germany_dm__rubbers') }}
    where home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        rubber_id,
        event_year,
        category,
        gender,
        away_player_1_starter_no as starter_no,
        away_player_1_name as full_name,
        away_player_1_name_raw as display_name_comma,
        away_player_1_club as club_name,
        away_player_1_qttr as qttr_value,
        away_player_1_has_starter as has_starter_record,
        fetched_at
    from {{ ref('stg_germany_dm__rubbers') }}
    where away_player_1_id is not null
),

ranked as (
    select
        *,
        count(*) over (partition by player_id)::integer as appearance_count,
        row_number() over (
            partition by player_id
            order by
                (full_name is not null) desc,
                has_starter_record desc,
                (club_name is not null) desc,
                (qttr_value is not null) desc,
                rubber_id asc
        ) as rn
    from appearances
)

select
    player_id,
    event_year,
    category,
    gender,
    starter_no,
    full_name,
    display_name_comma,
    club_name,
    qttr_value,
    appearance_count,
    has_starter_record,
    fetched_at
from ranked
where rn = 1
