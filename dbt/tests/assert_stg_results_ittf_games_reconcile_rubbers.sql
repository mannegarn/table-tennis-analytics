{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'Unpacked stg_results_ittf__games rows disagree with stg_results_ittf__rubbers game counts or exist for a default/non-Finished rubber. Check staging_results_ittf SQL.',
}}) }}

-- Verify unpacked stg_results_ittf__games counts and game winners reconcile
-- exactly with stg_results_ittf__rubbers for every Finished non-default
-- non-NO_SCORE row (games_count > 0), and that defaults/unfinished/zero-game
-- rows emit 0 game rows.
with game_agg as (
    select
        rubber_id,
        count(*)::smallint as actual_games_count,
        count(*) filter (where winner_side = 1)::smallint as actual_home_wins,
        count(*) filter (where winner_side = 2)::smallint as actual_away_wins
    from {{ ref('stg_results_ittf__games') }}
    group by rubber_id
)

select
    coalesce(r.rubber_id, g.rubber_id) as rubber_id,
    r.source_event_id,
    r.match_date_local as match_date,
    r.home_player_1_name,
    r.away_player_1_name,
    r.game_state,
    r.is_default_upstream,
    r.is_no_score_upstream,
    r.games_count,
    r.derived_home_games_won,
    r.derived_away_games_won,
    g.actual_games_count,
    g.actual_home_wins,
    g.actual_away_wins
from {{ ref('stg_results_ittf__rubbers') }} as r
full outer join game_agg as g
    on r.rubber_id = g.rubber_id
where
    r.rubber_id is null
    or (
        (
            r.game_state <> 'Finished'
            or r.is_default_upstream
            or r.is_no_score_upstream
        )
        and g.actual_games_count is not null
    )
    or (
        r.game_state = 'Finished'
        and not r.is_default_upstream
        and not r.is_no_score_upstream
        and r.games_count > 0
        and (
            g.actual_games_count is distinct from r.games_count
            or g.actual_home_wins is distinct from r.derived_home_games_won
            or g.actual_away_wins is distinct from r.derived_away_games_won
        )
    )
    or (
        r.game_state = 'Finished'
        and not r.is_default_upstream
        and not r.is_no_score_upstream
        and r.games_count = 0
        and g.actual_games_count is not null
    )
