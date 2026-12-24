{{ config(severity='warn') }}

-- Surface score or game-count anomalies on Finished MLTT non-overridable
-- rubbers (doubles and Season 2 cross-gender singles), kept warn-only because
-- corrections.league_match_score only overrides same-gender singles rubbers so
-- an un-overridable doubles or cross-gender quirk can never deadlock dbt build.
select
    r.rubber_id,
    r.tie_id,
    r.season,
    r.match_date_local as match_date,
    r.discipline,
    r.gender_category,
    r.is_cross_gender,
    r.home_games_won,
    r.away_games_won,
    r.derived_home_games_won,
    r.derived_away_games_won,
    r.games_count,
    r.tied_games_count,
    r.has_malformed_game_score
from {{ ref('stg_mltt__rubbers') }} as r
where
    r.game_state = 'Finished'
    and (
        r.discipline = 'doubles'
        or r.is_cross_gender
    )
    and (
        r.home_games_won is null
        or r.away_games_won is null
        or r.winner_side is null
        or (r.home_games_won + r.away_games_won) <> 3
        or r.home_games_won is distinct from r.derived_home_games_won
        or r.away_games_won is distinct from r.derived_away_games_won
        or r.games_count <> 3
        or r.has_malformed_game_score
        or r.tied_games_count > 0
    )
