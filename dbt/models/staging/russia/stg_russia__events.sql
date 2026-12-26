{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Russian competitions events:
--   1. PLNT Premier League ('plnt-premier-YYYY-YYYY', unified M+W per season)
--   2. PLNT Super League ('plnt-super-YYYY-YYYY', unified M+W per season)
--   3. FNTR senior national flagship events ('fntr-<championship_id>')
with plnt_date_keys as (
    select
        r.season_id,
        r.league_id,
        pt.season_start_year,
        pt.season_end_year,
        btrim(d.key) as date_key_raw,
        {{ normalize_cyrillic_match_key('d.key') }} as date_key_norm,
        r.fetched_at
    from {{ source('russia', 'plnt_results_raw') }} as r
    inner join {{ source('russia', 'plnt_targets') }} as pt
        on
            r.season_id = pt.season_id
            and r.league_id = pt.league_id
            and r.sex_id = pt.sex_id
    cross join
        lateral jsonb_each(
            case
                when jsonb_typeof(r.payload -> 'results') = 'object'
                    then r.payload -> 'results'
                else '{}'::jsonb
            end
        ) as d (key, val)
    where pt.is_active
),

plnt_dates_parsed as (
    select
        season_id,
        league_id,
        season_start_year,
        season_end_year,
        fetched_at,
        case
            when split_part(date_key_norm, ' ', 1) ~ '^[0-9]{1,2}$'
                then split_part(date_key_norm, ' ', 1)::integer
        end as day_num,
        case split_part(date_key_norm, ' ', 2)
            when 'января' then 1
            when 'февраля' then 2
            when 'марта' then 3
            when 'апреля' then 4
            when 'мая' then 5
            when 'июня' then 6
            when 'июля' then 7
            when 'августа' then 8
            when 'сентября' then 9
            when 'октября' then 10
            when 'ноября' then 11
            when 'декабря' then 12
        end as month_num
    from plnt_date_keys
),

plnt_valid_dates as (
    select
        season_id,
        league_id,
        fetched_at,
        case
            when month_num is null or day_num is null then null::date
            when day_num < 1 or day_num > 31 then null::date
            when month_num in (4, 6, 9, 11) and day_num > 30 then null::date
            when month_num = 2 and day_num > 29 then null::date
            when
                month_num = 2
                and day_num = 29
                and not (
                    (season_end_year % 4 = 0 and season_end_year % 100 <> 0)
                    or season_end_year % 400 = 0
                )
                then null::date
            else
                make_date(
                    case
                        when month_num >= 8 then season_start_year
                        else season_end_year
                    end,
                    month_num,
                    day_num
                )
        end as match_date_local
    from plnt_dates_parsed
),

plnt_date_bounds as (
    select
        season_id,
        league_id,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        max(fetched_at) as fetched_at
    from plnt_valid_dates
    group by
        season_id,
        league_id
),

plnt_events as (
    select
        case pt.league_id
            when 1 then 'plnt-premier-' || pt.season_name
            when 2 then 'plnt-super-' || pt.season_name
            else 'plnt-league-' || pt.league_id::text || '-' || pt.season_name
        end as source_event_id,
        'plnt'::text as upstream_source,
        case pt.league_id
            when 1 then 'plnt_premier'::text
            when 2 then 'plnt_super'::text
            else 'plnt_other'::text
        end as competition_type,
        case pt.league_id
            when 1 then 'plnt_premier'::text
            when 2 then 'plnt_super'::text
            else 'plnt_other'::text
        end as event_family,
        pt.season_name as season,
        min(pt.season_start_year)::smallint as event_year,
        case pt.league_id
            when 1 then 'PLNT Premier League ' || pt.season_name
            when 2 then 'PLNT Super League ' || pt.season_name
            else 'PLNT ' || pt.season_name
        end as event_name,
        'National League'::text as event_type,
        case pt.league_id
            when 1 then 'PLNT Premier League'::text
            when 2 then 'PLNT Super League'::text
            else 'PLNT'::text
        end as event_tier_name,
        least(
            coalesce(db.min_match_date, make_date(min(pt.season_start_year), 10, 1)),
            coalesce(db.max_match_date, make_date(max(pt.season_end_year), 6, 15))
        ) as start_date,
        greatest(
            coalesce(db.min_match_date, make_date(min(pt.season_start_year), 10, 1)),
            coalesce(db.max_match_date, make_date(max(pt.season_end_year), 6, 15))
        ) as end_date,
        'Russia'::text as country,
        null::text as city,
        'europe'::text as continent_code,
        3::smallint as utc_diff,
        bool_or(pt.is_current_season) as is_current_season,
        null::integer as championship_id,
        pt.season_id as plnt_season_id,
        pt.league_id as plnt_league_id,
        coalesce(db.fetched_at, max(pt.updated_at)) as fetched_at
    from {{ source('russia', 'plnt_targets') }} as pt
    left join plnt_date_bounds as db
        on
            pt.season_id = db.season_id
            and pt.league_id = db.league_id
    where pt.is_active
    group by
        pt.season_id,
        pt.league_id,
        pt.season_name,
        db.min_match_date,
        db.max_match_date,
        db.fetched_at
),

fntr_city_map (city_key, city_en) as (
    values
        ('москва', 'Moscow'),
        ('санкт-петербург', 'Saint Petersburg'),
        ('екатеринбург', 'Yekaterinburg'),
        ('казань', 'Kazan'),
        ('оренбург', 'Orenburg'),
        ('сочи', 'Sochi'),
        ('сириус', 'Sirius'),
        ('сочи (сириус)', 'Sirius'),
        ('верхняя пышма', 'Verkhnyaya Pyshma'),
        ('нижний новгород', 'Nizhny Novgorod'),
        ('краснодар', 'Krasnodar'),
        ('самара', 'Samara'),
        ('челябинск', 'Chelyabinsk'),
        ('уфа', 'Ufa'),
        ('пермь', 'Perm'),
        ('тюмень', 'Tyumen'),
        ('новосибирск', 'Novosibirsk'),
        ('волгоград', 'Volgograd'),
        ('чебоксары', 'Cheboksary'),
        ('пенза', 'Penza'),
        ('архангельск', 'Arkhangelsk'),
        ('красноярск', 'Krasnoyarsk'),
        ('калининград', 'Kaliningrad'),
        ('славянск-на-кубани', 'Slavyansk-na-Kubani'),
        ('кстово', 'Kstovo'),
        ('орехово-зуево', 'Orekhovo-Zuyevo'),
        ('балтым', 'Baltym'),
        ('богатые сабы', 'Bogatye Saby'),
        ('воронеж', 'Voronezh'),
        ('ростов-на-дону', 'Rostov-on-Don'),
        ('ярославль', 'Yaroslavl'),
        ('рязань', 'Ryazan'),
        ('саратов', 'Saratov'),
        ('омск', 'Omsk'),
        ('томск', 'Tomsk'),
        ('иркутск', 'Irkutsk'),
        ('хабаровск', 'Khabarovsk'),
        ('владивосток', 'Vladivostok')
),

fntr_base as (
    select
        et.championship_id,
        et.title,
        et.short_title,
        et.event_family,
        et.arrival_date,
        et.start_date as raw_start_date,
        et.finish_date as raw_finish_date,
        et.discovered_at,
        et.updated_at,
        coalesce(
            nullif(btrim(et.city), ''),
            {{ jsonb_text('cd.payload', 'city') }}
        ) as raw_city,
        case
            when
                btrim(coalesce(cd.payload ->> 'utc_diff', '')) ~ '^-?[0-9]{1,2}$'
                and (btrim(cd.payload ->> 'utc_diff'))::integer between -12 and 14
                then (btrim(cd.payload ->> 'utc_diff'))::smallint
            else 3::smallint
        end as utc_diff,
        coalesce(cd.fetched_at, et.updated_at) as fetched_at
    from {{ source('russia', 'fntr_event_targets') }} as et
    left join {{ source('russia', 'fntr_championship_details_raw') }} as cd
        on et.championship_id = cd.championship_id
    where
        et.is_active
        and exists (
            select 1
            from {{ source('russia', 'fntr_discipline_targets') }} as dt
            where
                dt.championship_id = et.championship_id
                and dt.is_active
        )
),

fntr_cleaned as (
    select
        fb.*,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(fb.raw_city, ''),
                    '^\s*(г\.|город|пгт\.?|пос\.?)\s*',
                    '',
                    'i'
                )
            ),
            ''
        ) as cleaned_city,
        least(
            coalesce(
                fb.raw_start_date,
                fb.arrival_date,
                fb.raw_finish_date,
                (fb.discovered_at at time zone 'UTC')::date
            ),
            coalesce(
                fb.raw_finish_date,
                fb.raw_start_date,
                fb.arrival_date,
                (fb.discovered_at at time zone 'UTC')::date
            )
        ) as start_date,
        greatest(
            coalesce(
                fb.raw_start_date,
                fb.arrival_date,
                fb.raw_finish_date,
                (fb.discovered_at at time zone 'UTC')::date
            ),
            coalesce(
                fb.raw_finish_date,
                fb.raw_start_date,
                fb.arrival_date,
                (fb.discovered_at at time zone 'UTC')::date
            )
        ) as end_date
    from fntr_base as fb
),

fntr_events as (
    select
        'fntr-' || fc.championship_id::text as source_event_id,
        'fntr'::text as upstream_source,
        fc.event_family as competition_type,
        fc.event_family,
        extract(year from fc.start_date)::integer::text as season,
        extract(year from fc.start_date)::smallint as event_year,
        case fc.event_family
            when 'russian_championships'
                then
                    'Russian National Championships '
                    || extract(year from fc.start_date)::integer::text
            when 'russian_cup'
                then
                    'Russian Cup '
                    || extract(year from fc.start_date)::integer::text
            when 'top_16'
                then
                    'Russian Top-16 '
                    || extract(year from fc.start_date)::integer::text
            when 'top_24'
                then
                    'Russian Top-24 '
                    || extract(year from fc.start_date)::integer::text
            when 'supercup'
                then
                    'FNTR Supercup '
                    || extract(year from fc.start_date)::integer::text
            when 'spartakiad'
                then
                    'All-Russian Spartakiad '
                    || extract(year from fc.start_date)::integer::text
            when 'sco_open'
                then
                    'SCO Open Cup '
                    || extract(year from fc.start_date)::integer::text
            when 'zakharov_cup'
                then
                    'Zakharov International Cup '
                    || extract(year from fc.start_date)::integer::text
            else
                coalesce(
                    {{ transliterate_cyrillic_ru('fc.short_title') }},
                    {{ transliterate_cyrillic_ru('fc.title') }},
                    'FNTR Event ' || fc.championship_id::text
                )
        end as event_name,
        case fc.event_family
            when 'russian_championships' then 'National Championships'::text
            when 'russian_cup' then 'National Cup'::text
            when 'top_16' then 'National Top-16'::text
            when 'top_24' then 'National Top-24'::text
            when 'supercup' then 'National Supercup'::text
            when 'spartakiad' then 'National Games'::text
            when 'sco_open' then 'International Tournament'::text
            when 'zakharov_cup' then 'International Tournament'::text
            else 'National Tournament'::text
        end as event_type,
        case fc.event_family
            when 'russian_championships' then 'Russian National Championships'::text
            when 'russian_cup' then 'Russian Cup'::text
            when 'top_16' then 'Russian Top-16'::text
            when 'top_24' then 'Russian Top-24'::text
            when 'supercup' then 'FNTR Supercup'::text
            when 'spartakiad' then 'All-Russian Spartakiad'::text
            when 'sco_open' then 'SCO Open Cup'::text
            when 'zakharov_cup' then 'Zakharov International Cup'::text
            else 'FNTR Event'::text
        end as event_tier_name,
        fc.start_date,
        fc.end_date,
        'Russia'::text as country,
        coalesce(
            cm.city_en,
            nullif({{ transliterate_cyrillic_ru('fc.cleaned_city') }}, '')
        ) as city,
        'europe'::text as continent_code,
        fc.utc_diff,
        coalesce(fc.end_date >= current_date, false) as is_current_season,
        fc.championship_id,
        null::integer as plnt_season_id,
        null::integer as plnt_league_id,
        fc.fetched_at
    from fntr_cleaned as fc
    left join fntr_city_map as cm
        on {{ normalize_cyrillic_match_key('fc.cleaned_city') }} = cm.city_key
)

select * from plnt_events
union all
select * from fntr_events
