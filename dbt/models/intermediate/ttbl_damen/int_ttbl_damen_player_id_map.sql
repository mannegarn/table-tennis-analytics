{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every distinct Click-TT person_id from
-- stg_ttbl_damen__players to one canonical intra-source player ID
-- (canonical_ttbl_damen_player_id) and surrogate key (ttbl_damen_player_sk),
-- applying verified intra-source merges from staging_corrections.player_identity_overrides.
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
),

resolved as (
    select
        p.person_id,
        coalesce(m.target_person_id, p.person_id) as canonical_ttbl_damen_player_id,
        (m.target_person_id is not null) as is_merged_person_id,
        case
            when m.target_person_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from distinct_persons as p
    left join ttbl_damen_merges as m
        on p.person_id = m.source_person_id
)

select
    person_id,
    canonical_ttbl_damen_player_id,
    {{ source_player_sk("'ttbl_damen'", 'canonical_ttbl_damen_player_id') }}
        as ttbl_damen_player_sk,
    is_merged_person_id,
    resolution_method
from resolved
