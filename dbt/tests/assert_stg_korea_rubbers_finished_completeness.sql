{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Finished Korea match has missing players, malformed points, or an unoverridden score/winner mismatch. Inspect the row and either add a league_match_score override or fix staging SQL.'
}}) }}

-- Verify every Finished Korea match in stg_korea__rubbers has required format,
-- scoring rule, and player fields, and (STRICTLY excluding rows covered by
-- korea_match_score_overrides so raw upstream typos never deadlock dbt build)
-- well-formed non-tied per-game scores agreeing with overall set counts and
-- winner_side.
with active_overrides as (
    select
        nullif(btrim(rubber_id), '') as rubber_id,
        (
            nullif(btrim(overall_scores), '') is not null
            or upper(coalesce(nullif(btrim(result_code), ''), '')) in (
                'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
            )
        ) as has_overall_or_default_override,
        (
            nullif(btrim(results_game_scores), '') is not null
            or upper(coalesce(nullif(btrim(result_code), ''), '')) in (
                'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
            )
        ) as has_game_or_default_override
    from {{ ref('korea_match_score_overrides') }}
)

select
    r.rubber_id,
    r.source_event_id,
    r.upstream_source,
    r.match_date_local as match_date,
    r.round_code,
    r.home_player_1_id,
    r.away_player_1_id,
    r.home_player_1_name,
    r.away_player_1_name,
    r.is_default_upstream,
    r.overall_score_raw,
    r.results_game_scores,
    r.winner_side,
    r.home_games_won,
    r.away_games_won,
    r.derived_home_games_won,
    r.derived_away_games_won,
    r.tied_games_count,
    r.has_malformed_game_score
from {{ ref('stg_korea__rubbers') }} as r
left join active_overrides as o
    on r.rubber_id = o.rubber_id
where
    r.game_state = 'Finished'
    and (
        r.round_code is null
        or r.best_of is null
        or r.max_points_per_game is null
        or r.advantage_per_game is null
        or (
            not r.is_default_upstream
            and (r.home_player_1_id is null or r.away_player_1_id is null)
        )
        or (
            not coalesce(o.has_overall_or_default_override, false)
            and (
                r.winner_side is null
                or (
                    not r.is_default_upstream
                    and (
                        r.home_games_won is null
                        or r.away_games_won is null
                        or (
                            r.home_games_won > r.away_games_won
                            and r.winner_side is distinct from 1
                        )
                        or (
                            r.away_games_won > r.home_games_won
                            and r.winner_side is distinct from 2
                        )
                    )
                )
            )
        )
        or (
            not coalesce(o.has_game_or_default_override, false)
            and (
                r.has_malformed_game_score
                or r.tied_games_count > 0
            )
        )
        or (
            not coalesce(o.has_overall_or_default_override, false)
            and not coalesce(o.has_game_or_default_override, false)
            and not r.is_default_upstream
            and r.games_count > 0
            and (
                r.home_games_won is distinct from r.derived_home_games_won
                or r.away_games_won is distinct from r.derived_away_games_won
            )
        )
    )
