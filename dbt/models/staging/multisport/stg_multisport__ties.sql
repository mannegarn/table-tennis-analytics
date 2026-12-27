{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook=[
        "create unique index on {{ this }} (tie_id)",
        "analyze {{ this }}",
    ],
) }}

-- Staged Multi-Sport Games team ties unpacked from
-- ingest_multisport.pages_raw.parsed_payload -> 'ties' across active
-- non-superseded target pages (1 row per tie_id). Date-only ties anchor at
-- local midday (12:00) before AT TIME ZONE e.timezone so the UTC calendar day
-- never shifts back by one day.
with active_pages as (
    select
        r.page_key,
        t.event_key,
        r.lang,
        r.parsed_payload,
        r.fetched_at,
        e.event_year,
        e.season,
        e.timezone
    from {{ source('multisport', 'pages_raw') }} as r
    inner join {{ source('multisport', 'event_targets') }} as t
        on r.page_key = t.page_key
    inner join {{ ref('stg_multisport__events') }} as e
        on t.event_key = e.event_key
    where
        t.is_active
        and t.superseded_by is null
),

ties_unpacked as materialized (
    select
        p.page_key,
        p.event_key,
        p.lang,
        p.event_year,
        p.season,
        p.timezone,
        p.fetched_at,
        t.ord as tie_ord,
        {{ jsonb_text('t.value', 'tie_id') }} as tie_id,
        upper({{ jsonb_text('t.value', 'gender') }}) as gender,
        upper({{ jsonb_text('t.value', 'round_code') }}) as round_code,
        {{ jsonb_text('t.value', 'round_label_raw') }} as round_label_raw,
        {{ jsonb_text('t.value', 'group_label') }} as group_label,
        {{ jsonb_safe_iso_date('t.value', 'match_date_local') }}
            as match_date_local,
        case
            when
                jsonb_typeof(t.value -> 'match_time_local') = 'string'
                and btrim(t.value ->> 'match_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then btrim(t.value ->> 'match_time_local')
        end as match_time_local,
        upper({{ jsonb_text('t.value', 'team_1_code') }}) as team_1_code_raw,
        {{ jsonb_text('t.value', 'team_1_name') }} as team_1_name,
        upper({{ jsonb_text('t.value', 'team_2_code') }}) as team_2_code_raw,
        {{ jsonb_text('t.value', 'team_2_name') }} as team_2_name,
        {{ jsonb_safe_int('t.value', 'team_1_score', 'smallint') }}
            as team_1_score,
        {{ jsonb_safe_int('t.value', 'team_2_score', 'smallint') }}
            as team_2_score,
        coalesce(
            {{ jsonb_text('t.value', 'tie_state') }},
            'Finished'::text
        ) as tie_state
    from active_pages as p
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.parsed_payload -> 'ties') = 'array'
                    then p.parsed_payload -> 'ties'
                else '[]'::jsonb
            end
        ) with ordinality as t (value, ord)
    where jsonb_typeof(t.value) = 'object'
),

ties_ranked as (
    select
        u.*,
        row_number() over (
            partition by u.tie_id
            order by
                u.fetched_at desc,
                u.page_key asc,
                u.tie_ord asc
        ) as rn
    from ties_unpacked as u
    where u.tie_id is not null
),

normalized as (
    select
        tie_id,
        event_key,
        event_key as source_event_id,
        page_key,
        lang,
        event_year,
        season,
        timezone,
        gender,
        case gender
            when 'M' then 'men'::text
            when 'F' then 'women'::text
        end as gender_category,
        round_code,
        round_label_raw,
        group_label,
        match_date_local,
        match_time_local,
        case
            when match_date_local is not null and match_time_local is not null
                then (
                    match_date_local::text || ' ' || match_time_local || ':00'
                )::timestamp
            when match_date_local is not null
                then match_date_local::timestamp + interval '12 hours'
        end as start_date_local,
        case team_1_code_raw
            when 'BHR' then 'BRN'
            when 'IRN' then 'IRI'
            when 'SVN' then 'SLO'
            when 'SVG' then 'VIN'
            when 'DEU' then 'GER'
            when 'HRV' then 'CRO'
            when 'GRC' then 'GRE'
            when 'DNK' then 'DEN'
            when 'MCO' then 'MON'
            when 'NLD' then 'NED'
            when 'PRT' then 'POR'
            when 'UNK' then null::text
            else team_1_code_raw
        end as team_1_code,
        team_1_name,
        case team_2_code_raw
            when 'BHR' then 'BRN'
            when 'IRN' then 'IRI'
            when 'SVN' then 'SLO'
            when 'SVG' then 'VIN'
            when 'DEU' then 'GER'
            when 'HRV' then 'CRO'
            when 'GRC' then 'GRE'
            when 'DNK' then 'DEN'
            when 'MCO' then 'MON'
            when 'NLD' then 'NED'
            when 'PRT' then 'POR'
            when 'UNK' then null::text
            else team_2_code_raw
        end as team_2_code,
        team_2_name,
        team_1_score,
        team_2_score,
        tie_state,
        fetched_at
    from ties_ranked
    where rn = 1
)

select
    tie_id,
    event_key,
    source_event_id,
    page_key,
    lang,
    event_year,
    season,
    gender,
    gender_category,
    round_code,
    round_label_raw,
    group_label,
    match_date_local,
    match_time_local,
    start_date_local,
    (start_date_local at time zone timezone) as start_date_utc,
    team_1_code,
    team_1_name,
    team_2_code,
    team_2_name,
    team_1_score,
    team_2_score,
    case
        when
            tie_state = 'Finished'
            and team_1_score is not null
            and team_2_score is not null
            then
                case
                    when team_1_score > team_2_score then 'Home'::text
                    when team_2_score > team_1_score then 'Away'::text
                    else 'Draw'::text
                end
    end as winner_side,
    tie_state,
    fetched_at
from normalized
