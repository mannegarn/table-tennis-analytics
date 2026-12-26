{% test match_score_overrides_valid(
    model,
    staging_rubbers_model,
    tie_id_column,
    rubber_ordinal_column,
    unassigned_player_policy='disallow_all',
    check_finished=true,
    default_result_code_sql="'PLAYED'",
    exclude_cross_gender=false,
    allow_game_scores=true
) %}
    {{ config(meta={'review_ui_fix': {
        'kind': 'correction',
        'table': 'league_match_score',
        'hint': 'A saved league score fix does not fit its rubber (unknown rubber, wrong player, or an impossible score). Find it by the IDs in the rows, then edit or undo it.'
    }}) }}
    {%- if not staging_rubbers_model or staging_rubbers_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid requires a non-empty staging_rubbers_model."
        ) }}
    {%- endif -%}
    {%- if not tie_id_column or tie_id_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid requires a non-empty tie_id_column."
        ) }}
    {%- endif -%}
    {%- if not rubber_ordinal_column or rubber_ordinal_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid requires a non-empty rubber_ordinal_column."
        ) }}
    {%- endif -%}
    {%- if unassigned_player_policy not in ['ignore', 'disallow_all', 'disallow_non_default'] -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid unassigned_player_policy must be "
            "'ignore', 'disallow_all', or 'disallow_non_default'."
        ) }}
    {%- endif -%}
    {%- if exclude_cross_gender is not boolean -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid exclude_cross_gender must be a boolean."
        ) }}
    {%- endif -%}
    {%- if allow_game_scores is not boolean -%}
        {{ exceptions.raise_compiler_error(
            "match_score_overrides_valid allow_game_scores must be a boolean."
        ) }}
    {%- endif -%}

with overrides as (
    select
        nullif(btrim(rubber_id), '') as rubber_id,
        nullif(btrim({{ tie_id_column }}), '') as tie_id,
        {{ rubber_ordinal_column }} as rubber_ordinal,
        nullif(btrim(overall_scores), '') as overall_scores,
        nullif(btrim(results_game_scores), '') as results_game_scores,
        nullif(btrim(result_code), '') as raw_result_code
    from {{ model }}
),

joined as (
    select
        o.rubber_id,
        o.tie_id,
        o.rubber_ordinal,
        o.overall_scores,
        o.results_game_scores,
        upper(
            coalesce(o.raw_result_code, {{ default_result_code_sql }})
        ) as effective_result_code,
        r.rubber_id as matched_rubber_id,
        r.discipline,
        r.game_state,
    {%- if exclude_cross_gender %}
        r.is_cross_gender,
        {%- endif %}
        r.home_player_1_id,
        r.away_player_1_id,
        r.{{ tie_id_column }} as stg_tie_id,
        r.{{ rubber_ordinal_column }} as stg_rubber_ordinal
    from overrides as o
    left join {{ ref(staging_rubbers_model) }} as r
        on o.rubber_id = r.rubber_id
),

invalid_game_tokens as (
    select distinct o.rubber_id
    from overrides as o
    cross join
        lateral unnest(string_to_array(o.results_game_scores, ',')) as tok (val)
    where
        o.results_game_scores is not null
        and upper(o.results_game_scores) <> 'OMIT'
        and btrim(tok.val) !~ '^[0-9]+-[0-9]+$'
)

select
    j.rubber_id,
    case
        when j.rubber_id is null then 'null_rubber_id'
        when j.matched_rubber_id is null then 'unknown_rubber_id'
        when j.discipline is distinct from 'singles' then 'non_singles_rubber'
    {%- if exclude_cross_gender %}
        when coalesce(j.is_cross_gender, false) then 'cross_gender_rubber'
        {%- endif %}
    {%- if check_finished %}
        when j.game_state is distinct from 'Finished' then 'inactive_rubber'
        {%- endif %}
    {%- if unassigned_player_policy == 'disallow_all' %}
        when
            j.home_player_1_id is null
            or j.away_player_1_id is null
            then 'unassigned_player_rubber'
        {%- elif unassigned_player_policy == 'disallow_non_default' %}
        when rt.result_code is null then 'unknown_result_code'
        when
            not rt.is_default_result
            and (
                j.home_player_1_id is null
                or j.away_player_1_id is null
            )
            then 'played_override_on_unassigned_player_rubber'
        {%- endif %}
        when
            j.tie_id is null
            or j.stg_tie_id is distinct from j.tie_id
            then '{{ tie_id_column }}_mismatch'
        when
            j.rubber_ordinal is null
            or j.stg_rubber_ordinal is distinct from j.rubber_ordinal
            then '{{ rubber_ordinal_column }}_mismatch'
    {%- if unassigned_player_policy != 'disallow_non_default' %}
        when rt.result_code is null then 'unknown_result_code'
        {%- endif %}
        when
            j.overall_scores is not null
            and j.overall_scores !~ '^[0-9]+-[0-9]+$'
            then 'invalid_overall_scores_format'
        when
            rt.is_default_result
            and j.results_game_scores is not null
            then 'game_scores_on_default_result'
    {%- if not allow_game_scores %}
        when j.results_game_scores is not null
            then 'game_scores_not_supported_for_tier_b_source'
    {%- endif %}
        when igt.rubber_id is not null then 'invalid_results_game_scores_token'
    end as violation
from joined as j
left join {{ ref('result_types') }} as rt
    on j.effective_result_code = rt.result_code
left join invalid_game_tokens as igt
    on j.rubber_id = igt.rubber_id
where
    j.rubber_id is null
    or j.matched_rubber_id is null
    or j.discipline is distinct from 'singles'
    {%- if exclude_cross_gender %}
    or coalesce(j.is_cross_gender, false)
    {%- endif %}
    {%- if check_finished %}
    or j.game_state is distinct from 'Finished'
    {%- endif %}
    {%- if unassigned_player_policy == 'disallow_all' %}
    or j.home_player_1_id is null
    or j.away_player_1_id is null
    {%- elif unassigned_player_policy == 'disallow_non_default' %}
    or (
        not coalesce(rt.is_default_result, false)
        and (
            j.home_player_1_id is null
            or j.away_player_1_id is null
        )
    )
    {%- endif %}
    or j.tie_id is null
    or j.stg_tie_id is distinct from j.tie_id
    or j.rubber_ordinal is null
    or j.stg_rubber_ordinal is distinct from j.rubber_ordinal
    or rt.result_code is null
    or (
        j.overall_scores is not null
        and j.overall_scores !~ '^[0-9]+-[0-9]+$'
    )
    or (
        rt.is_default_result
        and j.results_game_scores is not null
    )
{%- if not allow_game_scores %}
    or j.results_game_scores is not null
    {%- endif %}
    or igt.rubber_id is not null
{% endtest %}
