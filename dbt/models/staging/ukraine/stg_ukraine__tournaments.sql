{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per active landed Ukrainian tournament from ua-tabletennis.com,
-- deriving canonical competition metadata, Kyiv-local date bounds, and the
-- unified source_event_id grouping key (combining paired Men's & Women's
-- Super League seasons and same-week/same-city Nationals & Cup editions).
with base as (
    select
        tr.tournament_slug,
        nullif(btrim(tr.tournament_id), '') as tournament_id,
        lower(nullif(btrim(tr.series_slug), '')) as series_slug,
        nullif(
            btrim(regexp_replace(coalesce(tr.payload ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as tournament_name,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(tr.payload -> 'series' ->> 'name', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as series_name,
        lower(nullif(btrim(tr.payload -> 'series' ->> 'type'), '')) as series_type,
        {{ jsonb_safe_iso_timestamptz('tr.payload', 'start') }} as start_ts_utc,
        {{ jsonb_safe_iso_date('tr.payload', 'start', allow_timestamp_prefix=true) }}
            as start_date_fallback,
        {{ jsonb_safe_iso_timestamptz('tr.payload', 'end') }} as end_ts_utc,
        {{ jsonb_safe_iso_date('tr.payload', 'end', allow_timestamp_prefix=true) }}
            as end_date_fallback,
        case
            when jsonb_typeof(tr.payload -> 'place') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(tr.payload -> 'place' ->> 'city', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as city,
        case
            when jsonb_typeof(tr.payload -> 'place') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(tr.payload -> 'place' ->> 'name', ''),
                            '\s+',
                            ' ',
                            'g'
                        )
                    ),
                    ''
                )
        end as venue_name,
        tr.received_count,
        tr.fetched_at
    from {{ source('ukraine', 'tournaments_raw') }} as tr
    inner join {{ source('ukraine', 'tournament_targets') }} as tt
        on
            tr.tournament_slug = tt.tournament_slug
            and tt.is_active
),

with_raw_dates as (
    select
        b.*,
        coalesce(
            (b.start_ts_utc at time zone 'Europe/Kyiv')::date,
            b.start_date_fallback
        ) as raw_start_date,
        coalesce(
            (b.end_ts_utc at time zone 'Europe/Kyiv')::date,
            b.end_date_fallback
        ) as raw_end_date
    from base as b
),

with_dates as (
    select
        b.*,
        coalesce(b.raw_start_date, b.raw_end_date) as start_date,
        coalesce(b.raw_end_date, b.raw_start_date) as end_date,
        (
            b.series_slug in (
                'super-league',
                'women-super-league',
                'men-teams-championship',
                'women-teams-championship',
                'team-men-cup',
                'team-women-cup',
                'supercup',
                'qualification-matches'
            )
        ) as is_team_tournament,
        case
            when
                b.series_slug in (
                    'women-super-league',
                    'women-championship',
                    'women-teams-championship',
                    'women-cup',
                    'team-women-cup'
                )
                or lower(
                    concat_ws(
                        ' ',
                        b.tournament_slug,
                        b.tournament_name,
                        b.series_name
                    )
                ) ~ '(\ywomen\y|\yfemale\y|\yzhink|\yzhinoch|жіноч|жінки)'
                then 'women'::text
            else 'men'::text
        end as gender_category
    from with_raw_dates as b
),

with_season as (
    select
        d.*,
        case
            when d.series_slug in ('super-league', 'women-super-league')
                then
                    case
                        when extract(month from d.start_date) >= 7
                            then
                                extract(year from d.start_date)::integer::text
                                || '-'
                                || (extract(year from d.start_date)::integer + 1)::text
                        else
                            (extract(year from d.start_date)::integer - 1)::text
                            || '-'
                            || extract(year from d.start_date)::integer::text
                    end
            when d.series_slug = 'qualification-matches'
                then coalesce(
                    replace(
                        (
                            regexp_match(
                                coalesce(d.tournament_name, d.tournament_slug),
                                '(20[0-9]{2})[/-](20[0-9]{2})'
                            )
                        )[1]
                        || '-'
                        || (
                            regexp_match(
                                coalesce(d.tournament_name, d.tournament_slug),
                                '(20[0-9]{2})[/-](20[0-9]{2})'
                            )
                        )[2],
                        '/',
                        '-'
                    ),
                    case
                        when extract(month from d.start_date) < 7
                            then
                                (extract(year from d.start_date)::integer - 1)::text
                                || '-'
                                || extract(year from d.start_date)::integer::text
                        else
                            extract(year from d.start_date)::integer::text
                            || '-'
                            || (extract(year from d.start_date)::integer + 1)::text
                    end
                )
            else extract(year from d.start_date)::integer::text
        end as season,
        extract(year from d.start_date)::smallint as edition_year
    from with_dates as d
    where d.start_date is not null
)

select
    tournament_slug,
    tournament_id,
    series_slug,
    series_name,
    series_type,
    tournament_name,
    is_team_tournament,
    gender_category,
    season,
    edition_year,
    case
        when series_slug in ('super-league', 'women-super-league')
            then 'super-league-' || season
        when
            series_slug in (
                'men-championship',
                'women-championship',
                'men-teams-championship',
                'women-teams-championship'
            )
            then 'championship-' || edition_year::text
        when
            series_slug in (
                'men-cup',
                'women-cup',
                'team-men-cup',
                'team-women-cup'
            )
            then 'cup-' || edition_year::text
        when series_slug = 'supercup'
            then 'supercup-' || edition_year::text
        when series_slug = 'qualification-matches'
            then 'super-league-qualifiers-' || season
        else tournament_slug
    end as source_event_id,
    case
        when series_slug in ('super-league', 'women-super-league')
            then 'Ukrainian Super League ' || season
        when
            series_slug in (
                'men-championship',
                'women-championship',
                'men-teams-championship',
                'women-teams-championship'
            )
            then 'Ukrainian Championships ' || edition_year::text
        when
            series_slug in (
                'men-cup',
                'women-cup',
                'team-men-cup',
                'team-women-cup'
            )
            then 'Ukrainian Cup ' || edition_year::text
        when series_slug = 'supercup'
            then 'Ukrainian Super Cup ' || edition_year::text
        when series_slug = 'qualification-matches'
            then 'Ukrainian Super League Qualifiers ' || season
        else coalesce(series_name, tournament_slug)
    end as event_name,
    case
        when
            series_slug in (
                'super-league',
                'women-super-league',
                'qualification-matches'
            )
            then 'National League'::text
        when
            series_slug in (
                'men-championship',
                'women-championship',
                'men-teams-championship',
                'women-teams-championship'
            )
            then 'National Championships'::text
        else 'National Cup'::text
    end as event_type,
    case
        when series_slug in ('super-league', 'women-super-league')
            then 'Ukrainian Super League'::text
        when
            series_slug in (
                'men-championship',
                'women-championship',
                'men-teams-championship',
                'women-teams-championship'
            )
            then 'Ukrainian Championships'::text
        when
            series_slug in (
                'men-cup',
                'women-cup',
                'team-men-cup',
                'team-women-cup'
            )
            then 'Ukrainian Cup'::text
        when series_slug = 'supercup'
            then 'Ukrainian Super Cup'::text
        when series_slug = 'qualification-matches'
            then 'Ukrainian Super League Qualifiers'::text
        else coalesce(series_name, tournament_slug)
    end as event_tier_name,
    start_date,
    end_date,
    city,
    venue_name,
    received_count,
    fetched_at
from with_season
