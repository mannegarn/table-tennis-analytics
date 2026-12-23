{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'ttbl',
            'key_columns': ['rubber_id', 'set_number'],
        }
    },
) }}

-- Surface upstream umpire set-score typos (non-11pt-win-by-2), excluding
-- rubbers already fixed in ttbl_match_score_overrides or dismissed in
-- review_dismissals.
select
    s.rubber_id,
    s.match_id,
    s.season,
    coalesce(
        t.start_date_local::date,
        (t.start_date_utc at time zone 'UTC')::date
    ) as match_date,
    s.rubber_index,
    nullif(concat_ws(' / ', r.home_player_1_name, r.home_player_2_name), '') as home_players,
    nullif(concat_ws(' / ', r.away_player_1_name, r.away_player_2_name), '') as away_players,
    s.set_number,
    s.home_points,
    s.away_points
from {{ ref('stg_ttbl__sets') }} as s
left join {{ ref('stg_ttbl__rubbers') }} as r
    on s.rubber_id = r.rubber_id
left join {{ ref('stg_ttbl__ties') }} as t
    on s.match_id = t.match_id
where
    not s.is_standard_11pt_score
    and not exists (
        select 1
        from {{ ref('ttbl_match_score_overrides') }} as o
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
            and d.source_system = 'ttbl'
            and d.item_key = s.rubber_id::text || '|' || s.set_number::text
    )
