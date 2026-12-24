{{ config(
    alias='fct_senior_singles_games',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, game_number)",
        "analyze {{ this }}",
    ],
) }}

-- Clean MLTT senior singles per-game fact table (1 row per played game in a
-- same-gender MLTT singles rubber), mirroring other source senior singles game
-- fact tables for unified marts UNION ALL while retaining MLTT's 10-10 Golden
-- Point sudden-death flag on the source mart.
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
    g.is_10_10_sudden_death_game
from {{ ref('int_mltt_senior_singles_games') }} as g
inner join {{ ref('mltt__fct_senior_singles_matches') }} as fm
    on
        g.source_event_id = fm.source_event_id
        and g.rubber_id = fm.document_code
where fm.result_type in ('played', 'draw')
