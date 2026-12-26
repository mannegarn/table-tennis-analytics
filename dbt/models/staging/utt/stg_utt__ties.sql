{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per UTT team tie (Season 6 onward), FULL OUTER JOINing fixtures_raw
-- and matches_raw on tie_slug.
--
-- Key invariants:
--   - Stage/round labels come strictly from fixtures_raw fixtureTitle (NEVER
--     match-center data.fixture_title, which repeats the matchup title).
--   - home_team_score, away_team_score, and winner_side are computed in the
--     rubber-side frame (team_1_players = side '1'/Home, team_2_players =
--     side '2'/Away) by summing played rubber games so int_team_match_results
--     and fct_team_rubber_results always agree with p1/p2 rubber order.
--   - 'TBD' team names are normalized to NULL. When non-null header scores
--     strictly match swapped rubber game totals (fixing S6 TIE 2), team names
--     are swapped as well so latest_team_name and sub_event_description stay
--     aligned with the rubber players.
with matches_slim as materialized (
    select
        nullif(btrim(mr.tie_slug), '') as tie_slug,
        mr.season_number,
        mr.schedule_team1_score,
        mr.schedule_team2_score,
        nullif(btrim(mr.schedule_event_status), '') as schedule_event_status,
        case
            when jsonb_typeof(mr.payload -> 'data') = 'object'
                then mr.payload -> 'data'
        end as data_obj,
        mr.fetched_at
    from {{ source('utt', 'matches_raw') }} as mr
    inner join {{ ref('stg_utt__events') }} as ev
        on mr.season_number = ev.season_number
    where nullif(btrim(mr.tie_slug), '') is not null
),

raw_tie_rubbers as (
    select
        ms.tie_slug,
        m.ord as rubber_ord,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then m.value -> 'games'
            else '[]'::jsonb
        end as games_json
    from matches_slim as ms
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ms.data_obj -> 'matches') = 'array'
                    then ms.data_obj -> 'matches'
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

raw_tie_games as (
    select
        rtr.tie_slug,
        rtr.rubber_ord,
        case
            when
                jsonb_typeof(g.value -> 'team_1_Game_Score') in ('string', 'number')
                and btrim(g.value ->> 'team_1_Game_Score') ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 'team_1_Game_Score')::smallint
        end as p1_points,
        case
            when
                jsonb_typeof(g.value -> 'team_2_Game_Score') in ('string', 'number')
                and btrim(g.value ->> 'team_2_Game_Score') ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 'team_2_Game_Score')::smallint
        end as p2_points
    from raw_tie_rubbers as rtr
    cross join
        lateral jsonb_array_elements(rtr.games_json) as g (value)
    where jsonb_typeof(g.value) = 'object'
),

rubber_game_stats as (
    select
        tie_slug,
        rubber_ord,
        count(*) filter (
            where
            p1_points is not null
            and p2_points is not null
            and (p1_points > 0 or p2_points > 0)
        )::smallint as valid_games_count,
        count(*) filter (
            where
            p1_points is not null
            and p2_points is not null
            and (p1_points > 0 or p2_points > 0)
            and p1_points > p2_points
        )::smallint as home_games_won,
        count(*) filter (
            where
            p1_points is not null
            and p2_points is not null
            and (p1_points > 0 or p2_points > 0)
            and p2_points > p1_points
        )::smallint as away_games_won
    from raw_tie_games
    group by
        tie_slug,
        rubber_ord
),

tie_rubber_totals as (
    select
        rtr.tie_slug,
        count(*)::smallint as rubber_count,
        count(*) filter (
            where coalesce(rgs.valid_games_count, 0) > 0
        )::smallint as played_rubber_count,
        coalesce(sum(rgs.home_games_won), 0)::smallint as home_rubber_games_sum,
        coalesce(sum(rgs.away_games_won), 0)::smallint as away_rubber_games_sum
    from raw_tie_rubbers as rtr
    left join rubber_game_stats as rgs
        on
            rtr.tie_slug = rgs.tie_slug
            and rtr.rubber_ord = rgs.rubber_ord
    group by rtr.tie_slug
),

fixtures_raw_items as (
    select
        f.season_number,
        item.ord as item_ordinal,
        f.fetched_at as schedule_fetched_at,
        nullif(btrim(item.value ->> 'slug'), '') as tie_slug,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'fixtureTitle', ''), '\s+', ' ', 'g')),
            ''
        ) as fixture_title,
        nullif(
            btrim(
                regexp_replace(
                    regexp_replace(coalesce(item.value ->> 'title', ''), '\s+', ' ', 'g'),
                    '^\s*\*+\s*',
                    ''
                )
            ),
            ''
        ) as sched_title,
        {{ jsonb_safe_iso_timestamptz('item.value', 'date') }} as sched_start_utc,
        {{ jsonb_safe_iso_date('item.value', 'date', allow_timestamp_prefix=true) }}
            as sched_date_only,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'eventStatus', ''), '\s+', ' ', 'g')),
            ''
        ) as sched_event_status,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'stadium', ''), '\s+', ' ', 'g')),
            ''
        ) as sched_stadium,
        nullif(
            btrim(regexp_replace(coalesce(item.value ->> 'place', ''), '\s+', ' ', 'g')),
            ''
        ) as sched_place,
        case
            when jsonb_typeof(item.value -> 'team1') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(item.value -> 'team1' ->> 'teamName', ''), '\s+', ' ', 'g'
                        )
                    ),
                    ''
                )
        end as sched_team1_name_raw,
        case
            when jsonb_typeof(item.value -> 'team2') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(item.value -> 'team2' ->> 'teamName', ''), '\s+', ' ', 'g'
                        )
                    ),
                    ''
                )
        end as sched_team2_name_raw,
        {{ jsonb_safe_int('item.value', 'team1Score', 'smallint') }} as sched_team1_score,
        {{ jsonb_safe_int('item.value', 'team2Score', 'smallint') }} as sched_team2_score
    from {{ source('utt', 'fixtures_raw') }} as f
    inner join {{ ref('stg_utt__events') }} as ev
        on f.season_number = ev.season_number
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(f.payload -> 'data') = 'object'
                    and jsonb_typeof(f.payload -> 'data' -> 'fixturesAndResults') = 'array'
                    then f.payload -> 'data' -> 'fixturesAndResults'
                else '[]'::jsonb
            end
        ) with ordinality as item (value, ord)
    where jsonb_typeof(item.value) = 'object'
),

fixtures_dedup as (
    select distinct on (tie_slug)
        tie_slug,
        season_number,
        fixture_title,
        sched_title,
        sched_start_utc,
        sched_date_only,
        sched_event_status,
        sched_stadium,
        sched_place,
        sched_team1_name_raw,
        sched_team2_name_raw,
        sched_team1_score,
        sched_team2_score,
        schedule_fetched_at
    from fixtures_raw_items
    where tie_slug is not null
    order by
        tie_slug asc,
        season_number desc,
        (lower(coalesce(sched_event_status, '')) = 'completed') desc,
        (coalesce(sched_team1_score, 0) + coalesce(sched_team2_score, 0)) desc,
        (fixture_title is not null) desc,
        item_ordinal asc
),

matches_header as (
    select
        ms.tie_slug,
        ms.season_number,
        nullif(btrim(ms.data_obj ->> 'tie_id'), '') as upstream_tie_id,
        nullif(
            btrim(
                regexp_replace(
                    regexp_replace(coalesce(ms.data_obj ->> 'title', ''), '\s+', ' ', 'g'),
                    '^\s*\*+\s*',
                    ''
                )
            ),
            ''
        ) as mc_title,
        {{ jsonb_safe_iso_timestamptz('ms.data_obj', 'date') }} as mc_start_utc,
        {{ jsonb_safe_iso_date('ms.data_obj', 'date', allow_timestamp_prefix=true) }}
            as mc_date_only,
        nullif(
            btrim(regexp_replace(coalesce(ms.data_obj ->> 'event_status', ''), '\s+', ' ', 'g')),
            ''
        ) as mc_event_status,
        nullif(
            btrim(regexp_replace(coalesce(ms.data_obj ->> 'stadium', ''), '\s+', ' ', 'g')),
            ''
        ) as mc_stadium,
        nullif(
            btrim(regexp_replace(coalesce(ms.data_obj ->> 'place', ''), '\s+', ' ', 'g')),
            ''
        ) as mc_place,
        case
            when jsonb_typeof(ms.data_obj -> 'team1') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(ms.data_obj -> 'team1' ->> 'team_name', ''), '\s+', ' ', 'g'
                        )
                    ),
                    ''
                )
        end as mc_team1_name_raw,
        case
            when jsonb_typeof(ms.data_obj -> 'team2') = 'object'
                then nullif(
                    btrim(
                        regexp_replace(
                            coalesce(ms.data_obj -> 'team2' ->> 'team_name', ''), '\s+', ' ', 'g'
                        )
                    ),
                    ''
                )
        end as mc_team2_name_raw,
        case
            when jsonb_typeof(ms.data_obj -> 'team1') = 'object'
                then {{ jsonb_safe_int("ms.data_obj -> 'team1'", 'score', 'smallint') }}
        end as mc_team1_score,
        case
            when jsonb_typeof(ms.data_obj -> 'team2') = 'object'
                then {{ jsonb_safe_int("ms.data_obj -> 'team2'", 'score', 'smallint') }}
        end as mc_team2_score,
        ms.schedule_team1_score as mr_sched_team1_score,
        ms.schedule_team2_score as mr_sched_team2_score,
        ms.schedule_event_status as mr_sched_event_status,
        ms.fetched_at as match_fetched_at
    from matches_slim as ms
),

combined as (
    select
        coalesce(f.tie_slug, mh.tie_slug) as tie_id,
        coalesce(mh.season_number, f.season_number) as season_number,
        mh.upstream_tie_id,
        (f.tie_slug is not null) as is_in_schedule,
        (mh.tie_slug is not null) as has_match_detail,
        f.fixture_title as raw_round_token,
        coalesce(mh.mc_title, f.sched_title) as tie_title,
        coalesce(mh.mc_start_utc, f.sched_start_utc) as raw_start_utc,
        coalesce(mh.mc_date_only, f.sched_date_only) as raw_date_only,
        coalesce(
            mh.mc_event_status,
            f.sched_event_status,
            mh.mr_sched_event_status
        ) as event_status,
        coalesce(mh.mc_stadium, f.sched_stadium) as stadium,
        coalesce(mh.mc_place, f.sched_place) as place,
        coalesce(
            case
                when upper(coalesce(mh.mc_team1_name_raw, '')) <> 'TBD'
                    then mh.mc_team1_name_raw
            end,
            case
                when upper(coalesce(f.sched_team1_name_raw, '')) <> 'TBD'
                    then f.sched_team1_name_raw
            end
        ) as raw_home_team_name,
        coalesce(
            case
                when upper(coalesce(mh.mc_team2_name_raw, '')) <> 'TBD'
                    then mh.mc_team2_name_raw
            end,
            case
                when upper(coalesce(f.sched_team2_name_raw, '')) <> 'TBD'
                    then f.sched_team2_name_raw
            end
        ) as raw_away_team_name,
        case
            when mh.mc_team1_score is not null and mh.mc_team2_score is not null
                then mh.mc_team1_score
            when f.sched_team1_score is not null and f.sched_team2_score is not null
                then f.sched_team1_score
            else mh.mr_sched_team1_score
        end as header_home_score,
        case
            when mh.mc_team1_score is not null and mh.mc_team2_score is not null
                then mh.mc_team2_score
            when f.sched_team1_score is not null and f.sched_team2_score is not null
                then f.sched_team2_score
            else mh.mr_sched_team2_score
        end as header_away_score,
        coalesce(trt.rubber_count, 0)::smallint as rubber_count,
        coalesce(trt.played_rubber_count, 0)::smallint as played_rubber_count,
        coalesce(trt.home_rubber_games_sum, 0)::smallint as home_rubber_games_sum,
        coalesce(trt.away_rubber_games_sum, 0)::smallint as away_rubber_games_sum,
        f.schedule_fetched_at,
        mh.match_fetched_at
    from fixtures_dedup as f
    full outer join matches_header as mh
        on f.tie_slug = mh.tie_slug
    left join tie_rubber_totals as trt
        on coalesce(f.tie_slug, mh.tie_slug) = trt.tie_slug
),

aligned as (
    select
        c.*,
        ev.source_event_id,
        ev.event_name,
        ev.season,
        ev.city as event_city,
        coalesce(
            c.raw_start_utc,
            (c.raw_date_only::timestamp + interval '12 hours') at time zone 'Asia/Kolkata'
        ) as start_date_utc,
        coalesce(
            c.raw_start_utc at time zone 'Asia/Kolkata',
            c.raw_date_only::timestamp + interval '12 hours'
        ) as start_date_local,
        coalesce(
            (c.raw_start_utc at time zone 'Asia/Kolkata')::date,
            c.raw_date_only
        ) as match_date_local,
        coalesce(c.stadium, c.place) as venue_name,
        (
            c.played_rubber_count > 0
            and c.header_home_score is not null
            and c.header_away_score is not null
            and c.header_home_score = c.away_rubber_games_sum
            and c.header_away_score = c.home_rubber_games_sum
            and c.header_home_score <> c.header_away_score
        ) as is_header_swapped
    from combined as c
    inner join {{ ref('stg_utt__events') }} as ev
        on c.season_number = ev.season_number
),

with_explicit_round as (
    select
        a.*,
        case
            when a.raw_round_token is null then null::text
            when a.raw_round_token ~* 'semi[- ]?final' then 'SF'::text
            when
                a.raw_round_token ~* (
                    '(quarter[- ]?final|pre[- ]?quarter|eliminator|qualifier|'
                    || 'play[- ]?off|bronze|third|3rd)'
                )
                then null::text
            when a.raw_round_token ~* '\yfinals?\y' then 'F'::text
            when a.raw_round_token ~* '^league$' then 'LEAGUE'::text
            when a.raw_round_token ~* '^tie\s+[0-9]+$' then 'TIE_NUMERIC'::text
        end as explicit_round_code
    from aligned as a
),

season_knockout_bounds as (
    select
        season_number,
        min(match_date_local) filter (where explicit_round_code = 'SF') as min_sf_date,
        max(match_date_local) filter (where explicit_round_code = 'F') as final_date
    from with_explicit_round
    group by season_number
),

with_round as (
    select
        wer.*,
        case
            when wer.explicit_round_code in ('SF', 'F', 'LEAGUE')
                then wer.explicit_round_code
            when wer.explicit_round_code = 'TIE_NUMERIC'
                then
                    case
                        when
                            skb.final_date is not null
                            and skb.min_sf_date is not null
                            and wer.match_date_local is not null
                            and wer.match_date_local >= skb.min_sf_date
                            and wer.match_date_local < skb.final_date
                            then 'SF'::text
                        else 'LEAGUE'::text
                    end
            else 'LEAGUE'::text
        end as round_code,
        (wer.explicit_round_code is null) as is_unmapped_round_token
    from with_explicit_round as wer
    left join season_knockout_bounds as skb
        on wer.season_number = skb.season_number
),

with_scores_and_state as (
    select
        wr.*,
        case
            when wr.is_header_swapped then wr.raw_away_team_name
            else wr.raw_home_team_name
        end as home_team_name,
        case
            when wr.is_header_swapped then wr.raw_home_team_name
            else wr.raw_away_team_name
        end as away_team_name,
        case
            when wr.played_rubber_count > 0 then wr.home_rubber_games_sum
            else wr.header_home_score
        end as home_team_score,
        case
            when wr.played_rubber_count > 0 then wr.away_rubber_games_sum
            else wr.header_away_score
        end as away_team_score,
        case
            when lower(coalesce(wr.event_status, '')) = 'live'
                then 'Live'::text
            when
                wr.has_match_detail
                and wr.played_rubber_count > 0
                and (
                    lower(coalesce(wr.event_status, '')) = 'completed'
                    or (
                        wr.round_code in ('SF', 'F')
                        and greatest(wr.home_rubber_games_sum, wr.away_rubber_games_sum) >= 8
                    )
                    or (
                        wr.round_code = 'LEAGUE'
                        and (wr.home_rubber_games_sum + wr.away_rubber_games_sum) >= 15
                    )
                )
                then 'Finished'::text
            when
                wr.has_match_detail
                and wr.played_rubber_count > 0
                then 'Live'::text
            else 'Scheduled'::text
        end as tie_state
    from with_round as wr
)

select
    ws.tie_id,
    ws.upstream_tie_id,
    ws.season_number,
    ws.source_event_id,
    ws.event_name,
    ws.season,
    ws.is_in_schedule,
    ws.has_match_detail,
    ws.is_header_swapped,
    ws.raw_round_token,
    ws.is_unmapped_round_token,
    ws.round_code,
    case ws.round_code
        when 'LEAGUE' then 'League'::text
        when 'SF' then 'Semifinal'::text
        when 'F' then 'Final'::text
    end as round_name,
    case ws.round_code
        when 'LEAGUE' then 'league'::text
        else 'knockout'::text
    end as round_stage,
    case ws.round_code
        when 'LEAGUE' then 20::smallint
        when 'SF' then 80::smallint
        when 'F' then 90::smallint
    end as round_order,
    ws.tie_title,
    ws.event_status,
    ws.match_date_local,
    ws.start_date_local,
    ws.start_date_utc,
    ws.stadium,
    ws.place,
    ws.venue_name,
    ws.home_team_name,
    ws.away_team_name,
    ws.home_team_score,
    ws.away_team_score,
    ws.header_home_score,
    ws.header_away_score,
    ws.home_rubber_games_sum,
    ws.away_rubber_games_sum,
    ws.tie_state,
    case
        when ws.tie_state <> 'Finished' then null::text
        when ws.home_team_score > ws.away_team_score then 'Home'::text
        when ws.away_team_score > ws.home_team_score then 'Away'::text
    end as winner_side,
    ws.rubber_count,
    ws.played_rubber_count,
    ws.schedule_fetched_at,
    ws.match_fetched_at
from with_scores_and_state as ws
