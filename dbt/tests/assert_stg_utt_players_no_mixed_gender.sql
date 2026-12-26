{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A UTT player_id appeared in both men singles slots (M1/M4) and women singles slots (M2/M5). Check upstream UTT ties for a slot shift or overwritten Strapi player record.',
}}) }}

-- Hard-fail if any UTT singles player_id appears in both male slots (M1/M4)
-- and female slots (M2/M5) across Finished singles rubbers.
select
    player_id,
    player_name,
    gender as resolved_gender,
    latest_team_name,
    distinct_gender_count,
    first_season_number,
    latest_season_number
from {{ ref('stg_utt__players') }}
where distinct_gender_count > 1
