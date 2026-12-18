{% test senior_singles_matches_scope(
    model,
    dim_matches_model,
    expected_source_system=none,
    expected_gender_category=none,
    check_no_bye=false,
    extra_where=none
) %}
    {%- if not dim_matches_model or dim_matches_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_matches_scope requires a non-empty dim_matches_model string."
        ) }}
    {%- endif -%}

select
    fm.match_sk,
    fm.source_event_id,
    fm.document_code,
    fm.source_system,
    fm.p1_player_sk,
    fm.p2_player_sk,
    dm.discipline,
    dm.gender_category,
    dm.age_category,
    dm.is_youth,
    dm.is_para,
    dm.is_live,
    dm.result_status
from {{ model }} as fm
inner join {{ ref(dim_matches_model) }} as dm
    on fm.match_sk = dm.match_sk
where
    dm.discipline is distinct from 'singles'
    or dm.age_category is distinct from 'senior'
    or dm.is_youth is distinct from false
    or dm.is_para is distinct from false
    or dm.is_live is distinct from false
    or dm.result_status is distinct from 'OFFICIAL'
    or fm.p1_player_sk = fm.p2_player_sk
    {%- if expected_source_system is not none %}
    or fm.source_system is distinct from '{{ expected_source_system }}'
    {%- endif %}
    {%- if expected_gender_category is not none %}
    or dm.gender_category is distinct from '{{ expected_gender_category }}'
    {%- endif %}
    {%- if check_no_bye %}
    or fm.p1_player_name ilike 'bye'
    or fm.p2_player_name ilike 'bye'
    {%- endif %}
    {%- if extra_where is not none %}
    or ({{ extra_where }})
    {%- endif %}
{% endtest %}
