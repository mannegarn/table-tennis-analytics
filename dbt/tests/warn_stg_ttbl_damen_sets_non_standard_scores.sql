{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'ttbl_damen',
            'key_columns': ['rubber_id', 'set_number'],
        }
    },
) }}

-- Surface upstream umpire set-score typos (non-11pt-win-by-2), excluding
-- rubbers already fixed in ttbl_damen_match_score_overrides or dismissed in
-- review_dismissals.
select
    s.rubber_id,
    s.meeting_id,
    s.season,
    s.rubber_index,
    s.set_number,
    s.home_points,
    s.away_points
from {{ ref('stg_ttbl_damen__sets') }} as s
where
    not s.is_standard_11pt_score
    and not exists (
        select 1
        from {{ ref('ttbl_damen_match_score_overrides') }} as o
        where
            o.rubber_id = s.rubber_id
            and (
                o.results_game_scores is not null
                or upper(coalesce(o.result_code, '')) in (
                    'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
                )
            )
    )
    and not exists (
        select 1
        from {{ ref('review_dismissals') }} as d
        where
            d.check_name = 'non_standard_set_scores'
            and d.source_system = 'ttbl_damen'
            and d.item_key = s.rubber_id::text || '|' || s.set_number::text
    )
