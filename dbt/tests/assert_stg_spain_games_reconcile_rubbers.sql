{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'Unpacked stg_spain__games rows disagree with stg_spain__rubbers game '
        'counts or exist for a non-Finished rubber. Check staging_spain SQL.'
    )
}}) }}

-- Pure unpacking check (zero override exemptions): verify stg_spain__games
-- counts and game winners reconcile exactly with stg_spain__rubbers for every
-- Finished rubber, and that no stg_spain__games rows exist for non-Finished
-- rubbers.
with game_totals as (
    select
        rubber_id,
        count(*)::smallint as unpacked_games_count,
        count(*) filter (where winner_side = 'Home')::smallint as derived_home_games,
        count(*) filter (where winner_side = 'Away')::smallint as derived_away_games
    from {{ ref('stg_spain__games') }}
    group by rubber_id
),

finished_rubbers as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        rubber_number,
        games_count,
        derived_home_games_won,
        derived_away_games_won
    from {{ ref('stg_spain__rubbers') }}
    where game_state = 'Finished'
)

select
    coalesce(r.rubber_id, gt.rubber_id) as rubber_id,
    r.tie_id,
    r.source_event_id,
    r.rubber_number,
    r.games_count,
    r.derived_home_games_won,
    r.derived_away_games_won,
    coalesce(gt.unpacked_games_count, 0::smallint) as unpacked_games_count,
    coalesce(gt.derived_home_games, 0::smallint) as derived_home_games,
    coalesce(gt.derived_away_games, 0::smallint) as derived_away_games
from finished_rubbers as r
full outer join game_totals as gt
    on r.rubber_id = gt.rubber_id
where
    r.rubber_id is null
    or r.games_count is distinct from coalesce(gt.unpacked_games_count, 0::smallint)
    or r.derived_home_games_won is distinct from coalesce(gt.derived_home_games, 0::smallint)
    or r.derived_away_games_won is distinct from coalesce(gt.derived_away_games, 0::smallint)
