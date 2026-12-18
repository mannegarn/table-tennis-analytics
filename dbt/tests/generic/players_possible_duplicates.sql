{% test players_possible_duplicates(
    model,
    id_column,
    name_column,
    gender_column=none,
    dob_column=none,
    country_column=none,
    extra_exact_name_column=none
) %}
    {%- if not id_column or id_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "players_possible_duplicates requires a non-empty id_column."
        ) }}
    {%- endif -%}
    {%- if not name_column or name_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "players_possible_duplicates requires a non-empty name_column."
        ) }}
    {%- endif -%}
    {%- if (dob_column is none) != (country_column is none) -%}
        {{ exceptions.raise_compiler_error(
            "players_possible_duplicates requires both dob_column and country_column together."
        ) }}
    {%- endif -%}

with normalized as materialized (
    select
        {{ id_column }} as player_id,
        {{ name_column }} as player_name,
    {%- if gender_column is not none %}
        {{ gender_column }} as player_gender,
        {%- endif %}
    {%- if dob_column is not none %}
        {{ dob_column }} as player_dob,
        {{ country_column }} as player_country,
        {%- endif %}
    {%- if extra_exact_name_column is not none %}
        {{ extra_exact_name_column }} as player_extra_name,
        {%- endif %}
        case
            when {{ name_column }} is not null
                then {{ normalize_player_name_tokens(name_column) }}
        end as sorted_name_tokens
    from {{ model }}
)

select
    p1.player_id as player_1_id,
    p1.player_name as player_1_name,
    p2.player_id as player_2_id,
    p2.player_name as player_2_name
    {%- if gender_column is not none %},
    p1.player_gender as gender
    {%- endif %}
    {%- if dob_column is not none %},
    p1.player_dob as player_1_dob,
    p2.player_dob as player_2_dob,
    p1.player_country as player_1_country,
    p2.player_country as player_2_country
    {%- endif %}
    {%- if extra_exact_name_column is not none %},
    p1.player_extra_name as player_1_extra_name,
    p2.player_extra_name as player_2_extra_name
    {%- endif %}
from normalized as p1
inner join normalized as p2
    on
        p1.player_id < p2.player_id
    {%- if gender_column is not none %}
        and p1.player_gender = p2.player_gender
        {%- endif %}
where
    (
        p1.sorted_name_tokens is not null
        and p1.sorted_name_tokens = p2.sorted_name_tokens
    )
    {%- if extra_exact_name_column is not none %}
    or (
        p1.player_extra_name is not null
        and p1.player_extra_name = p2.player_extra_name
    )
    {%- endif %}
    {%- if dob_column is not none %}
    or (
        p1.player_dob is not null
        and p1.player_dob = p2.player_dob
        and p1.player_country is not null
        and p1.player_country = p2.player_country
    )
    {%- endif %}
{% endtest %}
