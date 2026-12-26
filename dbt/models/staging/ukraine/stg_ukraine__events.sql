{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per grouped Ukrainian competition event (Super League seasons,
-- Ukrainian Championships editions, Ukrainian Cup editions, Super Cup, and
-- Super League Qualifiers). Aggregates start/end dates and modal city across
-- paired Men's/Women's Singles & Teams tournaments.
with event_cities as (
    select distinct on (source_event_id)
        source_event_id,
        city
    from (
        select
            source_event_id,
            city,
            count(*) as tournament_count
        from {{ ref('stg_ukraine__tournaments') }}
        where city is not null
        group by
            source_event_id,
            city
    ) as c
    order by
        source_event_id asc,
        tournament_count desc,
        city asc
),

grouped as (
    select
        source_event_id,
        min(event_name) as event_name,
        min(event_type) as event_type,
        min(event_tier_name) as event_tier_name,
        min(season) as season,
        min(start_date) as start_date,
        max(end_date) as end_date,
        count(*)::integer as tournament_count,
        bool_or(end_date is null) as has_ongoing_tournament,
        max(fetched_at) as last_fetched_at
    from {{ ref('stg_ukraine__tournaments') }}
    group by source_event_id
)

select
    g.source_event_id,
    g.event_name,
    g.event_type,
    g.event_tier_name,
    g.season,
    extract(year from g.start_date)::smallint as event_year,
    g.start_date,
    g.end_date,
    'Ukraine'::text as country,
    ec.city,
    'europe'::text as continent_code,
    g.tournament_count,
    g.has_ongoing_tournament,
    g.last_fetched_at
from grouped as g
left join event_cities as ec
    on g.source_event_id = ec.source_event_id
