{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged distinct senior players observed across results.ittf.com men's and
-- women's matches and team rubbers (1 row per Bornan Reg player_id).
-- Carries verified numeric ITTF IDs (>= 90000) so int_player_identity links
-- players directly to int_wtt_player_catalog without name-only matching.
with appearances as (
    select
        r.home_player_1_id as player_id,
        r.home_player_1_name as player_name,
        r.gender,
        r.home_country_code as country_code,
        r.source_event_id,
        (r.discipline = 'singles' and r.game_state = 'Finished') as is_finished_singles,
        e.start_date as event_start_date,
        r.fetched_at
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('stg_results_ittf__events') }} as e
        on r.source_event_id = e.source_event_id
    where
        r.gender in ('M', 'F')
        and r.home_player_1_id is not null

    union all

    select
        r.away_player_1_id as player_id,
        r.away_player_1_name as player_name,
        r.gender,
        r.away_country_code as country_code,
        r.source_event_id,
        (r.discipline = 'singles' and r.game_state = 'Finished') as is_finished_singles,
        e.start_date as event_start_date,
        r.fetched_at
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('stg_results_ittf__events') }} as e
        on r.source_event_id = e.source_event_id
    where
        r.gender in ('M', 'F')
        and r.away_player_1_id is not null

    union all

    select
        r.home_player_2_id as player_id,
        r.home_player_2_name as player_name,
        r.gender,
        r.home_country_code as country_code,
        r.source_event_id,
        false as is_finished_singles,
        e.start_date as event_start_date,
        r.fetched_at
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('stg_results_ittf__events') }} as e
        on r.source_event_id = e.source_event_id
    where
        r.gender in ('M', 'F')
        and r.home_player_2_id is not null

    union all

    select
        r.away_player_2_id as player_id,
        r.away_player_2_name as player_name,
        r.gender,
        r.away_country_code as country_code,
        r.source_event_id,
        false as is_finished_singles,
        e.start_date as event_start_date,
        r.fetched_at
    from {{ ref('stg_results_ittf__rubbers') }} as r
    inner join {{ ref('stg_results_ittf__events') }} as e
        on r.source_event_id = e.source_event_id
    where
        r.gender in ('M', 'F')
        and r.away_player_2_id is not null
),

gender_counts as (
    select
        player_id,
        gender,
        count(*) as appearance_count,
        max(event_start_date) as latest_event_start_date
    from appearances
    group by player_id, gender
),

resolved_gender as (
    select distinct on (player_id)
        player_id,
        gender
    from gender_counts
    order by
        player_id asc,
        appearance_count desc,
        latest_event_start_date desc nulls last,
        gender asc
),

aggregated as (
    select
        a.player_id,
        (
            array_agg(
                a.player_name
                order by
                    a.event_start_date desc nulls last,
                    a.fetched_at desc,
                    a.player_name asc
            ) filter (where a.player_name is not null)
        )[1] as player_name,
        (
            array_agg(
                a.country_code
                order by
                    a.event_start_date desc nulls last,
                    a.fetched_at desc,
                    a.country_code asc
            ) filter (where a.country_code is not null)
        )[1] as country_code,
        count(distinct a.gender)::smallint as distinct_gender_count,
        max(a.event_start_date) as latest_event_start_date,
        count(distinct a.source_event_id)::integer as match_event_count,
        count(*) filter (where a.is_finished_singles)::integer as singles_matches_total,
        max(a.fetched_at) as latest_fetched_at
    from appearances as a
    group by a.player_id
)

select
    agg.player_id,
    coalesce(agg.player_name, agg.player_id) as player_name,
    rg.gender,
    agg.country_code,
    case
        when agg.player_id ~ '^[0-9]+$' and agg.player_id::bigint >= 90000
            then agg.player_id
    end as ittf_id,
    agg.distinct_gender_count,
    agg.latest_event_start_date,
    agg.match_event_count,
    agg.singles_matches_total,
    agg.latest_fetched_at
from aggregated as agg
inner join resolved_gender as rg
    on agg.player_id = rg.player_id
