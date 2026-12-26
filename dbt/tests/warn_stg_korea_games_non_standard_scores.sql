{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'korea',
            'key_columns': ['rubber_id', 'game_number'],
        }
    },
) }}

-- Surface non-standard Korean game scores (excluding matches already fixed in
-- korea_match_score_overrides or dismissed via review_dismissals).
select
    g.rubber_id,
    g.tie_id,
    g.source_event_id,
    g.upstream_source,
    g.season,
    r.match_date_local as match_date,
    r.home_player_1_name,
    r.away_player_1_name,
    g.game_number,
    g.home_points,
    g.away_points,
    g.is_decider_6pt_deuce_game,
    r.results_game_scores
from {{ ref('stg_korea__games') }} as g
left join {{ ref('stg_korea__rubbers') }} as r
    on g.rubber_id = r.rubber_id
where
    not g.is_standard_korea_score
    and not exists (
        select 1
        from {{ ref('korea_match_score_overrides') }} as o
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
            and d.source_system = 'korea'
            and d.item_key = g.rubber_id::text || '|' || g.game_number::text
    )
