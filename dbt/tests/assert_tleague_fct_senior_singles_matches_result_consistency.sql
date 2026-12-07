-- Verify winner/loser/defaulting player surrogate keys and natural IDs are
-- internally consistent on tleague__fct_senior_singles_matches.
select
    match_sk,
    document_code,
    winner_side,
    defaulting_side,
    p1_player_sk,
    p2_player_sk,
    winner_player_sk,
    loser_player_sk,
    defaulting_player_sk
from {{ ref('tleague__fct_senior_singles_matches') }}
where
    (
        winner_side = 1
        and (
            winner_player_sk is distinct from p1_player_sk
            or loser_player_sk is distinct from p2_player_sk
            or winner_player_id is distinct from p1_player_id
            or loser_player_id is distinct from p2_player_id
        )
    )
    or (
        winner_side = 2
        and (
            winner_player_sk is distinct from p2_player_sk
            or loser_player_sk is distinct from p1_player_sk
            or winner_player_id is distinct from p2_player_id
            or loser_player_id is distinct from p1_player_id
        )
    )
    or (
        winner_side is null
        and (
            winner_player_sk is not null
            or loser_player_sk is not null
            or winner_player_id is not null
            or loser_player_id is not null
            or defaulting_side is not null
            or defaulting_player_sk is not null
            or defaulting_player_id is not null
        )
    )
    or (
        defaulting_side = 1
        and (
            defaulting_player_sk is distinct from p1_player_sk
            or defaulting_player_id is distinct from p1_player_id
        )
    )
    or (
        defaulting_side = 2
        and (
            defaulting_player_sk is distinct from p2_player_sk
            or defaulting_player_id is distinct from p2_player_id
        )
    )
    or (
        defaulting_side is null
        and (defaulting_player_sk is not null or defaulting_player_id is not null)
    )
