-- Verify seeds.ttbl_match_score_overrides rows reference valid singles rubbers,
-- use valid result_codes, and have well-formed overall_scores and results_game_scores.
with overrides as (
    select
        nullif(btrim(rubber_id), '') as rubber_id,
        nullif(btrim(match_id), '') as match_id,
        rubber_index,
        nullif(btrim(overall_scores), '') as overall_scores,
        nullif(btrim(results_game_scores), '') as results_game_scores,
        upper(coalesce(nullif(btrim(result_code), ''), 'PLAYED')) as result_code
    from {{ ref('ttbl_match_score_overrides') }}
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
    o.rubber_id,
    case
        when o.rubber_id is null then 'null_rubber_id'
        when r.rubber_id is null then 'unknown_rubber_id'
        when r.discipline <> 'singles' then 'non_singles_rubber'
        when r.match_id <> o.match_id then 'match_id_mismatch'
        when r.rubber_index <> o.rubber_index then 'rubber_index_mismatch'
        when rt.result_code is null then 'unknown_result_code'
        when
            o.overall_scores is not null
            and o.overall_scores !~ '^[0-9]+-[0-9]+$'
            then 'invalid_overall_scores_format'
        when
            rt.is_default_result
            and o.results_game_scores is not null
            then 'game_scores_on_default_result'
        when igt.rubber_id is not null then 'invalid_results_game_scores_token'
    end as violation
from overrides as o
left join {{ ref('stg_ttbl__rubbers') }} as r
    on o.rubber_id = r.rubber_id
left join {{ ref('result_types') }} as rt
    on o.result_code = rt.result_code
left join invalid_game_tokens as igt
    on o.rubber_id = igt.rubber_id
where
    o.rubber_id is null
    or r.rubber_id is null
    or r.discipline <> 'singles'
    or r.match_id <> o.match_id
    or r.rubber_index <> o.rubber_index
    or rt.result_code is null
    or (
        o.overall_scores is not null
        and o.overall_scores !~ '^[0-9]+-[0-9]+$'
    )
    or (
        rt.is_default_result
        and o.results_game_scores is not null
    )
    or igt.rubber_id is not null
