{{ config(severity='warn') }}

-- Surface any PLAYED TTBL Damen singles rubber that looks like an unlabelled
-- walkover (11-0, 11-0, 11-0) or mid-match retirement (two consecutive 11-0 or
-- 0-11 sets in int_ttbl_damen_senior_singles_games) so it can be audited and
-- marked WO/RET in seeds.ttbl_damen_match_score_overrides.
with consecutive_bagels as (
    select distinct g1.rubber_id
    from {{ ref('int_ttbl_damen_senior_singles_games') }} as g1
    inner join {{ ref('int_ttbl_damen_senior_singles_games') }} as g2
        on
            g1.rubber_id = g2.rubber_id
            and g2.game_number = g1.game_number + 1
    where
        (
            g1.p1_points = 11
            and g1.p2_points = 0
            and g2.p1_points = 11
            and g2.p2_points = 0
        )
        or (
            g1.p1_points = 0
            and g1.p2_points = 11
            and g2.p1_points = 0
            and g2.p2_points = 11
        )
)

select
    s.rubber_id,
    s.meeting_id,
    s.season,
    s.rubber_number,
    s.p1_player_name,
    s.p2_player_name,
    s.overall_score_raw,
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
from {{ ref('int_ttbl_damen_senior_singles') }} as s
inner join consecutive_bagels as cb
    on s.rubber_id = cb.rubber_id
inner join {{ ref('stg_ttbl_damen__rubbers') }} as r
    on s.rubber_id = r.rubber_id
where s.result_type = 'played'
