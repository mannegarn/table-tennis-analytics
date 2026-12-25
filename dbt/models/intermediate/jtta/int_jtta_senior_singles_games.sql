{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player All-Japan senior singles
-- matches. Excludes default results (WO/RET/INJ/DSQ/DNS/NO_SCORE), cascade
-- byes, and OMIT overrides; applies verified score fixes from
-- staging_corrections.jtta_match_score_overrides and validates standard
-- 11-point win-by-2 rules within best_of.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.fiscal_year,
        r.event_year,
        r.season,
        r.match_code,
        r.rubber_number,
        r.match_format,
        r.best_of,
        r.is_walkover,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_jtta__rubbers') }} as r
    left join {{ ref('jtta_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_bye
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        fiscal_year,
        event_year,
        season,
        match_code,
        rubber_number,
        match_format,
        best_of,
        upper(
            coalesce(
                override_result_code,
                case
                    when is_walkover then 'WO'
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
        e.fiscal_year,
        e.event_year,
        e.season,
        e.match_code,
        e.rubber_number,
        e.match_format,
        e.best_of,
        tok.raw_ord,
        btrim(tok.score_token) as score_token
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, raw_ord)
    where
        e.result_code = 'PLAYED'
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
),

override_parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        fiscal_year,
        event_year,
        season,
        match_code,
        rubber_number,
        match_format,
        best_of,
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
        fiscal_year,
        event_year,
        season,
        match_code,
        rubber_number,
        match_format,
        best_of,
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
        e.fiscal_year,
        e.event_year,
        e.season,
        e.match_code,
        e.rubber_number,
        e.match_format,
        e.best_of,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_jtta__games') }} as sg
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
    source_event_id,
    fiscal_year,
    event_year,
    season,
    match_code,
    rubber_number,
    match_format,
    best_of,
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
        best_of is not null
        and game_number between 1 and best_of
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
