select
    match_sk,
    event_sk,
    player_sk,
    opponent_player_sk,
    player_side,
    source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    has_6_6_decider,
    has_sudden_death_11_10,
    is_point_log_complete,
    points_played,
    points_won,
    points_lost,
    serve_points,
    serve_won,
    serve_lost,
    receive_points,
    receive_won,
    receive_lost
from {{ ref('wtt__fct_player_match_point_stats') }}

union all

select
    match_sk,
    event_sk,
    player_sk,
    opponent_player_sk,
    player_side,
    source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    has_6_6_decider,
    has_sudden_death_11_10,
    is_point_log_complete,
    points_played,
    points_won,
    points_lost,
    serve_points,
    serve_won,
    serve_lost,
    receive_points,
    receive_won,
    receive_lost
from {{ ref('ttbl__fct_player_match_point_stats') }}

union all

select
    match_sk,
    event_sk,
    player_sk,
    opponent_player_sk,
    player_side,
    source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    has_6_6_decider,
    has_sudden_death_11_10,
    is_point_log_complete,
    points_played,
    points_won,
    points_lost,
    serve_points,
    serve_won,
    serve_lost,
    receive_points,
    receive_won,
    receive_lost
from {{ ref('tleague__fct_player_match_point_stats') }}
