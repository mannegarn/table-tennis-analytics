{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Swedish per-game scores (1 row per rubber_id, game_number) across
-- Pingisligan Herrar & Damer (ttstat.se) and Bordtennis-SM (SBTF Stupa).
-- Default/walkover matches emit 0 rows here.
with ttstat_raw_games as (
    select
        'ttstat:' || m.tie_id::text || ':' || (
            {{ jsonb_safe_int(
                'r.value', 'rubber_number', sql_type='smallint', positive_only=true
            ) }}
        )::text as rubber_id,
        g.ord,
        {{ jsonb_safe_int('g.value', 'home_points', sql_type='smallint') }}
            as home_points,
        {{ jsonb_safe_int('g.value', 'away_points', sql_type='smallint') }}
            as away_points
    from {{ source('sweden', 'ttstat_matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.value -> 'games') = 'array'
                    then r.value -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, ord)
    where
        jsonb_typeof(r.value) = 'object'
        and {{ jsonb_safe_int(
            'r.value', 'rubber_number', sql_type='smallint', positive_only=true
        ) }} is not null
        and jsonb_typeof(g.value) = 'object'
),

sbtf_sides as (
    select
        'sbtf:' || btrim(m.value ->> 'id') as rubber_id,
        row_number() over (
            partition by btrim(m.value ->> 'id')
            order by
                case
                    when btrim(coalesce(p.value ->> 'display_order', '')) ~ '^[0-9]+$'
                        then (btrim(p.value ->> 'display_order'))::integer
                end asc nulls last,
                p.ord asc
        ) as side_num,
        case
            when jsonb_typeof(p.value -> 'points') = 'array'
                then p.value -> 'points'
            else '[]'::jsonb
        end as points_json
    from {{ source('sweden', 'sbtf_category_matches_raw') }} as r
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.value -> 'participants') = 'array'
                    then m.value -> 'participants'
                else '[]'::jsonb
            end
        ) with ordinality as p (value, ord)
    where
        jsonb_typeof(m.value) = 'object'
        and btrim(coalesce(m.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
        and jsonb_typeof(p.value) = 'object'
),

sbtf_side_points as (
    select
        rubber_id,
        coalesce(
            (array_agg(points_json) filter (where side_num = 1))[1],
            '[]'::jsonb
        ) as home_points_json,
        coalesce(
            (array_agg(points_json) filter (where side_num = 2))[1],
            '[]'::jsonb
        ) as away_points_json
    from sbtf_sides
    group by rubber_id
),

sbtf_points_parsed as (
    select
        sp.rubber_id,
        hp.ord,
        case
            when btrim(coalesce(hp.val, '')) ~ '^[0-9]{1,4}$'
                then btrim(hp.val)::smallint
        end as home_points,
        case
            when btrim(coalesce(ap.val, '')) ~ '^[0-9]{1,4}$'
                then btrim(ap.val)::smallint
        end as away_points
    from sbtf_side_points as sp
    cross join
        lateral jsonb_array_elements_text(sp.home_points_json)
        with ordinality as hp (val, ord)
    inner join
        lateral jsonb_array_elements_text(sp.away_points_json)
        with ordinality as ap (val, ord)
        on hp.ord = ap.ord
),

sbtf_raw_games as (
    select
        rubber_id,
        ord,
        home_points,
        away_points
    from sbtf_points_parsed
    where
        home_points is not null
        and away_points is not null
        and (home_points > 0 or away_points > 0)
),

all_raw as (
    select
        rubber_id,
        ord,
        home_points,
        away_points
    from ttstat_raw_games
    union all
    select
        rubber_id,
        ord,
        home_points,
        away_points
    from sbtf_raw_games
),

joined as (
    select
        r.rubber_id,
        r.source_event_id,
        r.season,
        r.best_of,
        row_number() over (
            partition by r.rubber_id
            order by g.ord asc
        )::smallint as game_number,
        g.home_points,
        g.away_points,
        r.fetched_at
    from all_raw as g
    inner join {{ ref('stg_sweden__rubbers') }} as r
        on g.rubber_id = r.rubber_id
    where
        not r.is_default_upstream
        and g.home_points is not null
        and g.away_points is not null
)

select
    rubber_id,
    source_event_id,
    season,
    game_number,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    coalesce(
        game_number between 1 and coalesce(best_of, 7)
        and greatest(home_points, away_points) >= 11
        and abs(home_points - away_points) >= 2
        and (
            greatest(home_points, away_points) = 11
            or abs(home_points - away_points) = 2
        ),
        false
    ) as is_valid_11pt_game,
    fetched_at
from joined
