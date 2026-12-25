{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A UK cross-gender rubber leaked into unified marts.dim_matches. Cross-gender UK Senior Premier rubbers must stay in marts_uk.dim_matches only.',
}}) }}

-- Assert that unified marts.dim_matches never includes cross-gender UK Senior
-- Premier rubbers (M-vs-F singles or gender-asymmetric doubles), which must
-- stay isolated in marts_uk.dim_matches.
select
    dm.match_sk,
    dm.source_event_id,
    dm.document_code,
    dm.discipline,
    dm.gender_category,
    uk.is_cross_gender
from {{ ref('dim_matches') }} as dm
left join {{ ref('uk__dim_matches') }} as uk
    on dm.match_sk = uk.match_sk
where
    dm.source_system = 'uk'
    and (
        uk.is_cross_gender is distinct from false
        or (
            dm.discipline = 'singles'
            and (
                dm.gender_category is null
                or dm.gender_category not in ('men', 'women')
            )
        )
    )
