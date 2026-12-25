-- Staged British Clubs League Premier individual rubbers (1 row per rubber
-- inside a landed tie match card: 6 singles + 1 doubles in Senior Premier,
-- 6 singles in Women's Premier).
-- Side assignment strictly matches each player's entrantId against the parent
-- tie's home_entrant_id and away_entrant_id (never relying on array order).
with sets_raw as (
    select
        mr.match_id::text as tie_id,
        mr.match_id as upstream_match_id,
        mr.division_id,
        mr.competition_id,
        mr.competition_group,
        mr.season,
        mr.season_start_year,
        'premier-' || mr.season as source_event_id,
        {{ jsonb_safe_int('s.value', 'id') }} as upstream_set_id,
        coalesce({{ jsonb_safe_int('s.value', 'ordering') }} + 1, s.set_ord::integer)::smallint
            as rubber_number,
        {{ jsonb_safe_int('s.value', 'homeScore') }}::smallint as home_games_won,
        {{ jsonb_safe_int('s.value', 'awayScore') }}::smallint as away_games_won,
        s.value as set_json,
        t.division_stage,
        t.division_name,
        t.match_start_utc,
        t.match_datetime_local,
        t.match_date_local,
        t.venue_name,
        t.home_entrant_id,
        t.home_team_id,
        t.home_team_name,
        t.away_entrant_id,
        t.away_team_id,
        t.away_team_name,
        t.is_tie_forfeit,
        t.is_tie_abandoned,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order
    from {{ source('uk', 'matches_raw') }} as mr
    inner join {{ ref('stg_uk__ties') }} as t
        on mr.match_id = t.upstream_match_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'sets') = 'array'
                    then mr.payload -> 'sets'
                else '[]'::jsonb
            end
        ) with ordinality as s (value, set_ord)
    where jsonb_typeof(s.value) = 'object'
),

set_players as (
    select
        sr.tie_id || ':' || sr.rubber_number::text as rubber_id,
        case
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = sr.home_entrant_id then 'home'
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = sr.away_entrant_id then 'away'
        end as side,
        nullif(lower(btrim(p.value ->> 'userId')), '') as player_id,
        nullif(
            btrim(
                coalesce(
                    nullif(btrim(p.value ->> 'printoutName'), ''),
                    p.value ->> 'name'
                )
            ),
            ''
        ) as player_name,
        (nullif(btrim(p.value ->> 'scratch'), '') is not null) as is_scratch,
        (nullif(btrim(p.value ->> 'forfeit'), '') is not null) as is_forfeit,
        coalesce({{ jsonb_safe_int('p.value', 'doublesPairOrdering') }}, p.p_ord::integer)
            as slot_ord
    from sets_raw as sr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.set_json -> 'players') = 'array'
                    then sr.set_json -> 'players'
                else '[]'::jsonb
            end
        ) with ordinality as p (value, p_ord)
    where jsonb_typeof(p.value) = 'object'
),

side_players_ranked as (
    select
        rubber_id,
        side,
        player_id,
        player_name,
        is_scratch,
        is_forfeit,
        row_number() over (
            partition by rubber_id, side
            order by slot_ord asc, player_id asc nulls last, player_name asc nulls last
        ) as side_slot
    from set_players
    where side is not null
),

rubber_sides as (
    select
        rubber_id,
        count(*) filter (where side = 'home')::smallint as home_slot_count,
        count(*) filter (where side = 'away')::smallint as away_slot_count,
        max(player_id) filter (where side = 'home' and side_slot = 1)
            as home_player_1_id,
        max(player_name) filter (where side = 'home' and side_slot = 1)
            as home_player_1_name,
        max(player_id) filter (where side = 'home' and side_slot = 2)
            as home_player_2_id,
        max(player_name) filter (where side = 'home' and side_slot = 2)
            as home_player_2_name,
        max(player_id) filter (where side = 'away' and side_slot = 1)
            as away_player_1_id,
        max(player_name) filter (where side = 'away' and side_slot = 1)
            as away_player_1_name,
        max(player_id) filter (where side = 'away' and side_slot = 2)
            as away_player_2_id,
        max(player_name) filter (where side = 'away' and side_slot = 2)
            as away_player_2_name,
        coalesce(bool_or(is_scratch) filter (where side = 'home'), false)
            as home_scratch,
        coalesce(bool_or(is_scratch) filter (where side = 'away'), false)
            as away_scratch,
        coalesce(bool_or(is_forfeit) filter (where side = 'home'), false)
            as home_forfeit,
        coalesce(bool_or(is_forfeit) filter (where side = 'away'), false)
            as away_forfeit
    from side_players_ranked
    group by rubber_id
),

game_agg as (
    select
        rubber_id,
        count(*)::smallint as games_count,
        string_agg(
            home_points::text || '-' || away_points::text,
            ','
            order by game_number asc
        ) as results_game_scores,
        bool_or(home_points > 0 and away_points > 0) as has_partial_played_game
    from {{ ref('stg_uk__games') }}
    group by rubber_id
),

partial_games as (
    select
        sr.tie_id || ':' || sr.rubber_number::text as rubber_id,
        count(*) filter (
            where ({{ jsonb_safe_int('g.value', 'home') }} is null)
            <> ({{ jsonb_safe_int('g.value', 'away') }} is null)
        )::smallint as partial_games_count
    from sets_raw as sr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(sr.set_json -> 'games') = 'array'
                    then sr.set_json -> 'games'
                else '[]'::jsonb
            end
        ) as g (value)
    where jsonb_typeof(g.value) = 'object'
    group by sr.tie_id || ':' || sr.rubber_number::text
)

select
    sr.tie_id || ':' || sr.rubber_number::text as rubber_id,
    sr.tie_id,
    sr.upstream_match_id,
    sr.upstream_set_id,
    sr.division_id,
    sr.competition_id,
    sr.competition_group,
    sr.season,
    sr.season_start_year,
    sr.source_event_id,
    sr.division_stage,
    sr.division_name,
    sr.rubber_number,
    case
        when rs.home_slot_count = 1 and rs.away_slot_count = 1 then 'singles'::text
        when rs.home_slot_count = 2 and rs.away_slot_count = 2 then 'doubles'::text
    end as discipline,
    'Finished'::text as game_state,
    sr.match_start_utc,
    sr.match_datetime_local,
    sr.match_date_local,
    sr.venue_name,
    sr.home_team_id,
    sr.home_team_name,
    sr.away_team_id,
    sr.away_team_name,
    rs.home_player_1_id,
    rs.home_player_1_name,
    p_h1.gender as home_player_1_gender,
    rs.home_player_2_id,
    rs.home_player_2_name,
    p_h2.gender as home_player_2_gender,
    rs.away_player_1_id,
    rs.away_player_1_name,
    p_a1.gender as away_player_1_gender,
    rs.away_player_2_id,
    rs.away_player_2_name,
    p_a2.gender as away_player_2_gender,
    case
        when
            rs.home_slot_count = 1
            and rs.away_slot_count = 1
            and p_h1.gender is not null
            and p_a1.gender is not null
            and p_h1.gender <> p_a1.gender
            then true
        when
            rs.home_slot_count = 2
            and rs.away_slot_count = 2
            and (
                (
                    p_h1.gender = 'M'
                    and p_h2.gender = 'M'
                    and (p_a1.gender = 'F' or p_a2.gender = 'F')
                )
                or (
                    p_h1.gender = 'F'
                    and p_h2.gender = 'F'
                    and (p_a1.gender = 'M' or p_a2.gender = 'M')
                )
                or (
                    p_a1.gender = 'M'
                    and p_a2.gender = 'M'
                    and (p_h1.gender = 'F' or p_h2.gender = 'F')
                )
                or (
                    p_a1.gender = 'F'
                    and p_a2.gender = 'F'
                    and (p_h1.gender = 'M' or p_h2.gender = 'M')
                )
            )
            then true
        else false
    end as is_cross_gender,
    case
        when
            rs.home_slot_count = 1
            and rs.away_slot_count = 1
            and p_h1.gender is not null
            and p_a1.gender is not null
            then
                case
                    when p_h1.gender = 'M' and p_a1.gender = 'M' then 'men'::text
                    when p_h1.gender = 'F' and p_a1.gender = 'F' then 'women'::text
                    else 'mixed'::text
                end
        when
            rs.home_slot_count = 2
            and rs.away_slot_count = 2
            and p_h1.gender is not null
            and p_h2.gender is not null
            and p_a1.gender is not null
            and p_a2.gender is not null
            then
                case
                    when
                        p_h1.gender = 'M'
                        and p_h2.gender = 'M'
                        and p_a1.gender = 'M'
                        and p_a2.gender = 'M'
                        then 'men'::text
                    when
                        p_h1.gender = 'F'
                        and p_h2.gender = 'F'
                        and p_a1.gender = 'F'
                        and p_a2.gender = 'F'
                        then 'women'::text
                    else 'mixed'::text
                end
        when sr.competition_group = 'women_premier' then 'women'::text
        else 'men'::text
    end as gender_category,
    sr.home_games_won,
    sr.away_games_won,
    case
        when sr.home_games_won > sr.away_games_won then 'Home'::text
        when sr.away_games_won > sr.home_games_won then 'Away'::text
    end as winner_side,
    coalesce(ga.games_count, 0)::smallint as games_count,
    coalesce(pg.partial_games_count, 0)::smallint as partial_games_count,
    ga.results_game_scores,
    coalesce(ga.has_partial_played_game, false) as has_partial_played_game,
    coalesce(rs.home_scratch, false) as home_scratch,
    coalesce(rs.away_scratch, false) as away_scratch,
    coalesce(rs.home_scratch, false) or coalesce(rs.away_scratch, false) as is_scratch,
    coalesce(rs.home_forfeit, false) as home_forfeit,
    coalesce(rs.away_forfeit, false) as away_forfeit,
    sr.is_tie_forfeit
    or coalesce(rs.home_forfeit, false)
    or coalesce(rs.away_forfeit, false) as is_forfeit,
    sr.is_tie_abandoned,
    sr.raw_round_token,
    sr.round_code,
    sr.round_name,
    sr.round_stage,
    sr.round_order,
    'best_of_5'::text as match_format,
    5::smallint as best_of,
    null::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    2::smallint as advantage_per_game,
    null::smallint as sudden_death_point,
    'standard'::text as decider_game_rule
from sets_raw as sr
left join rubber_sides as rs
    on sr.tie_id || ':' || sr.rubber_number::text = rs.rubber_id
left join game_agg as ga
    on sr.tie_id || ':' || sr.rubber_number::text = ga.rubber_id
left join partial_games as pg
    on sr.tie_id || ':' || sr.rubber_number::text = pg.rubber_id
left join {{ ref('stg_uk__players') }} as p_h1
    on rs.home_player_1_id = p_h1.player_id
left join {{ ref('stg_uk__players') }} as p_h2
    on rs.home_player_2_id = p_h2.player_id
left join {{ ref('stg_uk__players') }} as p_a1
    on rs.away_player_1_id = p_a1.player_id
left join {{ ref('stg_uk__players') }} as p_a2
    on rs.away_player_2_id = p_a2.player_id
