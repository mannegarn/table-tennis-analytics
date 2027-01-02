{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every distinct TTBL Damen person_id ('NU...' from
-- legacy matches_raw and 'clicktt:<id>' from dttb.click-tt.de
-- clicktt_matches_raw) to one canonical intra-source player ID
-- (canonical_ttbl_damen_player_id) and surrogate key (ttbl_damen_player_sk).
--
-- Resolution order:
--   1. Deterministic 1:1 clicktt:<id> -> NU... bridge built from overlapping
--      Finished singles slots in stg_ttbl_damen__clicktt_player_bridge
--      (guarded by folded name tokens, strict 1:1 cardinality, and no
--      conflicting manual intra-source merges or dual external overrides).
--   2. Verified intra-source manual overrides from
--      staging_corrections.player_identity_overrides
--      (source_system = 'ttbl_damen', target_source_system = 'ttbl_damen'),
--      composed cleanly on top of Stage 1.
with distinct_persons as (
    select distinct person_id
    from {{ ref('stg_ttbl_damen__players') }}
),

ttbl_damen_merges as (
    select
        nullif(btrim(source_player_id), '') as source_person_id,
        nullif(btrim(target_source_player_id), '') as target_person_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl_damen'
        and target_source_system = 'ttbl_damen'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
        and nullif(btrim(source_player_id), '')
        <> nullif(btrim(target_source_player_id), '')
),

ttbl_damen_external_override_ids as (
    select distinct nullif(btrim(source_player_id), '') as person_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl_damen'
        and coalesce(target_source_system, '') <> 'ttbl_damen'
        and nullif(btrim(source_player_id), '') is not null
),

safe_clicktt_links as (
    select
        b.clicktt_person_id,
        b.nu_person_id
    from {{ ref('stg_ttbl_damen__clicktt_player_bridge') }} as b
    left join ttbl_damen_merges as m_clicktt_src
        on b.clicktt_person_id = m_clicktt_src.source_person_id
    left join ttbl_damen_merges as m_nu_src
        on b.nu_person_id = m_nu_src.source_person_id
    left join ttbl_damen_external_override_ids as ext_clicktt
        on b.clicktt_person_id = ext_clicktt.person_id
    left join ttbl_damen_external_override_ids as ext_nu
        on b.nu_person_id = ext_nu.person_id
    where
        b.is_valid_1to1_bridge
        and m_clicktt_src.source_person_id is null
        and m_nu_src.source_person_id is null
        and not (
            ext_clicktt.person_id is not null
            and ext_nu.person_id is not null
        )
),

stage1_auto as (
    select
        p.person_id,
        coalesce(cl.nu_person_id, p.person_id) as auto_canonical_id,
        (cl.nu_person_id is not null) as is_clicktt_bridged
    from distinct_persons as p
    left join safe_clicktt_links as cl
        on p.person_id = cl.clicktt_person_id
),

manual_merges_resolved as (
    select
        mm.source_person_id,
        coalesce(tgt.auto_canonical_id, mm.target_person_id) as target_canonical_id
    from ttbl_damen_merges as mm
    left join stage1_auto as tgt
        on mm.target_person_id = tgt.person_id
),

resolved as (
    select
        s1.person_id,
        case
            when
                m_raw.target_canonical_id is not null
                and m_raw.target_canonical_id <> s1.person_id
                then m_raw.target_canonical_id
            when
                m_grp.target_canonical_id is not null
                and m_grp.target_canonical_id <> s1.person_id
                then m_grp.target_canonical_id
            else s1.auto_canonical_id
        end as canonical_ttbl_damen_player_id,
        case
            when
                (
                    m_raw.target_canonical_id is not null
                    and m_raw.target_canonical_id <> s1.person_id
                )
                or (
                    m_grp.target_canonical_id is not null
                    and m_grp.target_canonical_id <> s1.person_id
                )
                then 'manual_override'::text
            when s1.is_clicktt_bridged then 'clicktt_overlap_bridge'::text
            else 'direct'::text
        end as resolution_method
    from stage1_auto as s1
    left join manual_merges_resolved as m_raw
        on s1.person_id = m_raw.source_person_id
    left join manual_merges_resolved as m_grp
        on
            s1.auto_canonical_id = m_grp.source_person_id
            and s1.auto_canonical_id <> s1.person_id
)

select
    person_id,
    canonical_ttbl_damen_player_id,
    {{ source_player_sk("'ttbl_damen'", 'canonical_ttbl_damen_player_id') }}
        as ttbl_damen_player_sk,
    (canonical_ttbl_damen_player_id <> person_id) as is_merged_person_id,
    resolution_method
from resolved
