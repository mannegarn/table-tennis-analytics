{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known UK raw player_id (British League Premier
-- TTLeagues userId GUIDs and English Senior Nationals 'tte:<membership_no>'
-- IDs from stg_uk__players and Finished stg_uk__rubbers) to one canonical
-- intra-UK player ID and deterministic source surrogate key (uk_player_sk).
--
-- Resolution order:
--   1. Guarded exact 1:1 same-gender tte_membership_no link between British
--      League Premier and English Nationals (strictly requires unique non-null
--      positive tte_membership_no in each sub-source and identical gender;
--      never merges by name alone or name + country). Prefers whichever side
--      already owns an active WTT/cross-league override (else British League
--      GUID), and never auto-merges if both sides hold external overrides.
--   2. Verified intra-UK manual overrides from
--      staging_corrections.player_identity_overrides (source_system = 'uk',
--      target_source_system = 'uk'), composed cleanly with Stage 1 for strict
--      idempotence.
with known_players as (
    select player_id
    from {{ ref('stg_uk__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_1_id is not null

    union

    select home_player_2_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_2_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_1_id is not null

    union

    select away_player_2_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_2_id is not null
),

uk_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'uk'
        and target_source_system = 'uk'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
        and nullif(btrim(source_player_id), '') <> nullif(btrim(target_source_player_id), '')
),

uk_external_override_ids as (
    select distinct nullif(btrim(source_player_id), '') as player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'uk'
        and coalesce(target_source_system, '') <> 'uk'
        and nullif(btrim(source_player_id), '') is not null
),

bl_unique_membership as (
    select
        tte_membership_no,
        min(player_id) as bl_player_id,
        min(gender) as bl_gender
    from {{ ref('stg_uk__players') }}
    where
        player_source = 'british_league'
        and tte_membership_no is not null
        and tte_membership_no > 0
    group by tte_membership_no
    having count(*) = 1
),

nat_unique_membership as (
    select
        tte_membership_no,
        min(player_id) as nat_player_id,
        min(gender) as nat_gender
    from {{ ref('stg_uk__players') }}
    where
        player_source = 'nationals'
        and tte_membership_no is not null
        and tte_membership_no > 0
    group by tte_membership_no
    having count(*) = 1
),

safe_tte_links as (
    select
        case
            when
                ext_nat.player_id is not null
                and ext_bl.player_id is null
                then bl.bl_player_id
            else nat.nat_player_id
        end as source_player_id,
        case
            when
                ext_nat.player_id is not null
                and ext_bl.player_id is null
                then nat.nat_player_id
            else bl.bl_player_id
        end as target_player_id
    from bl_unique_membership as bl
    inner join nat_unique_membership as nat
        on
            bl.tte_membership_no = nat.tte_membership_no
            and bl.bl_gender = nat.nat_gender
    left join uk_merges as m_bl_src
        on bl.bl_player_id = m_bl_src.source_player_id
    left join uk_merges as m_nat_src
        on nat.nat_player_id = m_nat_src.source_player_id
    left join uk_external_override_ids as ext_bl
        on bl.bl_player_id = ext_bl.player_id
    left join uk_external_override_ids as ext_nat
        on nat.nat_player_id = ext_nat.player_id
    where
        m_bl_src.source_player_id is null
        and m_nat_src.source_player_id is null
        and not (
            ext_bl.player_id is not null
            and ext_nat.player_id is not null
        )
),

stage1_auto as (
    select
        kp.player_id,
        coalesce(tl.target_player_id, kp.player_id) as auto_canonical_id,
        (tl.target_player_id is not null) as is_tte_linked
    from known_players as kp
    left join safe_tte_links as tl
        on kp.player_id = tl.source_player_id
),

manual_merges_resolved as (
    select
        mm.source_player_id,
        coalesce(tgt.auto_canonical_id, mm.target_player_id) as target_canonical_id
    from uk_merges as mm
    left join stage1_auto as tgt
        on mm.target_player_id = tgt.player_id
),

resolved as (
    select
        s1.player_id,
        case
            when
                m_raw.target_canonical_id is not null
                and m_raw.target_canonical_id <> s1.player_id
                then m_raw.target_canonical_id
            when
                m_grp.target_canonical_id is not null
                and m_grp.target_canonical_id <> s1.player_id
                then m_grp.target_canonical_id
            else s1.auto_canonical_id
        end as canonical_uk_player_id,
        case
            when
                (
                    m_raw.target_canonical_id is not null
                    and m_raw.target_canonical_id <> s1.player_id
                )
                or (
                    m_grp.target_canonical_id is not null
                    and m_grp.target_canonical_id <> s1.player_id
                )
                then 'manual_override'::text
            when s1.is_tte_linked then 'tte_membership_no'::text
            else 'direct'::text
        end as resolution_method
    from stage1_auto as s1
    left join manual_merges_resolved as m_raw
        on s1.player_id = m_raw.source_player_id
    left join manual_merges_resolved as m_grp
        on
            s1.auto_canonical_id = m_grp.source_player_id
            and s1.auto_canonical_id <> s1.player_id
)

select
    player_id,
    canonical_uk_player_id,
    {{ source_player_sk("'uk'", 'canonical_uk_player_id') }}
        as uk_player_sk,
    (canonical_uk_player_id <> player_id) as is_merged_player_id,
    resolution_method
from resolved
