{% macro excluded_mart_event_families(source_system) -%}
    {%- set exclusions = var('excluded_mart_event_families', {}) -%}
    {%- if exclusions is mapping -%}
        {{ return(exclusions.get(source_system, [])) }}
    {%- endif -%}
    {{ return([]) }}
{%- endmacro %}

{% macro is_excluded_mart_event_family(source_system, event_family_expr) -%}
    {%- set families = excluded_mart_event_families(source_system) -%}
    {%- if families | length == 0 -%}
        false
    {%- else -%}
        coalesce(
            {{ event_family_expr }} in (
        {%- for family in families %}
                '{{ family | replace("'", "''") }}'{% if not loop.last %},{% endif %}
        {%- endfor %}
            ),
            false
        )
    {%- endif -%}
{%- endmacro %}

{% macro excluded_mart_round_stages(source_system) -%}
    {%- set exclusions = var('excluded_mart_round_stages', {}) -%}
    {%- if exclusions is mapping -%}
        {{ return(exclusions.get(source_system, [])) }}
    {%- endif -%}
    {{ return([]) }}
{%- endmacro %}

{% macro is_excluded_mart_round_stage(source_system, round_stage_expr) -%}
    {%- set stages = excluded_mart_round_stages(source_system) -%}
    {%- if stages | length == 0 -%}
        false
    {%- else -%}
        coalesce(
            {{ round_stage_expr }} in (
        {%- for stage in stages %}
                '{{ stage | replace("'", "''") }}'{% if not loop.last %},{% endif %}
        {%- endfor %}
            ),
            false
        )
    {%- endif -%}
{%- endmacro %}
