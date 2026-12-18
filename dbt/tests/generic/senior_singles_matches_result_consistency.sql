{% test senior_singles_matches_result_consistency(model) -%}
select
    match_sk,
    source_event_id,
    document_code,
    result_type,
    is_default_result,
    is_rating_eligible,
    winner_side,
    defaulting_side,
    p1_player_sk,
    p2_player_sk,
    winner_player_sk,
    loser_player_sk,
    defaulting_player_sk
from {{ model }}
where
    (
        winner_side is not null
        and winner_side not in (1, 2)
    )
    or (
        defaulting_side is not null
        and defaulting_side not in (1, 2)
    )
    or is_default_result is null
    or (
        winner_side = 1
        and (
            winner_player_sk is null
            or loser_player_sk is null
            or winner_player_sk is distinct from p1_player_sk
            or loser_player_sk is distinct from p2_player_sk
            or winner_player_id is distinct from p1_player_id
            or loser_player_id is distinct from p2_player_id
        )
    )
    or (
        winner_side = 2
        and (
            winner_player_sk is null
            or loser_player_sk is null
            or winner_player_sk is distinct from p2_player_sk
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
            defaulting_player_sk is null
            or defaulting_player_sk is distinct from p1_player_sk
            or defaulting_player_id is distinct from p1_player_id
        )
    )
    or (
        defaulting_side = 2
        and (
            defaulting_player_sk is null
            or defaulting_player_sk is distinct from p2_player_sk
            or defaulting_player_id is distinct from p2_player_id
        )
    )
    or (
        defaulting_side is null
        and (
            defaulting_player_sk is not null
            or defaulting_player_id is not null
        )
    )
    or (
        is_default_result
        and (
            games_won_p1 is not null
            or games_won_p2 is not null
            or points_won_p1 is not null
            or points_won_p2 is not null
            or is_rating_eligible is distinct from false
            or (
                winner_side is not null
                and (
                    defaulting_side is distinct from (3 - winner_side)
                    or defaulting_player_sk is distinct from loser_player_sk
                    or defaulting_player_id is distinct from loser_player_id
                )
            )
        )
    )
    or (
        not is_default_result
        and (
            defaulting_side is not null
            or defaulting_player_sk is not null
            or defaulting_player_id is not null
        )
    )
    or (
        result_type = 'draw'
        and (
            winner_side is not null
            or games_won_p1 is null
            or games_won_p2 is null
            or games_won_p1 <> games_won_p2
        )
    )
{% endtest %}
