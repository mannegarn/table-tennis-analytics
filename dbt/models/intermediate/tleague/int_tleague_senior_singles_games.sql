{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player T.League senior singles
-- rubbers, mirroring int_ttbl_senior_singles_games (ADR 0013). Excludes
-- default results (WO/DSQ/INJ/RET/DNS) and OMIT overrides, applies verified
-- score fixes from staging_corrections.tleague_match_score_overrides, keeps official
-- scoreboard scores in p1_points/p2_points, and computes actual points played
-- in p1_points_played/p2_points_played (-6 per side on 6-6 deciding games).
with eligible_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.season,
        r.season_start_year,
        r.source_event_id,
        r.gender,
        r.stage,
        r.rubber_number,
        r.is_victory_match,
        upper(coalesce(nullif(btrim(o.result_code), ''), 'PLAYED')) as result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_tleague__rubbers') }} as r
    left join {{ ref('tleague_match_score_overrides') }} as o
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
        e.season,
        e.season_start_year,
        e.source_event_id,
        e.gender,
        e.stage,
        e.rubber_number,
        e.is_victory_match,
        tok.game_number::smallint as game_number,
        split_part(btrim(tok.score_token), '-', 1)::smallint as p1_points,
        split_part(btrim(tok.score_token), '-', 2)::smallint as p2_points,
        coalesce(sg.starts_at_6_6, false) as starts_at_6_6,
        coalesce(sg.home_timeout, false) as home_timeout,
        coalesce(sg.away_timeout, false) as away_timeout,
        coalesce(sg.rally_count, 0)::smallint as rally_count
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, game_number)
    left join {{ ref('stg_tleague__games') }} as sg
        on
            e.rubber_id = sg.rubber_id
            and tok.game_number = sg.game_number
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
        e.season,
        e.season_start_year,
        e.source_event_id,
        e.gender,
        e.stage,
        e.rubber_number,
        e.is_victory_match,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points,
        sg.starts_at_6_6,
        sg.home_timeout,
        sg.away_timeout,
        sg.rally_count
    from eligible_rubbers as e
    inner join {{ ref('stg_tleague__games') }} as sg
        on e.rubber_id = sg.rubber_id
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is null
),

all_games as (
    select * from override_games
    union all
    select * from upstream_games
)

select
    rubber_id,
    tie_id,
    season,
    season_start_year,
    source_event_id,
    gender,
    stage,
    rubber_number,
    is_victory_match,
    game_number,
    p1_points,
    p2_points,
    case
        when starts_at_6_6 then greatest(p1_points - 6, 0)::smallint
        else p1_points
    end as p1_points_played,
    case
        when starts_at_6_6 then greatest(p2_points - 6, 0)::smallint
        else p2_points
    end as p2_points_played,
    abs(p1_points - p2_points)::smallint as point_margin,
    case
        when p1_points > p2_points then 1::smallint
        when p2_points > p1_points then 2::smallint
    end as winner_side,
    starts_at_6_6,
    home_timeout,
    away_timeout,
    rally_count,
    (
        (
            not starts_at_6_6
            or (p1_points >= 6 and p2_points >= 6)
        )
        and (
            (
                greatest(p1_points, p2_points) = 11
                and least(p1_points, p2_points) between 0 and 9
            )
            or (
                greatest(p1_points, p2_points) > 11
                and least(p1_points, p2_points) >= 10
                and abs(p1_points - p2_points) = 2
            )
            or (
                greatest(p1_points, p2_points) = 11
                and least(p1_points, p2_points) = 10
            )
        )
    ) as is_valid_game_score
from all_games
