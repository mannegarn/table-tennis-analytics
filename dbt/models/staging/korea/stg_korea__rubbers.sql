{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Unified staged Korean senior singles matches across:
--   1. KSOC senior domestic tournaments (result.sports.or.kr/TT): standard
--      11-point win-by-2 (max=11, adv=2, sd=NULL, decider='standard'), Bo5
--      default with majority-mode round derivation.
--   2. KTTP Pro League (www.kttp.kr): Bo5 with Games 1-4 standard 11-point
--      win-by-2 and Game 5 first-to-6 win-by-2 ('first_to_6_deuce').
--
-- Key invariants:
--   - Chronology & UTC+9 guard: main/prelim/QUAL/GROUP/L matches anchor to
--     stage start date at 09:30/10:00/11:00 KST (00:30/01:00/02:00 UTC) and
--     finals/knockout/T matches anchor to stage end date at 14:00 KST
--     (05:00 UTC), guaranteeing (start_date_utc AT TIME ZONE 'UTC')::date =
--     match_date_local AND monotonic prelim -> knockout ordering in glicko2.py.
--   - No finished match in the future: while an event is still being played, an
--     estimated date is capped so the match does not start after fetched_at
--     (never before the event start). See the capped CTE.
--   - KSOC Nationals 본선 (is_finals_split = true) maps 예선 1..16 to 'R32'
--     (Top-32 first round, never 'QUAL').
--   - KTTP game_state = 'Finished' is inferred strictly from scores (>= 3 sets
--     won or explicit WO marker), never status_ko == '경기종료'.
--   - KTTP card players resolve against historical+current kttp_team_rosters_raw
--     on (gender, name_ko, normalized_team) stripping trailing '탁구단' and
--     spaces -> 'kttp:<wr_id>' ONLY when unique, else 'kttp_card:...' (no '|').
with ksoc_active_divs as (
    select
        to_cd,
        detail_class_cd,
        min(gender) as gender
    from {{ source('korea', 'ksoc_division_targets') }}
    where
        is_active
        and detail_class_cd in ('09A11', '09B11', '09311', '09611')
    group by
        to_cd,
        detail_class_cd
),

ksoc_div_brackets as (
    select
        to_cd,
        bool_or(detail_class_cd in ('09A11', '09B11')) as has_ab_div,
        bool_or(detail_class_cd in ('09311', '09611')) as has_36_div
    from ksoc_active_divs
    group by to_cd
),

ksoc_matches_unpacked as materialized (
    select
        'ksoc:'
        || m.to_cd
        || ':'
        || m.detail_class_cd
        || ':'
        || m.gubun
        || ':'
        || replace(m.match_slot_key, '|', '-') as rubber_id,
        m.to_cd,
        m.detail_class_cd,
        m.gubun,
        m.match_slot_key,
        m.received_count,
        et.competition_family,
        et.edition_number,
        et.is_finals_split,
        case
            when et.competition_family = 'nationals' and et.edition_number is not null
                then 'ksoc:nationals-' || et.edition_number::text
            when
                (et.to_cd = '202106487' or (db.has_ab_div and db.has_36_div))
                and m.detail_class_cd in ('09A11', '09B11')
                then 'ksoc:' || m.to_cd || '-enterprise'
            when
                (et.to_cd = '202106487' or (db.has_ab_div and db.has_36_div))
                and m.detail_class_cd in ('09311', '09611')
                then 'ksoc:' || m.to_cd || '-national'
            else 'ksoc:' || m.to_cd
        end as source_event_id,
        coalesce(
            dt.gender,
            case m.detail_class_cd
                when '09A11' then 'M'::text
                when '09311' then 'M'::text
                when '09B11' then 'F'::text
                when '09611' then 'F'::text
            end
        ) as gender,
        nullif(btrim(m.payload ->> 'round_label_ko'), '') as round_label_ko,
        nullif(btrim(replace(coalesce(m.payload ->> 'p1_id_no', ''), '|', '')), '')
            as p1_id_no,
        nullif(btrim(replace(coalesce(m.payload ->> 'p2_id_no', ''), '|', '')), '')
            as p2_id_no,
        nullif(
            btrim(
                replace(
                    replace(coalesce(m.payload ->> 'p1_name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p1_name_ko,
        nullif(
            btrim(
                replace(
                    replace(coalesce(m.payload ->> 'p2_name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p2_name_ko,
        nullif(btrim(m.payload ->> 'p1_result_tag'), '') as p1_result_tag,
        nullif(btrim(m.payload ->> 'p2_result_tag'), '') as p2_result_tag,
        {{ jsonb_safe_int('m.payload', 'p1_sets_raw', sql_type='smallint') }}
            as p1_sets_raw,
        {{ jsonb_safe_int('m.payload', 'p2_sets_raw', sql_type='smallint') }}
            as p2_sets_raw,
        nullif(btrim(m.payload ->> 'reason_code_ko'), '') as reason_code_ko,
        {{ jsonb_safe_iso_date('m.payload', 'match_date_raw') }} as match_date_raw,
        case
            when jsonb_typeof(m.payload -> 'sets') = 'array'
                then m.payload -> 'sets'
            else '[]'::jsonb
        end as sets_json,
        m.fetched_at
    from {{ source('korea', 'ksoc_matches_raw') }} as m
    inner join {{ source('korea', 'ksoc_event_targets') }} as et
        on m.to_cd = et.to_cd
    inner join ksoc_active_divs as dt
        on
            m.to_cd = dt.to_cd
            and m.detail_class_cd = dt.detail_class_cd
    inner join ksoc_div_brackets as db
        on m.to_cd = db.to_cd
    where
        et.is_active
        and et.competition_family <> 'excluded'
),

ksoc_sets_raw as (
    select
        m.rubber_id,
        coalesce(
            {{ jsonb_safe_int('s.value', 'game_number', sql_type='smallint', positive_only=true) }},
            s.ord::smallint
        ) as game_ord,
        s.ord::smallint as raw_ord,
        {{ jsonb_safe_int('s.value', 'p1_points', sql_type='smallint') }} as p1_pts,
        {{ jsonb_safe_int('s.value', 'p2_points', sql_type='smallint') }} as p2_pts
    from ksoc_matches_unpacked as m
    cross join
        lateral jsonb_array_elements(m.sets_json)
        with ordinality as s (value, ord)
    where jsonb_typeof(s.value) = 'object'
),

ksoc_set_agg as (
    select
        rubber_id,
        count(*) filter (where p1_pts is not null and p2_pts is not null)::smallint
            as games_count,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p1_pts > p2_pts
        )::smallint as derived_home_games_won,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p2_pts > p1_pts
        )::smallint as derived_away_games_won,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p1_pts = p2_pts
        )::smallint as tied_games_count,
        bool_or(p1_pts is null or p2_pts is null) as has_malformed_game_score,
        string_agg(
            p1_pts::text || '-' || p2_pts::text,
            ','
            order by game_ord asc, raw_ord asc
        ) filter (where p1_pts is not null and p2_pts is not null)
            as results_game_scores
    from ksoc_sets_raw
    group by rubber_id
),

ksoc_classified as (
    select
        m.*,
        ev.season,
        ev.event_year,
        ev.start_date as event_start_date,
        ev.end_date as event_end_date,
        ev.has_finals_split,
        coalesce(sa.games_count, 0::smallint) as raw_games_count,
        sa.derived_home_games_won as raw_derived_home_games_won,
        sa.derived_away_games_won as raw_derived_away_games_won,
        coalesce(sa.tied_games_count, 0::smallint) as raw_tied_games_count,
        coalesce(sa.has_malformed_game_score, false) as raw_has_malformed_game_score,
        sa.results_game_scores as raw_results_game_scores,
        (
            coalesce(m.reason_code_ko, '') ~ '(기권|불참|몰수|부전|부상|실격|반칙)'
            or coalesce(m.p1_result_tag, '') ~ '(기권|불참|몰수|부전|부상|실격|반칙)'
            or coalesce(m.p2_result_tag, '') ~ '(기권|불참|몰수|부전|부상|실격|반칙)'
            or (
                coalesce(sa.games_count, 0) = 0
                and coalesce(m.p1_sets_raw, 0) = 0
                and coalesce(m.p2_sets_raw, 0) = 0
                and (
                    (
                        coalesce(m.p1_result_tag, '') like '%승'
                        and coalesce(m.p2_result_tag, '') like '%패'
                    )
                    or (
                        coalesce(m.p1_result_tag, '') like '%패'
                        and coalesce(m.p2_result_tag, '') like '%승'
                    )
                )
            )
        ) as is_default_upstream,
        case
            when
                coalesce(m.reason_code_ko, '') ~ '부상'
                or coalesce(m.p1_result_tag, '') ~ '부상'
                or coalesce(m.p2_result_tag, '') ~ '부상'
                then 'INJ'::text
            when
                coalesce(m.reason_code_ko, '') ~ '(실격|반칙)'
                or coalesce(m.p1_result_tag, '') ~ '(실격|반칙)'
                or coalesce(m.p2_result_tag, '') ~ '(실격|반칙)'
                then 'DSQ'::text
            when
                (
                    coalesce(m.reason_code_ko, '') ~ '(기권|불참|몰수|부전)'
                    or coalesce(m.p1_result_tag, '') ~ '(기권|불참|몰수|부전)'
                    or coalesce(m.p2_result_tag, '') ~ '(기권|불참|몰수|부전)'
                )
                and coalesce(sa.games_count, 0) > 0
                then 'RET'::text
            when
                coalesce(m.reason_code_ko, '') ~ '(기권|불참|몰수|부전)'
                or coalesce(m.p1_result_tag, '') ~ '(기권|불참|몰수|부전)'
                or coalesce(m.p2_result_tag, '') ~ '(기권|불참|몰수|부전)'
                or (
                    coalesce(sa.games_count, 0) = 0
                    and coalesce(m.p1_sets_raw, 0) = 0
                    and coalesce(m.p2_sets_raw, 0) = 0
                    and (
                        (
                            coalesce(m.p1_result_tag, '') like '%승'
                            and coalesce(m.p2_result_tag, '') like '%패'
                        )
                        or (
                            coalesce(m.p1_result_tag, '') like '%패'
                            and coalesce(m.p2_result_tag, '') like '%승'
                        )
                    )
                )
                then 'WO'::text
            else 'PLAYED'::text
        end as result_code_upstream,
        case
            when
                m.gubun = 'L'
                or coalesce(m.round_label_ko, '') ~ '([0-9A-Za-z]\s*조|조별|리그|풀리그)'
                then 'GROUP'::text
            when coalesce(m.round_label_ko, '') ~ '(^|[^0-9])3[^0-9]*4위|동메달'
                then 'BRONZE'::text
            when coalesce(m.round_label_ko, '') ~ '(순위|5[^0-9]*8위|5[^0-9]*6위|7[^0-9]*8위|패자)'
                then 'PLACEMENT'::text
            when coalesce(m.round_label_ko, '') ~ '(^|[^0-9])128강' then 'R128'::text
            when coalesce(m.round_label_ko, '') ~ '(^|[^0-9])64강' then 'R64'::text
            when coalesce(m.round_label_ko, '') ~ '(^|[^0-9])32강' then 'R32'::text
            when coalesce(m.round_label_ko, '') ~ '(^|[^0-9])16강' then 'R16'::text
            when coalesce(m.round_label_ko, '') ~ '(준준결승|(^|[^0-9])8강)'
                then 'QF'::text
            when coalesce(m.round_label_ko, '') ~ '(준결승|(^|[^0-9])4강)'
                then 'SF'::text
            when
                m.is_finals_split
                and m.gubun = 'T'
                and coalesce(m.round_label_ko, '') ~ '예선'
                then 'R32'::text
            when coalesce(m.round_label_ko, '') ~ '예선' then 'QUAL'::text
            when coalesce(m.round_label_ko, '') ~ '결승' then 'F'::text
            when m.is_finals_split and m.gubun = 'T' then 'R32'::text
            else 'QUAL'::text
        end as round_code
    from ksoc_matches_unpacked as m
    inner join {{ ref('stg_korea__events') }} as ev
        on m.source_event_id = ev.source_event_id
    left join ksoc_set_agg as sa
        on m.rubber_id = sa.rubber_id
),

ksoc_timed as (
    select
        k.*,
        case k.round_code
            when 'QUAL' then 'qualifying'::text
            when 'GROUP' then 'group'::text
            when 'PLACEMENT' then 'placement'::text
            else 'knockout'::text
        end as round_stage,
        case k.round_code
            when 'QUAL' then 10::smallint
            when 'GROUP' then 20::smallint
            when 'R128' then 30::smallint
            when 'R64' then 40::smallint
            when 'R32' then 50::smallint
            when 'R16' then 60::smallint
            when 'QF' then 70::smallint
            when 'SF' then 80::smallint
            when 'BRONZE' then 85::smallint
            when 'F' then 90::smallint
            when 'PLACEMENT' then 110::smallint
            else 55::smallint
        end as round_order,
        case
            when k.has_finals_split and not k.is_finals_split then k.event_start_date
            when k.has_finals_split and k.is_finals_split then k.event_end_date
            when
                k.match_date_raw is not null
                and k.match_date_raw between k.event_start_date - interval '1 day'
                and k.event_end_date + interval '1 day'
                then k.match_date_raw
            when k.gubun = 'L' or k.round_code in ('QUAL', 'GROUP')
                then k.event_start_date
            else k.event_end_date
        end as planned_match_date,
        -- False only where the CASE above picks the portal's own exact date.
        (
            k.has_finals_split
            or k.match_date_raw is null
            or k.match_date_raw not between k.event_start_date - interval '1 day'
            and k.event_end_date + interval '1 day'
        ) as is_estimated_date,
        case
            when k.has_finals_split and not k.is_finals_split
                then
                    case
                        when k.gubun = 'L' or k.round_code in ('QUAL', 'GROUP')
                            then interval '9 hours 30 minutes'
                        else interval '11 hours'
                    end
            when k.has_finals_split and k.is_finals_split then interval '14 hours'
            when k.gubun = 'L' or k.round_code in ('QUAL', 'GROUP')
                then interval '10 hours'
            when k.round_code = 'PLACEMENT' then interval '15 hours'
            else interval '14 hours'
        end as local_time_offset,
        case
            when
                k.received_count > 0
                and (
                    k.is_default_upstream
                    or k.raw_games_count > 0
                    or (k.p1_sets_raw is not null and k.p2_sets_raw is not null)
                )
                then 'Finished'::text
            else 'Scheduled'::text
        end as game_state,
        case
            when
                coalesce(k.p1_result_tag, '') like '%승'
                and coalesce(k.p2_result_tag, '') not like '%승'
                then 1::smallint
            when
                coalesce(k.p2_result_tag, '') like '%승'
                and coalesce(k.p1_result_tag, '') not like '%승'
                then 2::smallint
            when
                coalesce(k.p1_result_tag, '') like '%패'
                and coalesce(k.p2_result_tag, '') not like '%패'
                then 2::smallint
            when
                coalesce(k.p2_result_tag, '') like '%패'
                and coalesce(k.p1_result_tag, '') not like '%패'
                then 1::smallint
            when
                not k.is_default_upstream
                and k.p1_sets_raw is not null
                and k.p2_sets_raw is not null
                and k.p1_sets_raw > k.p2_sets_raw
                then 1::smallint
            when
                not k.is_default_upstream
                and k.p1_sets_raw is not null
                and k.p2_sets_raw is not null
                and k.p2_sets_raw > k.p1_sets_raw
                then 2::smallint
            when
                not k.is_default_upstream
                and coalesce(k.raw_derived_home_games_won, 0)
                > coalesce(k.raw_derived_away_games_won, 0)
                then 1::smallint
            when
                not k.is_default_upstream
                and coalesce(k.raw_derived_away_games_won, 0)
                > coalesce(k.raw_derived_home_games_won, 0)
                then 2::smallint
        end as winner_side
    from ksoc_classified as k
),

ksoc_branch as (
    select
        k.rubber_id,
        k.rubber_id as tie_id,
        null::text as parent_tie_id,
        1::smallint as rubber_number,
        false as is_team_rubber,
        k.source_event_id,
        'ksoc'::text as upstream_source,
        k.competition_family,
        k.season,
        k.event_year,
        case when k.is_finals_split then 'finals'::text else 'main'::text end
            as stage_bucket,
        'singles'::text as discipline,
        k.gender,
        case k.gender
            when 'M' then 'men'::text
            when 'F' then 'women'::text
        end as gender_category,
        k.game_state,
        false as is_live,
        k.round_code,
        coalesce(k.round_label_ko, k.round_code) as round_label,
        k.round_stage,
        k.round_order,
        null::text as table_name,
        null::text as home_team_name,
        null::text as away_team_name,
        case when k.p1_id_no is not null then 'ksoc:' || k.p1_id_no end
            as home_player_1_id,
        k.p1_name_ko as home_player_1_name_ko,
        case when k.p2_id_no is not null then 'ksoc:' || k.p2_id_no end
            as away_player_1_id,
        k.p2_name_ko as away_player_1_name_ko,
        case
            when k.is_default_upstream then k.result_code_upstream
            when k.p1_sets_raw is not null and k.p2_sets_raw is not null
                then k.p1_sets_raw::text || '-' || k.p2_sets_raw::text
            when
                k.raw_derived_home_games_won is not null
                and k.raw_derived_away_games_won is not null
                then
                    k.raw_derived_home_games_won::text
                    || '-'
                    || k.raw_derived_away_games_won::text
        end as overall_score_raw,
        k.is_default_upstream,
        k.result_code_upstream,
        case
            when k.is_default_upstream and k.winner_side = 1 then 2::smallint
            when k.is_default_upstream and k.winner_side = 2 then 1::smallint
        end as upstream_defaulting_side,
        case
            when not k.is_default_upstream
                then coalesce(k.p1_sets_raw, k.raw_derived_home_games_won)
        end as home_games_won,
        case
            when not k.is_default_upstream
                then coalesce(k.p2_sets_raw, k.raw_derived_away_games_won)
        end as away_games_won,
        case
            when k.is_default_upstream then 0::smallint
            else k.raw_games_count
        end as games_count,
        case when not k.is_default_upstream then k.raw_derived_home_games_won end
            as derived_home_games_won,
        case when not k.is_default_upstream then k.raw_derived_away_games_won end
            as derived_away_games_won,
        case
            when k.is_default_upstream then 0::smallint
            else k.raw_tied_games_count
        end as tied_games_count,
        case
            when k.is_default_upstream then false
            else k.raw_has_malformed_game_score
        end as has_malformed_game_score,
        case when not k.is_default_upstream then k.raw_results_game_scores end
            as results_game_scores,
        case when k.game_state = 'Finished' then k.winner_side end as winner_side,
        k.event_start_date,
        k.planned_match_date,
        k.is_estimated_date,
        k.local_time_offset,
        k.fetched_at
    from ksoc_timed as k
),

-- Branch 2: KTTP Pro League (www.kttp.kr)
-- Single source of truth for competition_key -> source_event_id comes directly
-- from stg_korea__events.kttp_competition_keys (zero duplicated mappings).
kttp_event_lookup as (
    select
        source_event_id,
        competition_family,
        season,
        event_year,
        start_date as event_start_date,
        prelim_start_date,
        main_start_date,
        main_end_date,
        unnest(kttp_competition_keys) as competition_key
    from {{ ref('stg_korea__events') }}
    where
        upstream_source = 'kttp'
        and kttp_competition_keys is not null
),

kttp_roster_unpacked as materialized (
    select
        tr.snapshot_year,
        coalesce(nullif(btrim(pl.value ->> 'gender'), ''), tr.gender) as gender,
        {{ jsonb_safe_int('pl.value', 'wr_id', sql_type='integer', positive_only=true) }}
            as wr_id,
        nullif(
            btrim(
                replace(
                    replace(coalesce(pl.value ->> 'name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as name_ko,
        regexp_replace(
            regexp_replace(
                replace(
                    replace(
                        coalesce(
                            nullif(btrim(pl.value ->> 'team_name_ko'), ''),
                            tr.team_name_ko,
                            ''
                        ),
                        '|',
                        ''
                    ),
                    chr(160),
                    ' '
                ),
                '(남자|여자)?탁구단\s*$',
                ''
            ),
            '\s+',
            '',
            'g'
        ) as team_norm
    from {{ source('korea', 'kttp_team_rosters_raw') }} as tr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tr.payload -> 'players') = 'array'
                    then tr.payload -> 'players'
                else '[]'::jsonb
            end
        ) as pl (value)
    where jsonb_typeof(pl.value) = 'object'
),

kttp_roster_by_year as (
    select
        snapshot_year,
        gender,
        name_ko,
        team_norm,
        min(wr_id) as wr_id,
        count(distinct wr_id) as wr_cnt
    from kttp_roster_unpacked
    where
        wr_id is not null
        and name_ko is not null
        and team_norm <> ''
    group by
        snapshot_year,
        gender,
        name_ko,
        team_norm
),

kttp_roster_all_years as (
    select
        gender,
        name_ko,
        team_norm,
        min(wr_id) as wr_id,
        count(distinct wr_id) as wr_cnt
    from kttp_roster_unpacked
    where
        wr_id is not null
        and name_ko is not null
        and team_norm <> ''
    group by
        gender,
        name_ko,
        team_norm
),

kttp_cards_unpacked as materialized (
    select
        'kttp:' || replace(btrim(c.value ->> 'card_key'), '|', '-') as rubber_id,
        ct.competition_key,
        ct.competition_type,
        ct.competition_year,
        ev.source_event_id,
        ev.competition_family,
        ev.season,
        ev.event_year,
        ev.event_start_date,
        ev.prelim_start_date,
        ev.main_start_date,
        ev.main_end_date,
        coalesce(
            nullif(btrim(c.value ->> 'gender'), ''),
            case
                when
                    coalesce(c.value ->> 'division_label_ko', '') like '%남자%'
                    and coalesce(c.value ->> 'division_label_ko', '') not like '%여자%'
                    then 'M'::text
                when
                    coalesce(c.value ->> 'division_label_ko', '') like '%여자%'
                    and coalesce(c.value ->> 'division_label_ko', '') not like '%남자%'
                    then 'F'::text
            end
        ) as gender,
        nullif(btrim(c.value ->> 'division_label_ko'), '') as division_label_ko,
        nullif(btrim(c.value ->> 'title_raw'), '') as title_raw,
        nullif(btrim(c.value ->> 'status_ko'), '') as status_ko,
        case
            when nullif(btrim(c.value ->> 'table_label'), '') ~* '^table\s*$'
                then null::text
            else nullif(btrim(c.value ->> 'table_label'), '')
        end as table_name,
        nullif(
            btrim(
                replace(
                    replace(coalesce(c.value ->> 'p1_name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p1_name_ko,
        nullif(
            btrim(
                replace(
                    replace(coalesce(c.value ->> 'p2_name_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p2_name_ko,
        nullif(
            btrim(
                replace(
                    replace(coalesce(c.value ->> 'p1_team_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p1_team_ko,
        nullif(
            btrim(
                replace(
                    replace(coalesce(c.value ->> 'p2_team_ko', ''), '|', ''),
                    chr(160),
                    ' '
                )
            ),
            ''
        ) as p2_team_ko,
        regexp_replace(
            regexp_replace(
                replace(
                    replace(coalesce(c.value ->> 'p1_team_ko', ''), '|', ''),
                    chr(160),
                    ' '
                ),
                '(남자|여자)?탁구단\s*$',
                ''
            ),
            '\s+',
            '',
            'g'
        ) as p1_team_norm,
        regexp_replace(
            regexp_replace(
                replace(
                    replace(coalesce(c.value ->> 'p2_team_ko', ''), '|', ''),
                    chr(160),
                    ' '
                ),
                '(남자|여자)?탁구단\s*$',
                ''
            ),
            '\s+',
            '',
            'g'
        ) as p2_team_norm,
        nullif(btrim(c.value ->> 'p1_sets_raw'), '') as p1_sets_text,
        nullif(btrim(c.value ->> 'p2_sets_raw'), '') as p2_sets_text,
        {{ jsonb_safe_int('c.value', 'p1_sets_raw', sql_type='smallint') }}
            as p1_sets_raw,
        {{ jsonb_safe_int('c.value', 'p2_sets_raw', sql_type='smallint') }}
            as p2_sets_raw,
        {{ jsonb_safe_int('c.value', 'winner_side_raw', sql_type='smallint') }}
            as winner_side_raw,
        case
            when jsonb_typeof(c.value -> 'sets') = 'array'
                then c.value -> 'sets'
            else '[]'::jsonb
        end as sets_json,
        r.fetched_at
    from {{ source('korea', 'kttp_results_raw') }} as r
    inner join {{ source('korea', 'kttp_competition_targets') }} as ct
        on r.competition_key = ct.competition_key
    inner join kttp_event_lookup as ev
        on ct.competition_key = ev.competition_key
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload -> 'cards') = 'array'
                    then r.payload -> 'cards'
                else '[]'::jsonb
            end
        ) as c (value)
    where
        ct.is_active
        and jsonb_typeof(c.value) = 'object'
        and nullif(btrim(c.value ->> 'card_key'), '') is not null
        and not {{ jsonb_safe_bool('c.value', 'is_doubles') }}
        and coalesce(c.value ->> 'division_label_ko', '') not like '%복식%'
        and coalesce(c.value ->> 'p1_name_raw', '') not like '%/%'
        and coalesce(c.value ->> 'p2_name_raw', '') not like '%/%'
),

kttp_sets_raw as (
    select
        c.rubber_id,
        coalesce(
            {{ jsonb_safe_int('s.value', 'game_number', sql_type='smallint', positive_only=true) }},
            s.ord::smallint
        ) as game_ord,
        s.ord::smallint as raw_ord,
        {{ jsonb_safe_int('s.value', 'p1_points', sql_type='smallint') }} as p1_pts,
        {{ jsonb_safe_int('s.value', 'p2_points', sql_type='smallint') }} as p2_pts
    from kttp_cards_unpacked as c
    cross join
        lateral jsonb_array_elements(c.sets_json)
        with ordinality as s (value, ord)
    where jsonb_typeof(s.value) = 'object'
),

kttp_set_agg as (
    select
        rubber_id,
        count(*) filter (where p1_pts is not null and p2_pts is not null)::smallint
            as games_count,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p1_pts > p2_pts
        )::smallint as derived_home_games_won,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p2_pts > p1_pts
        )::smallint as derived_away_games_won,
        count(*) filter (
            where p1_pts is not null and p2_pts is not null and p1_pts = p2_pts
        )::smallint as tied_games_count,
        bool_or(p1_pts is null or p2_pts is null) as has_malformed_game_score,
        string_agg(
            p1_pts::text || '-' || p2_pts::text,
            ','
            order by game_ord asc, raw_ord asc
        ) filter (where p1_pts is not null and p2_pts is not null)
            as results_game_scores
    from kttp_sets_raw
    group by rubber_id
),

kttp_classified as (
    select
        c.*,
        coalesce(sa.games_count, 0::smallint) as raw_games_count,
        sa.derived_home_games_won as raw_derived_home_games_won,
        sa.derived_away_games_won as raw_derived_away_games_won,
        coalesce(sa.tied_games_count, 0::smallint) as raw_tied_games_count,
        coalesce(sa.has_malformed_game_score, false) as raw_has_malformed_game_score,
        sa.results_game_scores as raw_results_game_scores,
        case
            when p1y.wr_cnt = 1 then 'kttp:' || p1y.wr_id::text
            when p1a.wr_cnt = 1 then 'kttp:' || p1a.wr_id::text
            when c.p1_name_ko is not null and c.gender is not null
                then
                    'kttp_card:'
                    || c.gender
                    || ':'
                    || c.p1_name_ko
                    || ':'
                    || coalesce(nullif(c.p1_team_norm, ''), 'unknown:' || c.source_event_id)
        end as home_player_1_id,
        case
            when p2y.wr_cnt = 1 then 'kttp:' || p2y.wr_id::text
            when p2a.wr_cnt = 1 then 'kttp:' || p2a.wr_id::text
            when c.p2_name_ko is not null and c.gender is not null
                then
                    'kttp_card:'
                    || c.gender
                    || ':'
                    || c.p2_name_ko
                    || ':'
                    || coalesce(nullif(c.p2_team_norm, ''), 'unknown:' || c.source_event_id)
        end as away_player_1_id,
        (
            coalesce(c.status_ko, '') ~ '(기권|몰수|부전|부상|실격)'
            or coalesce(c.p1_sets_text, '') ~ '(기권|몰수|부전|부상|실격)'
            or coalesce(c.p2_sets_text, '') ~ '(기권|몰수|부전|부상|실격)'
            or upper(coalesce(c.p1_sets_text, '')) ~ 'W\.?O'
            or upper(coalesce(c.p2_sets_text, '')) ~ 'W\.?O'
        ) as is_default_upstream,
        case
            when
                coalesce(c.status_ko, '') ~ '부상'
                or coalesce(c.p1_sets_text, '') ~ '부상'
                or coalesce(c.p2_sets_text, '') ~ '부상'
                then 'INJ'::text
            when
                coalesce(c.status_ko, '') ~ '실격'
                or coalesce(c.p1_sets_text, '') ~ '실격'
                or coalesce(c.p2_sets_text, '') ~ '실격'
                then 'DSQ'::text
            when
                (
                    coalesce(c.status_ko, '') ~ '(기권|몰수|부전)'
                    or coalesce(c.p1_sets_text, '') ~ '(기권|몰수|부전)'
                    or coalesce(c.p2_sets_text, '') ~ '(기권|몰수|부전)'
                )
                and coalesce(sa.games_count, 0) > 0
                then 'RET'::text
            when
                coalesce(c.status_ko, '') ~ '(기권|몰수|부전)'
                or coalesce(c.p1_sets_text, '') ~ '(기권|몰수|부전)'
                or coalesce(c.p2_sets_text, '') ~ '(기권|몰수|부전)'
                or upper(coalesce(c.p1_sets_text, '')) ~ 'W\.?O'
                or upper(coalesce(c.p2_sets_text, '')) ~ 'W\.?O'
                then 'WO'::text
            else 'PLAYED'::text
        end as result_code_upstream,
        case
            when
                c.competition_type = 'L'
                or coalesce(c.title_raw, '') ~ '([0-9A-Za-z]\s*조|조별|리그|풀리그)'
                then 'GROUP'::text
            when coalesce(c.title_raw, '') ~ '(^|[^0-9])3[^0-9]*4위|동메달'
                then 'BRONZE'::text
            when coalesce(c.title_raw, '') ~ '(순위|5[^0-9]*8위|5[^0-9]*6위|7[^0-9]*8위|패자)'
                then 'PLACEMENT'::text
            when coalesce(c.title_raw, '') ~ '(^|[^0-9])64강' then 'R64'::text
            when coalesce(c.title_raw, '') ~ '(^|[^0-9])32강' then 'R32'::text
            when coalesce(c.title_raw, '') ~ '(^|[^0-9])16강' then 'R16'::text
            when coalesce(c.title_raw, '') ~ '(준준결승|(^|[^0-9])8강)'
                then 'QF'::text
            when coalesce(c.title_raw, '') ~ '(준결승|(^|[^0-9])4강)'
                then 'SF'::text
            when coalesce(c.title_raw, '') ~ '예선' then 'QUAL'::text
            when coalesce(c.title_raw, '') ~ '결승' then 'F'::text
            else 'PLAYOFF'::text
        end as round_code
    from kttp_cards_unpacked as c
    left join kttp_set_agg as sa
        on c.rubber_id = sa.rubber_id
    left join kttp_roster_by_year as p1y
        on
            c.competition_year = p1y.snapshot_year
            and c.gender = p1y.gender
            and c.p1_name_ko = p1y.name_ko
            and c.p1_team_norm = p1y.team_norm
    left join kttp_roster_all_years as p1a
        on
            c.gender = p1a.gender
            and c.p1_name_ko = p1a.name_ko
            and c.p1_team_norm = p1a.team_norm
    left join kttp_roster_by_year as p2y
        on
            c.competition_year = p2y.snapshot_year
            and c.gender = p2y.gender
            and c.p2_name_ko = p2y.name_ko
            and c.p2_team_norm = p2y.team_norm
    left join kttp_roster_all_years as p2a
        on
            c.gender = p2a.gender
            and c.p2_name_ko = p2a.name_ko
            and c.p2_team_norm = p2a.team_norm
),

kttp_timed as (
    select
        c.*,
        case c.round_code
            when 'GROUP' then 'group'::text
            when 'QUAL' then 'qualifying'::text
            when 'PLACEMENT' then 'placement'::text
            else 'knockout'::text
        end as round_stage,
        case c.round_code
            when 'QUAL' then 10::smallint
            when 'GROUP' then 20::smallint
            when 'R64' then 40::smallint
            when 'R32' then 50::smallint
            when 'PLAYOFF' then 55::smallint
            when 'R16' then 60::smallint
            when 'QF' then 70::smallint
            when 'SF' then 80::smallint
            when 'BRONZE' then 85::smallint
            when 'F' then 90::smallint
            when 'PLACEMENT' then 110::smallint
            else 55::smallint
        end as round_order,
        case
            when c.competition_type = 'L' then c.prelim_start_date
            when c.round_code in ('QUAL', 'GROUP') then c.main_start_date
            else c.main_end_date
        end as planned_match_date,
        case
            when c.competition_type = 'L' or c.round_code in ('QUAL', 'GROUP')
                then interval '10 hours'
            when c.round_code = 'PLACEMENT' then interval '15 hours'
            else interval '14 hours'
        end as local_time_offset,
        -- Infer Finished strictly from winning sets (>= 3) or explicit WO,
        -- never from status_ko == '경기종료' (live completed cards can keep
        -- status_ko = '경기중' while unfinished 1-0 cards stay non-Finished).
        case
            when c.is_default_upstream then 'Finished'::text
            when
                c.p1_sets_raw is not null
                and c.p2_sets_raw is not null
                and greatest(c.p1_sets_raw, c.p2_sets_raw) >= 3
                then 'Finished'::text
            when
                greatest(
                    coalesce(c.raw_derived_home_games_won, 0),
                    coalesce(c.raw_derived_away_games_won, 0)
                ) >= 3
                then 'Finished'::text
            when
                c.status_ko = '경기중'
                and (
                    coalesce(c.p1_sets_raw, 0) > 0
                    or coalesce(c.p2_sets_raw, 0) > 0
                    or c.raw_games_count > 0
                )
                then 'Live'::text
            else 'Scheduled'::text
        end as game_state,
        case
            when
                not c.is_default_upstream
                and c.p1_sets_raw is not null
                and c.p2_sets_raw is not null
                and c.p1_sets_raw > c.p2_sets_raw
                then 1::smallint
            when
                not c.is_default_upstream
                and c.p1_sets_raw is not null
                and c.p2_sets_raw is not null
                and c.p2_sets_raw > c.p1_sets_raw
                then 2::smallint
            when c.winner_side_raw in (1, 2) then c.winner_side_raw
            when
                not c.is_default_upstream
                and coalesce(c.raw_derived_home_games_won, 0)
                > coalesce(c.raw_derived_away_games_won, 0)
                then 1::smallint
            when
                not c.is_default_upstream
                and coalesce(c.raw_derived_away_games_won, 0)
                > coalesce(c.raw_derived_home_games_won, 0)
                then 2::smallint
        end as winner_side
    from kttp_classified as c
),

kttp_branch as (
    select
        c.rubber_id,
        c.rubber_id as tie_id,
        null::text as parent_tie_id,
        1::smallint as rubber_number,
        false as is_team_rubber,
        c.source_event_id,
        'kttp'::text as upstream_source,
        c.competition_family,
        c.season,
        c.event_year,
        c.competition_type as stage_bucket,
        'singles'::text as discipline,
        c.gender,
        case c.gender
            when 'M' then 'men'::text
            when 'F' then 'women'::text
        end as gender_category,
        c.game_state,
        (c.game_state = 'Live') as is_live,
        c.round_code,
        case
            when c.competition_type = 'L'
                then coalesce(c.division_label_ko, 'Group Stage'::text)
            else coalesce(c.title_raw, c.round_code)
        end as round_label,
        c.round_stage,
        c.round_order,
        c.table_name,
        c.p1_team_ko as home_team_name,
        c.p2_team_ko as away_team_name,
        c.home_player_1_id,
        c.p1_name_ko as home_player_1_name_ko,
        c.away_player_1_id,
        c.p2_name_ko as away_player_1_name_ko,
        case
            when c.is_default_upstream then c.result_code_upstream
            when c.p1_sets_raw is not null and c.p2_sets_raw is not null
                then c.p1_sets_raw::text || '-' || c.p2_sets_raw::text
            when
                c.raw_derived_home_games_won is not null
                and c.raw_derived_away_games_won is not null
                then
                    c.raw_derived_home_games_won::text
                    || '-'
                    || c.raw_derived_away_games_won::text
        end as overall_score_raw,
        c.is_default_upstream,
        c.result_code_upstream,
        case
            when c.is_default_upstream and c.winner_side = 1 then 2::smallint
            when c.is_default_upstream and c.winner_side = 2 then 1::smallint
        end as upstream_defaulting_side,
        case
            when not c.is_default_upstream
                then coalesce(c.p1_sets_raw, c.raw_derived_home_games_won)
        end as home_games_won,
        case
            when not c.is_default_upstream
                then coalesce(c.p2_sets_raw, c.raw_derived_away_games_won)
        end as away_games_won,
        case
            when c.is_default_upstream then 0::smallint
            else c.raw_games_count
        end as games_count,
        case when not c.is_default_upstream then c.raw_derived_home_games_won end
            as derived_home_games_won,
        case when not c.is_default_upstream then c.raw_derived_away_games_won end
            as derived_away_games_won,
        case
            when c.is_default_upstream then 0::smallint
            else c.raw_tied_games_count
        end as tied_games_count,
        case
            when c.is_default_upstream then false
            else c.raw_has_malformed_game_score
        end as has_malformed_game_score,
        case when not c.is_default_upstream then c.raw_results_game_scores end
            as results_game_scores,
        case when c.game_state = 'Finished' then c.winner_side end as winner_side,
        c.event_start_date,
        c.planned_match_date,
        -- KTTP publishes no match dates, so every date is estimated.
        true as is_estimated_date,
        c.local_time_offset,
        c.fetched_at
    from kttp_timed as c
),

unioned as (
    select * from ksoc_branch
    union all
    select * from kttp_branch
),

-- Late rounds are planned on the event's last day. When we collect before that
-- day, a finished match would get a date in the future. Move it back to the last
-- day on which its start time is not after fetched_at (Seoul time), but never
-- before the event start. Collected after the event, the planned date stands.
-- Exact portal dates are kept: their start time is only our guess.
capped as (
    select
        u.*,
        case
            when
                u.game_state = 'Finished'
                and u.is_estimated_date
                and u.planned_match_date::timestamp + u.local_time_offset
                > u.fetched_at at time zone 'Asia/Seoul'
                then
                    greatest(
                        u.event_start_date,
                        (
                            (u.fetched_at at time zone 'Asia/Seoul')
                            - u.local_time_offset
                        )::date
                    )
            else u.planned_match_date
        end as match_date_local
    from unioned as u
),

combined as (
    select
        c.*,
        (c.match_date_local::timestamp + c.local_time_offset) as start_date_local,
        (
            (c.match_date_local::timestamp + c.local_time_offset)
            at time zone 'Asia/Seoul'
        ) as start_date_utc
    from capped as c
),

-- Majority-mode best_of per (source_event_id, upstream_source, gender_category,
-- stage_bucket, round_code); defaults cleanly to Bo5 (5) across KSOC and KTTP
-- while exposing min/max winning sets for warn_korea_mixed_round_formats.
round_formats as (
    select
        source_event_id,
        upstream_source,
        gender_category,
        stage_bucket,
        round_code,
        min(greatest(home_games_won, away_games_won)) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) in (3, 4)
        )::smallint as round_min_winning_games,
        max(greatest(home_games_won, away_games_won)) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) in (3, 4)
        )::smallint as round_max_winning_games,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 4
        )::integer as round_bo7_count,
        count(*) filter (
            where
            game_state = 'Finished'
            and not is_default_upstream
            and home_games_won is not null
            and away_games_won is not null
            and greatest(home_games_won, away_games_won) = 3
        )::integer as round_bo5_count
    from combined
    group by
        source_event_id,
        upstream_source,
        gender_category,
        stage_bucket,
        round_code
),

player_gender_counts as (
    select
        player_id,
        count(distinct gender_category) as gender_count
    from (
        select
            home_player_1_id as player_id,
            gender_category
        from combined
        where
            discipline = 'singles'
            and game_state = 'Finished'
            and home_player_1_id is not null
        union all
        select
            away_player_1_id as player_id,
            gender_category
        from combined
        where
            discipline = 'singles'
            and game_state = 'Finished'
            and away_player_1_id is not null
    ) as pg
    group by player_id
),

with_rules as (
    select
        c.*,
        rf.round_min_winning_games,
        rf.round_max_winning_games,
        case
            when c.upstream_source = 'kttp' then 5::smallint
            when coalesce(rf.round_bo7_count, 0) > coalesce(rf.round_bo5_count, 0)
                then 7::smallint
            else 5::smallint
        end as best_of,
        coalesce(c.home_player_1_id = c.away_player_1_id, false) as is_self_match,
        (
            coalesce(hpg.gender_count, 0) > 1
            or coalesce(apg.gender_count, 0) > 1
        ) as is_cross_gender
    from combined as c
    left join round_formats as rf
        on
            c.source_event_id = rf.source_event_id
            and c.upstream_source = rf.upstream_source
            and c.gender_category = rf.gender_category
            and c.stage_bucket = rf.stage_bucket
            and c.round_code = rf.round_code
    left join player_gender_counts as hpg
        on c.home_player_1_id = hpg.player_id
    left join player_gender_counts as apg
        on c.away_player_1_id = apg.player_id
),

distinct_raw_names as (
    select home_player_1_name_ko as raw_name
    from with_rules
    where home_player_1_name_ko is not null
    union
    select away_player_1_name_ko as raw_name
    from with_rules
    where away_player_1_name_ko is not null
),

romanized_names as materialized (
    select
        raw_name,
        {{ transliterate_hangul('raw_name') }} as romanized_name
    from distinct_raw_names
)

select
    w.rubber_id,
    w.tie_id,
    w.parent_tie_id,
    w.rubber_number,
    w.is_team_rubber,
    w.source_event_id,
    w.upstream_source,
    w.competition_family,
    w.season,
    w.event_year,
    w.stage_bucket,
    w.discipline,
    w.gender,
    w.gender_category,
    w.game_state,
    w.is_live,
    w.round_code,
    w.round_label,
    w.round_stage,
    w.round_order,
    w.table_name,
    case w.best_of
        when 7 then 'best_of_7'::text
        else 'best_of_5'::text
    end as match_format,
    w.best_of,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    null::smallint as sudden_death_point,
    case
        when w.upstream_source = 'kttp' then 'first_to_6_deuce'::text
        else 'standard'::text
    end as decider_game_rule,
    w.round_min_winning_games,
    w.round_max_winning_games,
    w.home_team_name,
    w.away_team_name,
    w.home_player_1_id,
    hn.romanized_name as home_player_1_name,
    w.home_player_1_name_ko,
    w.away_player_1_id,
    an.romanized_name as away_player_1_name,
    w.away_player_1_name_ko,
    w.is_self_match,
    w.is_cross_gender,
    w.overall_score_raw,
    w.is_default_upstream,
    w.result_code_upstream,
    w.upstream_defaulting_side,
    w.home_games_won,
    w.away_games_won,
    w.games_count,
    w.derived_home_games_won,
    w.derived_away_games_won,
    w.tied_games_count,
    w.has_malformed_game_score,
    w.results_game_scores,
    w.winner_side,
    w.match_date_local,
    w.start_date_local,
    w.start_date_utc,
    w.fetched_at
from with_rules as w
left join romanized_names as hn
    on w.home_player_1_name_ko = hn.raw_name
left join romanized_names as an
    on w.away_player_1_name_ko = an.raw_name
