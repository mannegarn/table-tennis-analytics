{{ config(
    alias='fct_senior_singles_games',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, game_number)",
        "analyze {{ this }}",
    ],
) }}

-- Clean Japan T.League senior singles per-game fact table (1 row per played
-- game, retaining official scoreboard points in p1_points/p2_points per design
-- decision #2), mirroring marts_wtt.fct_senior_singles_games,
-- marts_ttbl.fct_senior_singles_games, and
-- marts_ttbl_damen.fct_senior_singles_games for unified marts UNION ALL.
select
    fm.match_sk,
    g.game_number,
    g.p1_points,
    g.p2_points,
    g.point_margin,
    g.winner_side,
    g.is_valid_game_score
from {{ ref('int_tleague_senior_singles_games') }} as g
inner join {{ ref('tleague__fct_senior_singles_matches') }} as fm
    on
        g.source_event_id = fm.source_event_id
        and g.rubber_id = fm.document_code
where fm.result_type in ('played', 'draw')
