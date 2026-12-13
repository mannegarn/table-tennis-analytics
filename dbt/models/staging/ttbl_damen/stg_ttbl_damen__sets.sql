{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpivot played TTBL Damen sets (1..5) from Finished rubbers, stripping (0, 0)
-- padding while preserving 1-based set_number and flagging non-standard 11-pt scores.
select
    r.rubber_id,
    r.meeting_id,
    r.season,
    r.group_id,
    r.competition_type,
    r.source_event_id,
    r.rubber_index,
    r.discipline,
    s.set_number::smallint as set_number,
    s.home_points,
    s.away_points,
    abs(s.home_points - s.away_points)::smallint as point_margin,
    case
        when s.home_points > s.away_points then 'Home'
        when s.away_points > s.home_points then 'Away'
    end as winner_side,
    (
        (
            greatest(s.home_points, s.away_points) = 11
            and least(s.home_points, s.away_points) between 0 and 9
        )
        or (
            greatest(s.home_points, s.away_points) > 11
            and least(s.home_points, s.away_points) >= 10
            and abs(s.home_points - s.away_points) = 2
        )
    ) as is_standard_11pt_score
from {{ ref('stg_ttbl_damen__rubbers') }} as r
cross join
    lateral (
        values
            (1, r.set_1_home_score, r.set_1_away_score),
            (2, r.set_2_home_score, r.set_2_away_score),
            (3, r.set_3_home_score, r.set_3_away_score),
            (4, r.set_4_home_score, r.set_4_away_score),
            (5, r.set_5_home_score, r.set_5_away_score)
    ) as s (set_number, home_points, away_points)
where
    r.game_state = 'Finished'
    and s.home_points is not null
    and s.away_points is not null
    and not (s.home_points = 0 and s.away_points = 0)
