{{ config(severity='warn') }}

-- Surface any PLAYED T.League singles rubber that looks like an unlabelled
-- walkover (has_walkover_marker or 11-0, 11-0, 11-0) or mid-match retirement
-- (two consecutive 11-0 or 0-11 games in int_tleague_senior_singles_games) so
-- it can be audited and marked WO/RET in seeds.tleague_match_score_overrides.
with consecutive_bagels as (
    select distinct g1.rubber_id
    from {{ ref('int_tleague_senior_singles_games') }} as g1
    inner join {{ ref('int_tleague_senior_singles_games') }} as g2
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
    s.tie_id,
    s.season,
    s.rubber_number,
    s.p1_player_name,
    s.p2_player_name,
    s.overall_score_raw,
    r.has_walkover_marker,
    r.results_game_scores
from {{ ref('int_tleague_senior_singles') }} as s
inner join {{ ref('stg_tleague__rubbers') }} as r
    on s.rubber_id = r.rubber_id
left join consecutive_bagels as cb
    on s.rubber_id = cb.rubber_id
where
    s.result_type = 'played'
    and (
        cb.rubber_id is not null
        or r.has_walkover_marker
    )
