{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player ETTU senior singles matches
-- and team rubbers, mirroring int_tleague_senior_singles_games (ADR 0013).
-- Excludes default results (WO/DSQ/INJ/RET/DNS/NO_SCORE) and OMIT overrides,
-- applies verified score fixes from staging_corrections.ettu_match_score_overrides,
-- and validates both standard 11-point win-by-2 sets and ETTU club 6-point
-- sudden-death 5th sets.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.event_id,
        r.source_event_id,
        r.season,
        r.competition_family,
        r.rubber_ordinal as rubber_number,
        r.is_team_rubber,
        r.is_golden_match,
        r.match_format,
        r.has_6pt_decider_rule,
        r.is_walkover,
        r.is_zero_point_scored,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_ettu__rubbers') }} as r
    left join {{ ref('ettu_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        event_id,
        source_event_id,
        season,
        competition_family,
        rubber_number,
        is_team_rubber,
        is_golden_match,
        match_format,
        has_6pt_decider_rule,
        upper(
            coalesce(
                override_result_code,
                case
                    when is_walkover or is_zero_point_scored then 'WO'
                    when
                        match_format = 'fixed_3_games'
                        and home_games_won = away_games_won
                        and games_count > 0
                        then 'DRAW'
                    else 'PLAYED'
                end
            )
        ) as result_code,
        override_game_scores
    from resolved_rubbers
),

override_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.event_id,
        e.source_event_id,
        e.season,
        e.competition_family,
        e.rubber_number,
        e.is_team_rubber,
        e.is_golden_match,
        e.match_format,
        e.has_6pt_decider_rule,
        tok.game_number::smallint as game_number,
        split_part(btrim(tok.score_token), '-', 1)::smallint as p1_points,
        split_part(btrim(tok.score_token), '-', 2)::smallint as p2_points
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, game_number)
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
        and btrim(tok.score_token) ~ '^[0-9]+-[0-9]+$'
        and btrim(tok.score_token) <> '0-0'
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.event_id,
        e.source_event_id,
        e.season,
        e.competition_family,
        e.rubber_number,
        e.is_team_rubber,
        e.is_golden_match,
        e.match_format,
        e.has_6pt_decider_rule,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_ettu__games') }} as sg
        on e.rubber_id = sg.rubber_id
    where
        e.result_code in ('PLAYED', 'DRAW')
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
    event_id,
    source_event_id,
    season,
    competition_family,
    rubber_number,
    is_team_rubber,
    is_golden_match,
    match_format,
    has_6pt_decider_rule,
    game_number,
    p1_points,
    p2_points,
    p1_points as p1_points_played,
    p2_points as p2_points_played,
    abs(p1_points - p2_points)::smallint as point_margin,
    case
        when p1_points > p2_points then 1::smallint
        when p2_points > p1_points then 2::smallint
    end as winner_side,
    (has_6pt_decider_rule and game_number = 5) as is_decider_6pt_game,
    case
        when has_6pt_decider_rule and game_number = 5
            then (
                greatest(p1_points, p2_points) = 6
                and least(p1_points, p2_points) between 0 and 5
            )
        else (
            (
                greatest(p1_points, p2_points) = 11
                and least(p1_points, p2_points) between 0 and 9
            )
            or (
                greatest(p1_points, p2_points) > 11
                and least(p1_points, p2_points) >= 10
                and abs(p1_points - p2_points) = 2
            )
        )
    end as is_valid_game_score
from all_games
