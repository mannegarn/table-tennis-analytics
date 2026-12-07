-- Verify seeds.tleague_match_score_overrides rows reference valid Finished
-- T.League singles rubbers, resolve to valid result_codes, and have well-formed
-- overall_scores and results_game_scores.
with overrides as (
    select
        nullif(btrim(rubber_id), '') as rubber_id,
        nullif(btrim(tie_id), '') as tie_id,
        rubber_number,
        nullif(btrim(overall_scores), '') as overall_scores,
        nullif(btrim(results_game_scores), '') as results_game_scores,
        nullif(btrim(result_code), '') as raw_result_code
    from {{ ref('tleague_match_score_overrides') }}
),

joined as (
    select
        o.rubber_id,
        o.tie_id,
        o.rubber_number,
        o.overall_scores,
        o.results_game_scores,
        upper(coalesce(o.raw_result_code, 'PLAYED')) as effective_result_code,
        r.rubber_id as matched_rubber_id,
        r.discipline,
        r.game_state,
        r.home_player_1_id,
        r.away_player_1_id,
        r.tie_id as rubber_tie_id,
        r.rubber_number as stg_rubber_number
    from overrides as o
    left join {{ ref('stg_tleague__rubbers') }} as r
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
        when j.discipline <> 'singles' then 'non_singles_rubber'
        when j.game_state <> 'Finished' then 'inactive_rubber'
        when rt.result_code is null then 'unknown_result_code'
        when
            not rt.is_default_result
            and (
                j.home_player_1_id is null
                or j.away_player_1_id is null
            )
            then 'played_override_on_unassigned_player_rubber'
        when
            j.tie_id is null
            or j.rubber_tie_id <> j.tie_id
            then 'tie_id_mismatch'
        when
            j.rubber_number is null
            or j.stg_rubber_number <> j.rubber_number
            then 'rubber_number_mismatch'
        when
            j.overall_scores is not null
            and j.overall_scores !~ '^[0-9]+-[0-9]+$'
            then 'invalid_overall_scores_format'
        when
            rt.is_default_result
            and j.results_game_scores is not null
            then 'game_scores_on_default_result'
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
    or j.discipline <> 'singles'
    or j.game_state <> 'Finished'
    or (
        not coalesce(rt.is_default_result, false)
        and (
            j.home_player_1_id is null
            or j.away_player_1_id is null
        )
    )
    or j.tie_id is null
    or j.rubber_tie_id <> j.tie_id
    or j.rubber_number is null
    or j.stg_rubber_number <> j.rubber_number
    or rt.result_code is null
    or (
        j.overall_scores is not null
        and j.overall_scores !~ '^[0-9]+-[0-9]+$'
    )
    or (
        rt.is_default_result
        and j.results_game_scores is not null
    )
    or igt.rubber_id is not null
