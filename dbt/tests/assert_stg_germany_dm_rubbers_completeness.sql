{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A staged Germany DM match has an unexpected score, round, category, or winner mismatch not covered by germany_dm_match_score_overrides. Inspect the row and add an override or fix staging.',
}}) }}

-- Verify every Finished staged Germany DM match has consistent category, stage,
-- round, best_of, and score/game-winner agreement, splitting overall-score vs
-- per-game override exemptions so an upstream typo never deadlocks dbt build.
with active_overrides as (
    select
        nullif(btrim(rubber_id), '') as rubber_id,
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
    from {{ ref('germany_dm_match_score_overrides') }}
)

select
    r.rubber_id,
    r.match_date_local as match_date,
    r.round_code,
    r.round_label_de,
    r.home_player_1_name,
    r.away_player_1_name,
    r.overall_score_raw,
    r.results_game_scores_raw,
    r.winner_side,
    r.advancing_name_raw,
    case
        when
            r.category is distinct from r.raw_category
            or r.stage is distinct from r.raw_stage
            then 'category_or_stage_mismatch'
        when r.round_code is null or r.best_of is null
            then 'unmapped_round_or_format'
        when r.has_malformed_game_token
            then 'malformed_game_score_token'
        when
            not r.is_walkover
            and r.result_hint is null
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
            and r.result_hint is null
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
            r.stage = 'ko'
            and r.advancing_name_raw is not null
            and r.winner_side = 1
            and r.advancing_name_raw is distinct from r.home_player_1_name_raw
            then 'advancing_name_disagrees_with_p1'
        when
            r.stage = 'ko'
            and r.advancing_name_raw is not null
            and r.winner_side = 2
            and r.advancing_name_raw is distinct from r.away_player_1_name_raw
            then 'advancing_name_disagrees_with_p2'
        when
            r.is_double_walkover
            and r.winner_side is not null
            then 'double_walkover_has_winner'
    end as violation
from {{ ref('stg_germany_dm__rubbers') }} as r
left join active_overrides as o
    on r.rubber_id = o.rubber_id
where
    r.category is distinct from r.raw_category
    or r.stage is distinct from r.raw_stage
    or r.round_code is null
    or r.best_of is null
    or (
        r.game_state = 'Finished'
        and not r.is_bye
        and (
            (
                not coalesce(o.has_game_or_default_override, false)
                and r.has_malformed_game_token
            )
            or (
                not coalesce(o.has_overall_or_default_override, false)
                and not coalesce(o.has_game_or_default_override, false)
                and not r.is_walkover
                and r.result_hint is null
                and (
                    r.home_games_won is distinct from r.derived_home_games_won
                    or r.away_games_won is distinct from r.derived_away_games_won
                )
            )
            or (
                not coalesce(o.has_overall_or_default_override, false)
                and (
                    (
                        not r.is_walkover
                        and r.result_hint is null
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
                        r.stage = 'ko'
                        and r.advancing_name_raw is not null
                        and r.winner_side = 1
                        and r.advancing_name_raw
                        is distinct from r.home_player_1_name_raw
                    )
                    or (
                        r.stage = 'ko'
                        and r.advancing_name_raw is not null
                        and r.winner_side = 2
                        and r.advancing_name_raw
                        is distinct from r.away_player_1_name_raw
                    )
                    or (
                        r.is_double_walkover
                        and r.winner_side is not null
                    )
                )
            )
        )
    )
