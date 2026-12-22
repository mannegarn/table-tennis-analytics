{{ config(
    alias='fct_senior_singles_games',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, game_number)",
        "analyze {{ this }}",
    ],
) }}

-- Clean ETTU senior singles per-game fact table (1 row per played game),
-- mirroring marts_wtt.fct_senior_singles_games, marts_ttbl.fct_senior_singles_games,
-- marts_ttbl_damen.fct_senior_singles_games, and
-- marts_tleague.fct_senior_singles_games for unified marts UNION ALL while
-- retaining ETTU's is_decider_6pt_game flag on the source mart.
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
    g.is_decider_6pt_game
from {{ ref('int_ettu_senior_singles_games') }} as g
inner join {{ ref('ettu__fct_senior_singles_matches') }} as fm
    on
        g.source_event_id = fm.source_event_id
        and g.rubber_id = fm.document_code
where fm.result_type in ('played', 'draw')
