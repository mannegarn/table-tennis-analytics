{{ config(
    alias='dim_players',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL players dimension (1 row per compiled TTBL human, 156 rows), keyed on
-- unified player_sk (matching WTT's player_sk when reconciled to ittf_id, or
-- falling back to source_player_sk for TTBL-only players). Applies TTBL-keyed
-- manual overrides from seeds.player_profile_overrides cleanly.
select
    i.player_sk,
    i.source_player_sk,
    p.canonical_ttbl_player_id,
    i.ittf_id,
    coalesce(i.wtt_player_name, p.full_name) as player_name,
    p.first_name as player_given_name,
    p.last_name as player_family_name,
    coalesce(i.wtt_country_code, i.ttbl_country_code_ioc) as country_code,
    null::text as country_name,
    coalesce(i.wtt_organization_code, i.ttbl_country_code_ioc) as organization_code,
    null::text as organization_name,
    coalesce(i.wtt_dob, p.dob, o.dob) as dob,
    p.gender,
    coalesce(nullif(btrim(o.hand), ''), p.hand) as hand,
    coalesce(nullif(btrim(o.grip), ''), p.grip) as grip,
    nullif(btrim(o.style), '') as style,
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
inner join {{ ref('int_ttbl_player_identity') }} as i
    on p.canonical_ttbl_player_id = i.canonical_ttbl_player_id
left join {{ ref('player_profile_overrides') }} as o
    on
        nullif(btrim(o.ittf_id), '') is null
        and lower(nullif(btrim(o.source_system), '')) = 'ttbl'
        and nullif(btrim(o.source_player_id), '') = p.canonical_ttbl_player_id
