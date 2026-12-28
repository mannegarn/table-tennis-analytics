{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-Korea player table (1 row per canonical_korea_player_id,
-- strictly scoped to Finished same-gender singles players). Consolidates manual
-- intra-Korea merges (e.g. ksoc:<id_no> -> kttp:<wr_id>) from
-- corrections.player_identity while keeping unlinked IDs separate.
-- Computes birth_year independently of exact dob so KSOC-only players retain
-- their roster birth_year for Review UI verification.
with mapped_slots as (
    select
        m.canonical_korea_player_id,
        m.korea_player_sk,
        m.player_id,
        p.player_name,
        p.player_given_name,
        p.player_family_name,
        p.name_ko,
        p.gender,
        p.country_code,
        p.dob,
        p.birth_year,
        p.height_cm,
        p.hand,
        p.grip,
        p.style,
        p.has_kttp_profile,
        p.has_ksoc_roster,
        p.latest_team_name,
        p.first_match_date,
        p.latest_match_date
    from {{ ref('int_korea_player_id_map') }} as m
    inner join {{ ref('stg_korea__players') }} as p
        on m.player_id = p.player_id
),

ranked_identity as (
    select
        canonical_korea_player_id,
        korea_player_sk,
        player_name as full_name,
        player_given_name as given_name,
        player_family_name as family_name,
        name_ko,
        gender,
        row_number() over (
            partition by canonical_korea_player_id
            order by
                (player_name is not null) desc,
                (gender is not null) desc,
                (player_id = canonical_korea_player_id) desc,
                has_kttp_profile desc,
                latest_match_date desc nulls last,
                player_name asc,
                player_id asc
        ) as rn
    from mapped_slots
),

best_identity as (
    select
        canonical_korea_player_id,
        korea_player_sk,
        full_name,
        given_name,
        family_name,
        name_ko,
        gender
    from ranked_identity
    where rn = 1
),

ranked_dob as (
    select
        canonical_korea_player_id,
        dob,
        row_number() over (
            partition by canonical_korea_player_id
            order by
                (player_id = canonical_korea_player_id) desc,
                has_kttp_profile desc,
                latest_match_date desc nulls last,
                dob asc,
                player_id asc
        ) as rn
    from mapped_slots
    where dob is not null
),

best_dob as (
    select
        canonical_korea_player_id,
        dob
    from ranked_dob
    where rn = 1
),

ranked_birth_year as (
    select
        canonical_korea_player_id,
        birth_year,
        row_number() over (
            partition by canonical_korea_player_id
            order by
                (dob is not null) desc,
                (player_id = canonical_korea_player_id) desc,
                has_kttp_profile desc,
                has_ksoc_roster desc,
                latest_match_date desc nulls last,
                birth_year asc,
                player_id asc
        ) as rn
    from mapped_slots
    where birth_year is not null
),

best_birth_year as (
    select
        canonical_korea_player_id,
        birth_year
    from ranked_birth_year
    where rn = 1
),

ranked_country as (
    select
        canonical_korea_player_id,
        country_code,
        row_number() over (
            partition by canonical_korea_player_id
            order by
                (player_id = canonical_korea_player_id) desc,
                has_kttp_profile desc,
                latest_match_date desc nulls last,
                country_code asc,
                player_id asc
        ) as rn
    from mapped_slots
    where country_code is not null
),

best_country as (
    select
        canonical_korea_player_id,
        country_code
    from ranked_country
    where rn = 1
),

best_profile_meta as (
    select
        canonical_korea_player_id,
        (
            array_agg(
                height_cm
                order by
                    (player_id = canonical_korea_player_id) desc,
                    has_kttp_profile desc,
                    latest_match_date desc nulls last,
                    height_cm asc,
                    player_id asc
            ) filter (where height_cm is not null)
        )[1] as height_cm,
        (
            array_agg(
                hand
                order by
                    (player_id = canonical_korea_player_id) desc,
                    has_kttp_profile desc,
                    latest_match_date desc nulls last,
                    hand asc,
                    player_id asc
            ) filter (where hand is not null)
        )[1] as hand,
        (
            array_agg(
                grip
                order by
                    (player_id = canonical_korea_player_id) desc,
                    has_kttp_profile desc,
                    latest_match_date desc nulls last,
                    grip asc,
                    player_id asc
            ) filter (where grip is not null)
        )[1] as grip,
        (
            array_agg(
                style
                order by
                    (player_id = canonical_korea_player_id) desc,
                    has_kttp_profile desc,
                    latest_match_date desc nulls last,
                    style asc,
                    player_id asc
            ) filter (where style is not null)
        )[1] as style,
        (
            array_agg(
                latest_team_name
                order by
                    latest_match_date desc nulls last,
                    has_kttp_profile desc,
                    (player_id = canonical_korea_player_id) desc,
                    latest_team_name asc,
                    player_id asc
            ) filter (where latest_team_name is not null)
        )[1] as latest_team_name,
        min(first_match_date) as first_match_date,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from mapped_slots
    group by canonical_korea_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.source_event_id,
        r.home_player_1_id,
        r.away_player_1_id,
        (
            {{ is_excluded_mart_event_family('korea', 'e.competition_family') }}
            or {{ is_excluded_mart_round_stage('korea', 'r.round_stage') }}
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
    from {{ ref('stg_korea__rubbers') }} as r
    inner join {{ ref('stg_korea__events') }} as e
        on r.source_event_id = e.source_event_id
    left join {{ ref('korea_match_score_overrides') }} as o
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
        m.canonical_korea_player_id,
        r.source_event_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_korea_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_korea_player_id,
        r.source_event_id,
        r.is_rubber_mart_excluded,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_korea_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_korea_player_id,
        count(distinct source_event_id)::integer as event_count,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total,
        not coalesce(bool_or(not is_rubber_mart_excluded), false)
            as is_mart_excluded
    from rubber_appearances
    group by canonical_korea_player_id
)

select
    bi.canonical_korea_player_id,
    bi.korea_player_sk,
    bi.full_name,
    bi.given_name,
    bi.family_name,
    bi.name_ko,
    bi.gender,
    bc.country_code,
    bd.dob,
    coalesce(
        extract(year from bd.dob)::smallint,
        bby.birth_year
    ) as birth_year,
    pm.height_cm,
    pm.hand,
    pm.grip,
    pm.style,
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
    on bi.canonical_korea_player_id = bd.canonical_korea_player_id
left join best_birth_year as bby
    on bi.canonical_korea_player_id = bby.canonical_korea_player_id
left join best_country as bc
    on bi.canonical_korea_player_id = bc.canonical_korea_player_id
inner join best_profile_meta as pm
    on bi.canonical_korea_player_id = pm.canonical_korea_player_id
left join match_counts as mc
    on bi.canonical_korea_player_id = mc.canonical_korea_player_id
