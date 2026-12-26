{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Single-pass JSONB unnesting of UTT match-center rubbers (Season 6 onward).
--
-- Key invariants:
--   - Discipline and gender are inferred strictly from UTT fixed slot order
--     (M1/M4 = men's singles, M2/M5 = women's singles, M3 = mixed doubles),
--     NEVER from upstream player_gender (62% blank and wrong on Nithyashree
--     Mani), guarded by assert_stg_utt_rubbers_slot_discipline_invariant and
--     assert_stg_utt_players_no_mixed_gender.
--   - home_games_won and away_games_won are derived from valid non-0-0 games[]
--     (handling S6 TIE 7 M4 blank score strings) so default_result_code_sql
--     agrees 100% with int_utt_senior_singles.
--   - results_game_scores_raw is emitted here so stg_utt__games unpacks from
--     this table without re-detoasting ingest_utt.matches_raw.
with matches_slim as materialized (
    select
        nullif(btrim(mr.tie_slug), '') as tie_id,
        case
            when
                jsonb_typeof(mr.payload -> 'data') = 'object'
                and jsonb_typeof(mr.payload -> 'data' -> 'matches') = 'array'
                then mr.payload -> 'data' -> 'matches'
            else '[]'::jsonb
        end as matches_json,
        mr.fetched_at
    from {{ source('utt', 'matches_raw') }} as mr
    inner join {{ ref('stg_utt__events') }} as ev
        on mr.season_number = ev.season_number
    where nullif(btrim(mr.tie_slug), '') is not null
),

raw_rubbers as materialized (
    select
        ms.tie_id,
        m.ord as rubber_ord,
        nullif(btrim(m.value ->> 'id'), '') as upstream_rubber_id,
        nullif(
            btrim(regexp_replace(coalesce(m.value ->> 'matchTitle', ''), '\s+', ' ', 'g')),
            ''
        ) as match_title,
        case
            when
                nullif(btrim(m.value ->> 'matchTitle'), '')
                ~* '^match[[:space:]]+[1-9][0-9]{0,2}$'
                then regexp_replace(
                    btrim(m.value ->> 'matchTitle'),
                    '^match[[:space:]]+',
                    '',
                    'i'
                )::smallint
            else m.ord::smallint
        end as rubber_number,
        case
            when
                jsonb_typeof(m.value -> 'team_1_score') in ('string', 'number')
                and btrim(m.value ->> 'team_1_score') ~ '^[0-9]{1,4}$'
                then btrim(m.value ->> 'team_1_score')::smallint
        end as stated_home_games_won,
        case
            when
                jsonb_typeof(m.value -> 'team_2_score') in ('string', 'number')
                and btrim(m.value ->> 'team_2_score') ~ '^[0-9]{1,4}$'
                then btrim(m.value ->> 'team_2_score')::smallint
        end as stated_away_games_won,
        case
            when jsonb_typeof(m.value -> 'team_1_players') = 'array'
                then m.value -> 'team_1_players'
            else '[]'::jsonb
        end as team_1_players_json,
        case
            when jsonb_typeof(m.value -> 'team_2_players') = 'array'
                then m.value -> 'team_2_players'
            else '[]'::jsonb
        end as team_2_players_json,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then m.value -> 'games'
            else '[]'::jsonb
        end as games_json,
        ms.fetched_at
    from matches_slim as ms
    cross join
        lateral jsonb_array_elements(ms.matches_json) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

keyed_rubbers as materialized (
    select
        tie_id || ':' || rubber_number::text as rubber_id,
        tie_id,
        rubber_ord,
        upstream_rubber_id,
        match_title,
        rubber_number,
        stated_home_games_won,
        stated_away_games_won,
        team_1_players_json,
        team_2_players_json,
        games_json,
        fetched_at
    from raw_rubbers
),

home_players_raw as (
    select
        kr.tie_id,
        kr.rubber_ord,
        row_number() over (
            partition by kr.tie_id, kr.rubber_ord
            order by p.ord asc
        ) as player_slot,
        nullif(btrim(p.value ->> 'player_id'), '') as player_id,
        nullif(
            btrim(regexp_replace(coalesce(p.value ->> 'player_name', ''), '\s+', ' ', 'g')),
            ''
        ) as player_name
    from keyed_rubbers as kr
    cross join
        lateral jsonb_array_elements(kr.team_1_players_json) with ordinality as p (value, ord)
    where
        jsonb_typeof(p.value) = 'object'
        and nullif(btrim(p.value ->> 'player_id'), '') is not null
),

home_players as (
    select
        tie_id,
        rubber_ord,
        count(*)::smallint as home_player_count,
        max(player_id) filter (where player_slot = 1) as home_player_1_id,
        max(player_name) filter (where player_slot = 1) as home_player_1_name,
        max(player_id) filter (where player_slot = 2) as home_player_2_id,
        max(player_name) filter (where player_slot = 2) as home_player_2_name
    from home_players_raw
    group by
        tie_id,
        rubber_ord
),

away_players_raw as (
    select
        kr.tie_id,
        kr.rubber_ord,
        row_number() over (
            partition by kr.tie_id, kr.rubber_ord
            order by p.ord asc
        ) as player_slot,
        nullif(btrim(p.value ->> 'player_id'), '') as player_id,
        nullif(
            btrim(regexp_replace(coalesce(p.value ->> 'player_name', ''), '\s+', ' ', 'g')),
            ''
        ) as player_name
    from keyed_rubbers as kr
    cross join
        lateral jsonb_array_elements(kr.team_2_players_json) with ordinality as p (value, ord)
    where
        jsonb_typeof(p.value) = 'object'
        and nullif(btrim(p.value ->> 'player_id'), '') is not null
),

away_players as (
    select
        tie_id,
        rubber_ord,
        count(*)::smallint as away_player_count,
        max(player_id) filter (where player_slot = 1) as away_player_1_id,
        max(player_name) filter (where player_slot = 1) as away_player_1_name,
        max(player_id) filter (where player_slot = 2) as away_player_2_id,
        max(player_name) filter (where player_slot = 2) as away_player_2_name
    from away_players_raw
    group by
        tie_id,
        rubber_ord
),

parsed_games as (
    select
        kr.tie_id,
        kr.rubber_ord,
        g.ord as game_ord,
        case
            when
                nullif(btrim(g.value ->> 'title'), '')
                ~* '^game[[:space:]]+[1-9][0-9]{0,2}$'
                then regexp_replace(
                    btrim(g.value ->> 'title'),
                    '^game[[:space:]]+',
                    '',
                    'i'
                )::smallint
            else g.ord::smallint
        end as game_number,
        nullif(btrim(g.value ->> 'team_1_Game_Score'), '') as raw_home_points,
        nullif(btrim(g.value ->> 'team_2_Game_Score'), '') as raw_away_points,
        case
            when
                jsonb_typeof(g.value -> 'team_1_Game_Score') in ('string', 'number')
                and btrim(g.value ->> 'team_1_Game_Score') ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 'team_1_Game_Score')::smallint
        end as home_points,
        case
            when
                jsonb_typeof(g.value -> 'team_2_Game_Score') in ('string', 'number')
                and btrim(g.value ->> 'team_2_Game_Score') ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 'team_2_Game_Score')::smallint
        end as away_points
    from keyed_rubbers as kr
    cross join
        lateral jsonb_array_elements(kr.games_json) with ordinality as g (value, ord)
    where jsonb_typeof(g.value) = 'object'
),

game_rollups as (
    select
        pg.tie_id,
        pg.rubber_ord,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (pg.home_points > 0 or pg.away_points > 0)
        )::smallint as games_count,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (pg.home_points > 0 or pg.away_points > 0)
            and pg.home_points > pg.away_points
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (pg.home_points > 0 or pg.away_points > 0)
            and pg.away_points > pg.home_points
        )::smallint as derived_away_games_won,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (pg.home_points > 0 or pg.away_points > 0)
            and pg.home_points = pg.away_points
        )::smallint as tied_games_count,
        coalesce(
            bool_or(
                (pg.raw_home_points is not null and pg.home_points is null)
                or (pg.raw_away_points is not null and pg.away_points is null)
                or ((pg.home_points is null) <> (pg.away_points is null))
            ),
            false
        ) as has_malformed_game_score,
        string_agg(
            pg.home_points::text || '-' || pg.away_points::text,
            ','
            order by pg.game_number asc, pg.game_ord asc
        ) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (pg.home_points > 0 or pg.away_points > 0)
        ) as results_game_scores_raw
    from parsed_games as pg
    group by
        pg.tie_id,
        pg.rubber_ord
),

enriched as (
    select
        kr.rubber_id,
        kr.tie_id,
        kr.upstream_rubber_id,
        kr.match_title,
        kr.rubber_number,
        t.season_number,
        t.source_event_id,
        t.event_name,
        t.season,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        t.match_date_local,
        t.start_date_local,
        t.start_date_utc,
        t.venue_name,
        t.home_team_name,
        t.away_team_name,
        t.tie_state,
        coalesce(hp.home_player_count, 0)::smallint as home_player_count,
        coalesce(ap.away_player_count, 0)::smallint as away_player_count,
        hp.home_player_1_id,
        hp.home_player_1_name,
        hp.home_player_2_id,
        hp.home_player_2_name,
        ap.away_player_1_id,
        ap.away_player_1_name,
        ap.away_player_2_id,
        ap.away_player_2_name,
        kr.stated_home_games_won,
        kr.stated_away_games_won,
        coalesce(gr.games_count, 0)::smallint as games_count,
        coalesce(gr.derived_home_games_won, 0)::smallint as derived_home_games_won,
        coalesce(gr.derived_away_games_won, 0)::smallint as derived_away_games_won,
        coalesce(gr.tied_games_count, 0)::smallint as tied_games_count,
        coalesce(gr.has_malformed_game_score, false) as has_malformed_game_score,
        gr.results_game_scores_raw,
        kr.fetched_at
    from keyed_rubbers as kr
    inner join {{ ref('stg_utt__ties') }} as t
        on kr.tie_id = t.tie_id
    left join home_players as hp
        on
            kr.tie_id = hp.tie_id
            and kr.rubber_ord = hp.rubber_ord
    left join away_players as ap
        on
            kr.tie_id = ap.tie_id
            and kr.rubber_ord = ap.rubber_ord
    left join game_rollups as gr
        on
            kr.tie_id = gr.tie_id
            and kr.rubber_ord = gr.rubber_ord
),

classified as (
    select
        e.*,
        case
            when e.rubber_number in (1, 4) then 'singles'::text
            when e.rubber_number in (2, 5) then 'singles'::text
            when e.rubber_number = 3 then 'mixed_doubles'::text
        end as discipline,
        case
            when e.rubber_number in (1, 4) then 'men'::text
            when e.rubber_number in (2, 5) then 'women'::text
            when e.rubber_number = 3 then 'mixed'::text
        end as gender_category,
        case
            when e.rubber_number in (1, 4) then 'M'::text
            when e.rubber_number in (2, 5) then 'F'::text
        end as inferred_singles_gender,
        (
            e.rubber_number in (1, 2, 4, 5)
            and e.home_player_1_id is not null
            and e.away_player_1_id is not null
            and e.home_player_1_id = e.away_player_1_id
        ) as is_self_match,
        case
            when e.games_count > 0 then e.derived_home_games_won
            else e.stated_home_games_won
        end as home_games_won,
        case
            when e.games_count > 0 then e.derived_away_games_won
            else e.stated_away_games_won
        end as away_games_won
    from enriched as e
),

with_state as (
    select
        c.*,
        case
            when c.is_self_match then 'Invalid'::text
            when c.games_count = 0 then 'Unplayed'::text
            when c.tie_state = 'Live' then 'Live'::text
            else 'Finished'::text
        end as game_state
    from classified as c
)

select
    ws.rubber_id,
    ws.tie_id,
    ws.upstream_rubber_id,
    ws.season_number,
    ws.source_event_id,
    ws.event_name,
    ws.season,
    ws.raw_round_token,
    ws.round_code,
    ws.round_name,
    ws.round_stage,
    ws.round_order,
    ws.match_date_local,
    ws.start_date_local,
    ws.start_date_utc,
    ws.venue_name,
    ws.home_team_name,
    ws.away_team_name,
    ws.match_title,
    ws.rubber_number,
    ws.discipline,
    ws.gender_category,
    ws.inferred_singles_gender,
    ws.is_self_match,
    'fixed_3_games'::text as match_format,
    null::smallint as best_of,
    3::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    1::smallint as advantage_per_game,
    11::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    ws.game_state,
    case
        when ws.game_state <> 'Finished' then null::text
        when ws.home_games_won > ws.away_games_won then 'Home'::text
        when ws.away_games_won > ws.home_games_won then 'Away'::text
    end as winner_side,
    ws.home_player_count,
    ws.away_player_count,
    ws.home_player_1_id,
    ws.home_player_1_name,
    ws.home_player_2_id,
    ws.home_player_2_name,
    ws.away_player_1_id,
    ws.away_player_1_name,
    ws.away_player_2_id,
    ws.away_player_2_name,
    ws.home_games_won,
    ws.away_games_won,
    ws.stated_home_games_won,
    ws.stated_away_games_won,
    ws.results_game_scores_raw,
    ws.games_count,
    ws.derived_home_games_won,
    ws.derived_away_games_won,
    ws.tied_games_count,
    ws.has_malformed_game_score,
    ws.fetched_at
from with_state as ws
