{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Deduplicated top-level senior able-bodied matches and team ties from
-- ingest_results_ittf.day_matches_raw (1 row per champ_code, match_key).
-- Filters strictly on senior able-bodied ODF event keys so embedded Para,
-- Youth, or Veteran draws inside multi-sport games (e.g. TTE2715) are excluded
-- before unpacking rubbers. Preserves source_match_date and source_item_ord so
-- stg_results_ittf__rubbers joins directly onto the winning daily JSON element.
with unpacked as (
    select
        e.champ_code,
        e.source_event_id,
        e.competition_family,
        e.season,
        e.event_year,
        dm.match_date,
        dm.fetched_at,
        item.ord::integer as item_ord,
        nullif(btrim(item.value ->> 'Key'), '') as match_key,
        item.value as match_json
    from {{ source('results_ittf', 'day_matches_raw') }} as dm
    inner join {{ ref('stg_results_ittf__events') }} as e
        on dm.champ_code = e.champ_code
    cross join
        lateral jsonb_array_elements(dm.payload)
        with ordinality as item (value, ord)
    where jsonb_typeof(item.value) = 'object'
),

scoped as (
    select
        u.*,
        split_part(u.match_key, '.', 1) as key_part_1,
        split_part(u.match_key, '.', 2) as key_part_2,
        split_part(u.match_key, '.', 3) as key_part_3,
        split_part(u.match_key, '.', 4) as key_part_4,
        {{ jsonb_safe_int("u.match_json", "Status", sql_type="smallint") }} as status_code
    from unpacked as u
    where
        u.match_key is not null
        and split_part(u.match_key, '.', 1) in ('M', 'W', 'X')
        and split_part(u.match_key, '.', 2) ~ '^(SINGLES|DOUBLES|TEAM)'
        and split_part(u.match_key, '.', 2) !~* (
            '(MS[0-9]|WS[0-9]|MT[0-9]|WT[0-9]|MD[0-9]|WD[0-9]|XD[0-9]|'
            || 'PARA|U[0-9]{2}|O[0-9]{2}|C[0-9]{2}|S[0-9]{2})'
        )
),

deduped as (
    select distinct on (champ_code, match_key)
        champ_code,
        source_event_id,
        competition_family,
        season,
        event_year,
        match_key,
        match_date as source_match_date,
        item_ord as source_item_ord,
        fetched_at,
        key_part_1,
        key_part_2,
        key_part_3,
        key_part_4,
        status_code,
        match_json
    from scoped
    order by
        champ_code asc,
        match_key asc,
        (coalesce(status_code, 0) = 1) desc,
        (
            {{ jsonb_safe_bool("match_json -> 'Home'", "Win") }}
            or {{ jsonb_safe_bool("match_json -> 'Away'", "Win") }}
        ) desc,
        match_date desc,
        fetched_at desc,
        item_ord desc
),

parsed as (
    select
        d.champ_code || ':' || d.match_key as tie_id,
        d.champ_code,
        d.source_event_id,
        d.competition_family,
        d.season,
        d.event_year,
        d.match_key,
        d.source_match_date,
        d.source_item_ord,
        d.key_part_1,
        d.key_part_2,
        d.key_part_3 as raw_round_token,
        case
            when d.key_part_3 ~ '^GP[0-9]{2}$' then 'GP##'::text
            else d.key_part_3
        end as lookup_round_token,
        d.key_part_4,
        (
            {{ jsonb_safe_bool("d.match_json", "IsTeam") }}
            or d.key_part_2 like 'TEAM%'
        ) as is_team_tie,
        case d.key_part_1
            when 'M' then 'men'::text
            when 'W' then 'women'::text
            when 'X' then 'mixed'::text
        end as gender_category,
        d.status_code,
        nullif(btrim(regexp_replace(coalesce(d.match_json ->> 'Desc', ''), '\s+', ' ', 'g')), '')
            as match_desc,
        nullif(btrim(d.match_json ->> 'RTime'), '') as rtime_raw,
        nullif(btrim(d.match_json ->> 'Venue'), '') as venue_name,
        nullif(btrim(d.match_json ->> 'Loc'), '') as table_number,
        nullif(btrim(d.match_json ->> 'LocDesc'), '') as table_name,
        nullif(btrim(d.match_json ->> 'Duration'), '') as duration,
        {{ jsonb_safe_bool("d.match_json", "HasStats") }} as has_stats,
        case
            when upper(btrim(coalesce(d.match_json -> 'Home' ->> 'Org', ''))) ~ '^[A-Z]{3}$'
                then upper(btrim(d.match_json -> 'Home' ->> 'Org'))
        end as home_team_code,
        case
            when upper(btrim(coalesce(d.match_json -> 'Away' ->> 'Org', ''))) ~ '^[A-Z]{3}$'
                then upper(btrim(d.match_json -> 'Away' ->> 'Org'))
        end as away_team_code,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(
                        nullif(btrim(d.match_json -> 'Home' ->> 'OrgDesc'), ''),
                        d.match_json -> 'Home' ->> 'Desc',
                        ''
                    ),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as home_team_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(
                        nullif(btrim(d.match_json -> 'Away' ->> 'OrgDesc'), ''),
                        d.match_json -> 'Away' ->> 'Desc',
                        ''
                    ),
                    '\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        ) as away_team_name,
        {{ jsonb_safe_int("d.match_json -> 'Home'", "Res", sql_type="smallint") }} as home_score,
        {{ jsonb_safe_int("d.match_json -> 'Away'", "Res", sql_type="smallint") }} as away_score,
        {{ jsonb_safe_bool("d.match_json -> 'Home'", "Win") }} as home_win,
        {{ jsonb_safe_bool("d.match_json -> 'Away'", "Win") }} as away_win,
        d.fetched_at
    from deduped as d
)

select
    p.tie_id,
    p.champ_code,
    p.source_event_id,
    p.competition_family,
    p.season,
    p.event_year,
    p.match_key,
    p.source_match_date,
    p.source_item_ord,
    p.is_team_tie,
    p.gender_category,
    p.key_part_1,
    p.key_part_2,
    p.raw_round_token,
    coalesce(
        rc.round_code,
        case
            when p.raw_round_token ~ '^GP[0-9A-Za-z]{2}$' then 'GROUP'::text
            when p.raw_round_token in ('PREL', 'R512') then 'QUAL'::text
            when p.raw_round_token ~ '^RND[0-9]+$' then 'QUAL'::text
            when p.raw_round_token ~ '^CON[0-9]+$' then 'CONSOLATION'::text
            when p.raw_round_token ~ '^[0-9]{4}$' then 'PLACEMENT'::text
            when p.raw_round_token ~ '^[0-9]{2,3}-$' then 'PLACEMENT'::text
        end
    ) as round_code,
    coalesce(
        rc.round_name,
        case
            when p.raw_round_token ~ '^GP[0-9A-Za-z]{2}$' then 'Group Stage'::text
            when p.raw_round_token = 'PREL' then 'Preliminary Round'::text
            when p.raw_round_token = 'R512' then 'Preliminary Round (R512)'::text
            when p.raw_round_token ~ '^RND[0-9]+$'
                then 'Qualifying Round ' || substring(p.raw_round_token from 4)
            when p.raw_round_token ~ '^CON[0-9]+$'
                then 'Consolation Round ' || substring(p.raw_round_token from 4)
            when p.raw_round_token ~ '^[0-9]{4}$'
                then
                    'Position '
                    || substring(p.raw_round_token from 1 for 2)::integer::text
                    || '-'
                    || substring(p.raw_round_token from 3 for 2)::integer::text
            when p.raw_round_token ~ '^[0-9]{2,3}-$'
                then 'Position ' || rtrim(p.raw_round_token, '-')
        end
    ) as round_name,
    coalesce(
        rc.round_stage,
        case
            when p.raw_round_token ~ '^GP[0-9A-Za-z]{2}$' then 'group'::text
            when p.raw_round_token in ('PREL', 'R512') then 'qualifying'::text
            when p.raw_round_token ~ '^RND[0-9]+$' then 'qualifying'::text
            when p.raw_round_token ~ '^CON[0-9]+$' then 'consolation'::text
            when p.raw_round_token ~ '^[0-9]{4}$' then 'placement'::text
            when p.raw_round_token ~ '^[0-9]{2,3}-$' then 'placement'::text
        end
    ) as round_stage,
    coalesce(
        rc.round_order,
        case
            when p.raw_round_token ~ '^GP[0-9A-Za-z]{2}$' then 20::smallint
            when p.raw_round_token in ('PREL', 'R512') then 10::smallint
            when p.raw_round_token = 'RND5' then 15::smallint
            when p.raw_round_token ~ '^RND[0-9]+$' then 15::smallint
            when p.raw_round_token = 'CON1' then 101::smallint
            when p.raw_round_token ~ '^CON[0-9]+$' then 105::smallint
            when p.raw_round_token ~ '^[0-9]{4}$' then 110::smallint
            when p.raw_round_token ~ '^[0-9]{2,3}-$' then 110::smallint
        end
    ) as round_order,
    (
        rc.round_code is null
        and p.raw_round_token !~ '^GP[0-9A-Za-z]{2}$'
        and p.raw_round_token not in ('PREL', 'R512')
        and p.raw_round_token !~ '^RND[0-9]+$'
        and p.raw_round_token !~ '^CON[0-9]+$'
        and p.raw_round_token !~ '^[0-9]{4}$'
        and p.raw_round_token !~ '^[0-9]{2,3}-$'
    ) as is_unmapped_round_token,
    case
        when p.raw_round_token ~ '^GP[0-9]{2}$'
            then substring(p.raw_round_token from 3 for 2)::smallint
    end as group_number,
    case
        when p.key_part_4 ~ '^[0-9]{4}'
            then substring(p.key_part_4 from 1 for 4)::integer
    end as match_number_in_round,
    p.source_match_date as match_date_local,
    case
        when p.rtime_raw ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
            then (p.source_match_date + p.rtime_raw::time)::timestamp
        else p.source_match_date::timestamp
    end as start_date_local,
    null::timestamptz as start_date_utc,
    p.status_code,
    case
        when p.status_code = 1 then 'Finished'::text
        when p.status_code = 2 then 'Live'::text
        else 'Scheduled'::text
    end as tie_state,
    p.match_desc,
    p.venue_name,
    p.table_number,
    p.table_name,
    p.duration,
    p.has_stats,
    p.home_team_code,
    p.away_team_code,
    p.home_team_name,
    p.away_team_name,
    p.home_score,
    p.away_score,
    case
        when p.status_code = 1 and p.home_win and not p.away_win then 1::smallint
        when p.status_code = 1 and p.away_win and not p.home_win then 2::smallint
        when
            p.status_code = 1
            and p.home_score is not null
            and p.away_score is not null
            and p.home_score > p.away_score
            then 1::smallint
        when
            p.status_code = 1
            and p.home_score is not null
            and p.away_score is not null
            and p.away_score > p.home_score
            then 2::smallint
    end as winner_side,
    p.fetched_at
from parsed as p
left join {{ ref('round_codes') }} as rc
    on p.lookup_round_token = rc.raw_round_token
