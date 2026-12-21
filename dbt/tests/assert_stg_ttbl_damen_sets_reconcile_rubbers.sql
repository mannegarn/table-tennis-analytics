{{ config(severity='warn') }}

-- Verify Finished rubbers have unpacked sets matching home_sets and away_sets totals.
-- Warn-only on raw staging so future upstream set-score issues surface without blocking
-- builds once fixed in staging_corrections.ttbl_damen_match_score_overrides.
with set_totals as (
    select
        rubber_id,
        count(*) as played_sets_count,
        count(*) filter (where winner_side = 'Home') as derived_home_sets,
        count(*) filter (where winner_side = 'Away') as derived_away_sets
    from {{ ref('stg_ttbl_damen__sets') }}
    group by rubber_id
)

select
    r.rubber_id,
    r.meeting_id,
    r.season,
    r.rubber_index,
    r.home_sets,
    r.away_sets,
    coalesce(st.played_sets_count, 0) as played_sets_count,
    coalesce(st.derived_home_sets, 0) as derived_home_sets,
    coalesce(st.derived_away_sets, 0) as derived_away_sets
from {{ ref('stg_ttbl_damen__rubbers') }} as r
left join set_totals as st
    on r.rubber_id = st.rubber_id
where
    r.game_state = 'Finished'
    and (
        coalesce(st.played_sets_count, 0) = 0
        or r.home_sets <> coalesce(st.derived_home_sets, 0)
        or r.away_sets <> coalesce(st.derived_away_sets, 0)
    )
