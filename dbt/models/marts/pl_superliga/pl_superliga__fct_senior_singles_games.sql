{{ config(
    alias='fct_senior_singles_games',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, game_number)",
        "analyze {{ this }}",
    ],
) }}

-- Clean Polish LOTTO Superliga and Ekstraklasa senior singles per-game fact
-- table (1 row per played game), mirroring marts_wtt.fct_senior_singles_games,
-- marts_ttbl.fct_senior_singles_games, marts_ttbl_damen.fct_senior_singles_games,
-- marts_tleague.fct_senior_singles_games, and
-- marts_ettu.fct_senior_singles_games for unified marts UNION ALL while
-- retaining Polish 6-pt decider and 10:10 sudden-death flags on the source mart.
select
    fm.match_sk,
    g.game_number,
    g.p1_points,
    g.p2_points,
    0::smallint as starting_points,
    g.p1_points_played,
    g.p2_points_played,
    g.point_margin,
    g.winner_side,
    g.is_valid_game_score,
    fm.is_rating_eligible,
    g.is_decider_6pt_game,
    g.is_10_10_sudden_death_game
from {{ ref('int_pl_superliga_senior_singles_games') }} as g
inner join {{ ref('pl_superliga__fct_senior_singles_matches') }} as fm
    on
        g.source_event_id = fm.source_event_id
        and g.rubber_id = fm.document_code
where fm.result_type = 'played'
