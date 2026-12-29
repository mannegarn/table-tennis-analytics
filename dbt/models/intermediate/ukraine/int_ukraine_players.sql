{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Ukraine player profile table (1 row per
-- canonical_ukraine_player_id, strictly scoped to Finished same-gender singles
-- players). Consolidates canonical transliterated name, gender, birth_year
-- (for Review UI display only), direct upstream ITTF ID, latest team name, and
-- deduplicated Finished singles counts across any merged UUIDs.
with joined as (
    select
        m.canonical_ukraine_player_id,
        m.ukraine_player_sk,
        m.player_id,
        p.player_slug,
        p.player_name,
        p.given_name,
        p.family_name,
        p.gender,
        p.birth_year,
        p.city,
        p.ittf_id,
        p.ligas_profile_url,
        p.latest_ligas_rating,
        p.latest_team_name,
        p.first_match_date,
        p.latest_match_date
    from {{ ref('int_ukraine_player_id_map') }} as m
    inner join {{ ref('stg_ukraine__players') }} as p
        on m.player_id = p.player_id
),

latest_team as (
    select distinct on (canonical_ukraine_player_id)
        canonical_ukraine_player_id,
        latest_team_name
    from joined
    where latest_team_name is not null
    order by
        canonical_ukraine_player_id asc,
        latest_match_date desc nulls last,
        (player_id = canonical_ukraine_player_id) desc,
        latest_team_name asc,
        player_id asc
),

finished_appearances as (
    select
        m.canonical_ukraine_player_id,
        r.source_event_id,
        (
            {{ is_excluded_mart_event_family('ukraine', 'e.event_tier_name') }}
            or {{ is_excluded_mart_round_stage('ukraine', 'r.round_stage') }}
        ) as is_rubber_mart_excluded
    from {{ ref('stg_ukraine__rubbers') }} as r
    inner join {{ ref('stg_ukraine__events') }} as e
        on r.source_event_id = e.source_event_id
    inner join {{ ref('int_ukraine_player_id_map') }} as m
        on r.home_player_1_id = m.player_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender

    union all

    select
        m.canonical_ukraine_player_id,
        r.source_event_id,
        (
            {{ is_excluded_mart_event_family('ukraine', 'e.event_tier_name') }}
            or {{ is_excluded_mart_round_stage('ukraine', 'r.round_stage') }}
        ) as is_rubber_mart_excluded
    from {{ ref('stg_ukraine__rubbers') }} as r
    inner join {{ ref('stg_ukraine__events') }} as e
        on r.source_event_id = e.source_event_id
    inner join {{ ref('int_ukraine_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
),

appearance_counts as (
    select
        canonical_ukraine_player_id,
        count(distinct source_event_id)::integer as event_count,
        count(*)::integer as singles_rubbers_played,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from finished_appearances
    group by canonical_ukraine_player_id
),

compiled as (
    select
        canonical_ukraine_player_id,
        min(ukraine_player_sk) as ukraine_player_sk,
        (
            array_agg(
                player_slug
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    player_slug asc
            ) filter (where player_slug is not null)
        )[1] as player_slug,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    player_name asc,
                    player_id asc
            ) filter (where player_name is not null)
        )[1] as full_name,
        (
            array_agg(
                given_name
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    given_name asc,
                    player_id asc
            ) filter (where given_name is not null)
        )[1] as given_name,
        (
            array_agg(
                family_name
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    family_name asc,
                    player_id asc
            ) filter (where family_name is not null)
        )[1] as family_name,
        (
            array_agg(
                gender
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    gender asc,
                    player_id asc
            ) filter (where gender is not null)
        )[1] as gender,
        (
            array_agg(
                birth_year
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    birth_year asc
            ) filter (where birth_year is not null)
        )[1] as birth_year,
        (
            array_agg(
                city
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    city asc
            ) filter (where city is not null)
        )[1] as city,
        (
            array_agg(
                ittf_id
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    ittf_id asc
            ) filter (where ittf_id is not null)
        )[1] as ittf_id,
        (
            array_agg(
                ligas_profile_url
                order by
                    (player_id = canonical_ukraine_player_id) desc,
                    latest_match_date desc nulls last,
                    ligas_profile_url asc
            ) filter (where ligas_profile_url is not null)
        )[1] as ligas_profile_url,
        max(latest_ligas_rating) as latest_ligas_rating,
        min(first_match_date) as first_match_date,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_ukraine_player_id
)

select
    c.canonical_ukraine_player_id,
    c.ukraine_player_sk,
    c.player_slug,
    c.full_name,
    c.given_name,
    c.family_name,
    c.gender,
    c.birth_year,
    null::text as country_code,
    null::date as dob,
    c.city,
    c.ittf_id,
    c.ligas_profile_url,
    c.latest_ligas_rating,
    lt.latest_team_name,
    c.first_match_date,
    c.latest_match_date,
    coalesce(ac.event_count, 0)::integer as event_count,
    coalesce(ac.singles_rubbers_played, 0)::integer as singles_rubbers_played,
    c.source_id_count,
    coalesce(ac.is_mart_excluded, true) as is_mart_excluded
from compiled as c
left join latest_team as lt
    on c.canonical_ukraine_player_id = lt.canonical_ukraine_player_id
left join appearance_counts as ac
    on c.canonical_ukraine_player_id = ac.canonical_ukraine_player_id
