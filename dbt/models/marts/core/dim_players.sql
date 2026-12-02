-- Unified players dimension deduplicated on player_sk across WTT and TTBL.
-- Reconciled players strictly preserve WTT canonical names/metadata (required
-- by WTT commentary attribution) while letting TTBL backfill NULL dob/hand/grip/head_shot
-- and attach physical, sponsor, and TTBL club/QTTR enrichment; TTBL-only players appear
-- with their deterministic TTBL player_sk and IOC country/organization display names.
with country_lookup as (
    select
        country_code,
        max(country_name) as country_name
    from {{ ref('wtt__dim_players') }}
    where
        country_code is not null
        and country_name is not null
    group by country_code
),

org_lookup as (
    select
        organization_code,
        max(organization_name) as organization_name
    from {{ ref('wtt__dim_players') }}
    where
        organization_code is not null
        and organization_name is not null
    group by organization_code
),

merged as (
    select
        coalesce(w.player_sk, t.player_sk) as player_sk,
        coalesce(w.ittf_id, t.ittf_id) as ittf_id,
        coalesce(w.player_name, t.player_name) as player_name,
        coalesce(w.player_given_name, t.player_given_name) as player_given_name,
        coalesce(w.player_family_name, t.player_family_name) as player_family_name,
        coalesce(w.country_code, t.country_code) as country_code,
        coalesce(w.country_name, t.country_name) as raw_country_name,
        coalesce(w.organization_code, t.organization_code) as organization_code,
        coalesce(w.organization_name, t.organization_name) as raw_organization_name,
        coalesce(w.dob, t.dob) as dob,
        coalesce(w.gender, t.gender) as gender,
        coalesce(w.hand, t.hand) as hand,
        coalesce(w.grip, t.grip) as grip,
        coalesce(w.style, t.style) as style,
        coalesce(w.head_shot, t.head_shot) as head_shot,
        coalesce(w.has_wtt_profile, false) as has_wtt_profile,
        t.height_cm,
        t.weight_kg,
        t.latest_outfitter_company as equipment_sponsor,
        t.latest_team_name as ttbl_team_name,
        t.latest_qttr_value as ttbl_qttr_value
    from {{ ref('wtt__dim_players') }} as w
    full outer join {{ ref('ttbl__dim_players') }} as t
        on w.player_sk = t.player_sk
)

select
    m.player_sk,
    m.ittf_id,
    m.player_name,
    m.player_given_name,
    m.player_family_name,
    m.country_code,
    coalesce(m.raw_country_name, cl.country_name) as country_name,
    m.organization_code,
    coalesce(m.raw_organization_name, ol.organization_name) as organization_name,
    m.dob,
    m.gender,
    m.hand,
    m.grip,
    m.style,
    m.head_shot,
    m.has_wtt_profile,
    m.height_cm,
    m.weight_kg,
    m.equipment_sponsor,
    m.ttbl_team_name,
    m.ttbl_qttr_value
from merged as m
left join country_lookup as cl
    on m.country_code = cl.country_code
left join org_lookup as ol
    on m.organization_code = ol.organization_code
