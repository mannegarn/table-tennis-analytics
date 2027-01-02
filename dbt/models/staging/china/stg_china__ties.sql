{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Chinese domestic team ties (1 row per CTTSL or All-China Team tie).
with source_payloads as (
    select
        r.event_key,
        r.upstream_source,
        r.fetched_at,
        e.season,
        e.start_date as event_start_date,
        e.stage_dates,
        case
            when jsonb_typeof(r.payload -> 'ties') = 'array'
                then r.payload -> 'ties'
            else '[]'::jsonb
        end as ties_json
    from {{ source('china', 'events_raw') }} as r
    inner join {{ ref('stg_china__events') }} as e
        on r.event_key = e.event_key
),

unpacked as (
    select
        sp.event_key,
        sp.upstream_source,
        sp.season,
        sp.event_start_date,
        sp.stage_dates,
        sp.fetched_at,
        {{ jsonb_text('t.value', 'tie_key') }} as tie_id,
        {{ jsonb_text('t.value', 'stage_label') }} as stage_label,
        {{ jsonb_text('t.value', 'round_code') }} as round_code,
        {{ jsonb_text('t.value', 'round_label') }} as round_label,
        {{ jsonb_safe_int('t.value', 'round_number', sql_type='smallint', positive_only=true) }}
            as round_number,
        {{ jsonb_safe_iso_date('t.value', 'tie_date') }} as explicit_tie_date,
        {{ jsonb_text('t.value', 'gender_category') }} as gender,
        {{ jsonb_text('t.value', 'team_a_name') }} as team_a_name,
        {{ jsonb_text('t.value', 'team_b_name') }} as team_b_name,
        {{ jsonb_safe_int('t.value', 'team_a_score', sql_type='smallint') }}
            as team_a_score,
        {{ jsonb_safe_int('t.value', 'team_b_score', sql_type='smallint') }}
            as team_b_score,
        {{ jsonb_safe_bool('t.value', 'is_first_to_8_games') }}
            as is_first_to_8_games
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.ties_json) as t (value)
    where jsonb_typeof(t.value) = 'object'
),

stage_dates_valid as (
    select
        e.event_key,
        kv.key as stage_key,
        case
            when
                kv.value
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
                then null::date
            when
                substring(kv.value from 6 for 2) in ('04', '06', '09', '11')
                and substring(kv.value from 9 for 2)::integer > 30
                then null::date
            when
                substring(kv.value from 6 for 2) = '02'
                and substring(kv.value from 9 for 2)::integer > 29
                then null::date
            when
                substring(kv.value from 6 for 2) = '02'
                and substring(kv.value from 9 for 2) = '29'
                and not (
                    (
                        substring(kv.value from 1 for 4)::integer % 4 = 0
                        and substring(kv.value from 1 for 4)::integer % 100 <> 0
                    )
                    or substring(kv.value from 1 for 4)::integer % 400 = 0
                )
                then null::date
            else kv.value::date
        end as stage_date
    from {{ ref('stg_china__events') }} as e
    cross join
        lateral jsonb_each_text(
            case
                when jsonb_typeof(e.stage_dates) = 'object'
                    then e.stage_dates
                else '{}'::jsonb
            end
        ) as kv (key, value)
),

with_dates as (
    select
        u.*,
        case u.gender
            when 'M' then 'men'
            when 'F' then 'women'
        end as gender_category,
        coalesce(
            u.explicit_tie_date,
            sd_rr.stage_date,
            sd_round.stage_date,
            u.event_start_date
        ) as tie_date_local
    from unpacked as u
    left join stage_dates_valid as sd_rr
        on
            u.event_key = sd_rr.event_key
            and u.round_code = 'RR'
            and u.round_number is not null
            and sd_rr.stage_key = ('RR-R' || lpad(u.round_number::text, 2, '0'))
    left join stage_dates_valid as sd_round
        on
            u.event_key = sd_round.event_key
            and u.round_code = sd_round.stage_key
    where u.tie_id is not null
)

select
    tie_id,
    event_key,
    season,
    upstream_source,
    gender,
    gender_category,
    stage_label,
    case
        when round_code = 'RR' then 'LEAGUE'
        else coalesce(round_code, 'LEAGUE')
    end as round_code,
    round_label,
    round_number,
    team_a_name,
    team_b_name,
    team_a_score,
    team_b_score,
    is_first_to_8_games,
    tie_date_local,
    case
        when team_a_score is null or team_b_score is null then null::smallint
        when team_a_score > team_b_score then 1::smallint
        when team_b_score > team_a_score then 2::smallint
    end as winner_side,
    fetched_at
from with_dates
