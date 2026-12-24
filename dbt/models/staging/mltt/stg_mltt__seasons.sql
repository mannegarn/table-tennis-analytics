{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per discovered in-scope MLTT season (Seasons 2 onward), enriched
-- with schedule-derived calendar bounds so upstream inverted season endDate
-- typos (such as Season 4's 2026-04-30 < 2026-09-01) never corrupt downstream
-- event date ranges.
with schedule_bounds as (
    select
        season_id,
        count(*)::integer as schedule_count,
        min(least(start_date, end_date)) as first_schedule_date,
        max(greatest(start_date, end_date)) as last_schedule_date
    from {{ source('mltt', 'schedule_targets') }}
    group by season_id
)

select
    sn.season_id,
    sn.season_id as source_event_id,
    sn.season_number,
    sn.season,
    sn.season_start_year::smallint as season_start_year,
    nullif(btrim(sn.season_name), '') as season_name,
    sn.is_current_season,
    sn.start_date as raw_start_date,
    sn.end_date as raw_end_date,
    (
        sn.start_date is not null
        and sn.end_date is not null
        and sn.end_date < sn.start_date
    ) as has_inverted_raw_dates,
    coalesce(sb.schedule_count, 0)::integer as schedule_count,
    sb.first_schedule_date,
    sb.last_schedule_date,
    coalesce(sb.first_schedule_date, sn.start_date, sn.end_date) as effective_start_date,
    coalesce(
        sb.last_schedule_date,
        case
            when
                sn.start_date is not null
                and sn.end_date is not null
                and sn.end_date >= sn.start_date
                then sn.end_date
            else coalesce(sn.start_date, sn.end_date)
        end
    ) as effective_end_date,
    sn.first_seen_at,
    sn.last_seen_at
from {{ source('mltt', 'season_targets') }} as sn
left join schedule_bounds as sb
    on sn.season_id = sb.season_id
