{{ config(
    alias='dim_players',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL Damen players dimension (1 row per compiled TTBL Damen human), keyed on
-- unified player_sk (matching WTT's player_sk when reconciled via manual
-- override, or falling back to source_player_sk for TTBL-Damen-only players).
-- WTT names, countries, and organizations strictly win when matched; applies
-- source_system = 'ttbl_damen' rows from seeds.player_profile_overrides.
select
    i.player_sk,
    i.source_player_sk,
    p.canonical_ttbl_damen_player_id,
    i.ittf_id,
    coalesce(i.wtt_player_name, p.full_name) as player_name,
    p.first_name as player_given_name,
    p.last_name as player_family_name,
    coalesce(i.wtt_country_code, i.ttbl_damen_country_code_ioc) as country_code,
    null::text as country_name,
    coalesce(
        i.wtt_organization_code,
        i.ttbl_damen_country_code_ioc
    ) as organization_code,
    null::text as organization_name,
    coalesce(i.wtt_dob, o.dob) as dob,
    p.gender,
    nullif(btrim(o.hand), '') as hand,
    nullif(btrim(o.grip), '') as grip,
    nullif(btrim(o.style), '') as style,
    null::text as head_shot,
    i.is_wtt_matched as has_wtt_profile,
    i.match_method,
    p.latest_season,
    p.latest_team_id,
    p.latest_team_name,
    p.latest_qttr_value,
    p.like_native,
    p.foreigner_type,
    p.person_id_count,
    p.season_count
from {{ ref('int_ttbl_damen_players') }} as p
inner join {{ ref('int_ttbl_damen_player_identity') }} as i
    on p.canonical_ttbl_damen_player_id = i.canonical_ttbl_damen_player_id
left join {{ ref('player_profile_overrides') }} as o
    on
        nullif(btrim(o.ittf_id), '') is null
        and lower(nullif(btrim(o.source_system), '')) = 'ttbl_damen'
        and nullif(btrim(o.source_player_id), '') = p.canonical_ttbl_damen_player_id
