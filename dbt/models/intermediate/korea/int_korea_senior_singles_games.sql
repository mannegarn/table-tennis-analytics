{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player same-gender Korean senior
-- singles matches across KSOC and KTTP. Excludes defaults
-- (WO/RET/INJ/DSQ/DNS/NO_SCORE) and OMIT overrides; applies verified score
-- fixes from staging_corrections.korea_match_score_overrides; validates KSOC
-- standard 11-pt win-by-2 and KTTP Game 5 first_to_6_deuce rules.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.upstream_source,
        r.season,
        r.rubber_number,
        r.match_format,
        r.best_of,
        r.decider_game_rule,
        r.is_default_upstream,
        r.result_code_upstream,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_korea__rubbers') }} as r
    left join {{ ref('korea_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and not r.is_self_match
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        upstream_source,
        season,
        rubber_number,
        match_format,
        best_of,
        decider_game_rule,
        upper(
            coalesce(
                override_result_code,
                case
                    when is_default_upstream then coalesce(result_code_upstream, 'WO')
                    else 'PLAYED'
                end
            )
        ) as result_code,
        override_game_scores
    from resolved_rubbers
),

override_tokens as (
    select
        e.rubber_id,
        e.tie_id,
        e.source_event_id,
        e.upstream_source,
        e.season,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.decider_game_rule,
        tok.raw_ord,
        btrim(tok.score_token) as score_token
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, raw_ord)
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
),

override_parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        upstream_source,
        season,
        rubber_number,
        match_format,
        best_of,
        decider_game_rule,
        raw_ord,
        case
            when score_token = '0-0' then null::smallint
            when score_token !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            else split_part(score_token, '-', 1)::smallint
        end as p1_points,
        case
            when score_token = '0-0' then null::smallint
            when score_token !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            else split_part(score_token, '-', 2)::smallint
        end as p2_points
    from override_tokens
),

override_games as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        upstream_source,
        season,
        rubber_number,
        match_format,
        best_of,
        decider_game_rule,
        row_number() over (
            partition by rubber_id
            order by raw_ord asc
        )::smallint as game_number,
        p1_points,
        p2_points
    from override_parsed
    where
        p1_points is not null
        and p2_points is not null
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.source_event_id,
        e.upstream_source,
        e.season,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.decider_game_rule,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_korea__games') }} as sg
        on e.rubber_id = sg.rubber_id
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is null
),

all_games as (
    select * from override_games
    union all
    select * from upstream_games
),

scored as (
    select
        ag.*,
        (ag.decider_game_rule = 'first_to_6_deuce' and ag.game_number = ag.best_of)
            as is_decider_6pt_deuce_game
    from all_games as ag
)

select
    s.rubber_id,
    s.tie_id,
    s.source_event_id,
    s.upstream_source,
    s.season,
    s.rubber_number,
    s.match_format,
    s.best_of,
    s.game_number,
    s.p1_points,
    s.p2_points,
    s.p1_points as p1_points_played,
    s.p2_points as p2_points_played,
    abs(s.p1_points - s.p2_points)::smallint as point_margin,
    case
        when s.p1_points > s.p2_points then 1::smallint
        when s.p2_points > s.p1_points then 2::smallint
    end as winner_side,
    s.is_decider_6pt_deuce_game,
    coalesce(
        s.best_of is not null
        and s.game_number between 1 and s.best_of
        and case
            when s.is_decider_6pt_deuce_game
                then (
                    (
                        greatest(s.p1_points, s.p2_points) = 6
                        and least(s.p1_points, s.p2_points) between 0 and 4
                    )
                    or (
                        greatest(s.p1_points, s.p2_points) > 6
                        and least(s.p1_points, s.p2_points) >= 5
                        and abs(s.p1_points - s.p2_points) = 2
                    )
                )
            else (
                (
                    greatest(s.p1_points, s.p2_points) = 11
                    and least(s.p1_points, s.p2_points) between 0 and 9
                )
                or (
                    greatest(s.p1_points, s.p2_points) > 11
                    and least(s.p1_points, s.p2_points) >= 10
                    and abs(s.p1_points - s.p2_points) = 2
                )
            )
        end,
        false
    ) as is_valid_game_score
from scored as s
