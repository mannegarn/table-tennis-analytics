{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A Finished or Walkover Spanish team tie has an outer tie score that '
        'disagrees with summed inner singles + doubles rubber wins (or an '
        'unexpected score on an admin-override tie).'
    )
}}) }}

-- Verify summed inner singles + doubles rubber wins in stg_spain__rubbers
-- equal outer home_tie_score and away_tie_score on every non-is_admin_override
-- Finished tie, assert 4-0/0-4 on is_admin_override Finished ties, and assert
-- 0 played rubbers on Walkover ties.
with rubber_wins as (
    select
        tie_id,
        count(*)::smallint as finished_rubbers_count,
        count(*) filter (where winner_side = 'Home')::smallint as home_rubbers_won,
        count(*) filter (where winner_side = 'Away')::smallint as away_rubbers_won
    from {{ ref('stg_spain__rubbers') }}
    where game_state = 'Finished'
    group by tie_id
),

bad_ties as (
    select
        t.tie_id,
        t.source_event_id,
        t.season,
        t.collection_mode,
        t.tie_state,
        t.is_admin_override,
        t.home_tie_score,
        t.away_tie_score,
        coalesce(rw.finished_rubbers_count, 0::smallint) as finished_rubbers_count,
        coalesce(rw.home_rubbers_won, 0::smallint) as home_rubbers_won,
        coalesce(rw.away_rubbers_won, 0::smallint) as away_rubbers_won,
        case
            when
                t.tie_state = 'Walkover'
                and coalesce(rw.finished_rubbers_count, 0) <> 0
                then 'walkover_has_played_rubbers'
            when
                t.tie_state = 'Scheduled'
                and coalesce(rw.finished_rubbers_count, 0) <> 0
                then 'scheduled_tie_has_played_rubbers'
            when
                t.tie_state = 'Cancelled'
                and coalesce(rw.finished_rubbers_count, 0) <> 0
                then 'cancelled_tie_has_played_rubbers'
            when
                t.tie_state = 'Finished'
                and coalesce(rw.finished_rubbers_count, 0) = 0
                then 'finished_tie_missing_rubbers'
            when
                t.tie_state = 'Finished'
                and t.is_admin_override
                and not (
                    greatest(
                        coalesce(t.home_tie_score, -1),
                        coalesce(t.away_tie_score, -1)
                    ) = 4
                    and least(
                        coalesce(t.home_tie_score, -1),
                        coalesce(t.away_tie_score, -1)
                    ) = 0
                )
                then 'admin_override_unexpected_score'
            when
                t.tie_state = 'Finished'
                and not t.is_admin_override
                and (
                    t.home_tie_score is distinct from coalesce(rw.home_rubbers_won, 0::smallint)
                    or t.away_tie_score is distinct from coalesce(rw.away_rubbers_won, 0::smallint)
                )
                then 'tie_score_vs_rubber_wins_mismatch'
        end as violation
    from {{ ref('stg_spain__ties') }} as t
    left join rubber_wins as rw
        on t.tie_id = rw.tie_id
)

select
    tie_id,
    source_event_id,
    season,
    collection_mode,
    tie_state,
    is_admin_override,
    home_tie_score,
    away_tie_score,
    finished_rubbers_count,
    home_rubbers_won,
    away_rubbers_won,
    violation
from bad_ties
where violation is not null
