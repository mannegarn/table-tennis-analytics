{% test senior_singles_result_consistency(
    model,
    expected_winning_games=none,
    ineligible_flag_columns=none,
    require_defaulting_side_without_winner=false
) %}
    {%- if expected_winning_games is not none and (
        expected_winning_games is not integer
        or expected_winning_games is boolean
        or expected_winning_games < 1
    ) -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_result_consistency expected_winning_games must be a positive integer."
        ) }}
    {%- endif -%}
    {%- if ineligible_flag_columns is not none and (
        ineligible_flag_columns is string
        or ineligible_flag_columns is not sequence
    ) -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_result_consistency ineligible_flag_columns must be a list of columns."
        ) }}
    {%- endif -%}
    {%- set ineligible_cols = ineligible_flag_columns or [] -%}

select
    rubber_id,
    season,
    coalesce(
        start_date_local::date,
        (start_date_utc at time zone 'UTC')::date
    ) as match_date,
    rubber_number,
    p1_player_name,
    p2_player_name,
    result_code,
    result_type,
    is_default_result,
    is_rating_eligible,
    winner_side,
    defaulting_side,
    games_won_p1,
    games_won_p2,
    derived_games_p1,
    derived_games_p2,
    points_won_p1,
    points_won_p2,
    has_score_anomaly,
    has_invalid_game_score
from {{ model }}
where
    has_score_anomaly is distinct from false
    or has_invalid_game_score is distinct from false
    or is_default_result is null
    {%- for col in ineligible_cols %}
    or {{ col }} is null
    or ({{ col }} and is_rating_eligible is distinct from false)
    {%- endfor %}
    or (
        result_type = 'played'
        and (
    {%- if ineligible_cols %}
            (
                {%- for col in ineligible_cols %}
                not {{ col }}
                and
                {%- endfor %}
                is_rating_eligible is distinct from true
            )
            {%- else %}
            is_rating_eligible is distinct from true
            {%- endif %}
            or winner_side is null
            or defaulting_side is not null
            or games_won_p1 is null
            or games_won_p2 is null
    {%- if expected_winning_games is not none %}
            or greatest(games_won_p1, games_won_p2) <> {{ expected_winning_games }}
            or least(games_won_p1, games_won_p2) not between 0 and {{ expected_winning_games - 1 }}
            {%- endif %}
            or (
                (derived_games_p1 is not null or derived_games_p2 is not null)
                and (
                    derived_games_p1 is distinct from games_won_p1
                    or derived_games_p2 is distinct from games_won_p2
                    or points_won_p1 is null
                    or points_won_p2 is null
                )
            )
        )
    )
    or (
        result_type = 'draw'
        and (
    {%- if ineligible_cols %}
            (
                {%- for col in ineligible_cols %}
                not {{ col }}
                and
                {%- endfor %}
                is_rating_eligible is distinct from true
            )
            {%- else %}
            is_rating_eligible is distinct from true
            {%- endif %}
            or winner_side is not null
            or defaulting_side is not null
            or games_won_p1 is null
            or games_won_p2 is null
            or games_won_p1 <> games_won_p2
            or (
                (derived_games_p1 is not null or derived_games_p2 is not null)
                and (
                    derived_games_p1 is distinct from games_won_p1
                    or derived_games_p2 is distinct from games_won_p2
                    or points_won_p1 is null
                    or points_won_p2 is null
                )
            )
        )
    )
    or (
        is_default_result
        and (
            is_rating_eligible is distinct from false
            or games_won_p1 is not null
            or games_won_p2 is not null
            or derived_games_p1 is not null
            or derived_games_p2 is not null
            or points_won_p1 is not null
            or points_won_p2 is not null
{%- if require_defaulting_side_without_winner %}
            or defaulting_side is null
            {%- else %}
            or (winner_side is not null and defaulting_side is null)
            {%- endif %}
        )
    )
{% endtest %}
