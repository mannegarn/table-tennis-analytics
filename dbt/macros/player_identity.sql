{% macro player_identity_sources() -%}
    {{
        return([
            'ttbl', 'ttbl_damen', 'tleague', 'ettu',
            'pl_superliga', 'mltt', 'jtta', 'uk', 'china', 'sweden',
            'results_ittf', 'utt', 'ukraine', 'russia', 'korea', 'spain',
            'multisport', 'germany_dm', 'usa',
        ])
    }}
{%- endmacro %}

{% macro player_identity_source_ranks() %}
    {% set sources = player_identity_sources() %}
    {% for src in sources %}
        select
            '{{ src }}'::text as source_system,
            {{ loop.index }}::smallint as source_priority
        {% if not loop.last %}
        union all
        {% endif %}
    {% endfor %}
{% endmacro %}
