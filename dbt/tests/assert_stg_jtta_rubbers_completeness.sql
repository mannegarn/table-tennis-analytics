{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A staged All-Japan match has an unexpected score, round, category, or winner mismatch not covered by a league score override. Inspect the row and add a score override or fix staging.'
}}) }}

-- Verify every staged All-Japan match has consistent category/format/round
-- mapping, valid score/winner consistency, and winner-name agreement, while
-- splitting overall-score vs per-game override exemptions cleanly so raw
-- staging never deadlocks dbt build on an upstream typo or retirement.
with active_overrides as (
    select
        rubber_id,
        (
            overall_scores is not null
            or upper(coalesce(result_code, '')) in (
                'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
            )
        ) as has_overall_or_default_override,
        (
            results_game_scores is not null
            or upper(coalesce(result_code, '')) in (
                'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
            )
        ) as has_game_or_default_override
    from {{ ref('jtta_match_score_overrides') }}
)

select
    r.rubber_id,
    r.match_date_local as match_date,
    r.round_label_ja,
    r.home_player_1_name,
    r.away_player_1_name,
    r.overall_score_raw,
    r.results_game_scores_raw,
    r.winner_side,
    r.winner_name_ja,
    case
        when
            r.category is distinct from r.raw_category
            or left(r.match_code, 2) is distinct from r.category
            then 'category_mismatch'
        when r.round_code is null or r.best_of is null
            then 'unmapped_round_or_format'
        when r.is_bye and not r.is_walkover
            then 'bye_without_walkover'
        when r.has_malformed_game_token
            then 'malformed_game_score_token'
        when r.is_walkover and r.games_count > 0
            then 'walkover_has_game_scores'
        when
            not r.is_walkover
            and (
                r.home_games_won is null
                or r.away_games_won is null
                or r.winner_side is null
                or greatest(r.home_games_won, r.away_games_won)
                <> (r.best_of + 1) / 2
                or least(r.home_games_won, r.away_games_won)
                not between 0 and (r.best_of - 1) / 2
            )
            then 'unexpected_played_score'
        when
            not r.is_walkover
            and (
                r.home_games_won is distinct from r.derived_home_games_won
                or r.away_games_won is distinct from r.derived_away_games_won
            )
            then 'played_score_disagrees_with_games'
        when
            r.is_walkover
            and not r.is_double_walkover
            and r.winner_side is null
            then 'single_walkover_missing_winner'
        when
            r.winner_side = 1
            and r.winner_name_ja is distinct from r.home_player_1_name
            then 'winner_name_disagrees_with_p1'
        when
            r.winner_side = 2
            and r.winner_name_ja is distinct from r.away_player_1_name
            then 'winner_name_disagrees_with_p2'
        when
            r.is_double_walkover
            and (r.winner_side is not null or r.winner_name_ja is not null)
            then 'double_walkover_has_winner'
    end as violation
from {{ ref('stg_jtta__rubbers') }} as r
left join active_overrides as o
    on r.rubber_id = o.rubber_id
where
    r.category is distinct from r.raw_category
    or left(r.match_code, 2) is distinct from r.category
    or r.round_code is null
    or r.best_of is null
    or (r.is_bye and not r.is_walkover)
    or (
        not r.is_bye
        and (
            (
                not coalesce(o.has_game_or_default_override, false)
                and r.has_malformed_game_token
            )
            or (
                not coalesce(o.has_overall_or_default_override, false)
                and not coalesce(o.has_game_or_default_override, false)
                and not r.is_walkover
                and (
                    r.home_games_won is distinct from r.derived_home_games_won
                    or r.away_games_won is distinct from r.derived_away_games_won
                )
            )
            or (
                not coalesce(o.has_overall_or_default_override, false)
                and (
                    (r.is_walkover and r.games_count > 0)
                    or (
                        not r.is_walkover
                        and (
                            r.home_games_won is null
                            or r.away_games_won is null
                            or r.winner_side is null
                            or greatest(r.home_games_won, r.away_games_won)
                            <> (r.best_of + 1) / 2
                            or least(r.home_games_won, r.away_games_won)
                            not between 0 and (r.best_of - 1) / 2
                        )
                    )
                    or (
                        r.is_walkover
                        and not r.is_double_walkover
                        and r.winner_side is null
                    )
                    or (
                        r.winner_side = 1
                        and r.winner_name_ja is distinct from r.home_player_1_name
                    )
                    or (
                        r.winner_side = 2
                        and r.winner_name_ja is distinct from r.away_player_1_name
                    )
                    or (
                        r.is_double_walkover
                        and (r.winner_side is not null or r.winner_name_ja is not null)
                    )
                )
            )
        )
    )
