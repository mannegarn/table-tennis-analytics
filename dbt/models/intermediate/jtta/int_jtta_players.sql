{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-JTTA player table (1 row per canonical_jtta_player_id).
-- Consolidates per-edition draw slots merged via corrections.player_identity
-- while keeping unlinked edition slots strictly separate and country_code NULL
-- (foreign residents may compete in All-Japan Championships, so citizenship is
-- never assumed from participation).
with mapped_slots as (
    select
        m.canonical_jtta_player_id,
        m.jtta_player_sk,
        m.player_id,
        p.fiscal_year,
        p.event_year,
        p.category,
        p.gender,
        p.draw_number,
        p.name_ja,
        p.affiliation_raw,
        p.club_ja,
        p.prefecture_ja,
        p.appearance_count
    from {{ ref('int_jtta_player_id_map') }} as m
    left join {{ ref('stg_jtta__players') }} as p
        on m.player_id = p.player_id
),

best_identity as (
    select distinct on (canonical_jtta_player_id)
        canonical_jtta_player_id,
        jtta_player_sk,
        name_ja,
        gender
    from mapped_slots
    order by
        canonical_jtta_player_id asc,
        (name_ja is not null) desc,
        event_year desc nulls last,
        (player_id = canonical_jtta_player_id) desc,
        appearance_count desc nulls last,
        player_id asc
),

latest_affiliation as (
    select distinct on (canonical_jtta_player_id)
        canonical_jtta_player_id,
        club_ja as latest_club_ja,
        prefecture_ja as latest_prefecture_ja,
        affiliation_raw as latest_affiliation_raw
    from mapped_slots
    where affiliation_raw is not null
    order by
        canonical_jtta_player_id asc,
        event_year desc nulls last,
        (player_id = canonical_jtta_player_id) desc,
        appearance_count desc nulls last,
        player_id asc
),

slot_stats as (
    select
        canonical_jtta_player_id,
        count(distinct player_id)::integer as source_id_count,
        count(distinct event_year)::integer as editions_played,
        min(event_year)::smallint as first_event_year,
        max(event_year)::smallint as latest_event_year
    from mapped_slots
    group by canonical_jtta_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.home_player_1_id,
        r.away_player_1_id,
        {{ is_excluded_mart_round_stage('jtta', 'r.round_stage') }}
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
    from {{ ref('stg_jtta__rubbers') }} as r
    left join {{ ref('jtta_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.game_state = 'Finished'
        and not r.is_bye
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_jtta_player_id,
        r.rubber_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_jtta_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_jtta_player_id,
        r.rubber_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_jtta_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_jtta_player_id,
        count(*) filter (where effective_result_code = 'PLAYED')::integer
            as singles_matches_played,
        count(*)::integer as singles_matches_total,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from rubber_appearances
    group by canonical_jtta_player_id
)

select
    bi.canonical_jtta_player_id,
    bi.jtta_player_sk,
    bi.name_ja as full_name,
    bi.name_ja,
    bi.gender,
    null::text as country_code,
    la.latest_club_ja,
    la.latest_prefecture_ja,
    la.latest_affiliation_raw,
    ss.first_event_year,
    ss.latest_event_year,
    ss.editions_played,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count,
    coalesce(mc.is_mart_excluded, true) as is_mart_excluded
from best_identity as bi
left join latest_affiliation as la
    on bi.canonical_jtta_player_id = la.canonical_jtta_player_id
inner join slot_stats as ss
    on bi.canonical_jtta_player_id = ss.canonical_jtta_player_id
left join match_counts as mc
    on bi.canonical_jtta_player_id = mc.canonical_jtta_player_id
