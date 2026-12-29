{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged USA Omnipong senior singles players (1 row per persistent Omnipong
-- player_id). Leaves country_code strictly NULL because Omnipong's State column
-- mixes US residential states of foreign pros with non-ISO codes (CH=China,
-- CN=Canada, FN=Foreign, BC/ON Canadian provinces). Preserves state_code_raw,
-- club_name, and latest_usatt_rating from t=100 rosters for Review UI context.
with appearances as (
    select
        home_player_1_id as player_id,
        p1_omnipong_player_id as omnipong_player_id,
        tournament_id,
        event_year,
        gender,
        home_player_1_name as full_name,
        home_player_1_name_raw as name_raw,
        p1_rating as draw_rating,
        rubber_id,
        fetched_at
    from {{ ref('stg_usa__rubbers') }}
    where home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        p2_omnipong_player_id as omnipong_player_id,
        tournament_id,
        event_year,
        gender,
        away_player_1_name as full_name,
        away_player_1_name_raw as name_raw,
        p2_rating as draw_rating,
        rubber_id,
        fetched_at
    from {{ ref('stg_usa__rubbers') }}
    where away_player_1_id is not null
),

appearance_stats as (
    select
        player_id,
        min(omnipong_player_id)::integer as omnipong_player_id,
        min(event_year)::smallint as first_event_year,
        max(event_year)::smallint as latest_event_year,
        count(distinct tournament_id)::integer as tournaments_entered,
        count(*)::integer as appearance_count,
        count(distinct gender)::integer as distinct_gender_count,
        max(fetched_at) as fetched_at
    from appearances
    group by player_id
),

ranked_draw_identity as (
    select
        player_id,
        full_name,
        name_raw,
        gender,
        draw_rating,
        row_number() over (
            partition by player_id
            order by
                (full_name is not null) desc,
                event_year desc nulls last,
                tournament_id desc nulls last,
                (draw_rating is not null) desc,
                rubber_id asc
        ) as rn
    from appearances
),

roster_unpacked as materialized (
    select
        rr.tournament_id,
        ev.event_year,
        {{ jsonb_safe_int(
            'p.value',
            'omnipong_player_id',
            sql_type='integer',
            positive_only=true
        ) }} as omnipong_player_id,
        {{ jsonb_text('p.value', 'full_name') }} as roster_full_name,
        {{ jsonb_text('p.value', 'name_raw') }} as roster_name_raw,
        {{ jsonb_text('p.value', 'state_code_raw') }} as state_code_raw,
        {{ jsonb_text('p.value', 'club_name') }} as club_name,
        coalesce(
            {{ jsonb_safe_int(
                'p.value',
                'elig_rating',
                sql_type='smallint',
                positive_only=true
            ) }},
            {{ jsonb_safe_int(
                'p.value',
                'seed_rating',
                sql_type='smallint',
                positive_only=true
            ) }}
        ) as roster_rating
    from {{ source('usa', 'rosters_raw') }} as rr
    inner join {{ ref('stg_usa__events') }} as ev
        on rr.tournament_id = ev.tournament_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rr.payload -> 'players') = 'array'
                    then rr.payload -> 'players'
                else '[]'::jsonb
            end
        ) as p (value)
    where jsonb_typeof(p.value) = 'object'
),

latest_roster as (
    select
        omnipong_player_id::text as player_id,
        roster_full_name,
        roster_name_raw,
        state_code_raw,
        club_name,
        roster_rating,
        row_number() over (
            partition by omnipong_player_id
            order by
                event_year desc nulls last,
                tournament_id desc nulls last,
                (state_code_raw is not null) desc,
                (club_name is not null) desc,
                (roster_rating is not null) desc
        ) as rn
    from roster_unpacked
    where omnipong_player_id is not null
)

select
    s.player_id,
    s.omnipong_player_id,
    coalesce(r.roster_full_name, d.full_name) as full_name,
    coalesce(r.roster_name_raw, d.name_raw) as name_raw,
    d.gender,
    null::text as country_code,
    r.state_code_raw,
    r.club_name,
    coalesce(r.roster_rating, d.draw_rating) as latest_usatt_rating,
    s.first_event_year,
    s.latest_event_year,
    s.tournaments_entered,
    s.appearance_count,
    s.distinct_gender_count,
    s.fetched_at
from appearance_stats as s
inner join ranked_draw_identity as d
    on
        s.player_id = d.player_id
        and d.rn = 1
left join latest_roster as r
    on
        s.player_id = r.player_id
        and r.rn = 1
