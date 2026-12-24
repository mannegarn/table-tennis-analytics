{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per discovered MLTT weekend stop, joined with season metadata and
-- deduplicated tie counts from schedule_matches_raw.
with schedule_tie_counts as (
    select
        sm.schedule_id,
        count(
            distinct case
                when
                    jsonb_typeof(m.value) = 'object'
                    and jsonb_typeof(m.value -> 'id') = 'string'
                    and lower(btrim(m.value ->> 'id'))
                    ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    then lower(btrim(m.value ->> 'id'))
            end
        )::integer as scheduled_tie_count,
        max(sm.fetched_at) as schedule_fetched_at
    from {{ source('mltt', 'schedule_matches_raw') }} as sm
    left join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sm.payload) = 'array' then sm.payload
                else '[]'::jsonb
            end
        ) as m (value)
        on true
    group by sm.schedule_id
),

cleaned as (
    select
        st.schedule_id,
        st.season_id,
        sn.source_event_id,
        sn.season_number,
        sn.season,
        sn.season_start_year,
        sn.season_name,
        nullif(btrim(regexp_replace(coalesce(st.venue, ''), '\s+', ' ', 'g')), '') as venue,
        nullif(btrim(regexp_replace(coalesce(st.city, ''), '\s+', ' ', 'g')), '') as city,
        nullif(btrim(regexp_replace(coalesce(st.state, ''), '\s+', ' ', 'g')), '') as state,
        least(st.start_date, st.end_date) as start_date,
        greatest(st.start_date, st.end_date) as end_date,
        st.start_date as raw_start_date,
        st.end_date as raw_end_date,
        coalesce(stc.scheduled_tie_count, 0)::integer as scheduled_tie_count,
        stc.schedule_fetched_at,
        st.first_seen_at,
        st.last_seen_at
    from {{ source('mltt', 'schedule_targets') }} as st
    inner join {{ ref('stg_mltt__seasons') }} as sn
        on st.season_id = sn.season_id
    left join schedule_tie_counts as stc
        on st.schedule_id = stc.schedule_id
)

select
    c.schedule_id,
    c.season_id,
    c.source_event_id,
    c.season_number,
    c.season,
    c.season_start_year,
    c.season_name,
    c.venue,
    c.city,
    c.state,
    case
        when c.venue is not null and c.city is not null and c.state is not null
            then c.venue || ' (' || c.city || ', ' || c.state || ')'
        when c.venue is not null and c.city is not null
            then c.venue || ' (' || c.city || ')'
        when c.venue is not null
            then c.venue
        when c.city is not null and c.state is not null
            then c.city || ', ' || c.state
        else coalesce(c.city, c.state)
    end as venue_label,
    (coalesce(c.venue, '') ilike '%championship%') as is_championship_weekend,
    c.start_date,
    c.end_date,
    c.raw_start_date,
    c.raw_end_date,
    c.scheduled_tie_count,
    c.schedule_fetched_at,
    c.first_seen_at,
    c.last_seen_at
from cleaned as c
