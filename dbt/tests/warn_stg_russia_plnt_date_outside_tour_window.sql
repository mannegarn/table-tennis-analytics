{{ config(severity='warn') }}

-- Cross-check reconstructed PLNT match dates against PLNT tour windows in
-- fntr_championships_raw (is_kc_champ = true). Uses a LEFT JOIN so future
-- seasons not yet listed in /api/fntr/championship never false-positive.
with fntr_plnt_raw as (
    select
        {{ normalize_cyrillic_match_key("item.value ->> 'title'") }} as norm_title,
        {{ jsonb_safe_iso_date('item.value', 'start_date', allow_timestamp_prefix=true) }}
            as start_date,
        {{ jsonb_safe_iso_date('item.value', 'finish_date', allow_timestamp_prefix=true) }}
            as finish_date
    from {{ source('russia', 'fntr_championships_raw') }} as c
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(c.payload) = 'array' then c.payload
                else '[]'::jsonb
            end
        ) as item (value)
    where
        jsonb_typeof(item.value) = 'object'
        and coalesce({{ jsonb_safe_bool('item.value', 'is_kc_champ', 'false') }}, false)
),

fntr_plnt_parsed as (
    select
        (regexp_match(norm_title, '(20[0-9]{2}-20[0-9]{2})'))[1] as season,
        case
            when norm_title like '%премьер-лиг%' or norm_title like '%премьер лиг%'
                then 1::integer
            when norm_title like '%супер лиг%' or norm_title like '%суперлиг%'
                then 2::integer
        end as plnt_league_id,
        case
            when norm_title like '%мужск%' then 'men'::text
            when norm_title like '%женск%' then 'women'::text
        end as gender_category,
        case
            when norm_title ~ '\y([1-9])\s+тур\y'
                then (regexp_match(norm_title, '\y([1-9])\s+тур\y'))[1] || ' тур'
            when norm_title like '%плей-офф%' or norm_title like '%плейофф%'
                then 'плей-офф'::text
            when norm_title ~ '\yкпс\y'
                then 'кпс'::text
        end as tour_key,
        least(start_date, coalesce(finish_date, start_date)) as win_start,
        greatest(coalesce(finish_date, start_date), start_date) as win_end
    from fntr_plnt_raw
    where start_date is not null
),

tour_windows as (
    select
        season,
        plnt_league_id,
        gender_category,
        tour_key,
        min(win_start) as win_start,
        max(win_end) as win_end
    from fntr_plnt_parsed
    where
        season is not null
        and plnt_league_id is not null
        and gender_category is not null
        and tour_key is not null
    group by
        season,
        plnt_league_id,
        gender_category,
        tour_key
),

plnt_ties as (
    select
        tie_id,
        source_event_id,
        season,
        plnt_league_id,
        gender_category,
        round_label,
        case
            when {{ normalize_cyrillic_match_key('round_label') }} ~ '^[1-9]\s+тур$'
                then {{ normalize_cyrillic_match_key('round_label') }}
            when {{ normalize_cyrillic_match_key('round_label') }} in ('плей-офф', 'плейофф')
                then 'плей-офф'::text
            when {{ normalize_cyrillic_match_key('round_label') }} = 'кпс'
                then 'кпс'::text
        end as tour_key,
        match_date_local
    from {{ ref('stg_russia__ties') }}
    where
        upstream_source = 'plnt'
        and match_date_local is not null
)

select
    t.tie_id,
    t.source_event_id,
    t.season,
    t.gender_category,
    t.round_label,
    t.match_date_local,
    w.win_start,
    w.win_end
from plnt_ties as t
left join tour_windows as w
    on
        t.season = w.season
        and t.plnt_league_id = w.plnt_league_id
        and t.gender_category = w.gender_category
        and t.tour_key = w.tour_key
where
    w.win_start is not null
    and (
        t.match_date_local < w.win_start - 1
        or t.match_date_local > w.win_end + 1
    )
