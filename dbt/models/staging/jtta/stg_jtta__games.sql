{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged All-Japan per-game scores (1 row per rubber_id, game_number) for
-- non-walkover, non-bye senior singles matches. Unpacks matches_raw once in a
-- materialized CTE before joining to stg_jtta__rubbers so large JSONB payloads
-- are never re-detoasted per match.
with source_payloads as (
    select
        fiscal_year,
        category as raw_category,
        case
            when jsonb_typeof(payload -> 'matches') = 'array'
                then payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('jtta', 'matches_raw') }}
),

unpacked_matches as materialized (
    select
        sp.fiscal_year,
        sp.raw_category,
        {{ jsonb_text('m.value', 'match_code') }} as match_code,
        case
            when jsonb_typeof(m.value -> 'game_scores_raw') = 'array'
                then m.value -> 'game_scores_raw'
            else '[]'::jsonb
        end as game_scores_json
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.matches_json) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

raw_games as (
    select
        r.rubber_id,
        r.fiscal_year,
        r.event_year,
        r.match_code,
        r.category,
        r.best_of,
        g.raw_ord,
        btrim(g.val #>> '{}') as raw_score,
        r.fetched_at
    from unpacked_matches as u
    inner join {{ ref('stg_jtta__rubbers') }} as r
        on
            u.fiscal_year = r.fiscal_year
            and u.raw_category = r.raw_category
            and u.match_code = r.match_code
    cross join
        lateral jsonb_array_elements(u.game_scores_json)
        with ordinality as g (val, raw_ord)
    where
        not r.is_walkover
        and not r.is_bye
        and jsonb_typeof(g.val) = 'string'
),

parsed as (
    select
        rubber_id,
        fiscal_year,
        event_year,
        match_code,
        category,
        best_of,
        raw_ord,
        raw_score,
        case
            when raw_score !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(raw_score, '-', 1)) > 5 then null::smallint
            when split_part(raw_score, '-', 1)::integer > 32767 then null::smallint
            else split_part(raw_score, '-', 1)::smallint
        end as home_points,
        case
            when raw_score !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(raw_score, '-', 2)) > 5 then null::smallint
            when split_part(raw_score, '-', 2)::integer > 32767 then null::smallint
            else split_part(raw_score, '-', 2)::smallint
        end as away_points,
        fetched_at
    from raw_games
),

numbered as (
    select
        rubber_id,
        fiscal_year,
        event_year,
        match_code,
        category,
        best_of,
        row_number() over (
            partition by rubber_id
            order by raw_ord asc
        )::smallint as game_number,
        raw_score,
        home_points,
        away_points,
        fetched_at
    from parsed
    where
        home_points is not null
        and away_points is not null
)

select
    rubber_id,
    fiscal_year,
    event_year,
    match_code,
    category,
    game_number,
    raw_score,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    coalesce(
        best_of is not null
        and game_number between 1 and best_of
        and greatest(home_points, away_points) >= 11
        and abs(home_points - away_points) >= 2
        and (
            greatest(home_points, away_points) = 11
            or abs(home_points - away_points) = 2
        ),
        false
    ) as is_valid_11pt_game,
    fetched_at
from numbered
