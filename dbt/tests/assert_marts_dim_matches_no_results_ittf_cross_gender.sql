{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A results.ittf.com cross-gender rubber leaked into unified marts.dim_matches. Cross-gender results_ittf rubbers must stay in marts_results_ittf.dim_matches only.',
}}) }}

-- Assert that unified marts.dim_matches never includes cross-gender
-- results.ittf.com rubbers (mixed-gender singles), which must stay isolated in
-- marts_results_ittf.dim_matches.
select
    dm.match_sk,
    dm.source_event_id,
    dm.document_code,
    dm.discipline,
    dm.gender_category,
    ri.is_cross_gender
from {{ ref('dim_matches') }} as dm
left join {{ ref('results_ittf__dim_matches') }} as ri
    on dm.match_sk = ri.match_sk
where
    dm.source_system = 'results_ittf'
    and (
        ri.is_cross_gender is distinct from false
        or (
            dm.discipline = 'singles'
            and (
                dm.gender_category is null
                or dm.gender_category not in ('men', 'women')
            )
        )
    )
