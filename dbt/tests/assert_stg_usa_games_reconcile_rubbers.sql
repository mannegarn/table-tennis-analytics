{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'Unpacked stg_usa__games rows disagree with stg_usa__rubbers game '
        'counts or exist for a walkover, bye, skipped, or scheduled match. '
        'Check staging_usa SQL.'
    ),
}}) }}

-- Pure staging SQL self-consistency check: verify unpacked stg_usa__games
-- counts and game winners reconcile exactly with stg_usa__rubbers for every
-- Finished non-walkover, non-bye, non-skipped match, and that no game rows
-- exist for defaults, byes, skipped, or scheduled slots.
with game_rollup as (
    select
        rubber_id,
        count(*)::smallint as unpacked_games_count,
        count(*) filter (where winner_side = 1)::smallint as derived_home_games,
        count(*) filter (where winner_side = 2)::smallint as derived_away_games
    from {{ ref('stg_usa__games') }}
    group by rubber_id
),

expected_rubbers as (
    select
        rubber_id,
        match_date_local as match_date,
        home_player_1_name,
        away_player_1_name,
        games_count,
        derived_home_games_won,
        derived_away_games_won
    from {{ ref('stg_usa__rubbers') }}
    where
        game_state = 'Finished'
        and not is_walkover
        and not is_bye
        and not is_skipped
)

select
    coalesce(r.rubber_id, g.rubber_id) as rubber_id,
    r.match_date,
    r.home_player_1_name,
    r.away_player_1_name,
    r.games_count,
    r.derived_home_games_won,
    r.derived_away_games_won,
    coalesce(g.unpacked_games_count, 0::smallint) as unpacked_games_count,
    coalesce(g.derived_home_games, 0::smallint) as derived_home_games,
    coalesce(g.derived_away_games, 0::smallint) as derived_away_games
from expected_rubbers as r
full outer join game_rollup as g
    on r.rubber_id = g.rubber_id
where
    r.rubber_id is null
    or r.games_count is distinct from coalesce(
        g.unpacked_games_count, 0::smallint
    )
    or r.derived_home_games_won is distinct from coalesce(
        g.derived_home_games, 0::smallint
    )
    or r.derived_away_games_won is distinct from coalesce(
        g.derived_away_games, 0::smallint
    )
