{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Germany-DM player table (1 row per
-- canonical_germany_dm_player_id). Consolidates per-edition starter IDs merged
-- via corrections.player_identity while keeping unlinked edition IDs distinct
-- and leaving country_code NULL on unlinked rows.
with mapped_slots as (
    select
        m.canonical_germany_dm_player_id,
        m.germany_dm_player_sk,
        m.player_id,
        p.event_year,
        p.category,
        p.gender,
        p.starter_no,
        p.full_name,
        p.club_name,
        p.qttr_value,
        p.appearance_count
    from {{ ref('int_germany_dm_player_id_map') }} as m
    left join {{ ref('stg_germany_dm__players') }} as p
        on m.player_id = p.player_id
),

best_identity as (
    select
        canonical_germany_dm_player_id,
        germany_dm_player_sk,
        full_name,
        gender
    from (
        select
            *,
            row_number() over (
                partition by canonical_germany_dm_player_id
                order by
                    (full_name is not null) desc,
                    event_year desc nulls last,
                    (player_id = canonical_germany_dm_player_id) desc,
                    appearance_count desc nulls last,
                    player_id asc
            ) as rn
        from mapped_slots
    ) as ranked
    where rn = 1
),

latest_club_row as (
    select
        canonical_germany_dm_player_id,
        club_name as latest_club
    from (
        select
            canonical_germany_dm_player_id,
            club_name,
            row_number() over (
                partition by canonical_germany_dm_player_id
                order by
                    event_year desc nulls last,
                    (player_id = canonical_germany_dm_player_id) desc,
                    appearance_count desc nulls last,
                    player_id asc
            ) as rn
        from mapped_slots
        where club_name is not null
    ) as ranked
    where rn = 1
),

latest_qttr_row as (
    select
        canonical_germany_dm_player_id,
        qttr_value as latest_qttr_value
    from (
        select
            canonical_germany_dm_player_id,
            qttr_value,
            row_number() over (
                partition by canonical_germany_dm_player_id
                order by
                    event_year desc nulls last,
                    (player_id = canonical_germany_dm_player_id) desc,
                    appearance_count desc nulls last,
                    player_id asc
            ) as rn
        from mapped_slots
        where qttr_value is not null
    ) as ranked
    where rn = 1
),

slot_stats as (
    select
        canonical_germany_dm_player_id,
        count(distinct player_id)::integer as source_id_count,
        count(distinct event_year)::integer as editions_played,
        min(event_year)::smallint as first_event_year,
        max(event_year)::smallint as latest_event_year
    from mapped_slots
    group by canonical_germany_dm_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.home_player_1_id,
        r.away_player_1_id,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                r.result_hint,
                case
                    when r.is_walkover then 'WO'
                    else 'PLAYED'
                end
            )
        ) as effective_result_code
    from {{ ref('stg_germany_dm__rubbers') }} as r
    left join {{ ref('germany_dm_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.game_state = 'Finished'
        and not r.is_bye
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_germany_dm_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_germany_dm_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_germany_dm_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_germany_dm_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_germany_dm_player_id,
        count(*) filter (where effective_result_code = 'PLAYED')::integer
            as singles_matches_played,
        count(*)::integer as singles_matches_total
    from rubber_appearances
    group by canonical_germany_dm_player_id
)

select
    bi.canonical_germany_dm_player_id,
    bi.germany_dm_player_sk,
    bi.full_name,
    bi.gender,
    null::text as country_code,
    lc.latest_club,
    lq.latest_qttr_value,
    ss.first_event_year,
    ss.latest_event_year,
    ss.editions_played,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count
from best_identity as bi
left join latest_club_row as lc
    on bi.canonical_germany_dm_player_id = lc.canonical_germany_dm_player_id
left join latest_qttr_row as lq
    on bi.canonical_germany_dm_player_id = lq.canonical_germany_dm_player_id
inner join slot_stats as ss
    on bi.canonical_germany_dm_player_id = ss.canonical_germany_dm_player_id
left join match_counts as mc
    on bi.canonical_germany_dm_player_id = mc.canonical_germany_dm_player_id
