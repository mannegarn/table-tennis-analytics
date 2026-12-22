{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished ETTU match/rubber has missing players, malformed points, or an unoverridden score/winner mismatch. Inspect the failing row and either add a league_match_score override or fix staging SQL.',
}}) }}

-- Verify every Finished ETTU match/rubber has a winner, non-null game counts,
-- valid player counts per discipline, and (unless covered by an active score
-- or default override in ettu_match_score_overrides) well-formed non-tied
-- points agreeing with upstream_winner_side.
select
    r.rubber_id,
    r.tie_id,
    r.event_id,
    r.rubber_ordinal,
    r.discipline,
    r.is_walkover,
    r.is_zero_point_scored,
    r.has_bye_player,
    r.has_malformed_points,
    r.winner_side,
    r.upstream_winner_side,
    r.home_games_won,
    r.away_games_won,
    r.tied_games_count,
    r.home_player_count,
    r.away_player_count,
    r.home_player_1_id,
    r.home_player_2_id,
    r.away_player_1_id,
    r.away_player_2_id
from {{ ref('stg_ettu__rubbers') }} as r
left join {{ ref('ettu_match_score_overrides') }} as o
    on r.rubber_id = nullif(btrim(o.rubber_id), '')
where
    r.game_state = 'Finished'
    and (
        (
            r.winner_side is null
            and not (
                r.match_format = 'fixed_3_games'
                and r.home_games_won = r.away_games_won
                and r.games_count > 0
            )
        )
        or r.home_games_won is null
        or r.away_games_won is null
        or (
            r.discipline = 'singles'
            and (
                r.home_player_count > 1
                or r.away_player_count > 1
                or r.home_player_2_id is not null
                or r.away_player_2_id is not null
            )
        )
        or (
            not r.is_walkover
            and not r.is_zero_point_scored
            and (
                r.home_player_1_id is null
                or r.away_player_1_id is null
                or (
                    r.discipline in ('doubles', 'mixed_doubles')
                    and (r.home_player_2_id is null or r.away_player_2_id is null)
                )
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
                r.has_malformed_points
                or r.tied_games_count > 0
                or (
                    not r.is_walkover
                    and not r.is_zero_point_scored
                    and (
                        (
                            r.home_games_won > r.away_games_won
                            and r.upstream_winner_side is distinct from 1
                        )
                        or (
                            r.away_games_won > r.home_games_won
                            and r.upstream_winner_side is distinct from 2
                        )
                    )
                )
            )
        )
    )
