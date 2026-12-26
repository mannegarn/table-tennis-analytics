{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged Korean table tennis players built STRICTLY from Finished same-gender
-- non-self singles appearances in stg_korea__rubbers (never roster-only or
-- doubles-only athletes). Enriched with ksoc_rosters_raw (affiliation +
-- birth_year) and kttp_players_raw (exact DOB, height, alma mater, play style).
--
-- Key identity rules:
--   1. transliterate_hangul() runs ONCE over a distinct-names CTE, emitting
--      2-token 'Family Givenname' Latin names while preserving raw name_ko.
--   2. KTTP play_style_ko maps 오른손/왼손 -> Right/Left, 쉐이크/펜홀더/중펜/일펜
--      -> Shakehand/Penhold, 수비/커트/쵸퍼 -> Defender, 공격/드라이브/속공 ->
--      Attacker, and 올라운드/other -> NULL (never emitting 'Allround').
--   3. country_code = 'KOR' ONLY on kttp:<wr_id> players whose name_ko matches
--      ^[가-힣]{2,4}$ AND whose alma_mater_ko matches a Korean school pattern
--      excluding 중국/일본/대만/홍콩. KSOC and kttp_card:* keep country_code NULL.
with singles_appearances as (
    select
        home_player_1_id as player_id,
        upstream_source,
        gender as division_gender,
        home_player_1_name_ko as app_name_ko,
        home_team_name as app_team_name,
        match_date_local,
        fetched_at
    from {{ ref('stg_korea__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        upstream_source,
        gender as division_gender,
        away_player_1_name_ko as app_name_ko,
        away_team_name as app_team_name,
        match_date_local,
        fetched_at
    from {{ ref('stg_korea__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null
),

appearance_summary as (
    select
        player_id,
        min(match_date_local) as first_match_date,
        max(match_date_local) as latest_match_date,
        max(fetched_at) as app_fetched_at
    from singles_appearances
    group by player_id
),

ranked_appearances as (
    select
        player_id,
        upstream_source,
        division_gender,
        app_name_ko,
        app_team_name,
        row_number() over (
            partition by player_id
            order by
                (app_name_ko is not null) desc,
                match_date_local desc nulls last,
                (app_team_name is not null) desc,
                division_gender asc,
                app_name_ko asc
        ) as rn
    from singles_appearances
),

latest_appearance as (
    select
        player_id,
        upstream_source,
        division_gender,
        app_name_ko,
        app_team_name
    from ranked_appearances
    where rn = 1
),

ksoc_roster_unpacked as materialized (
    select
        'ksoc:' || replace(btrim(a.value ->> 'id_no'), '|', '') as player_id,
        nullif(
            btrim(
                replace(
                    replace(coalesce(a.value ->> 'name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as roster_name_ko,
        case
            when
                {{ jsonb_safe_int(
                    'a.value', 'birth_year', sql_type='smallint', positive_only=true
                ) }}
                between 1920 and 2020
                then
                    {{ jsonb_safe_int(
                        'a.value', 'birth_year', sql_type='smallint', positive_only=true
                    ) }}
        end as roster_birth_year,
        coalesce(
            nullif(btrim(a.value ->> 'affiliation_clean'), ''),
            nullif(
                btrim(
                    regexp_replace(
                        coalesce(a.value ->> 'affiliation_raw', ''),
                        '\s*\([^)]*\)\s*$',
                        ''
                    )
                ),
                ''
            )
        ) as affiliation_clean,
        nullif(btrim(a.value ->> 'province_ko'), '') as province_ko,
        coalesce(et.end_date, et.start_date, (r.fetched_at at time zone 'UTC')::date)
            as event_date,
        r.fetched_at
    from {{ source('korea', 'ksoc_rosters_raw') }} as r
    left join {{ source('korea', 'ksoc_event_targets') }} as et
        on r.to_cd = et.to_cd
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload -> 'athletes') = 'array'
                    then r.payload -> 'athletes'
                else '[]'::jsonb
            end
        ) as a (value)
    where
        jsonb_typeof(a.value) = 'object'
        and nullif(btrim(a.value ->> 'id_no'), '') is not null
),

ksoc_roster_profile as (
    select
        player_id,
        (
            array_agg(
                roster_name_ko
                order by event_date desc nulls last, fetched_at desc, roster_name_ko asc
            ) filter (where roster_name_ko is not null)
        )[1] as roster_name_ko,
        (
            array_agg(
                roster_birth_year
                order by event_date desc nulls last, fetched_at desc, roster_birth_year asc
            ) filter (where roster_birth_year is not null)
        )[1] as roster_birth_year,
        (
            array_agg(
                affiliation_clean
                order by event_date desc nulls last, fetched_at desc, affiliation_clean asc
            ) filter (where affiliation_clean is not null)
        )[1] as latest_affiliation,
        (
            array_agg(
                province_ko
                order by event_date desc nulls last, fetched_at desc, province_ko asc
            ) filter (where province_ko is not null)
        )[1] as province_ko,
        max(fetched_at) as roster_fetched_at
    from ksoc_roster_unpacked
    group by player_id
),

kttp_bios_clean as materialized (
    select
        'kttp:' || wr_id::text as player_id,
        nullif(
            btrim(
                replace(
                    replace(coalesce(payload ->> 'name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as bio_name_ko,
        nullif(
            btrim(
                replace(
                    replace(coalesce(payload ->> 'team_name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as bio_team_name,
        {{ jsonb_safe_iso_date('payload', 'dob') }} as bio_dob,
        case
            when
                {{ jsonb_safe_int(
                    'payload', 'height_cm', sql_type='smallint', positive_only=true
                ) }}
                between 120 and 230
                then
                    {{ jsonb_safe_int(
                        'payload', 'height_cm', sql_type='smallint', positive_only=true
                    ) }}
        end as bio_height_cm,
        nullif(btrim(payload ->> 'alma_mater_ko'), '') as alma_mater_ko,
        nullif(btrim(payload ->> 'play_style_ko'), '') as play_style_ko,
        fetched_at as bio_fetched_at
    from {{ source('korea', 'kttp_players_raw') }}
    where received_count > 0
),

kttp_bios as (
    select
        player_id,
        bio_name_ko,
        bio_team_name,
        bio_dob,
        bio_height_cm,
        alma_mater_ko,
        play_style_ko,
        case
            when coalesce(play_style_ko, '') like '%오른손%'
                then 'Right'::text
            when coalesce(play_style_ko, '') like '%왼손%'
                then 'Left'::text
        end as hand,
        case
            when coalesce(play_style_ko, '') like '%쉐이크%'
                then 'Shakehand'::text
            when
                coalesce(play_style_ko, '') like '%펜홀더%'
                or coalesce(play_style_ko, '') like '%중펜%'
                or coalesce(play_style_ko, '') like '%일펜%'
                then 'Penhold'::text
        end as grip,
        case
            when
                coalesce(play_style_ko, '') like '%수비%'
                or coalesce(play_style_ko, '') like '%커트%'
                or coalesce(play_style_ko, '') like '%쵸퍼%'
                then 'Defender'::text
            when
                coalesce(play_style_ko, '') like '%공격%'
                or coalesce(play_style_ko, '') like '%드라이브%'
                or coalesce(play_style_ko, '') like '%속공%'
                then 'Attacker'::text
        end as style,
        case
            when
                bio_name_ko ~ '^[가-힣]{2,4}$'
                and alma_mater_ko
                ~ '(초등학교|중학교|고등학교|대학교|여고|여중|체고|공고|상고|중$|고$|대$)'
                and alma_mater_ko
                !~ '(중국|일본|대만|홍콩|북경|상해|청화|와세다|메이지|도쿄|교토|오사카|미국|유럽|독일|프랑스|러시아)'
                then 'KOR'::text
        end as country_code,
        bio_fetched_at
    from kttp_bios_clean
),

merged as (
    select
        s.player_id,
        la.upstream_source,
        coalesce(kb.bio_name_ko, kr.roster_name_ko, la.app_name_ko) as name_ko,
        la.division_gender as gender,
        case when s.player_id like 'kttp:%' then kb.country_code end as country_code,
        kb.bio_dob as dob,
        coalesce(
            extract(year from kb.bio_dob)::smallint,
            kr.roster_birth_year
        ) as birth_year,
        kb.bio_height_cm as height_cm,
        kb.hand,
        kb.grip,
        kb.style,
        kb.alma_mater_ko,
        kb.play_style_ko,
        kr.province_ko,
        (kb.player_id is not null) as has_kttp_profile,
        (kr.player_id is not null) as has_ksoc_roster,
        coalesce(kb.bio_team_name, la.app_team_name, kr.latest_affiliation)
            as latest_team_name,
        s.first_match_date,
        s.latest_match_date,
        coalesce(kb.bio_fetched_at, kr.roster_fetched_at, s.app_fetched_at)
            as fetched_at
    from appearance_summary as s
    inner join latest_appearance as la
        on s.player_id = la.player_id
    left join ksoc_roster_profile as kr
        on s.player_id = kr.player_id
    left join kttp_bios as kb
        on s.player_id = kb.player_id
),

distinct_names as (
    select distinct name_ko
    from merged
    where name_ko is not null
),

romanized_names as materialized (
    select
        name_ko,
        {{ transliterate_hangul('name_ko') }} as romanized_name
    from distinct_names
)

select
    m.player_id,
    m.upstream_source,
    coalesce(rn.romanized_name, m.name_ko, 'Korea Player ' || m.player_id)
        as player_name,
    case
        when
            regexp_replace(coalesce(m.name_ko, ''), '\s+', '', 'g')
            ~ '^[가-힣]{2,4}$'
            and rn.romanized_name like '% %'
            then nullif(split_part(rn.romanized_name, ' ', 2), '')
    end as player_given_name,
    case
        when
            regexp_replace(coalesce(m.name_ko, ''), '\s+', '', 'g')
            ~ '^[가-힣]{2,4}$'
            and rn.romanized_name like '% %'
            then nullif(split_part(rn.romanized_name, ' ', 1), '')
    end as player_family_name,
    m.name_ko,
    m.gender,
    m.country_code,
    m.dob,
    m.birth_year,
    m.height_cm,
    m.hand,
    m.grip,
    m.style,
    m.alma_mater_ko,
    m.play_style_ko,
    m.province_ko,
    m.has_kttp_profile,
    m.has_ksoc_roster,
    m.latest_team_name,
    m.first_match_date,
    m.latest_match_date,
    m.fetched_at
from merged as m
left join romanized_names as rn
    on m.name_ko = rn.name_ko
