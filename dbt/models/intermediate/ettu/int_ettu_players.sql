{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-ETTU player profile table (1 row per canonical_ettu_player_id).
-- Consolidates canonical name, gender, verified ITTF ID (90000..599999),
-- ETTU club license ID, coupled (country_name, country_code), latest rankings,
-- latest club name, and deduplicated event count across merged user_role_ids.
with joined as (
    select
        m.canonical_ettu_player_id,
        m.ettu_player_sk,
        m.player_id,
        p.player_name,
        p.gender,
        p.ittf_id,
        p.ettu_license_id,
        p.country_name,
        p.country_code,
        p.latest_european_rank,
        p.latest_world_rank,
        p.latest_club_name,
        p.latest_event_start_date,
        p.latest_fetched_at
    from {{ ref('int_ettu_player_id_map') }} as m
    inner join {{ ref('stg_ettu__players') }} as p
        on m.player_id = p.player_id
),

latest_country as (
    select distinct on (canonical_ettu_player_id)
        canonical_ettu_player_id,
        country_name,
        country_code
    from joined
    where country_name is not null
    order by
        canonical_ettu_player_id asc,
        latest_event_start_date desc nulls last,
        (player_id = canonical_ettu_player_id) desc,
        latest_fetched_at desc,
        country_name asc,
        player_id asc
),

player_events as (
    select
        m.canonical_ettu_player_id,
        r.event_id
    from {{ ref('stg_ettu__rubbers') }} as r
    inner join {{ ref('int_ettu_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union

    select
        m.canonical_ettu_player_id,
        r.event_id
    from {{ ref('stg_ettu__rubbers') }} as r
    inner join {{ ref('int_ettu_player_id_map') }} as m
        on r.home_player_2_id = m.player_id

    union

    select
        m.canonical_ettu_player_id,
        r.event_id
    from {{ ref('stg_ettu__rubbers') }} as r
    inner join {{ ref('int_ettu_player_id_map') }} as m
        on r.away_player_1_id = m.player_id

    union

    select
        m.canonical_ettu_player_id,
        r.event_id
    from {{ ref('stg_ettu__rubbers') }} as r
    inner join {{ ref('int_ettu_player_id_map') }} as m
        on r.away_player_2_id = m.player_id
),

event_counts as (
    select
        canonical_ettu_player_id,
        count(distinct event_id)::integer as match_event_count
    from player_events
    group by canonical_ettu_player_id
),

compiled as (
    select
        canonical_ettu_player_id,
        min(ettu_player_sk) as ettu_player_sk,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_ettu_player_id) desc,
                    latest_event_start_date desc nulls last,
                    latest_fetched_at desc,
                    player_id asc
            ) filter (where player_name is not null)
        )[1] as full_name,
        (
            array_agg(
                gender
                order by
                    (player_id = canonical_ettu_player_id) desc,
                    latest_event_start_date desc nulls last,
                    latest_fetched_at desc,
                    gender asc,
                    player_id asc
            ) filter (where gender is not null)
        )[1] as gender,
        (
            array_agg(
                ittf_id
                order by
                    (player_id = canonical_ettu_player_id) desc,
                    latest_event_start_date desc nulls last,
                    latest_fetched_at desc,
                    ittf_id asc,
                    player_id asc
            ) filter (where ittf_id is not null)
        )[1] as ittf_id,
        (
            array_agg(
                ettu_license_id
                order by
                    latest_event_start_date desc nulls last,
                    (player_id = canonical_ettu_player_id) desc,
                    latest_fetched_at desc,
                    ettu_license_id asc,
                    player_id asc
            ) filter (where ettu_license_id is not null)
        )[1] as ettu_license_id,
        (
            array_agg(
                latest_european_rank
                order by
                    latest_event_start_date desc nulls last,
                    (player_id = canonical_ettu_player_id) desc,
                    latest_fetched_at desc,
                    latest_european_rank asc,
                    player_id asc
            ) filter (where latest_european_rank is not null)
        )[1] as latest_european_rank,
        (
            array_agg(
                latest_world_rank
                order by
                    latest_event_start_date desc nulls last,
                    (player_id = canonical_ettu_player_id) desc,
                    latest_fetched_at desc,
                    latest_world_rank asc,
                    player_id asc
            ) filter (where latest_world_rank is not null)
        )[1] as latest_world_rank,
        (
            array_agg(
                latest_club_name
                order by
                    latest_event_start_date desc nulls last,
                    (player_id = canonical_ettu_player_id) desc,
                    latest_fetched_at desc,
                    latest_club_name asc,
                    player_id asc
            ) filter (where latest_club_name is not null)
        )[1] as latest_club_name,
        max(latest_event_start_date) as latest_event_start_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_ettu_player_id
)

select
    c.canonical_ettu_player_id,
    c.ettu_player_sk,
    c.full_name,
    c.gender,
    c.ittf_id,
    c.ettu_license_id,
    lc.country_name,
    lc.country_code,
    c.latest_european_rank,
    c.latest_world_rank,
    c.latest_club_name,
    c.latest_event_start_date,
    coalesce(ec.match_event_count, 0)::integer as match_event_count,
    c.source_id_count
from compiled as c
left join latest_country as lc
    on c.canonical_ettu_player_id = lc.canonical_ettu_player_id
left join event_counts as ec
    on c.canonical_ettu_player_id = ec.canonical_ettu_player_id
