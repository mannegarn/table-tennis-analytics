{% test players_possible_duplicates(
    model,
    source_system,
    id_column,
    name_column,
    gender_column=none,
    dob_column=none,
    country_column=none,
    extra_exact_name_column=none
) %}
    {%- if not source_system or source_system is not string -%}
        {{ exceptions.raise_compiler_error(
            "players_possible_duplicates requires a non-empty source_system."
        ) }}
    {%- endif -%}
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
    {%- if dob_column is not none and country_column is none -%}
        {{ exceptions.raise_compiler_error(
            "players_possible_duplicates requires country_column when dob_column is set."
        ) }}
    {%- endif -%}

with normalized_base as materialized (
    select
        {{ id_column }} as player_id,
        {{ name_column }} as player_name,
    {%- if gender_column is not none %}
        {{ gender_column }} as player_gender,
        {%- endif %}
    {%- if dob_column is not none %}
        {{ dob_column }} as player_dob,
        {%- endif %}
    {%- if country_column is not none %}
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
),

normalized as materialized (
    select
        *,
    {%- if country_column is not none %}
        {{ distinct_name_tokens('sorted_name_tokens') }} as distinct_tokens
        {%- else %}
        '{}'::text[] as distinct_tokens
        {%- endif %}
    from normalized_base
),

candidate_pairs as (
    select
        p1.player_id as player_1_id,
        p1.player_name as player_1_name,
        p2.player_id as player_2_id,
        p2.player_name as player_2_name,
    {%- if gender_column is not none %}
        p1.player_gender as gender,
        {%- endif %}
    {%- if dob_column is not none %}
        p1.player_dob as player_1_dob,
        p2.player_dob as player_2_dob,
        {%- endif %}
    {%- if country_column is not none %}
        p1.player_country as player_1_country,
        p2.player_country as player_2_country,
        {%- endif %}
    {%- if extra_exact_name_column is not none %}
        p1.player_extra_name as player_1_extra_name,
        p2.player_extra_name as player_2_extra_name,
        {%- endif %}
        coalesce(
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
            {%- endif %},
            false
        ) as is_exact_candidate,
    {%- if country_column is not none %}
        case
            when
                p1.player_country is not null
                and p1.player_country = p2.player_country
                and p1.distinct_tokens && p2.distinct_tokens
                and p1.distinct_tokens <> p2.distinct_tokens
                then {{ fuzzy_name_match_reason('p1.distinct_tokens', 'p2.distinct_tokens') }}
        end as fuzzy_match_reason
        {%- else %}
        null::text as fuzzy_match_reason
        {%- endif %}
    from normalized as p1
    inner join normalized as p2
        on
            p1.player_id::text collate "C" < p2.player_id::text collate "C"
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
    {%- if country_column is not none %}
        or (
            p1.player_country is not null
            and p1.player_country = p2.player_country
            and p1.distinct_tokens && p2.distinct_tokens
            and p1.distinct_tokens <> p2.distinct_tokens
        )
        {%- endif %}
),

candidates as (
    select
        player_1_id,
        player_1_name,
        player_2_id,
        player_2_name,
    {% if gender_column is not none %}
        gender,
    {% endif %}
    {% if dob_column is not none %}
        player_1_dob,
        player_2_dob,
    {% endif %}
    {% if country_column is not none %}
        player_1_country,
        player_2_country,
    {% endif %}
{% if extra_exact_name_column is not none %}
        player_1_extra_name,
        player_2_extra_name,
    {% endif %}
        case
            when not is_exact_candidate then fuzzy_match_reason
        end as fuzzy_match_reason
    from candidate_pairs
    where
        is_exact_candidate
        or fuzzy_match_reason is not null
)

select c.*
from candidates as c
where not exists (
    select 1
    from {{ ref('review_dismissals') }} as d
    where
        d.check_name = 'players_possible_duplicates'
        and d.source_system = '{{ source_system }}'
        and d.item_key in (
            c.player_1_id::text || '|' || c.player_2_id::text,
            c.player_2_id::text || '|' || c.player_1_id::text
        )
)
{% endtest %}
