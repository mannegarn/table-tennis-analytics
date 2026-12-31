{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player same-gender UK senior singles
-- matches and rubbers across British League Premier (Bo5) and English Senior
-- National Championships (Bo5 groups/R32, Bo7 R16-F). Excludes cross-gender
-- Senior Premier rubbers, team-forfeit placeholders without real players,
-- doubles, default results (WO/RET/DSQ/INJ/DNS/NO_SCORE), and OMIT overrides.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.division_id,
        r.competition_group,
        r.season,
        r.season_start_year,
        r.source_event_id,
        r.rubber_number,
        r.gender_category,
        r.match_format,
        r.best_of,
        r.result_suffix,
        r.is_scratch,
        r.is_forfeit,
        r.is_tie_abandoned,
        r.has_partial_played_game,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_uk__rubbers') }} as r
    left join {{ ref('uk_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and r.gender_category in ('men', 'women')
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        division_id,
        competition_group,
        season,
        season_start_year,
        source_event_id,
        rubber_number,
        gender_category,
        match_format,
        best_of,
        upper(
            coalesce(
                override_result_code,
                nullif(btrim(result_suffix), ''),
                case
                    when is_scratch and has_partial_played_game then 'RET'
                    when is_scratch or is_forfeit or is_tie_abandoned then 'WO'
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
        e.division_id,
        e.competition_group,
        e.season,
        e.season_start_year,
        e.source_event_id,
        e.rubber_number,
        e.gender_category,
        e.match_format,
        e.best_of,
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
        and btrim(tok.score_token) ~ '^[0-9]{1,4}-[0-9]{1,4}$'
        and btrim(tok.score_token) <> '0-0'
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.division_id,
        e.competition_group,
        e.season,
        e.season_start_year,
        e.source_event_id,
        e.rubber_number,
        e.gender_category,
        e.match_format,
        e.best_of,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_uk__games') }} as sg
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
    division_id,
    competition_group,
    season,
    season_start_year,
    source_event_id,
    rubber_number,
    gender_category,
    match_format,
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
    (
        best_of is not null
        and game_number between 1 and best_of
        and greatest(p1_points, p2_points) >= 11
        and (
            (
                greatest(p1_points, p2_points) = 11
                and abs(p1_points - p2_points) >= 2
            )
            or (
                greatest(p1_points, p2_points) > 11
                and abs(p1_points - p2_points) = 2
            )
        )
    ) as is_valid_game_score
from all_games
