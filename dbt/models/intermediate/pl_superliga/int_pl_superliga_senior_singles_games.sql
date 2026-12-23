{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player Polish LOTTO Superliga and
-- Ekstraklasa senior singles rubbers, mirroring int_ettu_senior_singles_games
-- (ADR 0013). Excludes default results (WO/DSQ/INJ/RET/DNS/NO_SCORE) and OMIT
-- overrides, applies verified score fixes from
-- staging_corrections.pl_superliga_match_score_overrides, and validates
-- standard 11-pt win-by-2 sets, 6-pt sudden-death deciders (Men >= 2023-2024
-- Bo5 5th set & 2026-2027+ R5 Bo3 3rd set; Women >= 2025-2026 Bo5 5th set),
-- and 10:10 sudden-death regular games (Men >= 2026-2027).
with eligible_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.match_id,
        r.league_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.division,
        r.gender,
        r.rubber_number,
        r.match_format,
        r.best_of,
        r.has_6pt_decider_rule,
        r.has_10_10_sudden_death_rule,
        upper(coalesce(nullif(btrim(o.result_code), ''), 'PLAYED')) as result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    left join {{ ref('pl_superliga_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

override_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.match_id,
        e.league_id,
        e.source_event_id,
        e.season,
        e.season_start_year,
        e.division,
        e.gender,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.has_6pt_decider_rule,
        e.has_10_10_sudden_death_rule,
        tok.game_number::smallint as game_number,
        split_part(btrim(tok.score_token), '-', 1)::smallint as p1_points,
        split_part(btrim(tok.score_token), '-', 2)::smallint as p2_points
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, game_number)
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
        and btrim(tok.score_token) ~ '^[0-9]+-[0-9]+$'
        and btrim(tok.score_token) <> '0-0'
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.match_id,
        e.league_id,
        e.source_event_id,
        e.season,
        e.season_start_year,
        e.division,
        e.gender,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.has_6pt_decider_rule,
        e.has_10_10_sudden_death_rule,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_pl_superliga__games') }} as sg
        on e.rubber_id = sg.rubber_id
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is null
),

all_games as (
    select * from override_games
    union all
    select * from upstream_games
),

scored as (
    select
        ag.*,
        (ag.has_6pt_decider_rule and ag.game_number = ag.best_of)
            as is_decider_6pt_game
    from all_games as ag
)

select
    s.rubber_id,
    s.tie_id,
    s.match_id,
    s.league_id,
    s.source_event_id,
    s.season,
    s.season_start_year,
    s.division,
    s.gender,
    s.rubber_number,
    s.match_format,
    s.best_of,
    s.has_6pt_decider_rule,
    s.has_10_10_sudden_death_rule,
    s.game_number,
    s.p1_points,
    s.p2_points,
    s.p1_points as p1_points_played,
    s.p2_points as p2_points_played,
    abs(s.p1_points - s.p2_points)::smallint as point_margin,
    case
        when s.p1_points > s.p2_points then 1::smallint
        when s.p2_points > s.p1_points then 2::smallint
    end as winner_side,
    s.is_decider_6pt_game,
    (
        s.has_10_10_sudden_death_rule
        and not s.is_decider_6pt_game
        and s.game_number between 1 and s.best_of
        and greatest(s.p1_points, s.p2_points) = 11
        and least(s.p1_points, s.p2_points) = 10
    ) as is_10_10_sudden_death_game,
    (
        s.game_number between 1 and s.best_of
        and case
            when s.is_decider_6pt_game
                then (
                    greatest(s.p1_points, s.p2_points) = 6
                    and least(s.p1_points, s.p2_points) between 0 and 5
                )
            when s.has_10_10_sudden_death_rule
                then (
                    greatest(s.p1_points, s.p2_points) = 11
                    and least(s.p1_points, s.p2_points) between 0 and 10
                )
            else (
                (
                    greatest(s.p1_points, s.p2_points) = 11
                    and least(s.p1_points, s.p2_points) between 0 and 9
                )
                or (
                    greatest(s.p1_points, s.p2_points) > 11
                    and least(s.p1_points, s.p2_points) >= 10
                    and abs(s.p1_points - s.p2_points) = 2
                )
            )
        end
    ) as is_valid_game_score
from scored as s
