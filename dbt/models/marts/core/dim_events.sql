with all_events as (
    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('wtt__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('ttbl__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('ttbl_damen__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('tleague__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('ettu__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('pl_superliga__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('mltt__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('jtta__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('uk__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('china__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('sweden__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('results_ittf__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('utt__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('ukraine__dim_events') }}
    where not is_mart_excluded

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('russia__dim_events') }}
    where not is_mart_excluded

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('korea__dim_events') }}
    where not is_mart_excluded

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('spain__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('multisport__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('germany_dm__dim_events') }}

    union all

    select
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        event_name,
        event_type,
        event_tier_name,
        event_year,
        start_date,
        end_date,
        duration_days,
        country,
        city,
        continent_code,
        ball_sponsor,
        table_sponsor,
        has_matches,
        has_match_details,
        has_commentary,
        has_sponsors
    from {{ ref('usa__dim_events') }}
),

catalog_match_counts as (
    select
        event_sk,
        count(*)::integer as total_matches
    from {{ ref('dim_matches') }}
    group by event_sk
),

senior_singles_counts as (
    select
        event_sk,
        count(*)::integer as senior_singles_matches
    from {{ ref('fct_senior_singles_matches') }}
    group by event_sk
)

select
    e.event_sk,
    e.source_system,
    e.source_event_id,
    e.event_name,
    e.event_type,
    e.event_tier_name,
    e.event_year,
    e.start_date,
    e.end_date,
    e.duration_days,
    e.country,
    e.city,
    e.continent_code,
    e.ball_sponsor,
    e.table_sponsor,
    e.has_matches,
    e.has_match_details,
    e.has_commentary,
    e.has_sponsors,
    coalesce(cm.total_matches, 0) as total_matches,
    coalesce(ss.senior_singles_matches, 0) as senior_singles_matches
from all_events as e
left join catalog_match_counts as cm
    on e.event_sk = cm.event_sk
left join senior_singles_counts as ss
    on e.event_sk = ss.event_sk
