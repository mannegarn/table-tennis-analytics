{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per unique ua-tabletennis.com player UUID who played at least 1
-- Finished same-gender singles match/rubber in an active Ukrainian tournament
-- (never roster-only non-players, so women listed on men's team rosters with 0
-- rubbers are never mis-gendered). Enriches from tournaments_raw competitor
-- entries and LEFT JOINs players_raw overviews to extract verified ITTF IDs
-- across both type = 'ittf' and type = 'ittf_youth'. Keeps country_code NULL
-- because ua-tabletennis.com does not publish player nationality.
with rubber_appearances as (
    select
        home_player_1_id as player_id,
        gender_category,
        tournament_slug,
        source_event_id,
        match_date_local,
        home_team_name as team_name
    from {{ ref('stg_ukraine__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        gender_category,
        tournament_slug,
        source_event_id,
        match_date_local,
        away_team_name as team_name
    from {{ ref('stg_ukraine__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and away_player_1_id is not null
),

played_player_stats as (
    select
        player_id,
        case
            when count(distinct gender_category) = 1
                then case min(gender_category) when 'men' then 'M' else 'F' end
        end as gender,
        count(distinct gender_category)::integer as distinct_gender_count,
        count(distinct source_event_id)::integer as event_count,
        count(*)::integer as singles_rubbers_played,
        min(match_date_local) as first_match_date,
        max(match_date_local) as latest_match_date,
        (
            array_agg(
                team_name
                order by
                    match_date_local desc nulls last,
                    tournament_slug desc,
                    team_name asc
            ) filter (where team_name is not null)
        )[1] as latest_team_name
    from rubber_appearances
    group by player_id
),

competitor_bios as (
    select
        t.tournament_slug,
        t.start_date,
        tr.fetched_at,
        nullif(btrim(comp.value -> 'player' ->> 'id'), '') as player_id,
        nullif(btrim(comp.value -> 'player' ->> 'slug'), '') as player_slug,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(comp.value -> 'player' ->> 'name', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as full_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(comp.value -> 'player' ->> 'lastName', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as last_name,
        case
            when
                coalesce(
                    jsonb_typeof(comp.value -> 'player' -> 'year'), ''
                ) in ('number', 'string')
                and btrim(comp.value -> 'player' ->> 'year') ~ '^(19|20)[0-9]{2}$'
                then btrim(comp.value -> 'player' ->> 'year')::smallint
        end as birth_year,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(comp.value -> 'player' ->> 'city', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as city
    from {{ ref('stg_ukraine__tournaments') }} as t
    inner join {{ source('ukraine', 'tournaments_raw') }} as tr
        on t.tournament_slug = tr.tournament_slug
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tr.payload -> 'competitors') = 'array'
                    then tr.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        not t.is_team_tournament
        and jsonb_typeof(comp.value) = 'object'
        and jsonb_typeof(comp.value -> 'player') = 'object'

    union all

    select
        t.tournament_slug,
        t.start_date,
        tr.fetched_at,
        nullif(btrim(pl.value ->> 'id'), '') as player_id,
        nullif(btrim(pl.value ->> 'slug'), '') as player_slug,
        nullif(
            btrim(regexp_replace(coalesce(pl.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as full_name,
        nullif(
            btrim(regexp_replace(coalesce(pl.value ->> 'lastName', ''), '\s+', ' ', 'g')),
            ''
        ) as last_name,
        case
            when
                coalesce(jsonb_typeof(pl.value -> 'year'), '') in ('number', 'string')
                and btrim(pl.value ->> 'year') ~ '^(19|20)[0-9]{2}$'
                then btrim(pl.value ->> 'year')::smallint
        end as birth_year,
        nullif(
            btrim(regexp_replace(coalesce(pl.value ->> 'city', ''), '\s+', ' ', 'g')),
            ''
        ) as city
    from {{ ref('stg_ukraine__tournaments') }} as t
    inner join {{ source('ukraine', 'tournaments_raw') }} as tr
        on t.tournament_slug = tr.tournament_slug
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tr.payload -> 'competitors') = 'array'
                    then tr.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(comp.value) = 'object'
                    and jsonb_typeof(comp.value -> 'players') = 'array'
                    then comp.value -> 'players'
                else '[]'::jsonb
            end
        ) as pl (value)
    where
        t.is_team_tournament
        and jsonb_typeof(pl.value) = 'object'
),

latest_comp_bio as (
    select
        player_id,
        (
            array_agg(
                player_slug
                order by
                    start_date desc nulls last,
                    fetched_at desc,
                    tournament_slug desc,
                    player_slug asc
            ) filter (where player_slug is not null)
        )[1] as player_slug,
        (
            array_agg(
                full_name
                order by
                    (full_name is not null) desc,
                    start_date desc nulls last,
                    fetched_at desc,
                    tournament_slug desc,
                    full_name asc
            ) filter (where full_name is not null)
        )[1] as full_name,
        (
            array_agg(
                last_name
                order by
                    (last_name is not null) desc,
                    start_date desc nulls last,
                    fetched_at desc,
                    tournament_slug desc,
                    last_name asc
            ) filter (where last_name is not null)
        )[1] as last_name,
        (
            array_agg(
                birth_year
                order by
                    start_date desc nulls last,
                    fetched_at desc,
                    birth_year asc
            ) filter (where birth_year is not null)
        )[1] as birth_year,
        (
            array_agg(
                city
                order by
                    start_date desc nulls last,
                    fetched_at desc,
                    city asc
            ) filter (where city is not null)
        )[1] as city
    from competitor_bios
    where player_id is not null
    group by player_id
),

overview_ratings as (
    select
        pr.player_id,
        lower(nullif(btrim(rt.value ->> 'type'), '')) as rating_type,
        nullif(btrim(rt.value ->> 'key'), '') as rating_key,
        case
            when
                coalesce(jsonb_typeof(rt.value -> 'value'), '') in ('number', 'string')
                and btrim(rt.value ->> 'value') ~ '^[0-9]+(\.[0-9]+)?$'
                then btrim(rt.value ->> 'value')::numeric(10, 2)
        end as rating_value,
        case
            when
                lower(nullif(btrim(rt.value ->> 'type'), '')) in ('ittf', 'ittf_youth')
                and jsonb_typeof(rt.value -> 'key') = 'string'
                then substring(
                    btrim(rt.value ->> 'key')
                    from '(?:playerId=|profile/|/)([1-9][0-9]{4,5})(?:[^0-9]|$)'
                )
        end as extracted_ittf_id
    from {{ source('ukraine', 'players_raw') }} as pr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(pr.payload -> 'ratings') = 'array'
                    then pr.payload -> 'ratings'
                else '[]'::jsonb
            end
        ) as rt (value)
    where jsonb_typeof(rt.value) = 'object'
),

overview_summary as (
    select
        pr.player_id,
        pr.player_slug as overview_slug,
        nullif(
            btrim(regexp_replace(coalesce(pr.payload ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as overview_name,
        case
            when
                coalesce(jsonb_typeof(pr.payload -> 'year'), '') in ('number', 'string')
                and btrim(pr.payload ->> 'year') ~ '^(19|20)[0-9]{2}$'
                then btrim(pr.payload ->> 'year')::smallint
        end as overview_birth_year,
        nullif(
            btrim(regexp_replace(coalesce(pr.payload ->> 'city', ''), '\s+', ' ', 'g')),
            ''
        ) as overview_city,
        (
            array_agg(
                r.extracted_ittf_id
                order by
                    case r.rating_type when 'ittf' then 0 else 1 end asc,
                    r.extracted_ittf_id asc
            ) filter (where r.extracted_ittf_id is not null)
        )[1] as ittf_id,
        (
            count(distinct r.extracted_ittf_id)
            filter (where r.extracted_ittf_id is not null) > 1
        ) as has_conflicting_ittf_ids,
        (
            array_agg(r.rating_key order by r.rating_key asc)
            filter (where r.rating_type = 'ligas' and r.rating_key is not null)
        )[1] as ligas_profile_url,
        (
            array_agg(r.rating_value order by r.rating_value desc)
            filter (where r.rating_type = 'ligas' and r.rating_value is not null)
        )[1] as latest_ligas_rating
    from {{ source('ukraine', 'players_raw') }} as pr
    left join overview_ratings as r
        on pr.player_id = r.player_id
    group by
        pr.player_id,
        pr.player_slug,
        pr.payload
),

combined as (
    select
        pps.player_id,
        coalesce(ov.overview_slug, cb.player_slug) as player_slug,
        coalesce(ov.overview_name, cb.full_name) as raw_player_name,
        cb.last_name as raw_family_name,
        pps.gender,
        pps.distinct_gender_count,
        coalesce(ov.overview_birth_year, cb.birth_year) as birth_year,
        coalesce(ov.overview_city, cb.city) as city,
        ov.ittf_id,
        coalesce(ov.has_conflicting_ittf_ids, false) as has_conflicting_ittf_ids,
        ov.ligas_profile_url,
        ov.latest_ligas_rating,
        (ov.player_id is not null) as has_overview_payload,
        pps.latest_team_name,
        pps.first_match_date,
        pps.latest_match_date,
        pps.event_count,
        pps.singles_rubbers_played
    from played_player_stats as pps
    left join latest_comp_bio as cb
        on pps.player_id = cb.player_id
    left join overview_summary as ov
        on pps.player_id = ov.player_id
),

-- /en/api/ leaves ~16% of players in Cyrillic even though player_slug always
-- carries their official ASCII Latin transliteration (family-given-YYYY). Fall
-- back to player_slug for Cyrillic names and normalize display names to
-- "Given Family" order to match other European national leagues.
parsed_names as (
    select
        c.*,
        (
            coalesce(c.raw_player_name, '') ~ '[А-Яа-яІіЇїЄєҐґ]'
            and coalesce(c.player_slug, '')
            ~ '^[a-z]+(-[a-z]+)+(-[0-9]{4}(-[0-9]+)?)?$'
        ) as use_slug_latin,
        string_to_array(
            regexp_replace(coalesce(c.player_slug, ''), '-[0-9]{4}(-[0-9]+)?$', ''),
            '-'
        ) as slug_parts
    from combined as c
),

resolved_names as (
    select
        p.*,
        case
            when p.use_slug_latin
                then initcap(p.slug_parts[1])
            else p.raw_family_name
        end as family_name,
        case
            when p.use_slug_latin
                then initcap(array_to_string(p.slug_parts[2:], ' '))
            when
                p.raw_family_name is not null
                and p.raw_player_name is not null
                and left(
                    lower(p.raw_player_name),
                    char_length(p.raw_family_name) + 1
                ) = lower(p.raw_family_name) || ' '
                then nullif(
                    btrim(
                        substring(
                            p.raw_player_name from char_length(p.raw_family_name) + 2
                        )
                    ),
                    ''
                )
        end as given_name
    from parsed_names as p
)

select
    player_id,
    player_slug,
    case
        when given_name is not null and family_name is not null
            then given_name || ' ' || family_name
        else raw_player_name
    end as player_name,
    given_name,
    family_name,
    gender,
    distinct_gender_count,
    birth_year,
    null::text as country_code,
    null::date as dob,
    city,
    ittf_id,
    has_conflicting_ittf_ids,
    ligas_profile_url,
    latest_ligas_rating,
    has_overview_payload,
    latest_team_name,
    first_match_date,
    latest_match_date,
    event_count,
    singles_rubbers_played
from resolved_names
