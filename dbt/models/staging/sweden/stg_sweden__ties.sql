{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Pingisligan Herrar & Damer team ties (1 row per ttstat.se tie_id).
-- Women's Pingisligan (2023-24+) plays up to 10 rubbers and can finish 5-5
-- (winner_side = 'Draw'); team-level walkovers ('0-0 (w.o.)') carry
-- tie_state = 'Walkover' and winner_side = NULL.
with unpacked as (
    select
        btrim(t.value ->> 'tie_id') as tie_id,
        s.season_id,
        'pingisligan-' || s.season as source_event_id,
        s.season,
        s.season_start_year::smallint as season_start_year,
        case s.gender_scope
            when 'M' then 'men'::text
            when 'F' then 'women'::text
        end as gender_category,
        s.phase,
        {{ jsonb_text('t.value', 'round_label') }} as round_label,
        {{ jsonb_safe_iso_date('t.value', 'match_date_local') }} as match_date_local,
        {{ jsonb_text('t.value', 'match_time_local') }} as match_time_local,
        {{ jsonb_text('t.value', 'home_team') }} as home_team,
        {{ jsonb_text('t.value', 'away_team') }} as away_team,
        {{ jsonb_text('t.value', 'tie_score_raw') }} as tie_score_raw,
        {{ jsonb_safe_int('t.value', 'home_score', sql_type='smallint') }}
            as home_score,
        {{ jsonb_safe_int('t.value', 'away_score', sql_type='smallint') }}
            as away_score,
        coalesce({{ jsonb_text('t.value', 'tie_state') }}, 'Scheduled'::text)
            as tie_state,
        s.fetched_at
    from {{ source('sweden', 'ttstat_schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'ties') = 'array'
                    then s.payload -> 'ties'
                else '[]'::jsonb
            end
        ) as t (value)
    where
        jsonb_typeof(t.value) = 'object'
        and btrim(coalesce(t.value ->> 'tie_id', '')) ~ '^[1-9][0-9]*$'
),

deduped as (
    select distinct on (tie_id) *
    from unpacked
    order by
        tie_id asc,
        fetched_at desc
),

with_rounds as (
    select
        d.*,
        case
            when d.round_label ~* '^omgång\s+([0-9]+)'
                then (regexp_match(d.round_label, '^omgång\s+([0-9]+)', 'i'))[1]::smallint
        end as round_num
    from deduped as d
)

select
    tie_id,
    season_id,
    source_event_id,
    season,
    season_start_year,
    gender_category,
    phase,
    case
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'final%'
            then 'F'::text
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'brons%'
            then 'BRONZE'::text
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'semifinal%'
            then 'SF'::text
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'kvartsfinal%'
            then 'QF'::text
        when phase = 'playoffs' then 'PLAYOFF'::text
        when phase = 'relegation_playoffs' then 'QUAL'::text
        else 'LEAGUE'::text
    end as round_code,
    round_label,
    case
        when phase = 'playoffs' then 'knockout'::text
        when phase = 'relegation_playoffs' then 'qualifying'::text
        else 'league'::text
    end as round_stage,
    case
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'final%'
            then 90::smallint
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'brons%'
            then 85::smallint
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'semifinal%'
            then 80::smallint
        when phase = 'playoffs' and lower(coalesce(round_label, '')) like 'kvartsfinal%'
            then 70::smallint
        when phase = 'playoffs' then 75::smallint
        when phase = 'relegation_playoffs' then 60::smallint
        when phase in ('championship_group', 'relegation_group')
            then least(30 + coalesce(round_num, 0), 59)::smallint
        else least(10 + coalesce(round_num, 0), 29)::smallint
    end as round_order,
    match_date_local,
    match_time_local,
    home_team,
    away_team,
    tie_score_raw,
    home_score,
    away_score,
    tie_state,
    case
        when
            tie_state = 'Finished'
            and home_score is not null
            and away_score is not null
            then
                case
                    when home_score > away_score then 'Home'::text
                    when away_score > home_score then 'Away'::text
                    else 'Draw'::text
                end
    end as winner_side,
    fetched_at
from with_rounds
