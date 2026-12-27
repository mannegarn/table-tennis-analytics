{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A multisport team tie outer score disagrees with summed inner '
        'singles + doubles rubber wins in stg_multisport__rubbers.'
    )
}}) }}

-- Verify summed inner singles + doubles rubber wins in stg_multisport__rubbers
-- equal outer team_1_score and team_2_score on every Finished team tie in
-- stg_multisport__ties.
with rubber_wins as (
    select
        tie_id,
        count(*)::smallint as finished_rubbers_count,
        count(*) filter (where winner_side = 1)::smallint as home_rubbers_won,
        count(*) filter (where winner_side = 2)::smallint as away_rubbers_won
    from {{ ref('stg_multisport__rubbers') }}
    where
        is_team_rubber
        and game_state = 'Finished'
    group by tie_id
),

bad_ties as (
    select
        t.tie_id,
        t.event_key,
        t.round_code,
        t.team_1_code,
        t.team_2_code,
        t.team_1_score,
        t.team_2_score,
        coalesce(rw.finished_rubbers_count, 0::smallint) as finished_rubbers_count,
        coalesce(rw.home_rubbers_won, 0::smallint) as home_rubbers_won,
        coalesce(rw.away_rubbers_won, 0::smallint) as away_rubbers_won,
        case
            when
                t.tie_state = 'Finished'
                and coalesce(rw.finished_rubbers_count, 0) = 0
                then 'finished_tie_missing_rubbers'::text
            when
                t.tie_state = 'Finished'
                and (
                    t.team_1_score is distinct from coalesce(rw.home_rubbers_won, 0::smallint)
                    or t.team_2_score is distinct from coalesce(rw.away_rubbers_won, 0::smallint)
                )
                then 'tie_score_vs_rubber_wins_mismatch'::text
        end as violation
    from {{ ref('stg_multisport__ties') }} as t
    left join rubber_wins as rw
        on t.tie_id = rw.tie_id
)

select
    tie_id,
    event_key,
    round_code,
    team_1_code,
    team_2_code,
    team_1_score,
    team_2_score,
    finished_rubbers_count,
    home_rubbers_won,
    away_rubbers_won,
    violation
from bad_ties
where violation is not null
