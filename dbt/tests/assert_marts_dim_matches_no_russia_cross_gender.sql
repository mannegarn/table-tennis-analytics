{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A cross-gender Russia match leaked into unified marts.dim_matches; check the not is_cross_gender filter in marts/core/dim_matches.sql.'
}}) }}

select
    r.match_sk,
    r.source_event_id,
    r.document_code,
    r.gender_category
from {{ ref('dim_matches') }} as m
inner join {{ ref('russia__dim_matches') }} as r
    on m.match_sk = r.match_sk
where
    m.source_system = 'russia'
    and (
        r.is_cross_gender
        or (
            r.discipline = 'singles'
            and (
                r.gender_category is null
                or r.gender_category not in ('men', 'women')
            )
        )
    )
