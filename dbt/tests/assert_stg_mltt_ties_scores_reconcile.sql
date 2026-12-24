{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished MLTT team tie score disagrees with schedule points or with the sum of its 5 rubbers plus Golden Game.',
}}) }}

-- Verify every Finished MLTT team tie reconciles:
-- 1. non-null home/away team scores
-- 2. result points match schedule points when present (unless overridden)
-- 3. teamA + teamB total points = 21 (unless overridden)
-- 4. non-walkover ties have 6-0/0-6 Golden Game and rubber + Golden Game = team_score
with overridden_ties as (
    select distinct nullif(btrim(tie_id), '') as tie_id
    from {{ ref('mltt_match_score_overrides') }}
    where nullif(btrim(tie_id), '') is not null
),

bad_ties as (
    select
        t.tie_id,
        t.schedule_id,
        t.season,
        t.match_date_local as match_date,
        t.home_team_name,
        t.away_team_name,
        t.home_team_score,
        t.away_team_score,
        t.home_rubber_points,
        t.away_rubber_points,
        t.home_golden_game_points,
        t.away_golden_game_points,
        case
            when t.home_team_score is null or t.away_team_score is null
                then 'missing_tie_score'
            when
                ot.tie_id is null
                and (
                    (
                        t.schedule_home_points is not null
                        and t.result_home_points is not null
                        and t.schedule_home_points is distinct from t.result_home_points
                    )
                    or (
                        t.schedule_away_points is not null
                        and t.result_away_points is not null
                        and t.schedule_away_points is distinct from t.result_away_points
                    )
                )
                then 'schedule_vs_result_score_mismatch'
            when
                ot.tie_id is null
                and (t.home_team_score + t.away_team_score) <> 21
                then 'tie_total_not_21'
            when
                ot.tie_id is null
                and not t.is_team_walkover
                and (
                    t.home_golden_game_points is null
                    or t.away_golden_game_points is null
                    or greatest(t.home_golden_game_points, t.away_golden_game_points) <> 6
                    or least(t.home_golden_game_points, t.away_golden_game_points) <> 0
                )
                then 'unexpected_golden_game_points'
            when
                ot.tie_id is null
                and not t.is_team_walkover
                and (
                    (t.home_rubber_points + t.home_golden_game_points)
                    is distinct from t.home_team_score
                    or (t.away_rubber_points + t.away_golden_game_points)
                    is distinct from t.away_team_score
                )
                then 'tie_score_vs_rubbers_plus_golden_mismatch'
        end as violation
    from {{ ref('stg_mltt__ties') }} as t
    left join overridden_ties as ot
        on t.tie_id = ot.tie_id
    where t.tie_state = 'Finished'
)

select
    tie_id,
    schedule_id,
    season,
    match_date,
    home_team_name,
    away_team_name,
    home_team_score,
    away_team_score,
    home_rubber_points,
    away_rubber_points,
    home_golden_game_points,
    away_golden_game_points,
    violation
from bad_ties
where violation is not null
