{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player Spanish Superdivisión senior
-- singles rubbers. Excludes default results (WO/DSQ/INJ/RET/DNS/NO_SCORE) and
-- OMIT overrides, applies verified score fixes from
-- staging_corrections.spain_match_score_overrides, and validates standard ITTF
-- 11-point win-by-2 scoring.
with eligible_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.sexo,
        r.gender_category,
        r.rubber_number,
        r.match_format,
        r.best_of,
        upper(coalesce(nullif(btrim(o.result_code), ''), 'PLAYED')) as result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_spain__rubbers') }} as r
    left join {{ ref('spain_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

override_tokens as (
    select
        e.rubber_id,
        e.tie_id,
        e.source_event_id,
        e.season,
        e.season_start_year,
        e.sexo,
        e.gender_category,
        e.rubber_number,
        e.match_format,
        e.best_of,
        tok.tok_ord,
        btrim(tok.score_token) as score_token
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, tok_ord)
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
        season,
        season_start_year,
        sexo,
        gender_category,
        rubber_number,
        match_format,
        best_of,
        tok_ord,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$' and score_token <> '0-0'
                then split_part(score_token, '-', 1)::smallint
        end as p1_points,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$' and score_token <> '0-0'
                then split_part(score_token, '-', 2)::smallint
        end as p2_points
    from override_tokens
),

override_games as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season,
        season_start_year,
        sexo,
        gender_category,
        rubber_number,
        match_format,
        best_of,
        row_number() over (
            partition by rubber_id
            order by tok_ord asc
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
        e.season_start_year,
        e.sexo,
        e.gender_category,
        e.rubber_number,
        e.match_format,
        e.best_of,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_spain__games') }} as sg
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
    season,
    season_start_year,
    sexo,
    gender_category,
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
        game_number between 1 and best_of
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
