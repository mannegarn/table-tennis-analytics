{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'multisport',
            'key_columns': ['rubber_id', 'game_number'],
        }
    },
) }}

-- Surface non-standard Multi-Sport Games / European majors PLAYED game scores
-- (excluding rubbers already fixed in multisport_match_score_overrides or
-- dismissed via review_dismissals).
select
    g.rubber_id,
    g.tie_id,
    g.source_event_id,
    g.season,
    r.match_date_local as match_date,
    g.gender_category,
    nullif(concat_ws(' / ', r.home_player_1_name, r.home_player_2_name), '')
        as home_players,
    nullif(concat_ws(' / ', r.away_player_1_name, r.away_player_2_name), '')
        as away_players,
    g.game_number,
    g.home_points,
    g.away_points,
    r.results_game_scores_raw
from {{ ref('stg_multisport__games') }} as g
left join {{ ref('stg_multisport__rubbers') }} as r
    on g.rubber_id = r.rubber_id
where
    g.result_status = 'PLAYED'
    and not g.is_standard_11pt_score
    and not exists (
        select 1
        from {{ ref('multisport_match_score_overrides') }} as o
        where
            nullif(btrim(o.rubber_id), '') = g.rubber_id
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
            and d.source_system = 'multisport'
            and d.item_key = g.rubber_id::text || '|' || g.game_number::text
    )
