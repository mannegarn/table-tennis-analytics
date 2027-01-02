{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Full known WTT/ITTF player catalog (1 row per ittf_id) combining WTT match
-- players from wtt__dim_players (priority 1) with remaining profiles from the
-- weekly full directory stg_wtt_player_directory (priority 2, enriched with
-- ITTF profiles and manual player_profile_overrides).
--
-- Keeps marts_wtt.dim_players and marts.dim_players scoped strictly to players
-- who played a match in the warehouse, while letting identity matching, review
-- candidate detection, and marts.dim_players enrichment resolve all ~57k ITTF IDs.
with directory_only as (
    select
        {{ player_sk('d.player_id') }} as player_sk,
        d.ittf_id,
        d.player_name,
        d.player_given_name,
        d.player_family_name,
        coalesce(nullif(btrim(o.country_code), ''), d.country_code) as country_code,
        case
            when
                nullif(btrim(o.country_code), '') is not null
                and nullif(btrim(o.country_code), '') is distinct from d.country_code
                then null::text
            else d.country_name
        end as country_name,
        coalesce(
            nullif(btrim(o.country_code), ''), d.organization_code
        ) as organization_code,
        case
            when
                nullif(btrim(o.country_code), '') is not null
                and nullif(btrim(o.country_code), '')
                is distinct from d.organization_code
                then null::text
            else d.organization_name
        end as organization_name,
        coalesce(o.dob, d.dob) as dob,
        d.gender,
        coalesce(nullif(btrim(o.hand), ''), d.normalized_hand, i.hand) as hand,
        coalesce(nullif(btrim(o.grip), ''), d.normalized_grip, i.grip) as grip,
        coalesce(nullif(btrim(o.style), ''), i.style) as style,
        d.head_shot,
        true as has_wtt_profile,
        false as in_wtt_dim_players
    from {{ ref('stg_wtt_player_directory') }} as d
    left join {{ ref('wtt__dim_players') }} as w
        on d.ittf_id = w.ittf_id
    left join {{ ref('ittf__dim_player_profiles') }} as i
        on d.player_id = i.player_id
    left join {{ ref('player_profile_overrides') }} as o
        on
            d.ittf_id = nullif(btrim(o.ittf_id), '')
            and nullif(btrim(o.ittf_id), '') is not null
    where w.ittf_id is null
)

select
    player_sk,
    ittf_id,
    player_name,
    player_given_name,
    player_family_name,
    country_code,
    country_name,
    organization_code,
    organization_name,
    dob,
    gender,
    hand,
    grip,
    style,
    head_shot,
    has_wtt_profile,
    true as in_wtt_dim_players
from {{ ref('wtt__dim_players') }}

union all

select
    player_sk,
    ittf_id,
    player_name,
    player_given_name,
    player_family_name,
    country_code,
    country_name,
    organization_code,
    organization_name,
    dob,
    gender,
    hand,
    grip,
    style,
    head_shot,
    has_wtt_profile,
    in_wtt_dim_players
from directory_only
