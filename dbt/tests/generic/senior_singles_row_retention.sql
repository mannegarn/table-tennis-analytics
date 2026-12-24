{% test senior_singles_row_retention(
    model,
    staging_rubbers_model,
    tie_id_column,
    rubber_ordinal_column,
    require_assigned_players=true,
    exclude_cross_gender=false
) %}
    {%- if not staging_rubbers_model or staging_rubbers_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_row_retention requires a non-empty staging_rubbers_model."
        ) }}
    {%- endif -%}
    {%- if not tie_id_column or tie_id_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_row_retention requires a non-empty tie_id_column."
        ) }}
    {%- endif -%}
    {%- if not rubber_ordinal_column or rubber_ordinal_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_row_retention requires a non-empty rubber_ordinal_column."
        ) }}
    {%- endif -%}
    {%- if exclude_cross_gender is not boolean -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_row_retention exclude_cross_gender must be a boolean."
        ) }}
    {%- endif -%}

select
    r.rubber_id,
    r.{{ tie_id_column }},
    r.season,
    r.{{ rubber_ordinal_column }}
from {{ ref(staging_rubbers_model) }} as r
left join {{ model }} as s
    on r.rubber_id = s.rubber_id
where
    r.discipline = 'singles'
    and r.game_state = 'Finished'
    {%- if require_assigned_players %}
    and r.home_player_1_id is not null
    and r.away_player_1_id is not null
    {%- endif %}
{%- if exclude_cross_gender %}
    and r.is_cross_gender is distinct from true
    {%- endif %}
    and s.rubber_id is null
{% endtest %}
