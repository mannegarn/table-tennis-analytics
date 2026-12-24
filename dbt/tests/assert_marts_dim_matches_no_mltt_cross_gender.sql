{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An MLTT cross-gender rubber leaked into unified marts.dim_matches. Cross-gender MLTT rubbers must stay in marts_mltt.dim_matches only.',
}}) }}

-- Assert that unified marts.dim_matches never includes cross-gender MLTT
-- rubbers (M-vs-F singles or gender-asymmetric doubles), which must stay
-- isolated in marts_mltt.dim_matches.
select
    dm.match_sk,
    dm.source_event_id,
    dm.document_code,
    dm.discipline,
    dm.gender_category,
    ml.is_cross_gender
from {{ ref('dim_matches') }} as dm
left join {{ ref('mltt__dim_matches') }} as ml
    on dm.match_sk = ml.match_sk
where
    dm.source_system = 'mltt'
    and (
        ml.is_cross_gender is distinct from false
        or (
            dm.discipline = 'singles'
            and (
                dm.gender_category is null
                or dm.gender_category not in ('men', 'women')
            )
        )
    )
