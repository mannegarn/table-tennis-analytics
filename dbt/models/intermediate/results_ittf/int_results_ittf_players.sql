{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-results_ittf player profile table (1 row per
-- canonical_results_ittf_player_id). Preserves verified numeric ITTF IDs
-- (>= 90000) so int_player_identity links directly to int_wtt_player_catalog.
with joined as (
    select
        m.canonical_results_ittf_player_id,
        m.results_ittf_player_sk,
        m.player_id,
        p.player_name,
        p.gender,
        p.ittf_id,
        p.country_code,
        p.latest_event_start_date,
        p.latest_fetched_at
    from {{ ref('int_results_ittf_player_id_map') }} as m
    inner join {{ ref('stg_results_ittf__players') }} as p
        on m.player_id = p.player_id
),

player_events as (
    select
        m.canonical_results_ittf_player_id,
        r.source_event_id,
        r.rubber_id,
        (
            r.discipline = 'singles'
            and not r.is_cross_gender
            and r.game_state = 'Finished'
        ) as is_finished_singles
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('int_results_ittf_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union

    select
        m.canonical_results_ittf_player_id,
        r.source_event_id,
        r.rubber_id,
        (
            r.discipline = 'singles'
            and not r.is_cross_gender
            and r.game_state = 'Finished'
        ) as is_finished_singles
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('int_results_ittf_player_id_map') }} as m
        on r.away_player_1_id = m.player_id

    union

    select
        m.canonical_results_ittf_player_id,
        r.source_event_id,
        r.rubber_id,
        false as is_finished_singles
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('int_results_ittf_player_id_map') }} as m
        on r.home_player_2_id = m.player_id

    union

    select
        m.canonical_results_ittf_player_id,
        r.source_event_id,
        r.rubber_id,
        false as is_finished_singles
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('int_results_ittf_player_id_map') }} as m
        on r.away_player_2_id = m.player_id
),

activity_counts as (
    select
        canonical_results_ittf_player_id,
        count(distinct source_event_id)::integer as match_event_count,
        count(distinct rubber_id) filter (where is_finished_singles)::integer
            as singles_matches_total
    from player_events
    group by canonical_results_ittf_player_id
),

compiled as (
    select
        canonical_results_ittf_player_id,
        min(results_ittf_player_sk) as results_ittf_player_sk,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_results_ittf_player_id) desc,
                    latest_event_start_date desc nulls last,
                    latest_fetched_at desc,
                    player_id asc
            ) filter (where player_name is not null)
        )[1] as full_name,
        (
            array_agg(
                gender
                order by
                    (player_id = canonical_results_ittf_player_id) desc,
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
                    (player_id = canonical_results_ittf_player_id) desc,
                    latest_event_start_date desc nulls last,
                    latest_fetched_at desc,
                    ittf_id asc,
                    player_id asc
            ) filter (where ittf_id is not null)
        )[1] as ittf_id,
        (
            array_agg(
                country_code
                order by
                    latest_event_start_date desc nulls last,
                    (player_id = canonical_results_ittf_player_id) desc,
                    latest_fetched_at desc,
                    country_code asc,
                    player_id asc
            ) filter (where country_code is not null)
        )[1] as country_code,
        max(latest_event_start_date) as latest_event_start_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_results_ittf_player_id
)

select
    c.canonical_results_ittf_player_id,
    c.results_ittf_player_sk,
    c.full_name,
    c.gender,
    c.ittf_id,
    c.country_code,
    c.latest_event_start_date,
    coalesce(ac.match_event_count, 0)::integer as match_event_count,
    coalesce(ac.singles_matches_total, 0)::integer as singles_matches_total,
    c.source_id_count
from compiled as c
left join activity_counts as ac
    on c.canonical_results_ittf_player_id = ac.canonical_results_ittf_player_id
