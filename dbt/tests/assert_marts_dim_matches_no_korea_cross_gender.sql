{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A cross-gender Korea match leaked into unified marts.dim_matches; check the not is_cross_gender filter in marts/core/dim_matches.sql.'
}}) }}

select
    k.match_sk,
    k.source_event_id,
    k.document_code,
    k.gender_category
from {{ ref('dim_matches') }} as m
inner join {{ ref('korea__dim_matches') }} as k
    on m.match_sk = k.match_sk
where
    m.source_system = 'korea'
    and (
        k.is_cross_gender
        or (
            k.discipline = 'singles'
            and (
                k.gender_category is null
                or k.gender_category not in ('men', 'women')
            )
        )
    )
