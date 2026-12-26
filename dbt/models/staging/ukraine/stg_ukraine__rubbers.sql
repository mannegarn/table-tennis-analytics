{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per non-cloned, non-0-0 senior singles match or team rubber across
-- all active Ukrainian tournaments (Tier B set scores only). Unpacks TOASTed
-- tournaments_raw.payload in one pass, skips isCloned entries, drops 0-0
-- unplayed rows, detects walkovers (-1), maps olympic bracket rounds
-- mathematically, infers Bo5 vs Bo7 per (tournament, stage, draw, round,
-- main-draw flag), and flags any cross-gender or self-play rows fail-closed.
with raw_tournaments as (
    select
        t.tournament_slug,
        t.tournament_id,
        t.source_event_id,
        t.series_slug,
        t.series_name,
        t.event_name,
        t.season,
        t.edition_year,
        t.is_team_tournament,
        t.gender_category,
        t.start_date as tournament_start_date,
        t.end_date as tournament_end_date,
        t.venue_name,
        tr.payload,
        case
            when jsonb_typeof(tr.payload -> 'stages') = 'array'
                then jsonb_array_length(tr.payload -> 'stages')
            else 0
        end as stage_count
    from {{ ref('stg_ukraine__tournaments') }} as t
    inner join {{ source('ukraine', 'tournaments_raw') }} as tr
        on t.tournament_slug = tr.tournament_slug
),

competitor_teams as (
    select
        rt.tournament_slug,
        nullif(btrim(comp.value ->> 'id'), '') as competitor_id,
        coalesce(
            nullif(
                btrim(regexp_replace(coalesce(comp.value ->> 'alias', ''), '\s+', ' ', 'g')),
                ''
            ),
            case
                when jsonb_typeof(comp.value -> 'team') = 'object'
                    then nullif(
                        btrim(
                            regexp_replace(
                                coalesce(comp.value -> 'team' ->> 'name', ''),
                                '\s+',
                                ' ',
                                'g'
                            )
                        ),
                        ''
                    )
            end
        ) as team_name
    from raw_tournaments as rt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rt.payload -> 'competitors') = 'array'
                    then rt.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        rt.is_team_tournament
        and jsonb_typeof(comp.value) = 'object'
),

competitor_players as (
    select
        rt.tournament_slug,
        nullif(btrim(comp.value -> 'player' ->> 'id'), '') as player_id,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(comp.value -> 'player' ->> 'name', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as player_name
    from raw_tournaments as rt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rt.payload -> 'competitors') = 'array'
                    then rt.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        not rt.is_team_tournament
        and jsonb_typeof(comp.value) = 'object'
        and jsonb_typeof(comp.value -> 'player') = 'object'

    union all

    select
        rt.tournament_slug,
        nullif(btrim(pl.value ->> 'id'), '') as player_id,
        nullif(
            btrim(regexp_replace(coalesce(pl.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as player_name
    from raw_tournaments as rt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rt.payload -> 'competitors') = 'array'
                    then rt.payload -> 'competitors'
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
        rt.is_team_tournament
        and jsonb_typeof(pl.value) = 'object'
),

player_names_by_tournament as (
    select distinct on (tournament_slug, player_id)
        tournament_slug,
        player_id,
        player_name
    from competitor_players
    where player_id is not null
    order by
        tournament_slug asc,
        player_id asc,
        (player_name is not null) desc,
        player_name asc
),

raw_rubbers as (
    select
        rt.tournament_slug,
        rt.tournament_id,
        rt.source_event_id,
        rt.series_slug,
        rt.series_name,
        rt.event_name,
        rt.season,
        rt.edition_year,
        rt.is_team_tournament,
        rt.gender_category,
        rt.tournament_start_date,
        rt.tournament_end_date,
        rt.venue_name,
        rt.stage_count,
        (st.stage_ord - 1)::integer as stage_idx,
        (dr.draw_ord - 1)::integer as draw_idx,
        nullif(btrim(dr.value ->> 'id'), '') as draw_id,
        nullif(
            btrim(regexp_replace(coalesce(dr.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as draw_name,
        lower(nullif(btrim(dr.value ->> 'type'), '')) as draw_type,
        case
            when jsonb_typeof(dr.value -> 'competitorIds') = 'array'
                then jsonb_array_length(dr.value -> 'competitorIds')
            else 0
        end as draw_competitor_count,
        nullif(btrim(m.value ->> 'id'), '') as match_id,
        nullif(btrim(m.value ->> 'competitorAId'), '') as home_competitor_id,
        nullif(btrim(m.value ->> 'competitorXId'), '') as away_competitor_id,
        case
            when jsonb_typeof(m.value -> 'isCloned') = 'boolean'
                then (m.value ->> 'isCloned')::boolean
            else false
        end as is_cloned,
        case
            when jsonb_typeof(m.value -> 'isReversed') = 'boolean'
                then (m.value ->> 'isReversed')::boolean
            else false
        end as is_reversed,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'round'), '') in ('number', 'string')
                and btrim(m.value ->> 'round') ~ '^[0-9]{1,4}$'
                then btrim(m.value ->> 'round')::integer
        end as match_round,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'index'), '') in ('number', 'string')
                and btrim(m.value ->> 'index') ~ '^[0-9]{1,5}$'
                then btrim(m.value ->> 'index')::integer
        end as match_index,
        {{ jsonb_safe_iso_timestamptz('m.value', 'time') }} as raw_time_utc,
        g.rubber_ord::smallint as rubber_number,
        nullif(btrim(g.value ->> 'playerAId'), '') as home_player_1_id,
        nullif(btrim(g.value ->> 'playerXId'), '') as away_player_1_id,
        case
            when
                coalesce(jsonb_typeof(g.value -> 'pointsA'), '') in ('number', 'string')
                and btrim(g.value ->> 'pointsA') ~ '^-?[0-9]{1,4}$'
                then btrim(g.value ->> 'pointsA')::smallint
        end as raw_home_games,
        case
            when
                coalesce(jsonb_typeof(g.value -> 'pointsX'), '') in ('number', 'string')
                and btrim(g.value ->> 'pointsX') ~ '^-?[0-9]{1,4}$'
                then btrim(g.value ->> 'pointsX')::smallint
        end as raw_away_games
    from raw_tournaments as rt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rt.payload -> 'stages') = 'array'
                    then rt.payload -> 'stages'
                else '[]'::jsonb
            end
        ) with ordinality as st (value, stage_ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(st.value) = 'object'
                    and jsonb_typeof(st.value -> 'draws') = 'array'
                    then st.value -> 'draws'
                else '[]'::jsonb
            end
        ) with ordinality as dr (value, draw_ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(dr.value) = 'object'
                    and jsonb_typeof(dr.value -> 'matches') = 'array'
                    then dr.value -> 'matches'
                else '[]'::jsonb
            end
        ) as m (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(m.value) = 'object'
                    and jsonb_typeof(m.value -> 'games') = 'array'
                    then m.value -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as g (value, rubber_ord)
    where
        jsonb_typeof(m.value) = 'object'
        and jsonb_typeof(g.value) = 'object'
),

active_rubbers as (
    select
        rr.*,
        case
            when rr.draw_type = 'olympic' and rr.draw_competitor_count >= 2
                then ceil(log(2, rr.draw_competitor_count::numeric))::integer
        end as bracket_rounds
    from raw_rubbers as rr
    where
        not rr.is_cloned
        and rr.match_id is not null
        and not (
            coalesce(rr.raw_home_games, 0) = 0
            and coalesce(rr.raw_away_games, 0) = 0
        )
),

with_coords as (
    select
        ar.*,
        case
            when
                ar.bracket_rounds is not null
                and ar.bracket_rounds >= 1
                and ar.match_index is not null
                then (ar.match_index / power(2, ar.bracket_rounds - 1)::integer)::integer
        end as round_idx,
        case
            when
                ar.bracket_rounds is not null
                and ar.bracket_rounds >= 1
                and ar.match_index is not null
                then (ar.match_index % power(2, ar.bracket_rounds - 1)::integer)::integer
        end as pos_in_round,
        (
            ar.draw_type = 'olympic'
            and ar.stage_count > 1
            and ar.stage_idx = 0
        ) as is_qual_bracket
    from active_rubbers as ar
),

with_round_meta as (
    select
        wc.*,
        case
            when wc.bracket_rounds is not null and wc.round_idx is not null
                then wc.bracket_rounds - 1 - wc.round_idx
        end as remaining_rounds,
        coalesce(
            wc.raw_time_utc,
            (
                (
                    coalesce(wc.tournament_start_date, wc.tournament_end_date)::timestamp
                    + interval '12 hours'
                ) at time zone 'Europe/Kyiv'
            )
        ) as start_date_utc,
        (
            wc.raw_home_games = -1 or wc.raw_away_games = -1
        ) as is_walkover,
        (
            wc.raw_home_games = -1 and wc.raw_away_games = -1
        ) as is_double_walkover
    from with_coords as wc
),

with_rounds_and_scores as (
    select
        wm.*,
        (wm.start_date_utc at time zone 'Europe/Kyiv') as start_date_local,
        (wm.start_date_utc at time zone 'Europe/Kyiv')::date as match_date_local,
        case
            when
                wm.draw_type = 'olympic'
                and not wm.is_qual_bracket
                and wm.remaining_rounds is not null
                and wm.remaining_rounds >= 0
                and wm.pos_in_round is not null
                then (wm.pos_in_round < power(2, wm.remaining_rounds)::integer)
            else false
        end as is_main_draw_path,
        case
            when wm.series_slug in ('super-league', 'women-super-league')
                then 'LEAGUE'::text
            when wm.series_slug = 'supercup' then 'F'::text
            when wm.series_slug = 'qualification-matches' then 'PLAYOFF'::text
            when wm.draw_type = 'group' then 'GROUP'::text
            when wm.is_qual_bracket then 'QUAL'::text
            when wm.draw_type = 'olympic' and wm.remaining_rounds is not null
                then
                    case
                        when wm.remaining_rounds = 0 and wm.pos_in_round = 0 then 'F'
                        when wm.remaining_rounds = 0 and wm.pos_in_round = 1
                            then 'BRONZE'
                        when wm.remaining_rounds = 0 then 'PLACEMENT'
                        when wm.remaining_rounds = 1 and wm.pos_in_round < 2 then 'SF'
                        when wm.remaining_rounds = 2 and wm.pos_in_round < 4 then 'QF'
                        when wm.remaining_rounds = 3 and wm.pos_in_round < 8 then 'R16'
                        when wm.remaining_rounds = 4 and wm.pos_in_round < 16 then 'R32'
                        when wm.remaining_rounds = 5 and wm.pos_in_round < 32 then 'R64'
                        when wm.remaining_rounds = 6 and wm.pos_in_round < 64 then 'R128'
                        else 'PLACEMENT'
                    end
            else 'GROUP'::text
        end as round_code,
        case
            when
                not wm.is_walkover
                and wm.raw_home_games >= 0
                and wm.raw_away_games >= 0
                then wm.raw_home_games
        end as home_games_won,
        case
            when
                not wm.is_walkover
                and wm.raw_home_games >= 0
                and wm.raw_away_games >= 0
                then wm.raw_away_games
        end as away_games_won,
        case
            when
                wm.raw_home_games is null
                or wm.raw_away_games is null
                or wm.raw_home_games < -1
                or wm.raw_away_games < -1
                or (
                    wm.home_player_1_id is not null
                    and wm.home_player_1_id = wm.away_player_1_id
                )
                then 'Invalid'::text
            else 'Finished'::text
        end as game_state
    from with_round_meta as wm
),

with_format as (
    select
        w.*,
        max(
            case
                when w.game_state = 'Finished'
                    then greatest(w.home_games_won, w.away_games_won)
            end
        ) over (
            partition by
                w.tournament_slug,
                w.stage_idx,
                w.draw_idx,
                coalesce(w.round_idx, -1),
                case
                    when w.is_main_draw_path then 'main'
                    when w.round_code = 'BRONZE' then 'bronze'
                    else 'other'
                end
        ) as round_max_winning_games,
        min(
            case
                when w.game_state = 'Finished'
                    then greatest(w.home_games_won, w.away_games_won)
            end
        ) over (
            partition by
                w.tournament_slug,
                w.stage_idx,
                w.draw_idx,
                coalesce(w.round_idx, -1),
                case
                    when w.is_main_draw_path then 'main'
                    when w.round_code = 'BRONZE' then 'bronze'
                    else 'other'
                end
        ) as round_min_winning_games
    from with_rounds_and_scores as w
),

-- Track player gender across played singles appearances to guard fail-closed
-- against any future cross-gender entry.
player_genders as (
    select
        player_id,
        count(distinct gender_category) as gender_count
    from (
        select
            home_player_1_id as player_id,
            gender_category
        from with_format
        where
            game_state = 'Finished'
            and home_player_1_id is not null

        union all

        select
            away_player_1_id as player_id,
            gender_category
        from with_format
        where
            game_state = 'Finished'
            and away_player_1_id is not null
    ) as pg
    group by player_id
)

select
    case
        when f.is_team_tournament
            then f.match_id || ':' || f.rubber_number::text
        else f.match_id
    end as rubber_id,
    f.match_id as tie_id,
    case
        when f.is_team_tournament then f.match_id
    end as parent_document_code,
    f.match_id,
    f.rubber_number,
    f.source_event_id,
    f.tournament_slug,
    f.tournament_id,
    f.series_slug,
    f.series_name,
    f.event_name,
    f.season,
    f.edition_year,
    f.is_team_tournament as is_team_rubber,
    'singles'::text as discipline,
    f.gender_category,
    f.stage_idx,
    f.draw_idx,
    f.draw_id,
    f.draw_name,
    f.draw_type,
    f.match_round,
    f.match_index,
    f.round_idx,
    f.pos_in_round,
    f.is_main_draw_path,
    f.is_reversed,
    f.round_code,
    case f.round_code
        when 'LEAGUE' then 'League'
        when 'GROUP' then 'Group Stage'
        when 'QUAL' then 'Qualifying'
        when 'PLAYOFF' then 'Play-off'
        when 'R128' then 'Round of 128'
        when 'R64' then 'Round of 64'
        when 'R32' then 'Round of 32'
        when 'R16' then 'Round of 16'
        when 'QF' then 'Quarterfinal'
        when 'SF' then 'Semifinal'
        when 'BRONZE' then 'Bronze Medal Match'
        when 'F' then 'Final'
        else 'Placement Match'
    end as round_name,
    case f.round_code
        when 'LEAGUE' then 'league'
        when 'GROUP' then 'group'
        when 'QUAL' then 'qualifying'
        when 'PLACEMENT' then 'placement'
        else 'knockout'
    end as round_stage,
    case f.round_code
        when 'LEAGUE' then least(10 + coalesce(f.match_round, 0), 39)
        when 'QUAL' then least(10 + coalesce(f.round_idx, 0), 19)
        when 'GROUP' then 20
        when 'R128' then 30
        when 'R64' then 40
        when 'R32' then 50
        when 'R16' then 60
        when 'QF' then 70
        when 'PLAYOFF' then 75
        when 'SF' then 80
        when 'BRONZE' then 85
        when 'F' then 90
        else 110
    end::smallint as round_order,
    f.match_date_local,
    f.start_date_local,
    f.start_date_utc,
    f.venue_name,
    hc.team_name as home_team_name,
    ac.team_name as away_team_name,
    f.home_competitor_id,
    f.away_competitor_id,
    f.home_player_1_id,
    hp.player_name as home_player_1_name,
    f.away_player_1_id,
    ap.player_name as away_player_1_name,
    coalesce(
        f.home_player_1_id = f.away_player_1_id,
        false
    ) as is_self_match,
    (
        coalesce(hpg.gender_count, 0) > 1
        or coalesce(apg.gender_count, 0) > 1
    ) as is_cross_gender,
    f.game_state,
    f.is_walkover,
    f.is_double_walkover,
    case
        when f.is_team_tournament then 5::smallint
        when f.round_max_winning_games = 4 then 7::smallint
        when f.round_max_winning_games = 3 then 5::smallint
        when f.edition_year = 2021 then 7::smallint
        else 5::smallint
    end as best_of,
    case
        when f.is_team_tournament then 'best_of_5'::text
        when f.round_max_winning_games = 4 then 'best_of_7'::text
        when f.round_max_winning_games = 3 then 'best_of_5'::text
        when f.edition_year = 2021 then 'best_of_7'::text
        else 'best_of_5'::text
    end as match_format,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    null::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    f.round_max_winning_games,
    f.round_min_winning_games,
    case
        when f.is_walkover then 'WO'::text
        when f.home_games_won is not null and f.away_games_won is not null
            then f.home_games_won::text || '-' || f.away_games_won::text
    end as overall_score_raw,
    f.home_games_won,
    f.away_games_won,
    case
        when f.is_double_walkover then null::smallint
        when f.is_walkover and f.raw_home_games = -1 and coalesce(f.raw_away_games, -1) >= 0
            then 2::smallint
        when f.is_walkover and f.raw_away_games = -1 and coalesce(f.raw_home_games, -1) >= 0
            then 1::smallint
        when not f.is_walkover and f.home_games_won > f.away_games_won then 1::smallint
        when not f.is_walkover and f.away_games_won > f.home_games_won then 2::smallint
    end as winner_side
from with_format as f
left join competitor_teams as hc
    on
        f.tournament_slug = hc.tournament_slug
        and f.home_competitor_id = hc.competitor_id
left join competitor_teams as ac
    on
        f.tournament_slug = ac.tournament_slug
        and f.away_competitor_id = ac.competitor_id
left join player_names_by_tournament as hp
    on
        f.tournament_slug = hp.tournament_slug
        and f.home_player_1_id = hp.player_id
left join player_names_by_tournament as ap
    on
        f.tournament_slug = ap.tournament_slug
        and f.away_player_1_id = ap.player_id
left join player_genders as hpg
    on f.home_player_1_id = hpg.player_id
left join player_genders as apg
    on f.away_player_1_id = apg.player_id
