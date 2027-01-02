{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-source TTBL Damen player profile table (1 row per unique
-- canonical_ttbl_damen_player_id). Consolidates latest club, Q-TTR, and
-- nationality across seasons, preferring League ('ligen') over Pokal and
-- true latest_match_start_utc within the player's latest season while
-- preserving non-null historical nationality/Q-TTR when newer click-TT rows
-- have NULL.
with joined as (
    select
        m.canonical_ttbl_damen_player_id,
        m.ttbl_damen_player_sk,
        m.person_id,
        p.season,
        p.competition_type,
        p.team_id,
        p.team_name,
        p.first_name,
        p.last_name,
        p.full_name,
        p.nationality,
        p.fed_rank,
        p.like_native,
        p.foreigner_type,
        p.latest_match_start_utc,
        p.fetched_at
    from {{ ref('int_ttbl_damen_player_id_map') }} as m
    inner join {{ ref('stg_ttbl_damen__players') }} as p
        on m.person_id = p.person_id
),

latest_row as (
    select distinct on (canonical_ttbl_damen_player_id)
        canonical_ttbl_damen_player_id,
        ttbl_damen_player_sk,
        first_name,
        last_name,
        full_name,
        season as latest_season,
        team_id as latest_team_id,
        team_name as latest_team_name
    from joined
    order by
        canonical_ttbl_damen_player_id asc,
        season desc,
        (competition_type = 'ligen') desc,
        latest_match_start_utc desc nulls last,
        (person_id = canonical_ttbl_damen_player_id) desc,
        fetched_at desc,
        team_id asc,
        person_id asc
),

consolidated as (
    select
        canonical_ttbl_damen_player_id,
        (
            array_agg(
                nationality
                order by
                    season desc,
                    (competition_type = 'ligen') desc,
                    latest_match_start_utc desc nulls last,
                    (person_id = canonical_ttbl_damen_player_id) desc,
                    fetched_at desc,
                    team_id asc,
                    person_id asc
            ) filter (where nationality is not null)
        )[1] as nationality,
        (
            array_agg(
                fed_rank
                order by
                    season desc,
                    (competition_type = 'ligen') desc,
                    latest_match_start_utc desc nulls last,
                    (person_id = canonical_ttbl_damen_player_id) desc,
                    fetched_at desc,
                    team_id asc,
                    person_id asc
            ) filter (where fed_rank is not null)
        )[1] as latest_qttr_value,
        (
            array_agg(
                like_native
                order by
                    season desc,
                    (competition_type = 'ligen') desc,
                    latest_match_start_utc desc nulls last,
                    (person_id = canonical_ttbl_damen_player_id) desc,
                    fetched_at desc,
                    team_id asc,
                    person_id asc
            ) filter (where like_native is not null)
        )[1] as like_native,
        (
            array_agg(
                foreigner_type
                order by
                    season desc,
                    (competition_type = 'ligen') desc,
                    latest_match_start_utc desc nulls last,
                    (person_id = canonical_ttbl_damen_player_id) desc,
                    fetched_at desc,
                    team_id asc,
                    person_id asc
            ) filter (where foreigner_type is not null)
        )[1] as foreigner_type,
        count(distinct person_id)::integer as person_id_count,
        count(distinct season)::integer as season_count
    from joined
    group by canonical_ttbl_damen_player_id
)

select
    lr.canonical_ttbl_damen_player_id,
    lr.ttbl_damen_player_sk,
    lr.first_name,
    lr.last_name,
    lr.full_name,
    'F'::text as gender,
    c.nationality,
    c.latest_qttr_value,
    c.like_native,
    c.foreigner_type,
    lr.latest_season,
    lr.latest_team_id,
    lr.latest_team_name,
    c.person_id_count,
    c.season_count
from latest_row as lr
inner join consolidated as c
    on lr.canonical_ttbl_damen_player_id = c.canonical_ttbl_damen_player_id
