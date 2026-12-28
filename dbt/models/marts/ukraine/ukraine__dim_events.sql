{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Ukrainian senior competitions events dimension (1 unified event per Super
-- League season, Ukrainian Championships edition, Ukrainian Cup edition,
-- Super Cup, and Super League Qualifiers). Coalesces match dates into
-- start_date / end_date so ongoing seasons without an upstream end date carry
-- an accurate latest played date.
with rubber_bounds as (
    select
        source_event_id,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_ukraine__rubbers') }}
    group by source_event_id
),

tie_counts as (
    select
        source_event_id,
        count(*)::integer as tie_count,
        count(*) filter (where tie_state = 'Finished')::integer as finished_tie_count,
        count(*) filter (where tie_state = 'Walkover')::integer as walkover_tie_count
    from {{ ref('stg_ukraine__ties') }}
    group by source_event_id
),

resolved as (
    select
        e.*,
        coalesce(
            least(e.start_date, rb.min_match_date),
            e.start_date,
            rb.min_match_date
        ) as eff_start_date,
        coalesce(
            greatest(e.end_date, rb.max_match_date),
            e.end_date,
            rb.max_match_date,
            e.start_date
        ) as eff_end_date,
        coalesce(rb.has_matches, false) as has_matches,
        coalesce(rb.has_match_details, false) as has_match_details,
        coalesce(tc.tie_count, 0)::integer as tie_count,
        coalesce(tc.finished_tie_count, 0)::integer as finished_tie_count,
        coalesce(tc.walkover_tie_count, 0)::integer as walkover_tie_count
    from {{ ref('stg_ukraine__events') }} as e
    left join rubber_bounds as rb
        on e.source_event_id = rb.source_event_id
    left join tie_counts as tc
        on e.source_event_id = tc.source_event_id
)

select
    {{ surrogate_key("'ukraine'", ['source_event_id']) }} as event_sk,
    'ukraine'::text as source_system,
    source_event_id,
    event_name,
    event_type,
    event_tier_name,
    extract(year from eff_start_date)::smallint as event_year,
    eff_start_date as start_date,
    eff_end_date as end_date,
    case
        when eff_start_date <= eff_end_date
            then (eff_end_date - eff_start_date + 1)::integer
    end as duration_days,
    country,
    city,
    continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors,
    season,
    tournament_count,
    has_ongoing_tournament,
    tie_count,
    finished_tie_count,
    walkover_tie_count,
    {{ is_excluded_mart_event_family('ukraine', 'event_tier_name') }}
        as is_mart_excluded
from resolved
where eff_start_date is not null
