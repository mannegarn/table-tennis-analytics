{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-set scores for Finished 2-player TTBL Damen senior singles rubbers,
-- mirroring int_ttbl_senior_singles_games (ADR 0013). Excludes default results
-- (WO/DSQ/RET/INJ/DNS) and rubbers marked OMIT in
-- staging_corrections.ttbl_damen_match_score_overrides, while applying verified score fixes.
with eligible_rubbers as (
    select
        r.rubber_id,
        r.meeting_id,
        r.season,
        r.group_id,
        r.competition_type,
        r.source_event_id,
        r.rubber_index,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.home_wo or r.guest_wo then 'WO'
                    when r.home_penalty or r.guest_penalty then 'DSQ'
                    else 'PLAYED'
                end
            )
        ) as result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores,
        r.set_1_home_score,
        r.set_1_away_score,
        r.set_2_home_score,
        r.set_2_away_score,
        r.set_3_home_score,
        r.set_3_away_score,
        r.set_4_home_score,
        r.set_4_away_score,
        r.set_5_home_score,
        r.set_5_away_score
    from {{ ref('stg_ttbl_damen__rubbers') }} as r
    left join {{ ref('ttbl_damen_match_score_overrides') }} as o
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
        e.meeting_id,
        e.season,
        e.group_id,
        e.competition_type,
        e.source_event_id,
        e.rubber_index,
        g.game_number::smallint as game_number,
        split_part(btrim(g.score_token), '-', 1)::smallint as p1_points,
        split_part(btrim(g.score_token), '-', 2)::smallint as p2_points
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as g (score_token, game_number)
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
        and btrim(g.score_token) ~ '^[0-9]+-[0-9]+$'
        and btrim(g.score_token) <> '0-0'
),

upstream_games as (
    select
        e.rubber_id,
        e.meeting_id,
        e.season,
        e.group_id,
        e.competition_type,
        e.source_event_id,
        e.rubber_index,
        s.game_number::smallint as game_number,
        s.p1_points,
        s.p2_points
    from eligible_rubbers as e
    cross join
        lateral (
            values
                (1, e.set_1_home_score, e.set_1_away_score),
                (2, e.set_2_home_score, e.set_2_away_score),
                (3, e.set_3_home_score, e.set_3_away_score),
                (4, e.set_4_home_score, e.set_4_away_score),
                (5, e.set_5_home_score, e.set_5_away_score)
        ) as s (game_number, p1_points, p2_points)
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is null
        and s.p1_points is not null
        and s.p2_points is not null
        and not (s.p1_points = 0 and s.p2_points = 0)
),

all_games as (
    select * from override_games
    union all
    select * from upstream_games
)

select
    rubber_id,
    meeting_id,
    season,
    group_id,
    competition_type,
    source_event_id,
    rubber_index,
    game_number,
    p1_points,
    p2_points,
    abs(p1_points - p2_points)::smallint as point_margin,
    case
        when p1_points > p2_points then 1::smallint
        when p2_points > p1_points then 2::smallint
    end as winner_side,
    (
        (
            greatest(p1_points, p2_points) = 11
            and least(p1_points, p2_points) between 0 and 9
        )
        or (
            greatest(p1_points, p2_points) > 11
            and least(p1_points, p2_points) >= 10
            and abs(p1_points - p2_points) = 2
        )
    ) as is_valid_game_score
from all_games
