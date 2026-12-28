{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-USA player table (1 row per canonical_usa_player_id).
-- Consolidates duplicate Omnipong accounts merged via corrections.player_identity,
-- keeps country_code strictly NULL (Omnipong State mixes US residence of foreign
-- pros with non-ISO codes), and computes is_mart_excluded = true only when a
-- player has zero Finished senior singles matches in non-excluded round stages.
with mapped_slots as (
    select
        m.canonical_usa_player_id,
        m.usa_player_sk,
        m.player_id,
        p.full_name,
        p.name_raw,
        p.gender,
        p.state_code_raw,
        p.club_name,
        p.latest_usatt_rating,
        p.first_event_year,
        p.latest_event_year,
        p.tournaments_entered,
        p.appearance_count
    from {{ ref('int_usa_player_id_map') }} as m
    left join {{ ref('stg_usa__players') }} as p
        on m.player_id = p.player_id
),

best_identity as (
    select
        canonical_usa_player_id,
        usa_player_sk,
        full_name,
        name_raw,
        gender,
        row_number() over (
            partition by canonical_usa_player_id
            order by
                (full_name is not null) desc,
                latest_event_year desc nulls last,
                (player_id = canonical_usa_player_id) desc,
                appearance_count desc nulls last,
                player_id asc
        ) as rn
    from mapped_slots
),

latest_affiliation as (
    select
        canonical_usa_player_id,
        state_code_raw as latest_state_code_raw,
        club_name as latest_club_name,
        latest_usatt_rating,
        row_number() over (
            partition by canonical_usa_player_id
            order by
                latest_event_year desc nulls last,
                (state_code_raw is not null) desc,
                (club_name is not null) desc,
                (latest_usatt_rating is not null) desc,
                (player_id = canonical_usa_player_id) desc,
                player_id asc
        ) as rn
    from mapped_slots
    where
        state_code_raw is not null
        or club_name is not null
        or latest_usatt_rating is not null
),

slot_stats as (
    select
        canonical_usa_player_id,
        count(distinct player_id)::integer as source_id_count,
        min(first_event_year)::smallint as first_event_year,
        max(latest_event_year)::smallint as latest_event_year
    from mapped_slots
    group by canonical_usa_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.tournament_id,
        r.home_player_1_id,
        r.away_player_1_id,
        {{ is_excluded_mart_round_stage('usa', 'r.round_stage') }}
            as is_rubber_mart_excluded,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.is_walkover then 'WO'
                    else 'PLAYED'
                end
            )
        ) as effective_result_code
    from {{ ref('stg_usa__rubbers') }} as r
    left join {{ ref('usa_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_bye
        and not r.is_skipped
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_usa_player_id,
        r.rubber_id,
        r.tournament_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_usa_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_usa_player_id,
        r.rubber_id,
        r.tournament_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_usa_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_usa_player_id,
        count(distinct tournament_id)::integer as editions_played,
        count(*) filter (where effective_result_code = 'PLAYED')::integer
            as singles_matches_played,
        count(*)::integer as singles_matches_total,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from rubber_appearances
    group by canonical_usa_player_id
)

select
    bi.canonical_usa_player_id,
    bi.usa_player_sk,
    bi.full_name,
    bi.name_raw,
    bi.gender,
    null::text as country_code,
    la.latest_state_code_raw,
    la.latest_club_name,
    la.latest_usatt_rating,
    ss.first_event_year,
    ss.latest_event_year,
    coalesce(mc.editions_played, 0)::integer as editions_played,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count,
    coalesce(mc.is_mart_excluded, true) as is_mart_excluded
from best_identity as bi
left join latest_affiliation as la
    on
        bi.canonical_usa_player_id = la.canonical_usa_player_id
        and la.rn = 1
inner join slot_stats as ss
    on bi.canonical_usa_player_id = ss.canonical_usa_player_id
left join match_counts as mc
    on bi.canonical_usa_player_id = mc.canonical_usa_player_id
where bi.rn = 1
