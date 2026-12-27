{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Spain player table (1 row per canonical_spain_player_id,
-- strictly scoped to Finished singles players). Consolidates manual
-- intra-Spain merges from corrections.player_identity while keeping unlinked
-- license IDs separate. latest_team_name orders strictly by recency
-- (latest_season_start_year desc nulls last, latest_match_date desc nulls last)
-- BEFORE the canonical-ID tie-breaker so merged returning players display their
-- current club.
with mapped_slots as (
    select
        m.canonical_spain_player_id,
        m.spain_player_sk,
        m.player_id,
        p.player_name,
        p.raw_name,
        p.gender,
        p.country_code,
        p.nacionalidad_raw,
        p.latest_team_id,
        p.latest_team_name,
        p.first_season_start_year,
        p.latest_season_start_year,
        p.first_match_date,
        p.latest_match_date
    from {{ ref('int_spain_player_id_map') }} as m
    inner join {{ ref('stg_spain__players') }} as p
        on m.player_id = p.player_id
),

ranked_identity as (
    select
        canonical_spain_player_id,
        spain_player_sk,
        player_name as full_name,
        raw_name,
        gender,
        row_number() over (
            partition by canonical_spain_player_id
            order by
                (player_name is not null) desc,
                (gender is not null) desc,
                (player_id = canonical_spain_player_id) desc,
                latest_season_start_year desc nulls last,
                latest_match_date desc nulls last,
                player_id asc
        ) as rn
    from mapped_slots
),

best_identity as (
    select
        canonical_spain_player_id,
        spain_player_sk,
        full_name,
        raw_name,
        gender
    from ranked_identity
    where rn = 1
),

ranked_country as (
    select
        canonical_spain_player_id,
        country_code,
        nacionalidad_raw,
        row_number() over (
            partition by canonical_spain_player_id
            order by
                latest_season_start_year desc nulls last,
                latest_match_date desc nulls last,
                (player_id = canonical_spain_player_id) desc,
                country_code asc,
                player_id asc
        ) as rn
    from mapped_slots
    where country_code is not null
),

best_country as (
    select
        canonical_spain_player_id,
        country_code,
        nacionalidad_raw
    from ranked_country
    where rn = 1
),

ranked_team as (
    select
        canonical_spain_player_id,
        latest_team_id,
        latest_team_name,
        row_number() over (
            partition by canonical_spain_player_id
            order by
                latest_season_start_year desc nulls last,
                latest_match_date desc nulls last,
                (player_id = canonical_spain_player_id) desc,
                latest_team_name asc,
                player_id asc
        ) as rn
    from mapped_slots
    where latest_team_name is not null
),

best_team as (
    select
        canonical_spain_player_id,
        latest_team_id,
        latest_team_name
    from ranked_team
    where rn = 1
),

slot_spans as (
    select
        canonical_spain_player_id,
        min(first_season_start_year)::smallint as first_season_start_year,
        max(latest_season_start_year)::smallint as last_season_start_year,
        min(first_match_date) as first_match_date,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from mapped_slots
    group by canonical_spain_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.source_event_id,
        r.home_player_1_id,
        r.away_player_1_id,
        upper(coalesce(nullif(btrim(o.result_code), ''), 'PLAYED'))
            as effective_result_code
    from {{ ref('stg_spain__rubbers') }} as r
    left join {{ ref('spain_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_spain_player_id,
        r.source_event_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_spain_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_spain_player_id,
        r.source_event_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_spain_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_spain_player_id,
        count(distinct source_event_id)::integer as event_count,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total
    from rubber_appearances
    group by canonical_spain_player_id
)

select
    bi.canonical_spain_player_id,
    bi.spain_player_sk,
    bi.full_name,
    bi.raw_name,
    bi.gender,
    bc.country_code,
    bc.nacionalidad_raw,
    bt.latest_team_id,
    bt.latest_team_name,
    sp.first_season_start_year,
    sp.last_season_start_year,
    sp.first_match_date,
    sp.latest_match_date,
    coalesce(mc.event_count, 0)::integer as event_count,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    sp.source_id_count
from best_identity as bi
inner join slot_spans as sp
    on bi.canonical_spain_player_id = sp.canonical_spain_player_id
left join best_country as bc
    on bi.canonical_spain_player_id = bc.canonical_spain_player_id
left join best_team as bt
    on bi.canonical_spain_player_id = bt.canonical_spain_player_id
left join match_counts as mc
    on bi.canonical_spain_player_id = mc.canonical_spain_player_id
