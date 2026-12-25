-- Staged British Clubs League Premier Division targets (1 row per division_id).
select
    dt.division_id,
    dt.competition_id,
    dt.competition_group,
    dt.season,
    dt.season_start_year,
    'premier-' || dt.season as source_event_id,
    btrim(dt.competition_name) as competition_name,
    btrim(dt.division_name) as division_name,
    dt.division_stage,
    dt.is_archived,
    dt.is_current_season,
    dm.results_count,
    dm.upcoming_count,
    dm.fetched_at as fixtures_fetched_at
from {{ source('uk', 'division_targets') }} as dt
left join {{ source('uk', 'division_matches_raw') }} as dm
    on dt.division_id = dm.division_id
