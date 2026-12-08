{{ config(
    materialized='view',
) }}

-- Unpack rally-level point rows from ingest_tleague.matches_raw.payload
-- (parsed from raw_html table.game-data-table cells with class="serve").
-- Kept as a view to avoid duplicating JSONB rally payloads on disk.
select
    m.tie_id || ':' || (r.value ->> 'rubber_number') as rubber_id,
    m.tie_id,
    m.season as source_event_id,
    (r.value ->> 'rubber_number')::smallint as rubber_number,
    (g.value ->> 'game_number')::smallint as game_number,
    (rl.value ->> 'seq')::smallint as rally_seq,
    coalesce((g.value ->> 'starts_at_6_6')::boolean, false) as starts_at_6_6,
    (rl.value ->> 'server_side')::smallint as server_side,
    (rl.value ->> 'winner_side')::smallint as winner_side,
    (rl.value ->> 'home_score')::smallint as home_score,
    (rl.value ->> 'away_score')::smallint as away_score
from {{ source('tleague', 'matches_raw') }} as m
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
            when
                jsonb_typeof(r.value) = 'object'
                and jsonb_typeof(r.value -> 'games') = 'array'
                then r.value -> 'games'
            else '[]'::jsonb
        end
    ) as g (value)
cross join
    lateral jsonb_array_elements(
        case
            when
                jsonb_typeof(g.value) = 'object'
                and jsonb_typeof(g.value -> 'rallies') = 'array'
                then g.value -> 'rallies'
            else '[]'::jsonb
        end
    ) as rl (value)
where
    jsonb_typeof(r.value) = 'object'
    and jsonb_typeof(g.value) = 'object'
    and jsonb_typeof(rl.value) = 'object'
    and coalesce((r.value ->> 'is_played')::boolean, false)
    and not coalesce((r.value ->> 'is_doubles')::boolean, false)
    and (rl.value ->> 'type') = 'point'
