{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished Polish team tie has an unexpected rubber count or score mismatch vs rubber wins.',
}}) }}

-- Verify Finished Polish team ties have valid played rubber counts (0 for
-- verified 3:0/0:3 team walkovers, 3..5 for played ties) reconciling with
-- home_score/away_score (allowing 3:0/0:3 administrative tie forfeits).
with bad_ties as (
    select
        t.tie_id,
        t.league_id,
        t.season,
        case
            when t.is_team_walkover and t.played_rubber_count <> 0
                then 'walkover_has_played_rubbers'
            when
                t.is_team_walkover
                and not (
                    greatest(coalesce(t.home_score, -1), coalesce(t.away_score, -1)) = 3
                    and least(coalesce(t.home_score, -1), coalesce(t.away_score, -1)) = 0
                )
                then 'walkover_unexpected_score'
            when not t.is_team_walkover and t.played_rubber_count not between 3 and 5
                then 'played_tie_invalid_played_count'
            when
                not t.is_team_walkover
                and t.is_admin_overturned_tie
                and not (
                    greatest(coalesce(t.home_score, -1), coalesce(t.away_score, -1)) = 3
                    and least(coalesce(t.home_score, -1), coalesce(t.away_score, -1)) = 0
                )
                then 'admin_overturned_tie_unexpected_score'
            when
                not t.is_team_walkover
                and not t.is_admin_overturned_tie
                and (
                    t.home_score is distinct from t.home_rubbers_won
                    or t.away_score is distinct from t.away_rubbers_won
                )
                then 'tie_score_vs_rubber_wins_mismatch'
        end as violation
    from {{ ref('stg_pl_superliga__ties') }} as t
    where t.tie_state = 'Finished'
)

select
    tie_id,
    league_id,
    season,
    violation
from bad_ties
where violation is not null
