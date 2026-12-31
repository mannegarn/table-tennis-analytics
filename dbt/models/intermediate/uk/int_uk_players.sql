{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-UK player profile table (1 row per canonical_uk_player_id).
-- Consolidates British League Premier GUIDs and English Senior Nationals
-- 'tte:<membership_no>' IDs merged via tte_membership_no or manual overrides,
-- computing is_mart_excluded = true ONLY when a player has zero Finished
-- appearances in non-excluded round stages (e.g. 2026 Nationals qualifying-only
-- entrants with no British League or Nationals main draw matches).
with joined as (
    select
        m.canonical_uk_player_id,
        m.uk_player_sk,
        m.player_id,
        p.player_source,
        p.player_name,
        p.gender,
        p.tte_membership_no,
        p.latest_county_code,
        p.latest_team_id,
        p.latest_team_name,
        p.appeared_in_senior_premier,
        p.appeared_in_women_premier,
        p.appeared_in_nationals,
        p.first_season_start_year,
        p.latest_season_start_year,
        p.latest_match_date
    from {{ ref('int_uk_player_id_map') }} as m
    inner join {{ ref('stg_uk__players') }} as p
        on m.player_id = p.player_id
),

latest_team as (
    select distinct on (canonical_uk_player_id)
        canonical_uk_player_id,
        latest_team_id,
        latest_team_name
    from joined
    where latest_team_name is not null
    order by
        canonical_uk_player_id asc,
        latest_season_start_year desc nulls last,
        latest_match_date desc nulls last,
        (player_id = canonical_uk_player_id) desc,
        latest_team_name asc,
        player_id asc
),

finished_appearances as (
    select
        m.canonical_uk_player_id,
        r.season,
        r.discipline,
        {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
            as is_rubber_mart_excluded
    from {{ ref('stg_uk__rubbers') }} as r
    inner join {{ ref('int_uk_player_id_map') }} as m
        on r.home_player_1_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_uk_player_id,
        r.season,
        r.discipline,
        {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
            as is_rubber_mart_excluded
    from {{ ref('stg_uk__rubbers') }} as r
    inner join {{ ref('int_uk_player_id_map') }} as m
        on r.home_player_2_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_uk_player_id,
        r.season,
        r.discipline,
        {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
            as is_rubber_mart_excluded
    from {{ ref('stg_uk__rubbers') }} as r
    inner join {{ ref('int_uk_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_uk_player_id,
        r.season,
        r.discipline,
        {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
            as is_rubber_mart_excluded
    from {{ ref('stg_uk__rubbers') }} as r
    inner join {{ ref('int_uk_player_id_map') }} as m
        on r.away_player_2_id = m.player_id
    where r.game_state = 'Finished'
),

appearance_counts as (
    select
        canonical_uk_player_id,
        count(distinct season)::integer as season_count,
        count(*) filter (where discipline = 'singles')::integer as singles_rubbers_played,
        count(*) filter (where discipline = 'doubles')::integer as doubles_rubbers_played,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from finished_appearances
    group by canonical_uk_player_id
),

compiled as (
    select
        canonical_uk_player_id,
        min(uk_player_sk) as uk_player_sk,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_uk_player_id) desc,
                    (player_source = 'british_league') desc,
                    latest_season_start_year desc nulls last,
                    latest_match_date desc nulls last,
                    player_name asc,
                    player_id asc
            ) filter (where player_name is not null)
        )[1] as full_name,
        case
            when bool_or(gender = 'F') then 'F'::text
            else 'M'::text
        end as gender,
        (
            array_agg(
                tte_membership_no
                order by
                    latest_season_start_year desc nulls last,
                    latest_match_date desc nulls last,
                    (player_id = canonical_uk_player_id) desc,
                    tte_membership_no asc,
                    player_id asc
            ) filter (where tte_membership_no is not null)
        )[1] as tte_membership_no,
        (
            array_agg(
                latest_county_code
                order by
                    latest_season_start_year desc nulls last,
                    latest_match_date desc nulls last,
                    latest_county_code asc,
                    player_id asc
            ) filter (where latest_county_code is not null)
        )[1] as latest_county_code,
        bool_or(appeared_in_senior_premier) as appeared_in_senior_premier,
        bool_or(appeared_in_women_premier) as appeared_in_women_premier,
        bool_or(appeared_in_nationals) as appeared_in_nationals,
        min(first_season_start_year)::integer as first_season_start_year,
        max(latest_season_start_year)::integer as latest_season_start_year,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_uk_player_id
)

select
    c.canonical_uk_player_id,
    c.uk_player_sk,
    c.full_name,
    c.gender,
    c.tte_membership_no,
    c.latest_county_code,
    lt.latest_team_id,
    lt.latest_team_name,
    c.appeared_in_senior_premier,
    c.appeared_in_women_premier,
    c.appeared_in_nationals,
    c.first_season_start_year,
    c.latest_season_start_year,
    c.latest_match_date,
    coalesce(ac.season_count, 0)::integer as season_count,
    coalesce(ac.singles_rubbers_played, 0)::integer as singles_rubbers_played,
    coalesce(ac.doubles_rubbers_played, 0)::integer as doubles_rubbers_played,
    c.source_id_count,
    coalesce(
        ac.is_mart_excluded,
        not (c.appeared_in_senior_premier or c.appeared_in_women_premier)
    ) as is_mart_excluded
from compiled as c
left join latest_team as lt
    on c.canonical_uk_player_id = lt.canonical_uk_player_id
left join appearance_counts as ac
    on c.canonical_uk_player_id = ac.canonical_uk_player_id
