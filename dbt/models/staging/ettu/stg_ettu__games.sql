{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpivot non-zero played games for all Finished (SCORED) ETTU matches and
-- team rubbers strictly from participants[].points, preserving the 6-point
-- deciding 5th-set rule used in ETTU club best-of-5 competitions.
with raw_items as (
    select
        btrim(sm.value ->> 'id') as rubber_id,
        sm.value -> 'participants' as participants_json
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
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
                when jsonb_typeof(m.value -> 'sub_matches') = 'array'
                    then m.value -> 'sub_matches'
                else '[]'::jsonb
            end
        ) as sm (value)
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
        and jsonb_typeof(sm.value) = 'object'
        and btrim(coalesce(sm.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            sm.value -> 'is_deleted' is null
            or jsonb_typeof(sm.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(sm.value -> 'is_deleted') = 'boolean'
                and not (sm.value ->> 'is_deleted')::boolean
            )
        )
        and btrim(coalesce(sm.value ->> 'status', '')) in ('SCORED', 'IN_PROGRESS')

    union all

    select
        btrim(m.value ->> 'id') as rubber_id,
        m.value -> 'participants' as participants_json
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    where
        c.discipline <> 'team'
        and jsonb_typeof(m.value) = 'object'
        and btrim(coalesce(m.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
        and btrim(coalesce(m.value ->> 'status', '')) = 'SCORED'
        and (
            jsonb_typeof(m.value -> 'sub_matches') <> 'array'
            or jsonb_array_length(m.value -> 'sub_matches') = 0
        )
),

finished_items as (
    select
        rub.rubber_id,
        rub.tie_id,
        rub.event_id,
        rub.source_event_id,
        rub.event_category_id,
        rub.competition_family,
        rub.discipline,
        rub.is_team_rubber,
        rub.is_golden_match,
        rub.is_walkover,
        rub.match_format,
        rub.has_6pt_decider_rule,
        ri.participants_json
    from {{ ref('stg_ettu__rubbers') }} as rub
    inner join raw_items as ri
        on rub.rubber_id = ri.rubber_id
    where rub.game_state = 'Finished'
),

ordered_sides as (
    select
        fi.rubber_id,
        row_number() over (
            partition by fi.rubber_id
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
    from finished_items as fi
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(fi.participants_json) = 'array'
                    then fi.participants_json
                else '[]'::jsonb
            end
        ) with ordinality as p (value, ord)
    where jsonb_typeof(p.value) = 'object'
),

side_points as (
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
    from ordered_sides
    group by rubber_id
),

unpivoted as (
    select
        fi.rubber_id,
        fi.tie_id,
        fi.event_id,
        fi.source_event_id,
        fi.event_category_id,
        fi.competition_family,
        fi.discipline,
        fi.is_team_rubber,
        fi.is_golden_match,
        fi.is_walkover,
        fi.match_format,
        fi.has_6pt_decider_rule,
        gs.game_number::smallint as game_number,
        case
            when btrim(coalesce(sp.home_points_json ->> (gs.game_number - 1), '')) ~ '^[0-9]+$'
                then (btrim(sp.home_points_json ->> (gs.game_number - 1)))::smallint
        end as home_points,
        case
            when btrim(coalesce(sp.away_points_json ->> (gs.game_number - 1), '')) ~ '^[0-9]+$'
                then (btrim(sp.away_points_json ->> (gs.game_number - 1)))::smallint
        end as away_points
    from finished_items as fi
    inner join side_points as sp
        on fi.rubber_id = sp.rubber_id
    cross join
        lateral generate_series(
            1,
            greatest(
                jsonb_array_length(sp.home_points_json),
                jsonb_array_length(sp.away_points_json)
            )
        ) as gs (game_number)
)

select
    u.rubber_id,
    u.tie_id,
    u.event_id,
    u.source_event_id,
    u.event_category_id,
    u.competition_family,
    u.discipline,
    u.is_team_rubber,
    u.is_golden_match,
    u.is_walkover,
    u.match_format,
    u.has_6pt_decider_rule,
    u.game_number,
    u.home_points,
    u.away_points,
    abs(u.home_points - u.away_points)::smallint as point_margin,
    case
        when u.home_points > u.away_points then 'Home'
        when u.away_points > u.home_points then 'Away'
    end as winner_side,
    (u.has_6pt_decider_rule and u.game_number = 5) as is_decider_6pt_game,
    case
        when u.has_6pt_decider_rule and u.game_number = 5
            then (
                greatest(u.home_points, u.away_points) = 6
                and least(u.home_points, u.away_points) between 0 and 5
            )
        else (
            (
                greatest(u.home_points, u.away_points) = 11
                and least(u.home_points, u.away_points) between 0 and 9
            )
            or (
                greatest(u.home_points, u.away_points) > 11
                and least(u.home_points, u.away_points) >= 10
                and abs(u.home_points - u.away_points) = 2
            )
        )
    end as is_standard_ettu_score
from unpivoted as u
where
    u.home_points is not null
    and u.away_points is not null
    and (u.home_points > 0 or u.away_points > 0)
