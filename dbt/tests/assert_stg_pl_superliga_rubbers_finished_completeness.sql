{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished Polish Superliga/Ekstraklasa rubber has missing players, malformed scores, or an unoverridden score mismatch. Inspect the failing row and either add a league_match_score override or fix staging SQL.',
}}) }}

-- Verify every Finished Polish Superliga/Ekstraklasa rubber has a valid
-- discipline, non-null game counts, exact player counts per discipline, and
-- (unless covered by an active override in pl_superliga_match_score_overrides)
-- a winner and well-formed game scores agreeing with home/away_games_won.
select
    r.rubber_id,
    r.tie_id,
    r.league_id,
    r.season,
    r.match_date_local as match_date,
    r.division,
    r.rubber_number,
    nullif(concat_ws(' / ', r.home_player_1_name, r.home_player_2_name), '') as home_players,
    nullif(concat_ws(' / ', r.away_player_1_name, r.away_player_2_name), '') as away_players,
    r.discipline,
    r.winner_side,
    r.home_games_won,
    r.away_games_won,
    r.derived_home_games_won,
    r.derived_away_games_won,
    r.games_count,
    r.tied_games_count,
    r.has_malformed_game_score,
    r.home_player_count,
    r.away_player_count,
    r.home_player_1_id,
    r.home_player_2_id,
    r.away_player_1_id,
    r.away_player_2_id
from {{ ref('stg_pl_superliga__rubbers') }} as r
left join {{ ref('pl_superliga_match_score_overrides') }} as o
    on r.rubber_id = nullif(btrim(o.rubber_id), '')
where
    r.game_state = 'Finished'
    and (
        r.discipline is null
        or r.home_games_won is null
        or r.away_games_won is null
        or (
            r.discipline = 'singles'
            and (
                r.home_player_count <> 1
                or r.away_player_count <> 1
                or r.home_player_1_id is null
                or r.away_player_1_id is null
                or r.home_player_2_id is not null
                or r.away_player_2_id is not null
            )
        )
        or (
            r.discipline = 'doubles'
            and (
                r.home_player_count <> 2
                or r.away_player_count <> 2
                or r.home_player_1_id is null
                or r.home_player_2_id is null
                or r.away_player_1_id is null
                or r.away_player_2_id is null
            )
        )
        or (
            not (
                o.rubber_id is not null
                and (
                    o.overall_scores is not null
                    or o.results_game_scores is not null
                    or upper(coalesce(o.result_code, '')) in (
                        'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
                    )
                )
            )
            and (
                r.winner_side is null
                or r.home_games_won is distinct from r.derived_home_games_won
                or r.away_games_won is distinct from r.derived_away_games_won
            )
        )
        or (
            not (
                o.rubber_id is not null
                and (
                    o.results_game_scores is not null
                    or upper(coalesce(o.result_code, '')) in (
                        'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
                    )
                )
            )
            and (
                r.games_count = 0
                or r.has_malformed_game_score
                or r.tied_games_count > 0
            )
        )
    )
