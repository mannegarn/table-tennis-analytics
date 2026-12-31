{{ config(
    alias='fct_senior_singles_games',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, game_number)",
        "analyze {{ this }}",
    ],
) }}

-- Clean UK senior singles per-game fact table across British League Premier
-- and English Senior National Championships (1 row per played game in a
-- same-gender singles match/rubber). Unified marts.fct_senior_singles_games
-- filters out is_mart_excluded.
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
    fm.is_mart_excluded
from {{ ref('int_uk_senior_singles_games') }} as g
inner join {{ ref('uk__fct_senior_singles_matches') }} as fm
    on
        g.source_event_id = fm.source_event_id
        and g.rubber_id = fm.document_code
where fm.result_type in ('played', 'draw')
