-- Staged British Clubs League Premier team ties (1 row per real tie across
-- finished match cards in matches_raw and upcoming fixtures in
-- division_matches_raw; withdrawn-team byes with null teamId are excluded).
with finished_ties as (
    select
        mr.match_id::text as tie_id,
        mr.match_id as upstream_match_id,
        mr.division_id,
        mr.competition_id,
        mr.competition_group,
        mr.season,
        mr.season_start_year,
        'premier-' || mr.season as source_event_id,
        d.division_stage,
        d.division_name,
        'Finished'::text as tie_state,
        nullif(btrim(mr.payload -> 'match' ->> 'date'), '')::timestamptz
            as match_start_utc,
        (
            nullif(btrim(mr.payload -> 'match' ->> 'date'), '')::timestamptz
            at time zone 'Europe/London'
        ) as match_datetime_local,
        (
            nullif(btrim(mr.payload -> 'match' ->> 'date'), '')::timestamptz
            at time zone 'Europe/London'
        )::date as match_date_local,
        nullif(btrim(mr.payload -> 'match' ->> 'venue'), '') as venue_name,
        {{ jsonb_safe_int("mr.payload -> 'match' -> 'home'", 'id') }} as home_entrant_id,
        {{ jsonb_safe_int("mr.payload -> 'match' -> 'home'", 'teamId') }} as home_team_id,
        nullif(
            btrim(
                coalesce(
                    mr.payload -> 'match' -> 'home' ->> 'displayName',
                    mr.payload -> 'match' -> 'home' ->> 'name'
                )
            ),
            ''
        ) as home_team_name,
        {{ jsonb_safe_int("mr.payload -> 'match' -> 'away'", 'id') }} as away_entrant_id,
        {{ jsonb_safe_int("mr.payload -> 'match' -> 'away'", 'teamId') }} as away_team_id,
        nullif(
            btrim(
                coalesce(
                    mr.payload -> 'match' -> 'away' ->> 'displayName',
                    mr.payload -> 'match' -> 'away' ->> 'name'
                )
            ),
            ''
        ) as away_team_name,
        coalesce(
            {{ jsonb_safe_int("mr.payload -> 'match' -> 'home'", 'score') }},
            mr.division_home_score
        ) as home_score,
        coalesce(
            {{ jsonb_safe_int("mr.payload -> 'match' -> 'away'", 'score') }},
            mr.division_away_score
        ) as away_score,
        (nullif(btrim(mr.payload -> 'match' ->> 'forfeit'), '') is not null)
            as is_tie_forfeit,
        nullif(btrim(mr.payload -> 'match' ->> 'forfeitReason'), '')
            as forfeit_reason,
        (nullif(btrim(mr.payload -> 'match' ->> 'abandoned'), '') is not null)
            as is_tie_abandoned,
        mr.fetched_at
    from {{ source('uk', 'matches_raw') }} as mr
    inner join {{ ref('stg_uk__divisions') }} as d
        on mr.division_id = d.division_id
),

upcoming_ties_raw as (
    select
        {{ jsonb_safe_int('m.value', 'id') }} as upstream_match_id,
        dm.division_id,
        dm.competition_id,
        dm.competition_group,
        dm.season,
        dm.season_start_year,
        'premier-' || dm.season as source_event_id,
        d.division_stage,
        d.division_name,
        'Scheduled'::text as tie_state,
        nullif(btrim(m.value ->> 'date'), '')::timestamptz as match_start_utc,
        (
            nullif(btrim(m.value ->> 'date'), '')::timestamptz
            at time zone 'Europe/London'
        ) as match_datetime_local,
        (
            nullif(btrim(m.value ->> 'date'), '')::timestamptz
            at time zone 'Europe/London'
        )::date as match_date_local,
        nullif(btrim(m.value ->> 'venue'), '') as venue_name,
        {{ jsonb_safe_int("m.value -> 'home'", 'id') }} as home_entrant_id,
        {{ jsonb_safe_int("m.value -> 'home'", 'teamId') }} as home_team_id,
        nullif(
            btrim(
                coalesce(
                    m.value -> 'home' ->> 'displayName',
                    m.value -> 'home' ->> 'name'
                )
            ),
            ''
        ) as home_team_name,
        {{ jsonb_safe_int("m.value -> 'away'", 'id') }} as away_entrant_id,
        {{ jsonb_safe_int("m.value -> 'away'", 'teamId') }} as away_team_id,
        nullif(
            btrim(
                coalesce(
                    m.value -> 'away' ->> 'displayName',
                    m.value -> 'away' ->> 'name'
                )
            ),
            ''
        ) as away_team_name,
        null::integer as home_score,
        null::integer as away_score,
        false as is_tie_forfeit,
        null::text as forfeit_reason,
        false as is_tie_abandoned,
        dm.fetched_at
    from {{ source('uk', 'division_matches_raw') }} as dm
    inner join {{ ref('stg_uk__divisions') }} as d
        on dm.division_id = d.division_id
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(dm.payload -> 'upcoming') = 'object'
                    and jsonb_typeof(dm.payload -> 'upcoming' -> 'matches') = 'array'
                    then dm.payload -> 'upcoming' -> 'matches'
                else '[]'::jsonb
            end
        ) as m (value)
    where
        jsonb_typeof(m.value) = 'object'
        and {{ jsonb_safe_int('m.value', 'id') }} is not null
        and {{ jsonb_safe_int("m.value -> 'home'", 'teamId') }} is not null
        and {{ jsonb_safe_int("m.value -> 'away'", 'teamId') }} is not null
),

upcoming_ties as (
    select distinct on (u.upstream_match_id)
        u.upstream_match_id::text as tie_id,
        u.upstream_match_id,
        u.division_id,
        u.competition_id,
        u.competition_group,
        u.season,
        u.season_start_year,
        u.source_event_id,
        u.division_stage,
        u.division_name,
        u.tie_state,
        u.match_start_utc,
        u.match_datetime_local,
        u.match_date_local,
        u.venue_name,
        u.home_entrant_id,
        u.home_team_id,
        u.home_team_name,
        u.away_entrant_id,
        u.away_team_id,
        u.away_team_name,
        u.home_score,
        u.away_score,
        u.is_tie_forfeit,
        u.forfeit_reason,
        u.is_tie_abandoned,
        u.fetched_at
    from upcoming_ties_raw as u
    left join finished_ties as f
        on u.upstream_match_id = f.upstream_match_id
    where f.upstream_match_id is null
    order by u.upstream_match_id asc, u.fetched_at desc, u.division_id desc
),

combined as (
    select * from finished_ties
    union all
    select * from upcoming_ties
)

select
    tie_id,
    upstream_match_id,
    division_id,
    competition_id,
    competition_group,
    season,
    season_start_year,
    source_event_id,
    division_stage,
    division_name,
    tie_state,
    match_start_utc,
    match_datetime_local,
    match_date_local,
    venue_name,
    home_entrant_id,
    home_team_id,
    home_team_name,
    away_entrant_id,
    away_team_id,
    away_team_name,
    home_score,
    away_score,
    case
        when tie_state <> 'Finished' then null::text
        when home_score > away_score then 'Home'
        when away_score > home_score then 'Away'
        when
            home_score is not null
            and away_score is not null
            and home_score = away_score
            and home_score > 0
            then 'Draw'
    end as winner_side,
    is_tie_forfeit,
    forfeit_reason,
    is_tie_abandoned,
    case division_stage
        when 'top_half' then 'Premier Top Half'
        when 'bottom_half' then 'Premier Bottom Half'
        else 'Premier Division'
    end as raw_round_token,
    'LEAGUE'::text as round_code,
    'League'::text as round_name,
    'league'::text as round_stage,
    10::smallint as round_order,
    fetched_at
from combined
