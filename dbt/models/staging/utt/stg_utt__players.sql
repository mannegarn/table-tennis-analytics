{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per distinct UTT player_id appearing in Finished singles rubbers
-- (strictly filtering discipline = 'singles' and game_state = 'Finished',
-- matching china/sweden so XD-only genderless players and XD-only duplicate
-- IDs never enter player dimensions).
--
-- Gender is inferred strictly from UTT fixed slot order (M1/M4 = 'M',
-- M2/M5 = 'F'), never from upstream player_gender. Upstream nationality is
-- unreliable and omitted (country_code = NULL, dob = NULL, head_shot = NULL).
with singles_appearances as (
    select
        home_player_1_id as player_id,
        home_player_1_name as player_name,
        inferred_singles_gender as gender,
        home_team_name as team_name,
        season_number,
        match_date_local,
        tie_id,
        fetched_at
    from {{ ref('stg_utt__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        away_player_1_name as player_name,
        inferred_singles_gender as gender,
        away_team_name as team_name,
        season_number,
        match_date_local,
        tie_id,
        fetched_at
    from {{ ref('stg_utt__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
),

summary as (
    select
        player_id,
        count(distinct gender)::smallint as distinct_gender_count,
        min(season_number)::smallint as first_season_number,
        max(season_number)::smallint as latest_season_number,
        max(match_date_local) as latest_match_date,
        count(*)::integer as singles_rubbers_played,
        max(fetched_at) as fetched_at
    from singles_appearances
    group by player_id
),

latest_identity as (
    select distinct on (player_id)
        player_id,
        player_name,
        gender
    from singles_appearances
    order by
        player_id asc,
        (player_name is not null) desc,
        season_number desc,
        match_date_local desc nulls last,
        player_name asc,
        gender asc,
        tie_id desc
),

latest_team as (
    select distinct on (player_id)
        player_id,
        team_name as latest_team_name
    from singles_appearances
    where team_name is not null
    order by
        player_id asc,
        season_number desc,
        match_date_local desc nulls last,
        tie_id desc,
        team_name asc
)

select
    s.player_id,
    li.player_name,
    li.gender,
    s.distinct_gender_count,
    null::text as country_code,
    null::date as dob,
    null::text as head_shot,
    lt.latest_team_name,
    s.first_season_number,
    s.latest_season_number,
    s.latest_match_date,
    s.singles_rubbers_played,
    s.fetched_at
from summary as s
inner join latest_identity as li
    on s.player_id = li.player_id
left join latest_team as lt
    on s.player_id = lt.player_id
