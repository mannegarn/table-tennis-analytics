{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Sweden player table (1 row per canonical_sweden_player_id).
-- Consolidates source IDs merged explicitly via corrections.player_identity
-- (for example linking a Bordtennis-SM sbtf:<id> slot to its Pingisligan
-- ttstat:<id> bio) while keeping unlinked IDs strictly separate. Preserves
-- exact DOB and IOC country_code from ttstat.se profiles so
-- exact_name_country_dob auto-matching works safely in int_player_identity.
with mapped_slots as (
    select
        m.canonical_sweden_player_id,
        m.sweden_player_sk,
        m.player_id,
        p.upstream_source,
        p.player_name,
        p.gender,
        p.country_code,
        p.dob,
        p.club_name,
        p.license_id,
        p.first_season,
        p.latest_season,
        p.latest_season_start_year
    from {{ ref('int_sweden_player_id_map') }} as m
    left join {{ ref('stg_sweden__players') }} as p
        on m.player_id = p.source_player_id
),

best_identity as (
    select distinct on (canonical_sweden_player_id)
        canonical_sweden_player_id,
        sweden_player_sk,
        player_name as full_name,
        gender,
        upstream_source
    from mapped_slots
    order by
        canonical_sweden_player_id asc,
        (player_name is not null) desc,
        (gender is not null) desc,
        (player_id = canonical_sweden_player_id) desc,
        (upstream_source = 'ttstat') desc,
        (dob is not null) desc,
        latest_season_start_year desc nulls last,
        player_id asc
),

best_dob as (
    select distinct on (canonical_sweden_player_id)
        canonical_sweden_player_id,
        dob
    from mapped_slots
    where dob is not null
    order by
        canonical_sweden_player_id asc,
        (player_id = canonical_sweden_player_id) desc,
        (upstream_source = 'ttstat') desc,
        latest_season_start_year desc nulls last,
        player_id asc
),

best_country as (
    select distinct on (canonical_sweden_player_id)
        canonical_sweden_player_id,
        country_code
    from mapped_slots
    where country_code is not null
    order by
        canonical_sweden_player_id asc,
        (player_id = canonical_sweden_player_id) desc,
        (upstream_source = 'ttstat') desc,
        latest_season_start_year desc nulls last,
        player_id asc
),

latest_team as (
    select distinct on (canonical_sweden_player_id)
        canonical_sweden_player_id,
        club_name as latest_team_name
    from mapped_slots
    where club_name is not null
    order by
        canonical_sweden_player_id asc,
        latest_season_start_year desc nulls last,
        (upstream_source = 'ttstat') desc,
        (player_id = canonical_sweden_player_id) desc,
        player_id asc
),

best_license as (
    select distinct on (canonical_sweden_player_id)
        canonical_sweden_player_id,
        license_id
    from mapped_slots
    where license_id is not null
    order by
        canonical_sweden_player_id asc,
        latest_season_start_year desc nulls last,
        player_id asc
),

slot_stats as (
    select
        canonical_sweden_player_id,
        count(distinct player_id)::integer as source_id_count,
        min(first_season) as first_season,
        max(latest_season) as latest_season
    from mapped_slots
    group by canonical_sweden_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.home_player_1_id,
        r.away_player_1_id,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.is_default_upstream then coalesce(r.result_suffix, 'WO')
                    else 'PLAYED'
                end
            )
        ) as effective_result_code
    from {{ ref('stg_sweden__rubbers') }} as r
    left join {{ ref('sweden_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_sweden_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_sweden_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_sweden_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_sweden_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_sweden_player_id,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total
    from rubber_appearances
    group by canonical_sweden_player_id
)

select
    bi.canonical_sweden_player_id,
    bi.sweden_player_sk,
    bi.full_name,
    bi.gender,
    bc.country_code,
    bd.dob,
    lt.latest_team_name,
    bl.license_id,
    ss.first_season,
    ss.latest_season,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count
from best_identity as bi
left join best_dob as bd
    on bi.canonical_sweden_player_id = bd.canonical_sweden_player_id
left join best_country as bc
    on bi.canonical_sweden_player_id = bc.canonical_sweden_player_id
left join latest_team as lt
    on bi.canonical_sweden_player_id = lt.canonical_sweden_player_id
left join best_license as bl
    on bi.canonical_sweden_player_id = bl.canonical_sweden_player_id
inner join slot_stats as ss
    on bi.canonical_sweden_player_id = ss.canonical_sweden_player_id
left join match_counts as mc
    on bi.canonical_sweden_player_id = mc.canonical_sweden_player_id
