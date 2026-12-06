{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Cross-source identity crosswalk mapping each compiled TTBL Damen player
-- (1 row per canonical_ttbl_damen_player_id) to marts_wtt.dim_players.
-- Click-TT has no birth dates, so players are NEVER matched automatically:
--   1. manual_override (seeds.player_identity_overrides with target_ittf_id <> 'NONE')
--   2. manual_block    (seeds.player_identity_overrides with target_ittf_id = 'NONE';
--                       forces ittf_id = NULL and hides candidate warnings)
--   3. source_only     (deterministic source_player_sk('ttbl_damen', canonical_id))
with ttbl_damen_players as (
    select
        p.canonical_ttbl_damen_player_id,
        p.ttbl_damen_player_sk,
        p.full_name,
        p.nationality as ttbl_damen_nationality_raw,
        coalesce(iso.ioc_code, p.nationality) as ttbl_damen_country_code_ioc
    from {{ ref('int_ttbl_damen_players') }} as p
    left join {{ ref('iso3_to_ioc_country_codes') }} as iso
        on p.nationality = iso.iso3_code
),

manual_ittf_overrides as (
    select
        nullif(btrim(source_player_id), '') as canonical_ttbl_damen_player_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl_damen'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_ittf_id), '') is not null
        and upper(btrim(target_ittf_id)) <> 'NONE'
),

manual_blocks as (
    select distinct nullif(btrim(source_player_id), '') as canonical_ttbl_damen_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl_damen'
        and nullif(btrim(source_player_id), '') is not null
        and upper(coalesce(btrim(target_ittf_id), '')) = 'NONE'
),

resolved as (
    select
        t.canonical_ttbl_damen_player_id,
        t.ttbl_damen_player_sk as source_player_sk,
        t.full_name as ttbl_damen_full_name,
        t.ttbl_damen_nationality_raw,
        t.ttbl_damen_country_code_ioc,
        mo.target_ittf_id as ittf_id,
        case
            when mo.target_ittf_id is not null then 'manual_override'
            when mb.canonical_ttbl_damen_player_id is not null then 'manual_block'
            else 'source_only'
        end as match_method
    from ttbl_damen_players as t
    left join manual_ittf_overrides as mo
        on t.canonical_ttbl_damen_player_id = mo.canonical_ttbl_damen_player_id
    left join manual_blocks as mb
        on t.canonical_ttbl_damen_player_id = mb.canonical_ttbl_damen_player_id
)

select
    r.canonical_ttbl_damen_player_id,
    r.source_player_sk,
    {{ player_sk('r.ittf_id', "'ttbl_damen'", 'r.canonical_ttbl_damen_player_id') }}
        as player_sk,
    r.ittf_id,
    r.match_method,
    (r.ittf_id is not null) as is_wtt_matched,
    r.ttbl_damen_full_name,
    r.ttbl_damen_nationality_raw,
    r.ttbl_damen_country_code_ioc,
    w.player_name as wtt_player_name,
    w.dob as wtt_dob,
    w.country_code as wtt_country_code,
    w.organization_code as wtt_organization_code
from resolved as r
left join {{ ref('wtt__dim_players') }} as w
    on r.ittf_id = w.ittf_id
