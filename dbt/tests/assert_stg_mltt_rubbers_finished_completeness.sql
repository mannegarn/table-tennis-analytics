{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished MLTT rubber has missing players, unknown gender, malformed scores, or an unoverridden singles score mismatch. Inspect the failing row and either add a league_match_score override or fix staging SQL.',
}}) }}

-- Verify every Finished MLTT rubber has a valid discipline, valid
-- gender_category, and exact player counts per discipline (1v1 / 2v2).
-- For singles rubbers (which support corrections.league_match_score overrides),
-- also enforce non-null game counts, a winner, and 3 well-formed games agreeing
-- with home/away_games_won unless covered by an active override (doubles score
-- anomalies surface via warn_stg_mltt_doubles_score_anomalies instead so an
-- un-overridable doubles quirk can never deadlock dbt build).
select
    r.rubber_id,
    r.tie_id,
    r.season,
    r.match_date_local as match_date,
    r.rubber_number,
    r.slot_name,
    nullif(concat_ws(' / ', r.home_player_1_name, r.home_player_2_name), '') as home_players,
    nullif(concat_ws(' / ', r.away_player_1_name, r.away_player_2_name), '') as away_players,
    r.discipline,
    r.gender_category,
    r.winner_side,
    r.home_games_won,
    r.away_games_won,
    r.derived_home_games_won,
    r.derived_away_games_won,
    r.games_count,
    r.tied_games_count,
    r.has_malformed_game_score,
    r.home_player_count,
    r.away_player_count
from {{ ref('stg_mltt__rubbers') }} as r
left join {{ ref('mltt_match_score_overrides') }} as o
    on r.rubber_id = nullif(btrim(o.rubber_id), '')
where
    r.game_state = 'Finished'
    and (
        r.discipline is null
        or r.gender_category is null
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
            r.discipline = 'singles'
            and not r.is_cross_gender
            and not (
                o.rubber_id is not null
                and (
                    o.overall_scores is not null
                    or o.results_game_scores is not null
                    or upper(coalesce(o.result_code, '')) in (
                        'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE', 'DRAW'
                    )
                )
            )
            and (
                r.home_games_won is null
                or r.away_games_won is null
                or r.winner_side is null
                or (r.home_games_won + r.away_games_won) <> 3
                or r.home_games_won is distinct from r.derived_home_games_won
                or r.away_games_won is distinct from r.derived_away_games_won
            )
        )
        or (
            r.discipline = 'singles'
            and not r.is_cross_gender
            and not (
                o.rubber_id is not null
                and (
                    o.results_game_scores is not null
                    or upper(coalesce(o.result_code, '')) in (
                        'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE', 'DRAW'
                    )
                )
            )
            and (
                r.games_count <> 3
                or r.has_malformed_game_score
                or r.tied_games_count > 0
            )
        )
    )
