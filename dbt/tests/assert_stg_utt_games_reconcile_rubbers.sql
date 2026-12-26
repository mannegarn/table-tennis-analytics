{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'Unpacked stg_utt__games rows disagree with stg_utt__rubbers game counts or exist for a non-Finished rubber. Check staging_utt SQL.',
}}) }}

-- Verify unpacked stg_utt__games counts and game winners reconcile exactly
-- with stg_utt__rubbers for every Finished rubber with games_count > 0, and
-- that non-Finished or zero-game rubbers emit 0 game rows.
with game_agg as (
    select
        rubber_id,
        count(*)::smallint as actual_games_count,
        count(*) filter (where winner_side = 'Home')::smallint as actual_home_wins,
        count(*) filter (where winner_side = 'Away')::smallint as actual_away_wins
    from {{ ref('stg_utt__games') }}
    group by rubber_id
)

select
    coalesce(r.rubber_id, g.rubber_id) as rubber_id,
    r.source_event_id,
    r.match_date_local as match_date,
    r.home_player_1_name,
    r.away_player_1_name,
    r.game_state,
    r.games_count,
    r.derived_home_games_won,
    r.derived_away_games_won,
    g.actual_games_count,
    g.actual_home_wins,
    g.actual_away_wins
from {{ ref('stg_utt__rubbers') }} as r
full outer join game_agg as g
    on r.rubber_id = g.rubber_id
where
    r.rubber_id is null
    or (
        r.game_state <> 'Finished'
        and g.actual_games_count is not null
    )
    or (
        r.game_state = 'Finished'
        and r.games_count > 0
        and (
            g.actual_games_count is distinct from r.games_count
            or g.actual_home_wins is distinct from r.derived_home_games_won
            or g.actual_away_wins is distinct from r.derived_away_games_won
        )
    )
    or (
        r.game_state = 'Finished'
        and r.games_count = 0
        and g.actual_games_count is not null
    )
