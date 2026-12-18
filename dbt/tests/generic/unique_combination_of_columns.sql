{% test unique_combination_of_columns(model, combination_of_columns) %}
    {%- if (
        not combination_of_columns
        or combination_of_columns is string
        or combination_of_columns is not sequence
    ) -%}
        {{ exceptions.raise_compiler_error(
            "unique_combination_of_columns requires a non-empty list of column names."
        ) }}
    {%- endif -%}
    {%- set columns_sql = combination_of_columns | join(',\n    ') -%}

select
    {{ columns_sql }},
    count(*) as row_count
from {{ model }}
group by
    {{ columns_sql }}
having count(*) > 1
{% endtest %}
