{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Chinese domestic players compiled from events_raw and enriched with
-- tabletennis.media player profiles (DOB, height, IOC country, hand/grip,
-- Simplified Chinese name) when linked via player_slug.
with event_players as (
    select
        r.event_key,
        r.upstream_source,
        e.season,
        r.fetched_at,
        {{ jsonb_text('p.value', 'source_player_id') }} as source_player_id,
        {{ jsonb_text('p.value', 'player_name') }} as player_name,
        {{ jsonb_text('p.value', 'player_name_zh') }} as player_name_zh,
        {{ jsonb_text('p.value', 'player_slug') }} as player_slug,
        {{ jsonb_text('p.value', 'gender_category') }} as gender,
        {{ jsonb_text('p.value', 'country_code') }} as country_code,
        {{ jsonb_text('p.value', 'team_name') }} as team_name
    from {{ source('china', 'events_raw') }} as r
    inner join {{ ref('stg_china__events') }} as e
        on r.event_key = e.event_key
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload -> 'players') = 'array'
                    then r.payload -> 'players'
                else '[]'::jsonb
            end
        ) as p (value)
    where jsonb_typeof(p.value) = 'object'
),

profile_bios as (
    select
        player_slug,
        {{ jsonb_text('payload', 'player_name') }} as profile_player_name,
        {{ jsonb_text('payload', 'player_name_zh') }} as profile_player_name_zh,
        {{ jsonb_safe_iso_date('payload', 'dob') }} as dob,
        {{ jsonb_safe_int('payload', 'height_cm', sql_type='smallint', positive_only=true) }}
            as height_cm,
        {{ jsonb_text('payload', 'country_code') }} as profile_country_code,
        {{ jsonb_text('payload', 'hand') }} as hand,
        {{ jsonb_text('payload', 'grip') }} as grip,
        {{ jsonb_text('payload', 'style') }} as style,
        fetched_at as profile_fetched_at
    from {{ source('china', 'players_raw') }}
),

base_identity as (
    select distinct on (ep.source_player_id)
        ep.source_player_id,
        ep.upstream_source,
        ep.player_name,
        ep.gender,
        ep.season as latest_season,
        ep.fetched_at
    from event_players as ep
    where ep.source_player_id is not null
    order by
        ep.source_player_id asc,
        ep.season desc,
        (ep.player_slug is not null) desc,
        ep.event_key desc
),

best_slug as (
    select distinct on (source_player_id)
        source_player_id,
        player_slug
    from event_players
    where
        source_player_id is not null
        and player_slug is not null
    order by
        source_player_id asc,
        season desc,
        event_key desc
),

best_name_zh as (
    select distinct on (source_player_id)
        source_player_id,
        player_name_zh
    from event_players
    where
        source_player_id is not null
        and player_name_zh is not null
    order by
        source_player_id asc,
        season desc,
        event_key desc
),

best_country as (
    select distinct on (source_player_id)
        source_player_id,
        country_code
    from event_players
    where
        source_player_id is not null
        and country_code is not null
    order by
        source_player_id asc,
        season desc,
        event_key desc
),

best_team as (
    select distinct on (source_player_id)
        source_player_id,
        team_name
    from event_players
    where
        source_player_id is not null
        and team_name is not null
    order by
        source_player_id asc,
        season desc,
        event_key desc
)

select
    d.source_player_id,
    d.upstream_source,
    coalesce(b.profile_player_name, d.player_name) as player_name,
    coalesce(nz.player_name_zh, b.profile_player_name_zh) as player_name_zh,
    sl.player_slug,
    d.gender,
    case d.gender
        when 'M' then 'men'
        when 'F' then 'women'
    end as gender_category,
    coalesce(b.profile_country_code, co.country_code) as country_code,
    tm.team_name,
    b.dob,
    b.height_cm,
    b.hand,
    b.grip,
    b.style,
    d.latest_season,
    coalesce(b.profile_fetched_at, d.fetched_at) as fetched_at
from base_identity as d
left join best_slug as sl
    on d.source_player_id = sl.source_player_id
left join best_name_zh as nz
    on d.source_player_id = nz.source_player_id
left join best_country as co
    on d.source_player_id = co.source_player_id
left join best_team as tm
    on d.source_player_id = tm.source_player_id
left join profile_bios as b
    on sl.player_slug = b.player_slug
