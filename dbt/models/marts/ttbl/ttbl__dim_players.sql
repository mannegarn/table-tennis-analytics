{{ config(
    alias='dim_players',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL players dimension (1 row per compiled TTBL human), keyed on
-- unified player_sk from intermediate.int_player_identity (WTT ittf|<id> when
-- matched, or anchor source_player_sk otherwise). Applies anchor-keyed and
-- self-keyed manual overrides from staging_corrections.player_profile_overrides cleanly.
select
    i.player_sk,
    i.source_player_sk,
    p.canonical_ttbl_player_id,
    i.ittf_id,
    coalesce(i.wtt_player_name, i.anchor_full_name, p.full_name) as player_name,
    p.first_name as player_given_name,
    p.last_name as player_family_name,
    coalesce(
        nullif(btrim(o_anchor.country_code), ''),
        nullif(btrim(o_self.country_code), ''),
        i.wtt_country_code,
        i.anchor_country_code_ioc,
        i.source_country_code_ioc
    ) as country_code,
    null::text as country_name,
    coalesce(
        nullif(btrim(o_anchor.country_code), ''),
        nullif(btrim(o_self.country_code), ''),
        i.wtt_organization_code,
        i.anchor_country_code_ioc,
        i.source_country_code_ioc
    ) as organization_code,
    null::text as organization_name,
    coalesce(
        i.wtt_dob,
        o_anchor.dob,
        o_self.dob,
        p.dob
    ) as dob,
    p.gender,
    coalesce(
        nullif(btrim(o_anchor.hand), ''),
        nullif(btrim(o_self.hand), ''),
        p.hand
    ) as hand,
    coalesce(
        nullif(btrim(o_anchor.grip), ''),
        nullif(btrim(o_self.grip), ''),
        p.grip
    ) as grip,
    coalesce(
        nullif(btrim(o_anchor.style), ''),
        nullif(btrim(o_self.style), '')
    ) as style,
    case
        when p.image_url ~* '^https?://' then p.image_url
        when p.image_url like '/%' then 'https://www.ttbl.de' || p.image_url
    end as head_shot,
    i.is_wtt_matched as has_wtt_profile,
    i.match_method,
    p.height_cm,
    p.weight_kg,
    p.nationality_secondary,
    p.latest_role,
    p.latest_league_team_id,
    p.latest_permanent_team_id,
    p.latest_team_name,
    p.latest_qttr_value,
    p.best_world_rank,
    p.latest_outfitter_company,
    p.latest_outfitter_website,
    p.latest_outfitter_link,
    case
        when p.action_image_url ~* '^https?://' then p.action_image_url
        when p.action_image_url like '/%' then 'https://www.ttbl.de' || p.action_image_url
    end as action_image_url,
    p.instagram_link,
    p.youtube_link,
    p.website_link
from {{ ref('int_ttbl_players') }} as p
inner join {{ ref('int_player_identity') }} as i
    on
        i.source_system = 'ttbl'
        and p.canonical_ttbl_player_id = i.canonical_source_player_id
left join {{ ref('player_profile_overrides') }} as o_anchor
    on
        nullif(btrim(o_anchor.ittf_id), '') is null
        and lower(nullif(btrim(o_anchor.source_system), '')) = i.anchor_source_system
        and nullif(btrim(o_anchor.source_player_id), '') = i.anchor_source_player_id
left join {{ ref('player_profile_overrides') }} as o_self
    on
        i.is_cross_league_linked
        and nullif(btrim(o_self.ittf_id), '') is null
        and lower(nullif(btrim(o_self.source_system), '')) = 'ttbl'
        and nullif(btrim(o_self.source_player_id), '') = p.canonical_ttbl_player_id
