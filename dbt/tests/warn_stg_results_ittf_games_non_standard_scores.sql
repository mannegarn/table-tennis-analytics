{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'results_ittf',
            'key_columns': ['rubber_id', 'game_number'],
        }
    },
) }}

-- Surface non-standard results.ittf.com game scores (failing standard 11-point
-- win-by-2 rules or exceeding best_of, excluding matches already fixed in
-- results_ittf_match_score_overrides or dismissed via review_dismissals).
select
    g.rubber_id,
    g.source_event_id,
    g.season,
    r.match_date_local as match_date,
    r.gender_category,
    r.round_name,
    r.home_player_1_name,
    r.away_player_1_name,
    g.game_number,
    g.home_points,
    g.away_points,
    r.results_game_scores_raw
from {{ ref('stg_results_ittf__games') }} as g
left join {{ ref('stg_results_ittf__rubbers') }} as r
    on g.rubber_id = r.rubber_id
where
    r.discipline = 'singles'
    and not r.is_cross_gender
    and not g.is_valid_11pt_game
    and not exists (
        select 1
        from {{ ref('results_ittf_match_score_overrides') }} as o
        where
            nullif(btrim(o.rubber_id), '') = g.rubber_id
            and (
                nullif(btrim(o.results_game_scores), '') is not null
                or upper(coalesce(nullif(btrim(o.result_code), ''), '')) in (
                    'WO', 'RET', 'INJ', 'DSQ', 'DNS', 'NO_SCORE'
                )
            )
    )
    and not exists (
        select 1
        from {{ ref('review_dismissals') }} as d
        where
            d.check_name = 'non_standard_set_scores'
            and d.source_system = 'results_ittf'
            and d.item_key = g.rubber_id::text || '|' || g.game_number::text
    )
