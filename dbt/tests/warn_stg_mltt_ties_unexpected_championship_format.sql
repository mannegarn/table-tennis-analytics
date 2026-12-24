{{ config(severity='warn') }}

-- Surface any MLTT Championship Weekend whose round breakdown is not exactly
-- (2 SF, 1 BRONZE, 1 F), or any regular-season weekend whose tie count is not
-- the standard 6 (catching Championship stops whose venue omits 'Championship').
with schedule_rollups as (
    select
        schedule_id,
        season,
        venue,
        bool_or(is_championship_weekend) as is_championship_weekend,
        count(*)::integer as tie_count,
        count(*) filter (where round_code = 'SF')::integer as sf_count,
        count(*) filter (where round_code = 'BRONZE')::integer as bronze_count,
        count(*) filter (where round_code = 'F')::integer as final_count,
        count(*) filter (where round_code not in ('SF', 'BRONZE', 'F'))::integer
            as other_championship_count
    from {{ ref('stg_mltt__ties') }}
    group by schedule_id, season, venue
)

select
    schedule_id,
    season,
    venue,
    is_championship_weekend,
    tie_count,
    sf_count,
    bronze_count,
    final_count,
    other_championship_count
from schedule_rollups
where
    (
        is_championship_weekend
        and (
            tie_count <> 4
            or sf_count <> 2
            or bronze_count <> 1
            or final_count <> 1
            or other_championship_count > 0
        )
    )
    or (
        not is_championship_weekend
        and tie_count <> 6
    )
