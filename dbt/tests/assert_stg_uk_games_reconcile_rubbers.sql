{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'Unpacked stg_uk__games counts disagree with stg_uk__rubbers.games_count. Check stg_uk__games and stg_uk__rubbers SQL.',
}}) }}

-- Assert unpacked stg_uk__games counts reconcile 1:1 with
-- stg_uk__rubbers.games_count for every UK rubber/match.
with game_counts as (
    select
        rubber_id,
        count(*)::smallint as actual_games_count
    from {{ ref('stg_uk__games') }}
    group by rubber_id
)

select
    r.rubber_id,
    r.competition_type,
    r.games_count as expected_games_count,
    coalesce(gc.actual_games_count, 0::smallint) as actual_games_count
from {{ ref('stg_uk__rubbers') }} as r
left join game_counts as gc
    on r.rubber_id = gc.rubber_id
where r.games_count <> coalesce(gc.actual_games_count, 0::smallint)
