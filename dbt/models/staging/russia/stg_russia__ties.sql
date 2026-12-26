{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged Russian team ties combining:
--   1. PLNT Premier & Super League team ties ('plnt:<tie_id>'), including
--      whole-team single and double walkovers (games = [], count_wins = 'wo')
--   2. FNTR stage=final M/F team knockout ties ('fntr-ko-tie:<serie_id>')
--   3. FNTR stage=group M/F team group ties ('fntr-grp-tie:<c>:<d>:<serie_id>')
-- Feeds intermediate.int_team_match_results for team win/loss attribution.
with plnt_date_entries as (
    select
        r.season_id,
        r.league_id,
        r.sex_id,
        pt.season_name,
        pt.season_start_year,
        pt.season_end_year,
        pt.league_name,
        pt.sex_name,
        {{ normalize_cyrillic_match_key('d.key') }} as date_key_norm,
        d.val as ties_json,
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
    where
        pt.is_active
        and jsonb_typeof(d.val) = 'array'
),

plnt_dates_parsed as (
    select
        de.*,
        case
            when split_part(de.date_key_norm, ' ', 1) ~ '^[0-9]{1,2}$'
                then split_part(de.date_key_norm, ' ', 1)::integer
        end as day_num,
        case split_part(de.date_key_norm, ' ', 2)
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
    from plnt_date_entries as de
),

plnt_ties_unpacked as (
    select
        'plnt:' || btrim(t.value ->> 'id') as tie_id,
        case dp.league_id
            when 1 then 'plnt-premier-' || dp.season_name
            when 2 then 'plnt-super-' || dp.season_name
            else 'plnt-league-' || dp.league_id::text || '-' || dp.season_name
        end as source_event_id,
        'plnt'::text as upstream_source,
        dp.season_name as season,
        dp.season_start_year::smallint as event_year,
        dp.season_id as plnt_season_id,
        dp.league_id as plnt_league_id,
        dp.sex_id as plnt_sex_id,
        null::integer as championship_id,
        null::integer as discipline_id,
        case dp.sex_id
            when 1 then 'men'::text
            when 2 then 'women'::text
        end as gender_category,
        nullif(btrim(t.value ->> 'tour'), '') as raw_tour,
        {{ normalize_cyrillic_match_key("t.value ->> 'tour'") }} as norm_tour,
        case
            when dp.month_num is null or dp.day_num is null then null::date
            when dp.day_num < 1 or dp.day_num > 31 then null::date
            when dp.month_num in (4, 6, 9, 11) and dp.day_num > 30 then null::date
            when dp.month_num = 2 and dp.day_num > 29 then null::date
            when
                dp.month_num = 2
                and dp.day_num = 29
                and not (
                    (dp.season_end_year % 4 = 0 and dp.season_end_year % 100 <> 0)
                    or dp.season_end_year % 400 = 0
                )
                then null::date
            else
                make_date(
                    case
                        when dp.month_num >= 8 then dp.season_start_year
                        else dp.season_end_year
                    end,
                    dp.month_num,
                    dp.day_num
                )
        end as match_date_local,
        {{ jsonb_safe_int("t.value -> 'team_a'", 'id', sql_type='bigint', positive_only=true) }}
            as home_team_id,
        nullif(btrim(t.value -> 'team_a' ->> 'name'), '') as home_team_name,
        {{ jsonb_safe_int("t.value -> 'team_b'", 'id', sql_type='bigint', positive_only=true) }}
            as away_team_id,
        nullif(btrim(t.value -> 'team_b' ->> 'name'), '') as away_team_name,
        nullif(btrim(t.value ->> 'count_wins_a'), '') as cw_a_raw,
        nullif(btrim(t.value ->> 'count_wins_b'), '') as cw_b_raw,
        {{ normalize_cyrillic_match_key("t.value ->> 'count_wins_a'") }} as cw_a_norm,
        {{ normalize_cyrillic_match_key("t.value ->> 'count_wins_b'") }} as cw_b_norm,
        {{ jsonb_safe_int('t.value', 'count_wins_a', sql_type='smallint') }} as home_score,
        {{ jsonb_safe_int('t.value', 'count_wins_b', sql_type='smallint') }} as away_score,
        case
            when jsonb_typeof(t.value -> 'games') = 'array'
                then jsonb_array_length(t.value -> 'games')
            else 0
        end as games_len,
        dp.fetched_at
    from plnt_dates_parsed as dp
    cross join
        lateral jsonb_array_elements(dp.ties_json) as t (value)
    where
        jsonb_typeof(t.value) = 'object'
        and btrim(coalesce(t.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
),

plnt_ties_ranked as (
    select
        u.*,
        row_number() over (
            partition by u.tie_id
            order by u.fetched_at desc
        ) as rn
    from plnt_ties_unpacked as u
),

plnt_ties_deduped as (
    select *
    from plnt_ties_ranked
    where rn = 1
),

plnt_ties_classified as (
    select
        p.*,
        case
            when p.norm_tour ~ '^[0-9]{1,2}\s+тур$'
                then (regexp_match(p.norm_tour, '^([0-9]{1,2})\s+тур$'))[1]::smallint
        end as tour_num,
        (
            p.norm_tour ~ '^[0-9]{1,2}\s+тур$'
            or p.norm_tour in ('плей-офф', 'плейофф', 'кпс')
        ) as is_recognized_tour,
        (
            coalesce(p.cw_a_norm, '') in ('wo', 'в', 'п')
            or coalesce(p.cw_b_norm, '') in ('wo', 'в', 'п')
        ) as is_wo_tie
    from plnt_ties_deduped as p
),

plnt_final as (
    select
        tie_id,
        source_event_id,
        upstream_source,
        season,
        event_year,
        plnt_season_id,
        plnt_league_id,
        plnt_sex_id,
        championship_id,
        discipline_id,
        gender_category,
        case
            when norm_tour in ('плей-офф', 'плейофф') then 'PLAYOFF'::text
            when norm_tour = 'кпс' then 'QUAL'::text
            else 'LEAGUE'::text
        end as round_code,
        raw_tour as round_label,
        case
            when norm_tour in ('плей-офф', 'плейофф') then 'knockout'::text
            when norm_tour = 'кпс' then 'qualifying'::text
            else 'league'::text
        end as round_stage,
        case
            when norm_tour in ('плей-офф', 'плейофф') then 55::smallint
            when norm_tour = 'кпс' then 60::smallint
            else least(10 + coalesce(tour_num, 0), 29)::smallint
        end as round_order,
        is_recognized_tour,
        match_date_local,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,
        coalesce(cw_a_raw, '') || '-' || coalesce(cw_b_raw, '') as tie_score_raw,
        home_score,
        away_score,
        case
            when is_wo_tie and games_len = 0 then 'Walkover'::text
            when
                (home_score is not null and home_score > 0)
                or (away_score is not null and away_score > 0)
                or games_len > 0
                then 'Finished'::text
            else 'Scheduled'::text
        end as tie_state,
        case
            when is_wo_tie and games_len = 0
                then
                    case
                        when
                            coalesce(cw_a_norm, '') in ('wo', 'п')
                            and coalesce(cw_b_norm, '') in ('wo', 'п')
                            then null::text
                        when
                            coalesce(cw_a_norm, '') = 'в'
                            or (
                                home_score is not null
                                and coalesce(cw_b_norm, '') in ('wo', 'п')
                            )
                            then 'Home'::text
                        when
                            coalesce(cw_b_norm, '') = 'в'
                            or (
                                away_score is not null
                                and coalesce(cw_a_norm, '') in ('wo', 'п')
                            )
                            then 'Away'::text
                    end
            when home_score is not null and away_score is not null
                then
                    case
                        when home_score > away_score then 'Home'::text
                        when away_score > home_score then 'Away'::text
                        when home_score > 0 then 'Draw'::text
                    end
        end as winner_side,
        fetched_at
    from plnt_ties_classified
),

-- Branch 2: FNTR stage=final M/F team knockout ties
fntr_team_names as (
    select distinct on (p.championship_id, p.discipline_id, team_id)
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        nullif(btrim(tm.value ->> 'name'), '') as team_name
    from {{ source('russia', 'fntr_participants_raw') }} as p
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            p.championship_id = dt.championship_id
            and p.discipline_id = dt.discipline_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.payload) = 'array' then p.payload
                else '[]'::jsonb
            end
        ) as tm (value)
    where
        dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(tm.value) = 'object'
        and {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
    order by
        p.championship_id asc,
        p.discipline_id asc,
        team_id asc,
        (nullif(btrim(tm.value ->> 'name'), '') is not null) desc
),

fntr_ko_team_meta as (
    select
        'fntr-ko-tie:' || serie_id::text as tie_id,
        min(round_code) as round_code,
        min(round_label) as round_label,
        min(round_stage) as round_stage,
        min(round_order) as round_order,
        min(match_date_local) as match_date_local,
        max(team_a_name) as team_a_name,
        max(team_b_name) as team_b_name,
        max(fetched_at) as gp_fetched_at
    from {{ ref('stg_russia__fntr_final_games') }}
    where
        is_team_rubber
        and serie_id is not null
    group by serie_id
),

fntr_ko_ties_raw as (
    select
        'fntr-ko-tie:' || btrim(s.value ->> 'id') as tie_id,
        ev.source_event_id,
        'fntr'::text as upstream_source,
        ev.season,
        ev.event_year,
        null::integer as plnt_season_id,
        null::integer as plnt_league_id,
        null::integer as plnt_sex_id,
        sr.championship_id,
        sr.discipline_id,
        case dt.discipline_kind
            when 'mens_team' then 'men'::text
            when 'womens_team' then 'women'::text
        end as gender_category,
        {{ jsonb_safe_int('s.value', 'team_a_id', sql_type='bigint', positive_only=true) }}
            as home_team_id,
        {{ jsonb_safe_int('s.value', 'team_b_id', sql_type='bigint', positive_only=true) }}
            as away_team_id,
        nullif(btrim(s.value ->> 'score_a'), '') as score_a_raw,
        nullif(btrim(s.value ->> 'score_b'), '') as score_b_raw,
        {{ normalize_cyrillic_match_key("s.value ->> 'score_a'") }} as score_a_norm,
        {{ normalize_cyrillic_match_key("s.value ->> 'score_b'") }} as score_b_norm,
        {{ jsonb_safe_int('s.value', 'score_a', sql_type='smallint') }} as home_score,
        {{ jsonb_safe_int('s.value', 'score_b', sql_type='smallint') }} as away_score,
        ev.end_date as event_end_date,
        sr.fetched_at as sched_fetched_at
    from {{ source('russia', 'fntr_schedules_raw') }} as sr
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            sr.championship_id = dt.championship_id
            and sr.discipline_id = dt.discipline_id
    inner join {{ ref('stg_russia__events') }} as ev
        on sr.championship_id = ev.championship_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.payload) = 'array' then sr.payload
                else '[]'::jsonb
            end
        ) as st (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(st.value) = 'object'
                    and jsonb_typeof(st.value -> 'table') = 'object'
                    and jsonb_typeof(st.value -> 'table' -> 'sections') = 'array'
                    then st.value -> 'table' -> 'sections'
                else '[]'::jsonb
            end
        ) as sec (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(sec.value) = 'object'
                    and jsonb_typeof(sec.value -> 'rounds') = 'array'
                    then sec.value -> 'rounds'
                else '[]'::jsonb
            end
        ) as rnd (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(rnd.value) = 'object'
                    and jsonb_typeof(rnd.value -> 'series') = 'array'
                    then rnd.value -> 'series'
                else '[]'::jsonb
            end
        ) as s (value)
    where
        sr.stage_type = 'final'
        and dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(s.value) = 'object'
        and not {{ jsonb_safe_bool('s.value', 'tour_skipped', 'false') }}
        and btrim(coalesce(s.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            {{ jsonb_safe_int('s.value', 'score_a', sql_type='smallint') }} > 0
            or {{ jsonb_safe_int('s.value', 'score_b', sql_type='smallint') }} > 0
            or coalesce(
                {{ normalize_cyrillic_match_key("s.value ->> 'score_a'") }},
                ''
            ) in ('в', 'п', 'wo', 'н/я', 'т.п.')
            or coalesce(
                {{ normalize_cyrillic_match_key("s.value ->> 'score_b'") }},
                ''
            ) in ('в', 'п', 'wo', 'н/я', 'т.п.')
        )
),

fntr_ko_ties_ranked as (
    select
        k.*,
        row_number() over (
            partition by k.tie_id
            order by k.sched_fetched_at desc
        ) as rn
    from fntr_ko_ties_raw as k
),

fntr_ko_ties_deduped as (
    select *
    from fntr_ko_ties_ranked
    where rn = 1
),

fntr_ko_final as (
    select
        k.tie_id,
        k.source_event_id,
        k.upstream_source,
        k.season,
        k.event_year,
        k.plnt_season_id,
        k.plnt_league_id,
        k.plnt_sex_id,
        k.championship_id,
        k.discipline_id,
        k.gender_category,
        coalesce(m.round_code, 'PLAYOFF'::text) as round_code,
        coalesce(m.round_label, 'Playoff'::text) as round_label,
        coalesce(m.round_stage, 'knockout'::text) as round_stage,
        coalesce(m.round_order, 75::smallint) as round_order,
        true as is_recognized_tour,
        coalesce(m.match_date_local, k.event_end_date) as match_date_local,
        k.home_team_id,
        coalesce(m.team_a_name, tn_a.team_name) as home_team_name,
        k.away_team_id,
        coalesce(m.team_b_name, tn_b.team_name) as away_team_name,
        coalesce(k.score_a_raw, '') || '-' || coalesce(k.score_b_raw, '') as tie_score_raw,
        k.home_score,
        k.away_score,
        case
            when
                coalesce(k.score_a_norm, '') in ('в', 'п', 'wo', 'н/я', 'т.п.')
                or coalesce(k.score_b_norm, '') in ('в', 'п', 'wo', 'н/я', 'т.п.')
                then 'Walkover'::text
            else 'Finished'::text
        end as tie_state,
        case
            when
                coalesce(k.score_a_norm, '') in ('в', 'п', 'wo', 'н/я', 'т.п.')
                or coalesce(k.score_b_norm, '') in ('в', 'п', 'wo', 'н/я', 'т.п.')
                then
                    case
                        when
                            coalesce(k.score_a_norm, '') in ('п', 'wo', 'н/я', 'т.п.')
                            and coalesce(k.score_b_norm, '') in ('п', 'wo', 'н/я', 'т.п.')
                            then null::text
                        when
                            coalesce(k.score_a_norm, '') = 'в'
                            and coalesce(k.score_b_norm, '') <> 'в'
                            then 'Home'::text
                        when
                            coalesce(k.score_b_norm, '') = 'в'
                            and coalesce(k.score_a_norm, '') <> 'в'
                            then 'Away'::text
                        when
                            k.home_score is not null
                            and coalesce(k.score_b_norm, '') in ('п', 'wo', 'н/я', 'т.п.')
                            then 'Home'::text
                        when
                            k.away_score is not null
                            and coalesce(k.score_a_norm, '') in ('п', 'wo', 'н/я', 'т.п.')
                            then 'Away'::text
                    end
            when k.home_score > k.away_score then 'Home'::text
            when k.away_score > k.home_score then 'Away'::text
            when k.home_score is not null and k.home_score = k.away_score then 'Draw'::text
        end as winner_side,
        greatest(k.sched_fetched_at, coalesce(m.gp_fetched_at, k.sched_fetched_at))
            as fetched_at
    from fntr_ko_ties_deduped as k
    left join fntr_ko_team_meta as m
        on k.tie_id = m.tie_id
    left join fntr_team_names as tn_a
        on
            k.championship_id = tn_a.championship_id
            and k.discipline_id = tn_a.discipline_id
            and k.home_team_id = tn_a.team_id
    left join fntr_team_names as tn_b
        on
            k.championship_id = tn_b.championship_id
            and k.discipline_id = tn_b.discipline_id
            and k.away_team_id = tn_b.team_id
),

-- Branch 3: FNTR stage=group M/F team group ties
fntr_grp_final as (
    select
        tie_id,
        source_event_id,
        'fntr'::text as upstream_source,
        season,
        event_year,
        null::integer as plnt_season_id,
        null::integer as plnt_league_id,
        null::integer as plnt_sex_id,
        championship_id,
        discipline_id,
        gender_category,
        'GROUP'::text as round_code,
        case
            when group_order is not null then 'Group ' || group_order::text
            else 'Group Stage'::text
        end as round_label,
        'group'::text as round_stage,
        20::smallint as round_order,
        true as is_recognized_tour,
        match_date_local,
        team_a_id as home_team_id,
        home_team_name,
        team_b_id as away_team_id,
        away_team_name,
        coalesce(home_score::text, '') || '-' || coalesce(away_score::text, '')
            as tie_score_raw,
        home_score,
        away_score,
        'Finished'::text as tie_state,
        case
            when home_score > away_score then 'Home'::text
            when away_score > home_score then 'Away'::text
            when home_score is not null and home_score = away_score then 'Draw'::text
        end as winner_side,
        fetched_at
    from {{ ref('stg_russia__fntr_group_team_ties') }}
)

select * from plnt_final
union all
select * from fntr_ko_final
union all
select * from fntr_grp_final
