{% test senior_singles_matches_gender_consistency(model, dim_players_model) %}
    {%- if not dim_players_model or dim_players_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_matches_gender_consistency requires a non-empty dim_players_model."
        ) }}
    {%- endif -%}

select
    fm.match_sk,
    fm.source_event_id,
    fm.document_code,
    fm.gender_category,
    p1.gender as p1_gender,
    p2.gender as p2_gender
from {{ model }} as fm
inner join {{ ref(dim_players_model) }} as p1
    on fm.p1_player_sk = p1.player_sk
inner join {{ ref(dim_players_model) }} as p2
    on fm.p2_player_sk = p2.player_sk
where
    (
        p1.gender is not null
        and fm.gender_category is distinct from case
            when p1.gender = 'M' then 'men'
            when p1.gender = 'F' then 'women'
        end
    )
    or (
        p2.gender is not null
        and fm.gender_category is distinct from case
            when p2.gender = 'M' then 'men'
            when p2.gender = 'F' then 'women'
        end
    )
{% endtest %}
