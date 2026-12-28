{% test senior_singles_suspected_defaults(
    model,
    source_system,
    games_model,
    staging_rubbers_model,
    tie_id_column,
    walkover_marker_column=none,
    extra_staging_columns=none
) %}
    {%- if not source_system or source_system is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_suspected_defaults requires a non-empty source_system."
        ) }}
    {%- endif -%}
    {%- if not games_model or games_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_suspected_defaults requires a non-empty games_model."
        ) }}
    {%- endif -%}
    {%- if not staging_rubbers_model or staging_rubbers_model is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_suspected_defaults requires a non-empty staging_rubbers_model."
        ) }}
    {%- endif -%}
    {%- if not tie_id_column or tie_id_column is not string -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_suspected_defaults requires a non-empty tie_id_column."
        ) }}
    {%- endif -%}
    {%- if extra_staging_columns is not none and (
        extra_staging_columns is string
        or extra_staging_columns is not sequence
    ) -%}
        {{ exceptions.raise_compiler_error(
            "senior_singles_suspected_defaults extra_staging_columns must be a list of columns."
        ) }}
    {%- endif -%}
    {%- set extra_cols = extra_staging_columns or [] -%}

with source_rows as (
    select *
    from {{ model }}
),

consecutive_bagels as (
    select distinct g1.rubber_id
    from {{ ref(games_model) }} as g1
    inner join {{ ref(games_model) }} as g2
        on
            g1.rubber_id = g2.rubber_id
            and g2.game_number = g1.game_number + 1
    where
        (
            g1.p1_points = 11
            and g1.p2_points = 0
            and g2.p1_points in (11, 6, 7)
            and g2.p2_points = 0
        )
        or (
            g1.p1_points = 0
            and g1.p2_points = 11
            and g2.p1_points = 0
            and g2.p2_points in (11, 6, 7)
        )
)

select
    s.rubber_id,
    s.{{ tie_id_column }},
    s.season,
    coalesce(
        s.start_date_local::date,
        (s.start_date_utc at time zone 'UTC')::date
    ) as match_date,
    s.rubber_number,
    s.p1_player_name,
    s.p2_player_name,
    s.overall_score_raw
    {%- if walkover_marker_column is not none %},
    r.{{ walkover_marker_column }}
    {%- endif %}
    {%- for col in extra_cols %},
    r.{{ col }}
    {%- endfor %}
from source_rows as s
inner join {{ ref(staging_rubbers_model) }} as r
    on s.rubber_id = r.rubber_id
left join consecutive_bagels as cb
    on s.rubber_id = cb.rubber_id
where
    s.result_type = 'played'
    and not exists (
        select 1
        from {{ ref('review_dismissals') }} as d
        where
            d.check_name = 'senior_singles_suspected_defaults'
            and d.source_system = '{{ source_system }}'
            and d.item_key = s.rubber_id::text
    )
    {%- if walkover_marker_column is not none %}
    and (
        cb.rubber_id is not null
        or r.{{ walkover_marker_column }}
    )
    {%- else %}
    and cb.rubber_id is not null
    {%- endif %}
{% endtest %}
