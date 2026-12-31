select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('wtt__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('ttbl__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('ttbl_damen__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('tleague__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('ettu__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('pl_superliga__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('mltt__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('jtta__fct_senior_singles_games') }}
where not is_mart_excluded

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('uk__fct_senior_singles_games') }}
where not is_mart_excluded

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('china__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('sweden__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('results_ittf__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('utt__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('russia__fct_senior_singles_games') }}
where not is_mart_excluded

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('korea__fct_senior_singles_games') }}
where not is_mart_excluded

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('spain__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('multisport__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('germany_dm__fct_senior_singles_games') }}

union all

select
    match_sk,
    game_number,
    p1_points,
    p2_points,
    starting_points,
    p1_points_played,
    p2_points_played,
    point_margin,
    winner_side,
    is_valid_game_score,
    is_rating_eligible
from {{ ref('usa__fct_senior_singles_games') }}
where not is_mart_excluded
