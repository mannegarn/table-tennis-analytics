{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Korean table tennis events combining:
--   1. KSOC senior domestic tournaments (result.sports.or.kr/TT):
--      - Nationals main + 본선/단식결선 pairs merge into 1 logical event
--        ('ksoc:nationals-<edition>').
--      - Dual-bracket events with BOTH A/B (Enterprise) and 3/6 (National)
--        senior divisions (e.g. 202106487) split into '-enterprise' and
--        '-national' logical events so every event has <= 1 Final per gender.
--      - All other active senior-bearing KSOC tournaments emit 'ksoc:<to_cd>'.
--   2. KTTP Pro League (www.kttp.kr):
--      - Verified official 2025-2026 competition date ranges collapse prelim
--        ('L') and main draw ('T') into 1 logical event per series stop.
--      - Unmapped future KTTP competitions fall back to 'kttp:<key>' with
--        discovered_at clamped to competition_year and flag
--        is_unmapped_kttp_date = true for alerting.
with ksoc_active_div_summary as (
    select
        to_cd,
        bool_or(detail_class_cd in ('09A11', '09B11')) as has_ab_div,
        bool_or(detail_class_cd in ('09311', '09611')) as has_36_div
    from {{ source('korea', 'ksoc_division_targets') }}
    where
        is_active
        and detail_class_cd in ('09A11', '09B11', '09311', '09611')
    group by to_cd
),

ksoc_city_map (city_ko, city_en) as (
    values
        ('제천', 'Jecheon'),
        ('삼척', 'Samcheok'),
        ('당진', 'Dangjin'),
        ('광명', 'Gwangmyeong'),
        ('인천', 'Incheon'),
        ('대구', 'Daegu'),
        ('서울', 'Seoul'),
        ('부산', 'Busan'),
        ('대전', 'Daejeon'),
        ('광주', 'Gwangju'),
        ('울산', 'Ulsan'),
        ('세종', 'Sejong'),
        ('수원', 'Suwon'),
        ('화성', 'Hwaseong'),
        ('안산', 'Ansan'),
        ('용인', 'Yongin'),
        ('성남', 'Seongnam'),
        ('고양', 'Goyang'),
        ('부천', 'Bucheon'),
        ('시흥', 'Siheung'),
        ('평택', 'Pyeongtaek'),
        ('포천', 'Pocheon'),
        ('김포', 'Gimpo'),
        ('춘천', 'Chuncheon'),
        ('강릉', 'Gangneung'),
        ('원주', 'Wonju'),
        ('속초', 'Sokcho'),
        ('홍천', 'Hongcheon'),
        ('횡성', 'Hoengseong'),
        ('인제', 'Inje'),
        ('평창', 'Pyeongchang'),
        ('태백', 'Taebaek'),
        ('양양', 'Yangyang'),
        ('청주', 'Cheongju'),
        ('충주', 'Chungju'),
        ('단양', 'Danyang'),
        ('진천', 'Jincheon'),
        ('보은', 'Boeun'),
        ('천안', 'Cheonan'),
        ('아산', 'Asan'),
        ('청양', 'Cheongyang'),
        ('서천', 'Seocheon'),
        ('보령', 'Boryeong'),
        ('홍성', 'Hongseong'),
        ('예산', 'Yesan'),
        ('전주', 'Jeonju'),
        ('군산', 'Gunsan'),
        ('익산', 'Iksan'),
        ('무주', 'Muju'),
        ('남원', 'Namwon'),
        ('정읍', 'Jeongeup'),
        ('목포', 'Mokpo'),
        ('여수', 'Yeosu'),
        ('순천', 'Suncheon'),
        ('해남', 'Haenam'),
        ('영광', 'Yeonggwang'),
        ('장흥', 'Jangheung'),
        ('포항', 'Pohang'),
        ('김천', 'Gimcheon'),
        ('구미', 'Gumi'),
        ('경주', 'Gyeongju'),
        ('안동', 'Andong'),
        ('영주', 'Yeongju'),
        ('문경', 'Mungyeong'),
        ('상주', 'Sangju'),
        ('영천', 'Yeongcheon'),
        ('예천', 'Yecheon'),
        ('창원', 'Changwon'),
        ('김해', 'Gimhae'),
        ('진주', 'Jinju'),
        ('통영', 'Tongyeong'),
        ('사천', 'Sacheon'),
        ('양산', 'Yangsan'),
        ('밀양', 'Miryang'),
        ('거제', 'Geoje'),
        ('서귀포', 'Seogwipo'),
        ('제주', 'Jeju')
),

ksoc_bracket_rows as (
    select
        et.to_cd,
        et.event_name_ko,
        et.competition_family,
        et.edition_number,
        et.is_finals_split,
        et.venue_ko,
        least(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_start_date,
        greatest(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_end_date,
        et.updated_at as fetched_at,
        'enterprise'::text as bracket_kind
    from {{ source('korea', 'ksoc_event_targets') }} as et
    inner join ksoc_active_div_summary as ds
        on et.to_cd = ds.to_cd
    where
        et.is_active
        and et.competition_family <> 'excluded'
        and not (et.competition_family = 'nationals' and et.edition_number is not null)
        and (et.to_cd = '202106487' or (ds.has_ab_div and ds.has_36_div))
        and ds.has_ab_div

    union all

    select
        et.to_cd,
        et.event_name_ko,
        et.competition_family,
        et.edition_number,
        et.is_finals_split,
        et.venue_ko,
        least(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_start_date,
        greatest(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_end_date,
        et.updated_at as fetched_at,
        'national'::text as bracket_kind
    from {{ source('korea', 'ksoc_event_targets') }} as et
    inner join ksoc_active_div_summary as ds
        on et.to_cd = ds.to_cd
    where
        et.is_active
        and et.competition_family <> 'excluded'
        and not (et.competition_family = 'nationals' and et.edition_number is not null)
        and (et.to_cd = '202106487' or (ds.has_ab_div and ds.has_36_div))
        and ds.has_36_div

    union all

    select
        et.to_cd,
        et.event_name_ko,
        et.competition_family,
        et.edition_number,
        et.is_finals_split,
        et.venue_ko,
        least(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_start_date,
        greatest(
            coalesce(et.start_date, et.end_date, (et.discovered_at at time zone 'UTC')::date),
            coalesce(et.end_date, et.start_date, (et.discovered_at at time zone 'UTC')::date)
        ) as norm_end_date,
        et.updated_at as fetched_at,
        null::text as bracket_kind
    from {{ source('korea', 'ksoc_event_targets') }} as et
    inner join ksoc_active_div_summary as ds
        on et.to_cd = ds.to_cd
    where
        et.is_active
        and et.competition_family <> 'excluded'
        and (
            (et.competition_family = 'nationals' and et.edition_number is not null)
            or not (et.to_cd = '202106487' or (ds.has_ab_div and ds.has_36_div))
        )
),

ksoc_logical as (
    select
        case
            when competition_family = 'nationals' and edition_number is not null
                then 'ksoc:nationals-' || edition_number::text
            when bracket_kind is not null
                then 'ksoc:' || to_cd || '-' || bracket_kind
            else 'ksoc:' || to_cd
        end as source_event_id,
        competition_family,
        edition_number,
        bracket_kind,
        min(to_cd) as primary_to_cd,
        (
            array_agg(
                event_name_ko
                order by is_finals_split asc, to_cd asc
            )
        )[1] as event_name_ko,
        (
            array_agg(
                nullif(btrim(venue_ko), '')
                order by is_finals_split asc, to_cd asc
            ) filter (where nullif(btrim(venue_ko), '') is not null)
        )[1] as venue_ko,
        min(norm_start_date) as start_date,
        max(norm_end_date) as end_date,
        bool_or(is_finals_split) as has_finals_split,
        max(fetched_at) as fetched_at
    from ksoc_bracket_rows
    group by
        case
            when competition_family = 'nationals' and edition_number is not null
                then 'ksoc:nationals-' || edition_number::text
            when bracket_kind is not null
                then 'ksoc:' || to_cd || '-' || bracket_kind
            else 'ksoc:' || to_cd
        end,
        competition_family,
        edition_number,
        bracket_kind
),

ksoc_with_city as (
    select
        kl.*,
        case
            when kl.edition_number is not null
                then
                    kl.edition_number::text
                    || case
                        when kl.edition_number % 100 in (11, 12, 13) then 'th'
                        when kl.edition_number % 10 = 1 then 'st'
                        when kl.edition_number % 10 = 2 then 'nd'
                        when kl.edition_number % 10 = 3 then 'rd'
                        else 'th'
                    end
        end as edition_ordinal,
        (
            select cm.city_en
            from ksoc_city_map as cm
            where kl.venue_ko like '%' || cm.city_ko || '%'
            order by char_length(cm.city_ko) desc, cm.city_en asc
            limit 1
        ) as city_en
    from ksoc_logical as kl
),

ksoc_events as (
    select
        kw.source_event_id,
        'ksoc'::text as upstream_source,
        kw.competition_family,
        extract(year from kw.start_date)::integer::text as season,
        extract(year from kw.start_date)::smallint as event_year,
        case kw.competition_family
            when 'nationals'
                then
                    coalesce(
                        kw.edition_ordinal,
                        extract(year from kw.start_date)::integer::text
                    )
                    || ' Korean National Championships'
            when 'jongbyeol'
                then
                    coalesce(
                        kw.edition_ordinal,
                        extract(year from kw.start_date)::integer::text
                    )
                    || ' Korean National Jongbyeol Championships'
            when 'presidents_cup'
                then
                    coalesce(
                        kw.edition_ordinal,
                        extract(year from kw.start_date)::integer::text
                    )
                    || ' Korean President''s Cup'
            when 'national_sports_festival'
                then
                    coalesce(
                        kw.edition_ordinal,
                        extract(year from kw.start_date)::integer::text
                    )
                    || ' Korean National Sports Festival'
            when 'trials'
                then
                    case kw.primary_to_cd
                        when '202309057'
                            then '2023 Korea National Team Trials (AG/AC Final)'
                        when '202309059'
                            then '2023 Korea National Team Reserve Evaluation'
                        when '202308988'
                            then '2023 Korea National Team Trials (AG/AC Prelim)'
                        when '202100019'
                            then '2020 Tokyo Olympic Korea National Team Trials (1st)'
                        else
                            extract(year from kw.start_date)::integer::text
                            || ' Korea National Team Trials'
                            || case
                                when kw.event_name_ko like '%최종%' then ' (Final)'
                                when kw.event_name_ko like '%상비군%'
                                    then ' (Reserve Evaluation)'
                                when kw.event_name_ko like '%1차%' then ' (1st)'
                                when kw.event_name_ko like '%2차%' then ' (2nd)'
                                else ' (' || kw.primary_to_cd || ')'
                            end
                    end
            when 'corporate'
                then
                    extract(year from kw.start_date)::integer::text
                    || ' Korean Corporate '
                    || case
                        when kw.event_name_ko like '%춘계%' then 'Spring'
                        when kw.event_name_ko like '%추계%' then 'Autumn'
                        when kw.event_name_ko like '%회장기%' then 'President''s Cup'
                        else 'Open'
                    end
                    || ' Championships'
                    || case
                        when kw.bracket_kind = 'enterprise' then ' (Enterprise)'
                        when kw.bracket_kind = 'national' then ' (National)'
                        when kw.event_name_ko like '%기업%' then ' (Enterprise)'
                        when
                            kw.event_name_ko like '%내셔널%'
                            or kw.event_name_ko like '%내셔날%'
                            then ' (National)'
                        else ''
                    end
            else
                extract(year from kw.start_date)::integer::text
                || ' KSOC Tournament (' || kw.primary_to_cd || ')'
        end as event_name,
        case kw.competition_family
            when 'nationals' then 'National Championships'::text
            when 'jongbyeol' then 'National Championships'::text
            when 'presidents_cup' then 'National Cup'::text
            when 'national_sports_festival' then 'National Games'::text
            when 'trials' then 'National Trials'::text
            when 'corporate' then 'National Tournament'::text
            else 'National Tournament'::text
        end as event_type,
        case kw.competition_family
            when 'nationals' then 'Korean National Championships'::text
            when 'jongbyeol' then 'Korean Jongbyeol Championships'::text
            when 'presidents_cup' then 'Korean President''s Cup'::text
            when 'national_sports_festival' then 'Korean National Sports Festival'::text
            when 'trials' then 'Korea National Team Trials'::text
            when 'corporate' then 'Korean Corporate Championships'::text
            else 'KSOC Tournament'::text
        end as event_tier_name,
        kw.start_date,
        kw.end_date,
        kw.start_date as prelim_start_date,
        kw.end_date as prelim_end_date,
        kw.start_date as main_start_date,
        kw.end_date as main_end_date,
        'Korea Republic'::text as country,
        kw.city_en as city,
        'asia'::text as continent_code,
        coalesce(kw.end_date >= current_date, false) as is_current_season,
        false as is_unmapped_kttp_date,
        kw.has_finals_split,
        null::text[] as kttp_competition_keys,
        kw.fetched_at
    from ksoc_with_city as kw
),

-- Verified official 2025-2026 KTTP Pro League stop metadata (KTTP endpoints
-- omit calendar dates; unmapped future competitions fall back below and alert
-- via warn_stg_korea_kttp_unmapped_competition_dates).
kttp_known_map (
    competition_key,
    source_event_id,
    competition_family,
    event_name,
    event_tier_name,
    start_date,
    end_date,
    prelim_start_date,
    prelim_end_date,
    main_start_date,
    main_end_date,
    city
) as (
    values
        (
            '16-L', 'kttp:2025-series-1', 'kttp_series',
            '2025 KTTP Pro League Series 1', 'KTTP Pro League',
            date '2025-06-06', date '2025-06-15',
            date '2025-06-06', date '2025-06-08',
            date '2025-06-13', date '2025-06-15',
            'Gwangmyeong'
        ),
        (
            '18-T', 'kttp:2025-series-1', 'kttp_series',
            '2025 KTTP Pro League Series 1', 'KTTP Pro League',
            date '2025-06-06', date '2025-06-15',
            date '2025-06-06', date '2025-06-08',
            date '2025-06-13', date '2025-06-15',
            'Gwangmyeong'
        ),
        (
            '20-L', 'kttp:2025-series-2', 'kttp_series',
            '2025 KTTP Pro League Series 2', 'KTTP Pro League',
            date '2025-08-26', date '2025-08-31',
            date '2025-08-26', date '2025-08-27',
            date '2025-08-29', date '2025-08-31',
            'Incheon'
        ),
        (
            '22-T', 'kttp:2025-series-2', 'kttp_series',
            '2025 KTTP Pro League Series 2', 'KTTP Pro League',
            date '2025-08-26', date '2025-08-31',
            date '2025-08-26', date '2025-08-27',
            date '2025-08-29', date '2025-08-31',
            'Incheon'
        ),
        (
            '23-T', 'kttp:2025-finals', 'kttp_finals',
            '2025 KTTP Pro League Finals', 'KTTP Pro League Finals',
            date '2025-11-14', date '2025-11-16',
            date '2025-11-14', date '2025-11-16',
            date '2025-11-14', date '2025-11-16',
            'Gwangmyeong'
        ),
        (
            '26-L', 'kttp:2026-series-1', 'kttp_series',
            '2026 KTTP Pro League Series 1', 'KTTP Pro League',
            date '2026-03-17', date '2026-03-22',
            date '2026-03-17', date '2026-03-19',
            date '2026-03-21', date '2026-03-22',
            'Incheon'
        ),
        (
            '27-T', 'kttp:2026-series-1', 'kttp_series',
            '2026 KTTP Pro League Series 1', 'KTTP Pro League',
            date '2026-03-17', date '2026-03-22',
            date '2026-03-17', date '2026-03-19',
            date '2026-03-21', date '2026-03-22',
            'Incheon'
        ),
        (
            '31-T', 'kttp:2026-presidents-cup', 'kttp_presidents_cup',
            '2026 KTTP President''s Cup Pro League', 'KTTP Pro League',
            date '2026-07-06', date '2026-07-12',
            date '2026-07-06', date '2026-07-12',
            date '2026-07-06', date '2026-07-12',
            'Daegu'
        ),
        (
            '33-T', 'kttp:2026-series-3', 'kttp_series',
            '2026 KTTP Pro League Series 3', 'KTTP Pro League',
            date '2026-08-29', date '2026-08-30',
            date '2026-08-29', date '2026-08-30',
            date '2026-08-29', date '2026-08-30',
            'Jecheon'
        ),
        (
            '35-T', 'kttp:2026-finals', 'kttp_finals',
            '2026 KTTP Pro League Finals', 'KTTP Pro League Finals',
            date '2026-11-12', date '2026-11-15',
            date '2026-11-12', date '2026-11-15',
            date '2026-11-12', date '2026-11-15',
            'Gwangmyeong'
        )
),

kttp_resolved as (
    select
        ct.competition_key,
        coalesce(km.source_event_id, 'kttp:' || ct.competition_key) as source_event_id,
        coalesce(km.competition_family, 'kttp_other'::text) as competition_family,
        coalesce(
            km.event_name,
            ct.competition_year::text || ' KTTP Pro League (' || ct.competition_key || ')'
        ) as event_name,
        coalesce(km.event_tier_name, 'KTTP Pro League'::text) as event_tier_name,
        coalesce(
            km.start_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as start_date,
        coalesce(
            km.end_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as end_date,
        coalesce(
            km.prelim_start_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as prelim_start_date,
        coalesce(
            km.prelim_end_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as prelim_end_date,
        coalesce(
            km.main_start_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as main_start_date,
        coalesce(
            km.main_end_date,
            least(
                make_date(ct.competition_year, 12, 31),
                greatest(
                    make_date(ct.competition_year, 1, 1),
                    (ct.discovered_at at time zone 'UTC')::date
                )
            )
        ) as main_end_date,
        km.city,
        (km.competition_key is null) as is_unmapped_kttp_date,
        ct.updated_at as fetched_at
    from {{ source('korea', 'kttp_competition_targets') }} as ct
    left join kttp_known_map as km
        on ct.competition_key = km.competition_key
    where ct.is_active
),

kttp_events as (
    select
        source_event_id,
        'kttp'::text as upstream_source,
        min(competition_family) as competition_family,
        extract(year from min(start_date))::integer::text as season,
        extract(year from min(start_date))::smallint as event_year,
        min(event_name) as event_name,
        'National League'::text as event_type,
        min(event_tier_name) as event_tier_name,
        min(start_date) as start_date,
        max(end_date) as end_date,
        min(prelim_start_date) as prelim_start_date,
        max(prelim_end_date) as prelim_end_date,
        min(main_start_date) as main_start_date,
        max(main_end_date) as main_end_date,
        'Korea Republic'::text as country,
        min(city) as city,
        'asia'::text as continent_code,
        coalesce(max(end_date) >= current_date, false) as is_current_season,
        bool_or(is_unmapped_kttp_date) as is_unmapped_kttp_date,
        false as has_finals_split,
        array_agg(competition_key order by competition_key)::text[]
            as kttp_competition_keys,
        max(fetched_at) as fetched_at
    from kttp_resolved
    group by source_event_id
)

select * from ksoc_events
union all
select * from kttp_events
