{{ config(
    alias='dim_players',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Japan T.League players dimension (1 row per compiled T.League player), keyed
-- on unified player_sk (matching WTT's player_sk when reconciled, or falling
-- back to source_player_sk for T.League-only players). WTT names, countries,
-- and organizations strictly win when matched; applies source_system = 'tleague'
-- rows from seeds.player_profile_overrides. Keeps head_shot NULL per tleague.jp
-- operating rules (never redistribute scraped player images).
select
    i.player_sk,
    i.source_player_sk,
    p.canonical_tleague_player_id,
    i.ittf_id,
    coalesce(i.wtt_player_name, p.full_name) as player_name,
    null::text as player_given_name,
    null::text as player_family_name,
    coalesce(i.wtt_country_code, i.tleague_country_code) as country_code,
    null::text as country_name,
    coalesce(
        i.wtt_organization_code,
        i.tleague_country_code
    ) as organization_code,
    null::text as organization_name,
    coalesce(i.wtt_dob, p.dob, o.dob) as dob,
    p.gender,
    coalesce(nullif(btrim(o.hand), ''), p.hand) as hand,
    coalesce(nullif(btrim(o.grip), ''), p.grip) as grip,
    coalesce(nullif(btrim(o.style), ''), p.style) as style,
    null::text as head_shot,
    i.is_wtt_matched as has_wtt_profile,
    i.match_method,
    p.has_profile,
    p.name_ja,
    p.name_en,
    p.height_cm,
    p.world_ranking,
    p.best_world_ranking,
    p.latest_season,
    p.latest_team_slug,
    p.latest_team_name_ja,
    p.source_id_count
from {{ ref('int_tleague_players') }} as p
inner join {{ ref('int_tleague_player_identity') }} as i
    on p.canonical_tleague_player_id = i.canonical_tleague_player_id
left join {{ ref('player_profile_overrides') }} as o
    on
        nullif(btrim(o.ittf_id), '') is null
        and lower(nullif(btrim(o.source_system), '')) = 'tleague'
        and nullif(btrim(o.source_player_id), '') = p.canonical_tleague_player_id
