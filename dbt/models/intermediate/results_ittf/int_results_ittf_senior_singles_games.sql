{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player results.ittf.com senior
-- singles matches and team rubbers. Excludes defaults (WO/RET/INJ/DSQ/DNS/
-- NO_SCORE) and OMIT overrides; validates standard 11-point win-by-2 rules
-- within best_of or scheduled_games.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.rubber_number,
        r.match_format as upstream_match_format,
        r.scheduled_games,
        r.home_games_won,
        r.away_games_won,
        r.is_default_upstream,
        r.is_no_score_upstream,
        r.result_code_upstream,
        nullif(btrim(o.overall_scores), '') as override_overall_scores,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores,
        case
            when r.match_format = 'fixed_3_games' then null::smallint
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and greatest(
                    split_part(btrim(o.overall_scores), '-', 1)::integer,
                    split_part(btrim(o.overall_scores), '-', 2)::integer
                ) = 4
                then 7::smallint
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and greatest(
                    split_part(btrim(o.overall_scores), '-', 1)::integer,
                    split_part(btrim(o.overall_scores), '-', 2)::integer
                ) = 3
                then 5::smallint
            else r.best_of
        end as best_of
    from {{ ref('stg_results_ittf__rubbers') }} as r
    left join {{ ref('results_ittf_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and not r.is_cross_gender
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season,
        rubber_number,
        case
            when upstream_match_format = 'fixed_3_games'
                then 'fixed_3_games'::text
            when best_of = 7 then 'best_of_7'::text
            else 'best_of_5'::text
        end as match_format,
        best_of,
        scheduled_games,
        upper(
            coalesce(
                override_result_code,
                case
                    when is_default_upstream then coalesce(result_code_upstream, 'WO')
                    when is_no_score_upstream then 'NO_SCORE'
                    when
                        upstream_match_format = 'fixed_3_games'
                        and home_games_won is not null
                        and away_games_won is not null
                        and home_games_won = away_games_won
                        and home_games_won > 0
                        then 'DRAW'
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
        e.season,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.scheduled_games,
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
        season,
        rubber_number,
        match_format,
        best_of,
        scheduled_games,
        raw_ord,
        case
            when score_token = '0-0' then null::smallint
            when score_token !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(score_token, '-', 1)) > 5 then null::smallint
            when split_part(score_token, '-', 1)::integer > 32767 then null::smallint
            else split_part(score_token, '-', 1)::smallint
        end as p1_points,
        case
            when score_token = '0-0' then null::smallint
            when score_token !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(score_token, '-', 2)) > 5 then null::smallint
            when split_part(score_token, '-', 2)::integer > 32767 then null::smallint
            else split_part(score_token, '-', 2)::smallint
        end as p2_points
    from override_tokens
),

override_games as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season,
        rubber_number,
        match_format,
        best_of,
        scheduled_games,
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
        e.season,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.scheduled_games,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_results_ittf__games') }} as sg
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
    source_event_id,
    season,
    rubber_number,
    match_format,
    best_of,
    scheduled_games,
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
    coalesce(
        coalesce(best_of, scheduled_games) is not null
        and game_number between 1 and coalesce(best_of, scheduled_games)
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
        ),
        false
    ) as is_valid_game_score
from all_games
