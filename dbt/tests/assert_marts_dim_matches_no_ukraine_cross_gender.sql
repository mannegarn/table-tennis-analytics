{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A cross-gender Ukraine match leaked into unified marts.dim_matches; check the not is_cross_gender filter in marts/core/dim_matches.sql.'
}}) }}

select
    u.match_sk,
    u.source_event_id,
    u.document_code,
    u.gender_category
from {{ ref('dim_matches') }} as m
inner join {{ ref('ukraine__dim_matches') }} as u
    on m.match_sk = u.match_sk
where
    m.source_system = 'ukraine'
    and (
        u.is_cross_gender
        or (
            u.discipline = 'singles'
            and (
                u.gender_category is null
                or u.gender_category not in ('men', 'women')
            )
        )
    )
