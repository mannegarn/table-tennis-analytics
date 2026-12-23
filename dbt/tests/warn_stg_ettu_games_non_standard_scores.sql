{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'non_standard_set_scores',
            'source_system': 'ettu',
            'key_columns': ['rubber_id', 'game_number'],
        }
    },
) }}

-- Surface non-standard ETTU game scores (excluding explicit walkovers,
-- rubbers already fixed in ettu_match_score_overrides, or dismissed items).
select
    g.rubber_id,
    g.tie_id,
    g.event_id,
    coalesce(
        t.start_date_local::date,
        (t.start_date_utc at time zone 'UTC')::date
    ) as match_date,
    nullif(concat_ws(' / ', r.home_player_1_name, r.home_player_2_name), '') as home_players,
    nullif(concat_ws(' / ', r.away_player_1_name, r.away_player_2_name), '') as away_players,
    g.game_number,
    g.home_points,
    g.away_points,
    r.results_game_scores,
    g.is_decider_6pt_game
from {{ ref('stg_ettu__games') }} as g
left join {{ ref('stg_ettu__rubbers') }} as r
    on g.rubber_id = r.rubber_id
left join {{ ref('stg_ettu__ties') }} as t
    on g.tie_id = t.tie_id
where
    not g.is_walkover
    and not g.is_standard_ettu_score
    and not exists (
        select 1
        from {{ ref('ettu_match_score_overrides') }} as o
        where
            o.rubber_id = g.rubber_id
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
            and d.source_system = 'ettu'
            and d.item_key = g.rubber_id::text || '|' || g.game_number::text
    )
