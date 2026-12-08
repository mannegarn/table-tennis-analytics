{{ config(
    alias='fct_player_match_point_stats',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk, player_sk)",
        "create index on {{ this }} (player_sk)",
        "analyze {{ this }}",
    ],
) }}

-- Per-player, per-match serve and receive point totals for played German TTBL
-- Men senior singles matches (2 rows per tracked match).
-- Handles DecrementPoint rollbacks, tablet retransmission duplicates on
-- (match_sk, set_number, home_points, away_points), pre-match Substitutions
-- (score-delta winner_side before actor_player_sk), and server derivation via
-- is_ace_point / is_server_error_point with EventSetStart 2-serve fallback.
with played_matches as materialized (
    select
        match_sk,
        event_sk,
        p1_player_sk,
        p2_player_sk,
        gender_category,
        best_of,
        is_rating_eligible,
        points_won_p1,
        points_won_p2
    from {{ ref('ttbl__fct_senior_singles_matches') }}
    where
        has_result
        and not is_default_result
        and result_type = 'played'
        and p1_player_sk is not null
        and p2_player_sk is not null
),

set_starts_ranked as (
    select
        su.match_sk,
        su.set_number,
        case
            when su.actor_player_sk = fm.p1_player_sk then 1::smallint
            when su.actor_player_sk = fm.p2_player_sk then 2::smallint
        end as start_server,
        row_number() over (
            partition by su.match_sk, su.set_number
            order by su.sequence_ord desc
        ) as rn
    from {{ ref('ttbl__fct_scoring_updates') }} as su
    inner join played_matches as fm
        on su.match_sk = fm.match_sk
    where
        su.event_type in ('EventSetStart', 'EventService')
        and su.home_points = 0
        and su.away_points = 0
        and su.set_number between 1 and 5
        and su.actor_player_sk in (fm.p1_player_sk, fm.p2_player_sk)
),

set_opening_servers as (
    select
        match_sk,
        set_number,
        start_server
    from set_starts_ranked
    where rn = 1
),

base_events as materialized (
    select
        su.match_sk,
        su.set_number,
        su.sequence_ord,
        su.event_type,
        su.home_points,
        su.away_points,
        su.actor_player_sk,
        su.is_ace_point,
        su.is_server_error_point,
        fm.p1_player_sk,
        fm.p2_player_sk
    from {{ ref('ttbl__fct_scoring_updates') }} as su
    inner join played_matches as fm
        on su.match_sk = fm.match_sk
    where
        su.event_type in ('Point', 'DecrementPoint')
        and su.home_points is not null
        and su.away_points is not null
        and su.set_number between 1 and 5
),

surviving_pts as (
    select p.*
    from base_events as p
    where
        p.event_type = 'Point'
        and not exists (
            select 1
            from base_events as d
            where
                d.match_sk = p.match_sk
                and d.set_number = p.set_number
                and d.event_type = 'DecrementPoint'
                and d.sequence_ord > p.sequence_ord
                and (
                    d.home_points < p.home_points
                    or d.away_points < p.away_points
                )
        )
),

deduped_pts as (
    select
        *,
        row_number() over (
            partition by match_sk, set_number, home_points, away_points
            order by sequence_ord asc
        ) as rn
    from surviving_pts
),

ordered_pts as (
    select
        d.match_sk,
        d.set_number,
        d.home_points,
        d.away_points,
        d.actor_player_sk,
        d.is_ace_point,
        d.is_server_error_point,
        d.p1_player_sk,
        d.p2_player_sk,
        ss.start_server,
        coalesce(
            lag(d.home_points) over (
                partition by d.match_sk, d.set_number
                order by d.sequence_ord asc
            ),
            0
        ) as prev_h,
        coalesce(
            lag(d.away_points) over (
                partition by d.match_sk, d.set_number
                order by d.sequence_ord asc
            ),
            0
        ) as prev_a
    from deduped_pts as d
    left join set_opening_servers as ss
        on
            d.match_sk = ss.match_sk
            and d.set_number = ss.set_number
    where d.rn = 1
),

classified_pts as (
    select
        match_sk,
        home_points,
        away_points,
        is_ace_point,
        is_server_error_point,
        start_server,
        (home_points + away_points - 1) as total_prev,
        case
            when home_points > prev_h and away_points = prev_a then 1::smallint
            when away_points > prev_a and home_points = prev_h then 2::smallint
            when actor_player_sk = p1_player_sk then 1::smallint
            when actor_player_sk = p2_player_sk then 2::smallint
        end as winner_side
    from ordered_pts
),

resolved_pts as (
    select
        match_sk,
        winner_side,
        case
            when
                winner_side in (1, 2)
                and is_ace_point is true
                and is_server_error_point is false
                then winner_side
            when
                winner_side in (1, 2)
                and is_ace_point is false
                and is_server_error_point is true
                then (3 - winner_side)::smallint
            when start_server is not null and total_prev >= 0
                then
                    case
                        when
                            (
                                case
                                    when total_prev < 20 then (total_prev / 2)
                                    else (10 + total_prev - 20)
                                end
                            ) % 2 = 0
                            then start_server
                        else (3 - start_server)::smallint
                    end
        end as server_side
    from classified_pts
),

match_agg as materialized (
    select
        fm.match_sk,
        fm.event_sk,
        fm.p1_player_sk,
        fm.p2_player_sk,
        fm.gender_category,
        fm.best_of,
        fm.is_rating_eligible,
        fm.points_won_p1,
        fm.points_won_p2,
        count(*)::smallint as total_points,
        count(*) filter (where r.winner_side = 1)::smallint as p1_won,
        count(*) filter (where r.winner_side = 2)::smallint as p2_won,
        count(*) filter (where r.server_side = 1)::smallint as p1_serve_points,
        count(*) filter (where r.server_side = 1 and r.winner_side = 1)::smallint as p1_serve_won,
        count(*) filter (where r.server_side = 2)::smallint as p2_serve_points,
        count(*) filter (where r.server_side = 2 and r.winner_side = 2)::smallint as p2_serve_won
    from played_matches as fm
    inner join resolved_pts as r
        on fm.match_sk = r.match_sk
    where
        r.winner_side in (1, 2)
        and r.server_side in (1, 2)
    group by
        fm.match_sk,
        fm.event_sk,
        fm.p1_player_sk,
        fm.p2_player_sk,
        fm.gender_category,
        fm.best_of,
        fm.is_rating_eligible,
        fm.points_won_p1,
        fm.points_won_p2
    having count(*) > 0
)

select
    match_sk,
    event_sk,
    p1_player_sk as player_sk,
    p2_player_sk as opponent_player_sk,
    1::smallint as player_side,
    'ttbl'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    false as has_6_6_decider,
    false as has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p1_won as points_won,
    p2_won as points_lost,
    p1_serve_points as serve_points,
    p1_serve_won as serve_won,
    (p1_serve_points - p1_serve_won)::smallint as serve_lost,
    p2_serve_points as receive_points,
    (p2_serve_points - p2_serve_won)::smallint as receive_won,
    p2_serve_won as receive_lost
from match_agg

union all

select
    match_sk,
    event_sk,
    p2_player_sk as player_sk,
    p1_player_sk as opponent_player_sk,
    2::smallint as player_side,
    'ttbl'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    false as has_6_6_decider,
    false as has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p2_won as points_won,
    p1_won as points_lost,
    p2_serve_points as serve_points,
    p2_serve_won as serve_won,
    (p2_serve_points - p2_serve_won)::smallint as serve_lost,
    p1_serve_points as receive_points,
    (p1_serve_points - p1_serve_won)::smallint as receive_won,
    p1_serve_won as receive_lost
from match_agg
