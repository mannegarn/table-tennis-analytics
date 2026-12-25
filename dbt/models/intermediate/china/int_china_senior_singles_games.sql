{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player Chinese domestic senior
-- singles matches and team rubbers (Tier A rows plus any Tier B rows given
-- verified override game scores). Tier B matches without game scores emit
-- 0 rows here cleanly. Excludes defaults (WO/RET/INJ/DSQ/DNS/NO_SCORE) and
-- OMIT overrides; validates standard 11-point win-by-2 rules within
-- best_of / scheduled_games.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.event_key,
        r.season,
        r.rubber_number,
        r.match_format,
        r.best_of,
        r.scheduled_games,
        r.is_default_upstream,
        r.result_suffix,
        r.home_games_won,
        r.away_games_won,
        case
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and char_length(split_part(btrim(o.overall_scores), '-', 1)) <= 5
                and split_part(btrim(o.overall_scores), '-', 1)::integer <= 32767
                then split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and char_length(split_part(btrim(o.overall_scores), '-', 2)) <= 5
                and split_part(btrim(o.overall_scores), '-', 2)::integer <= 32767
                then split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_china__rubbers') }} as r
    left join {{ ref('china_match_score_overrides') }} as o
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
        source_event_id,
        event_key,
        season,
        rubber_number,
        match_format,
        best_of,
        scheduled_games,
        upper(
            coalesce(
                override_result_code,
                case
                    when is_default_upstream then result_suffix
                    when
                        match_format = 'fixed_3_games'
                        and coalesce(override_games_p1, home_games_won)
                        = coalesce(override_games_p2, away_games_won)
                        and coalesce(override_games_p1, home_games_won) > 0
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
        e.event_key,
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
        event_key,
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
        event_key,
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
        e.event_key,
        e.season,
        e.rubber_number,
        e.match_format,
        e.best_of,
        e.scheduled_games,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_china__games') }} as sg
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
    event_key,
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
