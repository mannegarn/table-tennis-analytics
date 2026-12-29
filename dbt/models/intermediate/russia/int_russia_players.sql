{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Russia player table (1 row per canonical_russia_player_id,
-- strictly scoped to Finished same-gender singles players). Consolidates any
-- manual intra-Russia merges from corrections.player_identity while keeping
-- unlinked IDs separate. Preserves ICAO Doc 9303 transliterated Latin names,
-- exact DOB, and verified 'RUS' country_code (NULL for foreign/CIS players).
with mapped_slots as (
    select
        m.canonical_russia_player_id,
        m.russia_player_sk,
        m.player_id,
        p.player_name,
        p.player_given_name,
        p.player_family_name,
        p.name_ru,
        p.gender,
        p.country_code,
        p.dob,
        p.birth_year,
        p.hand,
        p.sport_title,
        p.city_ru,
        p.region_ru,
        p.has_fntr_profile,
        p.latest_team_name,
        p.first_match_date,
        p.latest_match_date
    from {{ ref('int_russia_player_id_map') }} as m
    inner join {{ ref('stg_russia__players') }} as p
        on m.player_id = p.player_id
),

best_identity as (
    select distinct on (canonical_russia_player_id)
        canonical_russia_player_id,
        russia_player_sk,
        player_name as full_name,
        player_given_name as given_name,
        player_family_name as family_name,
        name_ru,
        gender
    from mapped_slots
    order by
        canonical_russia_player_id asc,
        (player_name is not null) desc,
        (gender is not null) desc,
        (player_id = canonical_russia_player_id) desc,
        has_fntr_profile desc,
        latest_match_date desc nulls last,
        player_name asc,
        player_id asc
),

best_dob as (
    select distinct on (canonical_russia_player_id)
        canonical_russia_player_id,
        dob,
        birth_year
    from mapped_slots
    where dob is not null
    order by
        canonical_russia_player_id asc,
        (player_id = canonical_russia_player_id) desc,
        has_fntr_profile desc,
        latest_match_date desc nulls last,
        dob asc,
        player_id asc
),

best_country as (
    select distinct on (canonical_russia_player_id)
        canonical_russia_player_id,
        country_code
    from mapped_slots
    where country_code is not null
    order by
        canonical_russia_player_id asc,
        (player_id = canonical_russia_player_id) desc,
        has_fntr_profile desc,
        latest_match_date desc nulls last,
        country_code asc,
        player_id asc
),

best_profile_meta as (
    select
        canonical_russia_player_id,
        (
            array_agg(
                hand
                order by
                    (player_id = canonical_russia_player_id) desc,
                    latest_match_date desc nulls last,
                    hand asc,
                    player_id asc
            ) filter (where hand is not null)
        )[1] as hand,
        (
            array_agg(
                sport_title
                order by
                    (player_id = canonical_russia_player_id) desc,
                    latest_match_date desc nulls last,
                    sport_title asc,
                    player_id asc
            ) filter (where sport_title is not null)
        )[1] as sport_title,
        (
            array_agg(
                city_ru
                order by
                    (player_id = canonical_russia_player_id) desc,
                    latest_match_date desc nulls last,
                    city_ru asc,
                    player_id asc
            ) filter (where city_ru is not null)
        )[1] as city_ru,
        (
            array_agg(
                region_ru
                order by
                    (player_id = canonical_russia_player_id) desc,
                    latest_match_date desc nulls last,
                    region_ru asc,
                    player_id asc
            ) filter (where region_ru is not null)
        )[1] as region_ru,
        (
            array_agg(
                latest_team_name
                order by
                    latest_match_date desc nulls last,
                    (player_id = canonical_russia_player_id) desc,
                    latest_team_name asc,
                    player_id asc
            ) filter (where latest_team_name is not null)
        )[1] as latest_team_name,
        min(first_match_date) as first_match_date,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from mapped_slots
    group by canonical_russia_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.source_event_id,
        r.home_player_1_id,
        r.away_player_1_id,
        (
            {{ is_excluded_mart_event_family('russia', 'e.event_family') }}
            or {{ is_excluded_mart_round_stage('russia', 'r.round_stage') }}
        ) as is_rubber_mart_excluded,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.is_default_upstream
                        then coalesce(r.result_code_upstream, 'WO')
                    else 'PLAYED'
                end
            )
        ) as effective_result_code
    from {{ ref('stg_russia__rubbers') }} as r
    inner join {{ ref('stg_russia__events') }} as e
        on r.source_event_id = e.source_event_id
    left join {{ ref('russia_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and not r.is_self_match
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_russia_player_id,
        r.source_event_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_russia_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_russia_player_id,
        r.source_event_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_russia_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_russia_player_id,
        count(distinct source_event_id)::integer as event_count,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from rubber_appearances
    group by canonical_russia_player_id
)

select
    bi.canonical_russia_player_id,
    bi.russia_player_sk,
    bi.full_name,
    bi.given_name,
    bi.family_name,
    bi.name_ru,
    bi.gender,
    bc.country_code,
    bd.dob,
    bd.birth_year,
    pm.hand,
    pm.sport_title,
    pm.city_ru,
    pm.region_ru,
    pm.latest_team_name,
    pm.first_match_date,
    pm.latest_match_date,
    coalesce(mc.event_count, 0)::integer as event_count,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    pm.source_id_count,
    coalesce(mc.is_mart_excluded, true) as is_mart_excluded
from best_identity as bi
left join best_dob as bd
    on bi.canonical_russia_player_id = bd.canonical_russia_player_id
left join best_country as bc
    on bi.canonical_russia_player_id = bc.canonical_russia_player_id
inner join best_profile_meta as pm
    on bi.canonical_russia_player_id = pm.canonical_russia_player_id
left join match_counts as mc
    on bi.canonical_russia_player_id = mc.canonical_russia_player_id
